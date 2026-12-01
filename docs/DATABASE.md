# Database Documentation (`docs/DATABASE.md`)

This project uses **SQLite** with `PRAGMA foreign_keys = ON` enforced on every connection via `config/db.py`.

## Phase 1 Tables & Constraints

### `accounts_user` (`accounts.User`)
Custom `AbstractUser` model storing authentication identity and role membership.
- **Key fields:** `username` (unique), `email` (unique), `role` (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`), `phone_number`, `is_active`, `is_staff`, `is_superuser`.
- **SQLite constraint:**
  - `accounts_user_valid_role`: `CHECK (role IN ('STUDENT', 'WARDEN', 'HOSTEL_ADMIN'))`

### `accounts_studentprofile` (`accounts.StudentProfile`)
1-to-1 profile for users with role `STUDENT`.
- **Key fields:** `user_id` (unique FK -> `accounts_user`), `student_id` (unique), `programme`, `year_of_study`, `gender`, `fee_category`, `quota_category`, `requires_accessibility`, `accessibility_notes`, `emergency_contact_name`, `emergency_contact_phone`.
- **SQLite constraints:**
  - `accounts_student_valid_year_of_study`: `year_of_study BETWEEN 1 AND 10`
  - `accounts_student_valid_gender`, `accounts_student_valid_fee_category`, `accounts_student_valid_quota_category`

### `accounts_wardenprofile` (`accounts.WardenProfile`)
1-to-1 staff profile for users with role `WARDEN`.
- **Key fields:** `user_id` (unique FK -> `accounts_user`), `employee_id` (unique), `department`, `office_location`.

### `accounts_systemsetting` (`accounts.SystemSetting`)
Singleton system configuration managed strictly by `HOSTEL_ADMIN`.
- **Key fields:** `institution_name`, `academic_session_label`, `allow_student_registration`, `default_allocation_seed`, soft-constraint default weights (`weight_hostel_preference`, `weight_room_type_preference`, `weight_roommate_compatibility`, `weight_programme_cohort`), `max_hostel_preferences`, `email_notifications_enabled`, `updated_by_id`.
- **SQLite constraints:** Non-negative weights (`>= 0.0`) and `max_hostel_preferences >= 1` (sum-to-1.0 validation enforced in `SystemSetting.clean()`).

### `audit_auditentry` (`audit.AuditEntry`)
Append-only audit trail recording system mutations and security events.
- **Key fields:** `actor_id` (nullable FK -> `accounts_user`, `SET_NULL`), `actor_username`, `actor_role`, `action`, `entity_type`, `entity_id`, `hostel_id`, `timestamp`, `change_summary`, `metadata` (JSON).
- **Immutability:** Application-level guards in `AuditEntry.save()` and `AuditEntry.delete()` raise `PermissionDenied` on updates/deletes; Django Admin registration is read-only.

## Phase 2 Tables & Constraints (`inventory`)

### `inventory_hostel` (`inventory.Hostel`)
- **Key fields:** `name` (unique), `code` (unique), `hostel_type` (`BOYS`, `GIRLS`, `COED`), `address`, `description`, `is_active`.
- **SQLite constraint:** `inventory_hostel_valid_type`.

### `inventory_block` (`inventory.Block`)
- **Key fields:** `hostel_id` (FK -> `inventory_hostel`), `name`, `gender_restriction` (`MALE`, `FEMALE`, `MIXED`).
- **SQLite constraints:** `inventory_block_unique_hostel_name` on `(hostel_id, name)`, `inventory_block_valid_gender`.

### `inventory_floor` (`inventory.Floor`)
- **Key fields:** `block_id` (FK -> `inventory_block`), `floor_number` (`PositiveSmallIntegerField`).
- **SQLite constraint:** `inventory_floor_unique_block_number` on `(block_id, floor_number)`.

### `inventory_room` (`inventory.Room`)
- **Key fields:** `floor_id` (FK -> `inventory_floor`), `room_number`, `room_type` (`SINGLE`, `DOUBLE`, `TRIPLE`, `DORMITORY`), `capacity`, `is_accessible`, `accessibility_notes`, `gender_restriction` (`INHERIT`, `MALE`, `FEMALE`, `MIXED`), `is_active`.
- **SQLite constraints:** `inventory_room_unique_floor_number` on `(floor_id, room_number)`, `inventory_room_positive_capacity` (`capacity >= 1`), `inventory_room_valid_type`, `inventory_room_valid_gender`.

### `inventory_bed` (`inventory.Bed`)
- **Key fields:** `room_id` (FK -> `inventory_room`), `bed_number`, `is_accessible`, `status` (`AVAILABLE`, `RESERVED`, `ALLOCATED`, `UNDER_MAINTENANCE`), `notes`.
- **SQLite constraints:** `inventory_bed_unique_room_number` on `(room_id, bed_number)`, `inventory_bed_valid_status`.
- **Service/Model invariant:** Number of beds in a room cannot exceed `room.capacity`.

### `inventory_wardenassignment` (`inventory.WardenAssignment`)
- **Key fields:** `warden_id` (FK -> `accounts_user`), `hostel_id` (FK -> `inventory_hostel`), `assigned_by_id` (FK -> `accounts_user`), `assigned_at`, `is_active`.
- **SQLite constraint:** `inventory_unique_warden_hostel` on `(warden_id, hostel_id)`.
- **Validation:** Only users with `role == WARDEN` can be assigned.

## Phase 3 Tables & Constraints (`cycles`, `applications`, `eligibility`)

### `cycles_allocationcycle` (`cycles.AllocationCycle`)
- **Key fields:** `name` (unique), `academic_year`, `opening_date`, `closing_date`, `status` (`DRAFT`, `OPEN`, `CLOSED`, `ALLOCATED`, `PUBLISHED`, `ARCHIVED`), `required_documents` (JSON list), `description`, `created_by_id`.
- **SQLite constraints:** `cycles_closing_on_or_after_opening` (`closing_date >= opening_date`), `cycles_valid_status`.

### `cycles_cyclequota` (`cycles.CycleQuota`)
- **Key fields:** `cycle_id` (FK -> `cycles_allocationcycle`), `quota_category`, `seat_limit`.
- **SQLite constraints:** `cycles_unique_quota_per_cycle` on `(cycle_id, quota_category)`, `cycles_valid_quota_category`.

### `cycles_eligibilityrule` (`cycles.EligibilityRule`)
- **Key fields:** `cycle_id` (FK -> `cycles_allocationcycle`), `name`, `rule_type`, `operator`, `rule_value` (JSON), `is_mandatory`, `is_active`.
- **SQLite constraints:** `cycles_valid_rule_type`, `cycles_valid_rule_operator`.

### `applications_application` (`applications.Application`)
- **Key fields:** `student_id` (FK -> `accounts_user`), `cycle_id` (FK -> `cycles_allocationcycle`), `status`, `document_verification_status`, `verified_by_id`, `verified_at`, `verification_notes`, `statement_of_need`, `submitted_at`.
- **SQLite constraints:** `applications_unique_student_cycle` on `(student_id, cycle_id)`, `applications_valid_status`, `applications_valid_doc_status`.

### `applications_supportingdocument` (`applications.SupportingDocument`)
- **Key fields:** `application_id` (FK -> `applications_application`), `document_type`, `file`, `original_filename`, `file_size_bytes`, `verification_status`, `reviewer_notes`, `uploaded_at`.
- **Security:** Uploads validated for extension, size (5 MB), and file header signatures; downloads served solely through `applications:download_document` with object-level authorization.

### `eligibility_eligibilityresult` (`eligibility.EligibilityResult`)
- **Key fields:** `application_id` (FK -> `applications_application`), `rule_id` (nullable FK -> `cycles_eligibilityrule`), `evaluation_batch` (UUID), `rule_name`, `rule_type`, `is_mandatory`, `passed`, `explanation`, `evaluated_at`.

## Phase 4 Tables & Constraints (`preferences`, `compatibility`)

### `preferences_preference` (`preferences.Preference`)
- **Key fields:** `application_id` (unique FK -> `applications_application`), `ranked_room_types` (JSON ordered list), `is_locked`, `locked_at`, `created_at`, `updated_at`.

### `preferences_hostelpreference` (`preferences.HostelPreference`)
- **Key fields:** `preference_id` (FK -> `preferences_preference`), `hostel_id` (FK -> `inventory_hostel`), `rank`.
- **SQLite constraints:** `preferences_unique_hostel_rank` on `(preference_id, rank)`, `preferences_unique_hostel_choice` on `(preference_id, hostel_id)`, `preferences_hostel_rank_positive` (`rank >= 1`).

### `preferences_roommatepreference` (`preferences.RoommatePreference`)
- **Key fields:** `preference_id` (FK -> `preferences_preference`), `preferred_student_id` (FK -> `accounts_user`), `rank`.
- **SQLite constraints:** `preferences_unique_roommate_rank` on `(preference_id, rank)`, `preferences_unique_roommate_choice` on `(preference_id, preferred_student_id)`, `preferences_roommate_rank_positive` (`rank >= 1`).

### `compatibility_compatibilityresponse` (`compatibility.CompatibilityResponse`)
- **Key fields:** `application_id` (unique FK -> `applications_application`), `consent_given`, `consent_timestamp`, `encrypted_payload` (Fernet ciphertext token), `updated_at`.
- **SQLite constraint:** `compatibility_consent_required` (`consent_given = 1`).
- **Privacy:** Plaintext lifestyle answers are never persisted in SQLite and never exposed to other users.

### `compatibility_questionnairedeletionlog` (`compatibility.QuestionnaireDeletionLog`)
- **Key fields:** `application_id` (FK -> `applications_application`), `requested_by_id` (FK -> `accounts_user`), `deleted_at`, `reason`.

## Phase 5 Tables & Constraints (`allocation`, `waitlist`)

### `allocation_allocationrun` (`allocation.AllocationRun`)
- **Key fields:** `cycle_id` (FK -> `cycles_allocationcycle`), `triggered_by_id`, `execution_mode` (`HTTP_SYNC`, `MANAGEMENT_COMMAND`), `status` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`), `progress_percent`, `total_candidates`, `processed_count`, `allocated_count`, `waitlisted_count`, `random_seed`, `algorithm_version`, `configuration_snapshot` (JSON), `error_message`, `started_at`, `completed_at`.
- **SQLite constraints:** `allocation_run_valid_exec_mode`, `allocation_run_valid_status`, `allocation_run_valid_progress` (`progress_percent <= 100`).

