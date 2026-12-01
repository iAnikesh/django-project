# Allocation & Compatibility Algorithms (`docs/ALLOCATION_ALGORITHM.md`)

## 1. Execution Model (Synchronous, Zero Task Queues)
- No Redis, Celery, or message brokers exist in the project.
- **Standard Runs (UI):** Hostel Admin runs `execute_allocation_run(..., execution_mode="HTTP_SYNC")`.
- **Large Batches (CLI):** `python manage.py run_allocation --cycle-id <id> --seed 42` invokes the exact same `execute_allocation_run()` service.
- **Atomicity & Failure Safety:** `AllocationDraft`, `AllocationAssignment`, and `WaitlistEntry` records are persisted inside `with transaction.atomic():`. Any mid-run exception rolls back all draft/assignment records completely, while the outer `AllocationRun` catches the exception to save `status = FAILED`, `error_details`, and `completed_at`.

## 2. Deterministic Candidate Processing (`apps/allocation/engine.py`)
1. Filter `Application(cycle=cycle, status=ELIGIBLE)` and `Bed(status=AVAILABLE, room__is_active=True, hostel__is_active=True)`.
2. Sort eligible students deterministically by `(0 if requires_accessibility else 1, submitted_at, id)` so accessible beds are prioritized fairly for students who need them.
3. Evaluate every candidate `(application, bed)` against all **7 Hard Constraints**:
   - One bed per student in a draft
   - One student per bed
   - Bed status must be `AVAILABLE` in an active room & hostel
   - Gender rules (`HostelType` and `Room.effective_gender_restriction`)
   - Cycle quota caps (`AllocationCycle.quota_limits[quota_category]`)
   - Accessibility requirement (`bed.is_accessible or room.is_accessible`)
   - Room capacity (`draft_occupants + existing_allocated < room.capacity`)

## 3. Soft Preference & Compatibility Scoring (`apps/allocation/scoring.py`)
Valid candidates receive a weighted normalized score in `[0.0, 1.0]`:
$$\text{score} = 0.45 \cdot S_{\text{hostel}} + 0.30 \cdot S_{\text{room}} + 0.25 \cdot S_{\text{compat}}$$
- **Hostel preference ($S_{\text{hostel}}$):** Ranked match among `preferred_hostel_1/2/3` (`(N - rank + 1) / N`; `0.50` neutral if omitted).
- **Room preference ($S_{\text{room}}$):** `1.0` for `preferred_room_type`, `0.6` for `secondary_room_type`, `0.50` neutral if omitted.
- **Roommate compatibility ($S_{\text{compat}}$):**
  Computed in `apps/applications/services.py` using normalized weighted distance across the 5 lifestyle answers (`1..5`):
  `sleep_schedule (0.25)`, `cleanliness (0.25)`, `study_habits (0.20)`, `noise_preference (0.15)`, `daily_routine (0.15)`:
  $$\text{pair}(A, B) = \sum_{d} w_d \left(1 - \frac{|A_d - B_d|}{4}\right)$$
  Blended cleanly with explicit `preferred_roommate` matches when co-located.
- **Tie-Breaking:** Deterministic `random.Random(seed).random()` ensures repeating a run with the same seed and inputs always yields the exact same `AllocationDraft`.
