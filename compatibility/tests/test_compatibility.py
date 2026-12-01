"""Tests for consent-gated encrypted questionnaire, scoring, privacy, and deletion."""
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from applications.services import submit_application
from compatibility.models import CompatibilityResponse, QuestionnaireDeletionLog
from compatibility.scoring import compute_pairwise_compatibility, compute_room_group_compatibility
from compatibility.services import (
    delete_compatibility_response,
    get_own_compatibility_answers,
    save_compatibility_response,
)
from cycles.models import CycleStatus
from cycles.services import create_cycle


@pytest.fixture
def compat_env(db):
    admin = User.objects.create_user(
        username="cmp_admin",
        email="cmp_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden = User.objects.create_user(
        username="cmp_warden",
        email="cmp_warden@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    s1 = User.objects.create_user(username="cmp_s1", email="cs1@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s1, student_id="CS-1", programme="B.Tech", year_of_study=1, gender=Gender.MALE)
    s2 = User.objects.create_user(username="cmp_s2", email="cs2@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s2, student_id="CS-2", programme="B.Tech", year_of_study=1, gender=Gender.MALE)
    s3 = User.objects.create_user(username="cmp_s3", email="cs3@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s3, student_id="CS-3", programme="B.Tech", year_of_study=1, gender=Gender.MALE)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Compat Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    app1 = submit_application(s1, cycle)
    app2 = submit_application(s2, cycle)
    app3 = submit_application(s3, cycle)
    return {"admin": admin, "warden": warden, "s1": s1, "s2": s2, "s3": s3, "app1": app1, "app2": app2, "app3": app3}


@pytest.mark.django_db
def test_consent_required_encryption_at_rest_and_privacy_isolation(client, compat_env):
    s1, s2, admin, warden = compat_env["s1"], compat_env["s2"], compat_env["admin"], compat_env["warden"]
    app1 = compat_env["app1"]

    sample_answers = {
        "sleep_schedule": 1,
        "study_habits": 2,
        "cleanliness": 5,
        "noise_tolerance": 1,
        "daily_routine": 2,
    }

    # Explicit consent required at service & DB level
    with pytest.raises(ValidationError):
        save_compatibility_response(actor=s1, application=app1, consent_given=False, answers=sample_answers)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO compatibility_compatibilityresponse
                    (application_id, consent_given, encrypted_payload, updated_at)
                    VALUES (%s, 0, 'dummy', '2026-01-01 00:00:00')
                    """,
                    [app1.pk],
                )

    resp_obj = save_compatibility_response(actor=s1, application=app1, consent_given=True, answers=sample_answers)
    assert "sleep_schedule" not in resp_obj.encrypted_payload
    assert "cleanliness" not in resp_obj.encrypted_payload

    # Only owning student can decrypt/view raw responses
    assert get_own_compatibility_answers(s1, app1) == sample_answers
    for unauthorized in (s2, warden, admin):
        with pytest.raises(PermissionDenied):
            get_own_compatibility_answers(unauthorized, app1)
        client.force_login(unauthorized)
        assert client.get(reverse("compatibility:questionnaire", args=[app1.pk])).status_code == 403

    client.force_login(s1)
    page_html = client.get(reverse("compatibility:questionnaire", args=[app1.pk])).content.decode()
    assert "Roommate Compatibility Questionnaire" in page_html
    assert 'href="#"' not in page_html


@pytest.mark.django_db
def test_pairwise_and_group_scoring_and_deletion_workflow(client, compat_env):
    s1, s2, s3 = compat_env["s1"], compat_env["s2"], compat_env["s3"]
    app1, app2, app3 = compat_env["app1"], compat_env["app2"], compat_env["app3"]

    save_compatibility_response(
        actor=s1,
        application=app1,
        consent_given=True,
        answers={"sleep_schedule": 1, "study_habits": 1, "cleanliness": 5, "noise_tolerance": 1, "daily_routine": 1},
    )
    # Identical answers -> compatibility = 1.0
    save_compatibility_response(
        actor=s2,
        application=app2,
        consent_given=True,
        answers={"sleep_schedule": 1, "study_habits": 1, "cleanliness": 5, "noise_tolerance": 1, "daily_routine": 1},
    )
    # Maximally opposite answers -> compatibility = 0.0
    save_compatibility_response(
        actor=s3,
        application=app3,
        consent_given=True,
        answers={"sleep_schedule": 5, "study_habits": 5, "cleanliness": 1, "noise_tolerance": 5, "daily_routine": 5},
    )

    assert compute_pairwise_compatibility(app1, app2) == 1.0
    assert compute_pairwise_compatibility(app1, app3) == 0.0

    group_score = compute_room_group_compatibility(app1, [app2, app3])
    assert 0.0 <= group_score <= 1.0
    assert group_score == pytest.approx((1.0 + 0.0 + 0.0) / 3.0, abs=1e-3)

    # Deletion via HTTP by another student is blocked (403)
    client.force_login(s2)
    assert (
        client.post(
            reverse("compatibility:delete", args=[app1.pk]),
            data={"confirm_delete": True, "reason": "Unauthorized"},
        ).status_code
        == 403
    )

    # Owning student deletes questionnaire data permanently
    client.force_login(s1)
    del_resp = client.post(
        reverse("compatibility:delete", args=[app1.pk]),
        data={"confirm_delete": True, "reason": "Privacy preference"},
    )
    assert del_resp.status_code == 302
    assert not CompatibilityResponse.objects.filter(application=app1).exists()
    assert QuestionnaireDeletionLog.objects.filter(application=app1, requested_by=s1).exists()

    # Refresh app1 relation cache and verify neutral fallback scoring
    app1.refresh_from_db()
    assert compute_pairwise_compatibility(app1, app2) == 0.5