### `allocation_allocationdraft` (`allocation.AllocationDraft`)
- **Key fields:** `allocation_run_id` (unique FK -> `allocation_allocationrun`), `cycle_id`, `status` (`DRAFT`, `UNDER_REVIEW`, `APPROVED`, `PUBLISHED`), `created_at`, `updated_at`.
- **SQLite constraint:** `allocation_draft_valid_status`.

### `allocation_allocationassignment` (`allocation.AllocationAssignment`)
- **Key fields:** `draft_id` (FK -> `allocation_allocationdraft`), `application_id` (FK -> `applications_application`), `bed_id` (FK -> `inventory_bed`), `total_score`, `score_breakdown` (JSON), `explanation`, `is_override`, `is_active`.
- **SQLite constraints:** `allocation_unique_app_per_draft` on `(draft_id, application_id)`, `allocation_unique_bed_per_draft` on `(draft_id, bed_id)`.

### `waitlist_waitlistentry` & `waitlist_waitlistmovement` (`waitlist`)
- **Key fields (`WaitlistEntry`):** `cycle_id`, `draft_id`, `application_id`, `position`, `status` (`WAITING`, `PROMOTED`, `REMOVED`, `EXPIRED`), `priority_score`, `reason`.
- **SQLite constraints:** `waitlist_unique_waiting_app_per_cycle` (partial unique index where `status='WAITING'`), `waitlist_unique_app_per_draft`, `waitlist_positive_position`, `waitlist_valid_status`.

