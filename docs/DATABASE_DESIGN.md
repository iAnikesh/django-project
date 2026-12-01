# Database Design (`docs/DATABASE_DESIGN.md`)

**Database:** SQLite with `PRAGMA foreign_keys = ON` activated on every connection (`config/db.py`).

## Models by Application (23 Models Across 5 Apps)

### 1. `apps.accounts` (2 models)
- **`User` (`accounts_user`):** `AbstractUser` with unique `email`, `role` (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`), `phone_number`, and SQLite check constraint `accounts_user_valid_role`.
- **`StudentProfile` (`accounts_studentprofile`):** `OneToOne -> User`, unique `student_id`, `programme`, `year_of_study` (`1..10`), `gender`, `quota_category`, `requires_accessibility`, `accessibility_notes`, `emergency_contact`.

### 2. `apps.hostel` (7 models)
- **`Hostel -> Block -> Floor -> Room -> Bed`:** Clean hierarchical physical inventory with unique constraints per parent (`hostel_unique_block_name`, `hostel_unique_floor_number`, `hostel_unique_room_number`, `hostel_unique_bed_number`) and capacity/gender/status check constraints.
- **`WardenAssignment`:** Maps `User[WARDEN]` to `Hostel` with `unique(warden, hostel)` and active flag.
- **`AllocationCycle`:** `name`, `academic_year`, `opening_date`, `closing_date` (`closing >= opening`), `status`, `required_documents` JSON list, `eligible_programmes`, `min_year_of_study`..`max_year_of_study`, `require_document_verification`, `quota_limits` JSON dict.

### 3. `apps.applications` (5 models)
- **`Application`:** `FK -> User`, `FK -> AllocationCycle`, `unique(student, cycle)`, `status`, `document_verification_status`, `verified_by`, `verified_at`, `verification_notes`.
- **`ApplicationDocument`:** `FK -> Application`, `document_type`, `file` (`media/documents/...`), `original_filename`.
- **`EligibilityResult`:** `FK -> Application`, `passed`, `summary`, `details` (JSON criterion checklist), `evaluated_at`.
- **`Preference`:** `OneToOne -> Application`, `preferred_hostel_1/2/3` FKs -> `Hostel`, `preferred_room_type`, `secondary_room_type`, `preferred_roommate` FK -> `User`, `is_locked`.
- **`CompatibilityResponse`:** `OneToOne -> Application`, `consent_given` (`CHECK consent_given = 1`), integer Likert (`1..5`) columns (`sleep_schedule`, `study_habits`, `noise_preference`, `cleanliness`, `daily_routine`).

### 4. `apps.allocation` (8 models)
- **`AllocationRun`:** `FK -> AllocationCycle`, `triggered_by`, `execution_mode` (`HTTP_SYNC`/`MANAGEMENT_COMMAND`), `status` (`RUNNING`/`COMPLETED`/`FAILED`), `random_seed`, `algorithm_version`, `allocated_count`, `waitlisted_count`, `error_details`.
- **`AllocationDraft`:** `OneToOne -> AllocationRun`, `FK -> AllocationCycle`, `status` (`DRAFT`/`UNDER_REVIEW`/`APPROVED`/`PUBLISHED`), `published_by`, `published_at`.
- **`AllocationAssignment`:** `FK -> AllocationDraft`, `FK -> Application`, `FK -> Bed`, `score`, `explanation`, `is_override`, `unique(draft, application)` & `unique(draft, bed)`.
- **`Approval`:** `FK -> AllocationDraft`, `FK -> Hostel`, `FK -> User[WARDEN]`, `comments`, `approved_at`, `published_by`, `published_at`, `unique(draft, hostel)`.
- **`Override`:** `FK -> AllocationAssignment`, `FK -> User[WARDEN]`, `old_bed`, `new_bed`, `reason` (`CHECK reason != ''`).
- **`WaitlistEntry`:** `FK -> AllocationCycle`, `FK -> AllocationDraft`, `FK -> Application`, `position` (`>= 1`), `status` (`WAITING`/`PROMOTED`/`REMOVED`), `unique(cycle, application)`.
- **`AllocationLetter`:** `OneToOne -> AllocationAssignment`, unique `letter_number`, `pdf_file` (`media/letters/...`), `generated_at`.
- **`AuditLog`:** `actor`, `actor_username`, `action`, `target_type`, `target_id`, `hostel`, `summary`, `created_at`.
*(Count note: `8` models in `allocation` + `2 + 7 + 5 + 1` = **23 domain models** total, down cleanly from 31.)*

### 5. `apps.notifications` (1 model)
- **`Notification`:** `FK -> User`, `title`, `message`, `category`, `related_url`, `is_read`, `email_sent`, `created_at`.
