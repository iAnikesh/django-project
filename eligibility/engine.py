"""Pure deterministic eligibility rule evaluation engine."""
from dataclasses import dataclass

from django.db.models import Q

from applications.models import Application, VerificationStatus
from cycles.models import EligibilityRule, RuleOperator, RuleType
from inventory.models import Bed, BedStatus


@dataclass(frozen=True)
class RuleEvaluationOutcome:
    """Result of evaluating one EligibilityRule against an Application."""

    passed: bool
    explanation: str


def _normalize_list(rule_value: dict) -> list[str]:
    raw_values = rule_value.get("values")
    if raw_values is None and "value" in rule_value:
        raw_values = [rule_value["value"]]
    if not isinstance(raw_values, list):
        raw_values = [raw_values] if raw_values is not None else []
    return [str(v).strip().upper() for v in raw_values if str(v).strip()]


def _compare_scalar_list(actual_str: str, operator: str, rule_value: dict, label: str) -> RuleEvaluationOutcome:
    allowed = _normalize_list(rule_value)
    actual_norm = actual_str.strip().upper()
    if operator == RuleOperator.IN:
        passed = actual_norm in allowed
        return RuleEvaluationOutcome(
            passed=passed,
            explanation=(
                f"{label} '{actual_str}' is in allowed set {allowed}."
                if passed
                else f"{label} '{actual_str}' is not in allowed set {allowed}."
            ),
        )
    if operator == RuleOperator.NOT_IN:
        passed = actual_norm not in allowed
        return RuleEvaluationOutcome(
            passed=passed,
            explanation=(
                f"{label} '{actual_str}' is not excluded."
                if passed
                else f"{label} '{actual_str}' is in excluded set {allowed}."
            ),
        )
    if operator == RuleOperator.EQUALS:
        target = allowed[0] if allowed else ""
        passed = actual_norm == target
        return RuleEvaluationOutcome(
            passed=passed,
            explanation=(
                f"{label} '{actual_str}' matches '{target}'."
                if passed
                else f"{label} '{actual_str}' does not match required '{target}'."
            ),
        )
    return RuleEvaluationOutcome(False, f"Unsupported operator '{operator}' for {label}.")


def _compare_numeric(actual_val: int, operator: str, rule_value: dict, label: str) -> RuleEvaluationOutcome:
    if operator in {RuleOperator.IN, RuleOperator.NOT_IN}:
        return _compare_scalar_list(str(actual_val), operator, rule_value, label)

    raw_target = rule_value.get("value")
    if raw_target is None and isinstance(rule_value.get("values"), list) and rule_value["values"]:
        raw_target = rule_value["values"][0]
    try:
        target = int(raw_target)
    except (TypeError, ValueError):
        return RuleEvaluationOutcome(False, f"Invalid numeric rule configuration for {label}.")

    if operator == RuleOperator.MIN:
        passed = actual_val >= target
        return RuleEvaluationOutcome(
            passed=passed,
            explanation=(
                f"{label} ({actual_val}) meets minimum requirement (>= {target})."
                if passed
                else f"{label} ({actual_val}) is below minimum requirement ({target})."
            ),
        )
    if operator == RuleOperator.MAX:
        passed = actual_val <= target
        return RuleEvaluationOutcome(
            passed=passed,
            explanation=(
                f"{label} ({actual_val}) meets maximum limit (<= {target})."
                if passed
                else f"{label} ({actual_val}) exceeds maximum limit ({target})."
            ),
        )
    if operator == RuleOperator.EQUALS:
        passed = actual_val == target
        return RuleEvaluationOutcome(
            passed=passed,
            explanation=(
                f"{label} ({actual_val}) equals {target}."
                if passed
                else f"{label} ({actual_val}) does not equal {target}."
            ),
        )
    return RuleEvaluationOutcome(False, f"Unsupported numeric operator '{operator}' for {label}.")


def evaluate_rule(rule: EligibilityRule, application: Application) -> RuleEvaluationOutcome:
    """Evaluate a single EligibilityRule deterministically against an Application."""
    profile = getattr(application.student, "student_profile", None)
    if profile is None:
        return RuleEvaluationOutcome(False, "Student profile is missing.")

    value_cfg = rule.rule_value or {}

    if rule.rule_type == RuleType.PROGRAMME:
        return _compare_scalar_list(profile.programme, rule.operator, value_cfg, "Programme")

    if rule.rule_type == RuleType.YEAR_OF_STUDY:
        return _compare_numeric(profile.year_of_study, rule.operator, value_cfg, "Year of study")

    if rule.rule_type == RuleType.FEE_CATEGORY:
        return _compare_scalar_list(profile.fee_category, rule.operator, value_cfg, "Fee category")

    if rule.rule_type == RuleType.QUOTA_CATEGORY:
        return _compare_scalar_list(profile.quota_category, rule.operator, value_cfg, "Quota category")

    if rule.rule_type == RuleType.ACCESSIBILITY:
        if rule.operator == RuleOperator.EQUALS:
            expected_raw = value_cfg.get("value")
            if expected_raw is None and isinstance(value_cfg.get("values"), list) and value_cfg["values"]:
                expected_raw = value_cfg["values"][0]
            expected = str(expected_raw).strip().lower() in {"1", "true", "yes"}
            passed = profile.requires_accessibility == expected
            return RuleEvaluationOutcome(
                passed=passed,
                explanation=(
                    f"Accessibility requirement ({profile.requires_accessibility}) matches policy ({expected})."
                    if passed
                    else f"Accessibility requirement ({profile.requires_accessibility}) does not match policy ({expected})."
                ),
            )
        if not profile.requires_accessibility:
            return RuleEvaluationOutcome(True, "Student does not require special accessibility accommodation.")
        has_accessible_bed = (
            Bed.objects.filter(
                status=BedStatus.AVAILABLE,
                room__is_active=True,
                room__floor__block__hostel__is_active=True,
            )
            .filter(Q(is_accessible=True) | Q(room__is_accessible=True))
            .exists()
        )
        return RuleEvaluationOutcome(
            passed=has_accessible_bed,
            explanation=(
                "Accessible hostel bed inventory is available for student requirement."
                if has_accessible_bed
                else "No available accessible beds found in active hostel inventory."
            ),
        )

    if rule.rule_type == RuleType.DOCUMENT_VERIFICATION:
        if application.document_verification_status == VerificationStatus.REJECTED:
            return RuleEvaluationOutcome(False, "Supporting documents were rejected during verification.")
        if application.document_verification_status != VerificationStatus.VERIFIED:
            return RuleEvaluationOutcome(False, "Supporting documents have not yet been verified by Hostel Admin.")

        required_docs = [str(d).strip().lower() for d in (application.cycle.required_documents or []) if str(d).strip()]
        if required_docs:
            verified_types = {
                doc.document_type.strip().lower()
                for doc in application.documents.filter(verification_status=VerificationStatus.VERIFIED)
            }
            missing = [doc for doc in required_docs if doc not in verified_types]
            if missing:
                return RuleEvaluationOutcome(
                    False,
                    f"Missing verified required documents: {', '.join(missing)}.",
                )
        return RuleEvaluationOutcome(True, "All required supporting documents are uploaded and verified.")

    return RuleEvaluationOutcome(False, f"Unsupported rule type '{rule.rule_type}'.")
