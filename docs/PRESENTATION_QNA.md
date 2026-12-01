# Presentation & Viva Q&A Guide (`docs/PRESENTATION_QNA.md`)

## 1. Quick Viva Pitch
"Our Hostel Management System is built as a clean 5-app Django MVT application (`accounts`, `hostel`, `applications`, `allocation`, `notifications`) backed by SQLite and Bootstrap 5. Instead of over-engineering task queues or external AI APIs, it implements an explainable constraint-based allocation engine with Warden approval governance, waiting-list promotion, PDF allocation letters via WeasyPrint, and synchronous notifications."

## 2. Anticipated Viva Questions & Answers

1. **Why did you organize the project into 5 apps (`accounts`, `hostel`, `applications`, `allocation`, `notifications`)?**
   - Each app represents one coherent domain boundary without single-model app bloat. `accounts` owns identity & RBAC; `hostel` owns physical inventory & cycles; `applications` owns intake, eligibility & preferences; `allocation` owns matching, review governance, waitlist, PDFs & audit; `notifications` handles SQLite inbox & Django email.

2. **How do you enforce the 3 user roles (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`) securely?**
   - Stored cleanly in `accounts.User.role` with a SQLite `CheckConstraint`, enforced in views via role decorators (`student_required`, `warden_required`, `hostel_admin_required`) and queryset scoping (`get_authorized_hostels`, `get_applications_for_user`, `get_waitlist_entries_for_user`). Even if a student tampers with registration/profile POST data, role escalation is blocked in backend forms and views.

3. **Can a Hostel Admin publish an allocation draft without Warden review?**
   - No. `publish_draft_for_hostel()` in `apps/allocation/services.py` requires an existing `Approval` record signed by an assigned `WARDEN`, and `approve_draft_for_hostel()` raises `PermissionDenied` if called by a `HOSTEL_ADMIN`. Once published, beds and applications become `ALLOCATED` and future overrides are rejected.

4. **How does the allocation engine guarantee reproducibility and fairness?**
   - Eligible applications are sorted deterministically (accessibility need first, then submission timestamp, then ID), filtered by all 7 hard constraints, scored by normalized weighted preferences + roommate compatibility (`[0, 1]`), and tie-broken via `random.Random(seed)` using the seed saved on `AllocationRun`. Re-running with the same seed and data produces the identical draft.

5. **How is roommate compatibility calculated without AI/ML?**
   - Students answer 5 lifestyle questions (`1–5` scale) after giving explicit consent (`CHECK consent_given = 1`). Pairwise compatibility computes $1 - |a - b| / 4$ weighted across sleep schedule (`0.25`), cleanliness (`0.25`), study habits (`0.20`), noise preference (`0.15`), and daily routine (`0.15`), yielding a score in `[0.0, 1.0]`.

6. **How do you handle large datasets without Redis or Celery?**
   - Standard runs execute synchronously in HTTP requests via `execute_allocation_run()`, while larger cycles use `python manage.py run_allocation --cycle-id <id>`, which calls the exact same engine outside HTTP timeouts and records status/seed/errors in `AllocationRun`.

7. **What happens if allocation persistence fails midway?**
   - Draft, assignment, and waitlist writes happen inside `with transaction.atomic():`. Any exception rolls back all draft/assignment/waitlist changes so zero partial records remain, while the outer handler sets `AllocationRun.status = FAILED` and stores `error_details`.

8. **How are uploaded documents secured?**
   - `validate_uploaded_document()` checks extension (`.pdf`, `.jpg`, `.jpeg`, `.png`), size (`<= 5 MB`), and file header magic bytes, storing files under randomized UUID filenames in `media/documents/`. There is no public `/media/` route; downloads go through `document_download_view`, which calls `assert_can_view_application()`.

9. **Why use SQLite `PRAGMA foreign_keys = ON` and service-level governance?**
   - SQLite disables FK checks by default unless enabled per connection (`config/db.py`). Also SQLite `CHECK` constraints cannot reference other tables, so cross-table rules like mandatory Warden approval prior to publication are cleanly enforced inside Django `transaction.atomic()` services.

10. **How are PDF allocation letters and notifications delivered?**
    - Official letters are rendered from HTML templates (`allocation_letter.html`) and converted to PDF via WeasyPrint (`apps/allocation/pdf.py`) strictly for published allocations. Notifications are stored synchronously in SQLite (`Notification`) and paired with Django's `send_mail()` using the console backend locally.