## Phase 6 Tables & Constraints (`review`, `publication`)

### `review_override` (`review.Override`)
- **Key fields:** `original_assignment_id` (FK -> `allocation_allocationassignment`), `warden_id` (FK -> `accounts_user`), `old_bed_id`, `new_bed_id`, `reason`, `overridden_at`.
- **SQLite constraint:** `review_override_nonempty_reason` (`reason != ''`).

### `review_approval` (`review.Approval`)
- **Key fields:** `draft_id` (FK -> `allocation_allocationdraft`), `hostel_id` (FK -> `inventory_hostel`), `approving_warden_id` (FK -> `accounts_user`), `comments`, `approved_at`.
- **SQLite constraint:** `review_unique_approval_per_draft_hostel` on `(draft_id, hostel_id)`.

### `publication_hostelpublication` (`publication.HostelPublication`)
- **Key fields:** `draft_id`, `hostel_id`, `approval_id` (FK -> `review_approval`, `PROTECT`), `published_by_id`, `published_at`.
- **SQLite constraint:** `publication_unique_draft_hostel` on `(draft_id, hostel_id)`.
- **Governance invariant:** Enforced in `publication/services.py` (never via SQLite `CHECK` across related tables): no draft hostel slice may be published without a recorded `Approval` row, and published allocations are immutable.

## Phase 7 Tables

### `notifications_notification` (`notifications.Notification`)
- **Key fields:** `recipient_id` (FK -> `accounts_user`, `CASCADE`), `created_by_id` (FK -> `accounts_user`, `SET_NULL`, nullable), `title`, `message`, `category` (`SYSTEM`, `APPLICATION`, `ELIGIBILITY`, `ALLOCATION`, `PUBLICATION`, `WAITLIST`), `related_url`, `is_read`, `read_at`, `email_sent`, `created_at`.
- **SQLite constraint:** `notifications_valid_category` (`category IN (...)`).
- **Notes:** Created synchronously alongside optional `django.core.mail.send_mail` dispatch when `SystemSetting.email_notifications_enabled` is `True`. The `analytics` app owns no database tables and computes role-scoped aggregates from existing SQLite tables.

