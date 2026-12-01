# Allocation Algorithm Documentation (`docs/ALLOCATION_ALGORITHM.md`)

## 1. Execution Architecture
- **Synchronous In-Process Engine:** Implemented in pure Python across `allocation/constraints.py`, `allocation/scoring.py`, `allocation/engine.py`, and `allocation/services.py`.
- **Two Entry Points (No Redis / No Celery):**
  1. **HTTP Service (`execute_allocation_run(..., execution_mode="HTTP_SYNC")`):** Triggered by Hostel Admin from the UI for standard academic datasets.
  2. **Management Command (`python manage.py run_allocation --cycle-id <id>`):** Executed outside HTTP requests for larger datasets.
- **Transactional Atomicity:** `AllocationDraft`, `AllocationAssignment`, `WaitlistEntry`, and `WaitlistMovement` records are committed inside `transaction.atomic()`. Any mid-run exception rolls back all draft/assignment changes while recording `status=FAILED`, `error_message`, and `completed_at` on `AllocationRun`.

## 2. Candidate Ordering & Filtering
1. Only applications with `status = ELIGIBLE` for the target cycle enter the solver.
2. Only beds with `status = AVAILABLE` inside active rooms (`Room.is_active=True`) and active hostels (`Hostel.is_active=True`) are eligible for assignment.
3. Candidates are sorted deterministically by:
   - Accessibility need priority (`requires_accessibility=True` first so accessible beds are not consumed unnecessarily by non-accessible applicants),
   - Submission timestamp (`submitted_at` ascending),
   - Application primary key (`id` ascending).

## 3. Hard Constraints (`allocation/constraints.py`)
Every candidate `(application, bed)` assignment must satisfy all 7 mandatory constraints:
1. **Single Bed per Student:** An application cannot hold more than one bed in a draft (`allocation_unique_app_per_draft`).
2. **Single Student per Bed:** A bed cannot be assigned to more than one application in a draft (`allocation_unique_bed_per_draft`).
3. **Gender Restrictions:** Enforces `Hostel.hostel_type` (`BOYS`/`GIRLS`/`COED`) and `Room.effective_gender_restriction` (`MALE`/`FEMALE`/`MIXED`).
4. **Reservation Quota Limits:** Enforces cycle-level `CycleQuota.seat_limit` per `quota_category`.
5. **Accessibility Requirements:** Applicants with `requires_accessibility=True` are matched only to beds where `bed.is_accessible` or `room.is_accessible` is `True`.
6. **Bed Availability:** Only `AVAILABLE` beds in active rooms and active hostels can be selected.
7. **Room Capacity:** Pre-existing `ALLOCATED` beds plus draft occupants in a room cannot exceed `Room.capacity`.

## 4. Soft-Constraint Scoring (`allocation/scoring.py`)
Valid `(application, bed)` pairs are scored in `[0.0, 1.0]` using normalized `SystemSetting` weights (`w_hostel + w_room_type + w_compat + w_cohort = 1.0`):
1. **Hostel Preference Satisfaction (`w_hostel`):** Ranked choice decay `(N - rank + 1) / N` (neutral `0.5` if no preferences submitted; `0.0` if unranked).
2. **Room-Type Preference Satisfaction (`w_room_type`):** Ranked choice decay `(M - rank + 1) / M` (neutral `0.5` if none submitted).
3. **Roommate Compatibility (`w_compat`):** Uses `compatibility.scoring.compute_room_group_compatibility` (Fernet-decrypted in memory strictly during scoring, neutral `0.5` when room is empty or responses are absent/deleted) blended with mutual/one-way `RoommatePreference` matches.
4. **Programme Cohort Proximity (`w_cohort`):** Measures fraction of current room occupants (or floor occupants) sharing the applicant's `StudentProfile.programme`.

## 5. Deterministic Tie-Breaking & Explainability
- Ties in `total_score` are broken using `random.Random(seed).random()` with the run's persisted `random_seed`.
- Every `AllocationAssignment` stores `total_score`, `score_breakdown` (JSON), and a human-readable `explanation`.
- Eligible students with no valid bed assignment enter `WaitlistEntry` (`status=WAITING`) with a recorded `WaitlistMovement` and reason.
- **Draft-Only Guarantee:** The engine creates `AllocationDraft(status="DRAFT")` only; publication requires Warden review and recorded `Approval` (Phase 6).
