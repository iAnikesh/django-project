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
