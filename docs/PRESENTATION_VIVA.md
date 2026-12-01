# Presentation & Viva Preparation Guide (`docs/PRESENTATION_VIVA.md`)

## 1. Project Summary
- **Title:** Hostel Management System (INT253 – Development With Django)
- **Architecture:** Modular **Django 5.2 MVT** web application backed by **SQLite** (`PRAGMA foreign_keys=ON`), **Bootstrap 5** templates, **Vanilla JavaScript**, Django session authentication, synchronous Django service modules, and **pytest / pytest-django**.
- **Scope Discipline:** Pure Django MVT + synchronous execution — no Redis, no Celery/task queues, no Django REST Framework (DRF), no JWT, and no React/Vite SPA.

## 2. All 14 Modular Django Apps (Phases 1–7)
| Phase | App | Primary Responsibility |
| :--- | :--- | :--- |
| Phase 1 | `accounts` | Custom `User` (3 fixed roles), `StudentProfile`, `WardenProfile`, `SystemSetting`, dashboards |
| Phase 1 | `audit` | Append-only immutable `AuditEntry` trail scoped by role and `hostel_id` |
| Phase 2 | `inventory` | Physical hierarchy (`Hostel` -> `Block` -> `Floor` -> `Room` -> `Bed`) and `WardenAssignment` |
| Phase 3 | `cycles` | `AllocationCycle`, `CycleQuota`, configurable `EligibilityRule` |
| Phase 3 | `applications` | Student `Application` + `SupportingDocument` (magic-byte/size validation & authorized `FileResponse`) |
| Phase 3 | `eligibility` | Deterministic `EligibilityResult` evaluation across year, programme, fee category, gender, and documents |
| Phase 4 | `preferences` | Ranked `HostelPreference`, room-type preferences, roommate requests, automatic close-window locking |
| Phase 4 | `compatibility` | Consent-gated `CompatibilityResponse` (Fernet-encrypted at rest), `[0, 1]` scoring, deletion workflow |
| Phase 5 | `allocation` | Deterministic seeded engine (`7` hard constraints, `4` weighted soft constraints, `AllocationRun` & `AllocationDraft`) |
| Phase 5 | `waitlist` | Read-only ordered `WaitlistEntry` & `WaitlistMovement` inspection scoped by role |
| Phase 6 | `review` | Mandatory Warden `Override` (hard-constraint re-checked, nonempty reason) & per-hostel `Approval` |
| Phase 6 | `publication` | Approval-gated `HostelPublication`, immutable published bed state, and Student results view |
| Phase 7 | `notifications` | SQLite `Notification` inbox + synchronous `django.core.mail` dispatch + unread badge context processor |
| Phase 7 | `analytics` | Read-only role-scoped occupancy, room-type distribution, Rank-1 satisfaction, and Admin cycle funnel |

## 3. End-to-End Functional Flow (Demo Walkthrough)
1. **Hostel Admin** configures hostels/blocks/floors/rooms/beds (`inventory`), assigns **Wardens** (`WardenAssignment`), and opens an `AllocationCycle` with `CycleQuota` and `EligibilityRule` (`cycles`).
2. **Student** registers/signs in, updates `StudentProfile`, submits an `Application` with `SupportingDocument` uploads (`applications`), ranks hostel/room/roommate choices (`preferences`), and optionally submits encrypted lifestyle responses with explicit consent (`compatibility`).
3. **Hostel Admin** verifies uploaded documents -> `applications/services.py` invokes `eligibility/services.py` and emits synchronous notifications (`notifications`).
4. **Hostel Admin** runs the allocation engine (`execute_allocation_run` from UI or `python manage.py run_allocation --cycle-id <id>`) -> produces `AllocationDraft(status="DRAFT")`, explainable `AllocationAssignment` rows (`total_score`, `score_breakdown`, `explanation`), and `WaitlistEntry` rows.
5. **Warden** reviews draft assignments for **only** their assigned hostels, performs validated bed `Override` reassignments if needed, and records `Approval` (`review`), which notifies active Hostel Admins.
6. **Warden** or **Hostel Admin** publishes approved hostel slices (`publication`), atomically finalizing `Bed.status = ALLOCATED`, `Application.status = ALLOCATED`, immutable `HostelPublication` records, and notifying allocated & waitlisted students.
7. **Warden** (scoped to assigned hostels) and **Hostel Admin** (global + funnel) inspect live metrics in `analytics`.

## 4. Key Architectural & Governance Decisions
- **Exactly Three Roles:** `STUDENT`, `WARDEN`, `HOSTEL_ADMIN` enforced via Django `TextChoices`, SQLite `CheckConstraint`, view decorators (`config/permissions.py`), and service assertions.
- **Approval Governance Invariant:** Even `HOSTEL_ADMIN` cannot bypass Warden `Approval` when calling `publish_draft_for_hostel`. Because SQLite `CHECK` constraints cannot inspect related tables, this cross-table invariant is enforced inside transactional service logic (`publication/services.py`).
- **Secure Media Handling:** Supporting documents are never served via unauthenticated `/media/` static routing. Downloads go through `applications:download_document` which enforces `assert_can_view_application` and streams via `FileResponse`.
- **Privacy by Design (`compatibility`):** Raw questionnaire JSON is encrypted at rest using Fernet (`cryptography`), decrypted only in memory during scoring, never exposed to Wardens or other students, and supports permanent deletion with a `QuestionnaireDeletionLog` entry.
- **No Task Queues / Synchronous Determinism:** `AllocationRun` stores `execution_mode` (`HTTP_SYNC` or `MANAGEMENT_COMMAND`), `progress_percent`, `random_seed`, and any `error_message` on `FAILED`. All assignments, waitlist rows, and draft updates execute inside `transaction.atomic()` so failures produce zero partial records.

## 5. Likely Viva Questions & Crisp Answers
1. **Why SQLite instead of PostgreSQL/MySQL, and how did you handle SQLite limitations?**
   - Chosen to keep deployment self-contained for academic MVT delivery without external DB/broker infrastructure. We explicitly enable `PRAGMA foreign_keys=ON` on every SQLite connection (`config/db.py`), use SQLite `CheckConstraint` and conditional `UniqueConstraint` for local table invariants, avoid PostgreSQL-only `select_for_update` semantics, and enforce cross-table governance rules (like approval-before-publication) inside Django `transaction.atomic()` services.
2. **Why did you avoid Redis and Celery?**
   - Architecture constraint mandates zero external brokers or background workers. All notifications (`SQLite` + `django.core.mail`), eligibility checks, and normal allocation runs execute synchronously inside service modules, while large batch allocations run synchronously outside HTTP via `python manage.py run_allocation --cycle-id <id>` with `AllocationRun` state tracking.
3. **How do you guarantee a Hostel Admin cannot publish unapproved allocations?**
   - `HostelPublication` requires a non-null `PROTECT` foreign key to `review.Approval`, and `publish_draft_for_hostel()` in `publication/services.py` verifies the matching `(draft, hostel)` `Approval` exists before changing `Bed` or `Application` statuses — even when `actor.role == HOSTEL_ADMIN`.
4. **How is the allocation engine both optimal and reproducible?**
   - Hard constraints filter invalid `(application, bed)` candidates (unique student, unique bed, gender rules, quota caps, accessibility, bed availability, room capacity). Valid pairs receive a normalized `[0, 1]` weighted soft score (hostel rank, room-type rank, compatibility, programme cohort). Ties break via `random.Random(seed).random()` with the seed stored on `AllocationRun`, so identical inputs + seed always produce the exact same draft.
5. **How are uploaded documents secured against spoofing and unauthorized access?**
   - `applications/validators.py` checks file extensions (`.pdf`, `.jpg`, `.jpeg`, `.png`), size limits (`MAX_DOCUMENT_SIZE_BYTES = 5 MB`), and file header magic bytes. There is no public `/media/` route; every download requires authentication and passes `assert_can_view_application` (`STUDENT` owner, authorized `WARDEN`, or `HOSTEL_ADMIN`) before streaming via `FileResponse`.
6. **How is roommate questionnaire data protected if the database file is inspected?**
   - `CompatibilityResponse.encrypted_payload` stores Fernet-encrypted JSON using `QUESTIONNAIRE_ENCRYPTION_KEY` (`compatibility/encryption.py`, with a SHA-256 `SECRET_KEY` fallback in dev/test when unset). Plaintext responses are never stored in plain columns and are never rendered to Wardens or peers.
7. **How is Warden authorization scoped across the entire application?**
   - Through `WardenAssignment` and helpers in `inventory/permissions.py` (`get_authorized_hostels`, `assert_can_access_hostel`). Applications, preferences, allocation drafts, overrides, approvals, audit logs (`hostel_id`), waitlists, and Phase 7 analytics all filter strictly by the Warden's active assigned hostels.
8. **What happens if the allocation algorithm throws an error mid-run?**
   - Draft, assignment, and waitlist writes happen inside `transaction.atomic()`. If any error occurs, the transaction rolls back cleanly leaving zero partial records, while the outer `AllocationRun` row is updated with `status="FAILED"`, `error_message`, and `completed_at`.
9. **How do notifications work without an async queue?**
   - `notifications/services.py` exposes `notify_user()`, which synchronously persists a `Notification` row in SQLite and calls `django.core.mail.send_mail(..., fail_silently=True)` whenever `SystemSetting.email_notifications_enabled` is `True` and the user has an email address. Hooked directly into application, eligibility, approval, publication, and waitlist services.
10. **How did you test security, constraints, and RBAC regressions?**
    - Using `pytest` + `pytest-django` across all apps, covering model/DB `CheckConstraint`/`UniqueConstraint` enforcement, `403` RBAC isolation tests, object-level document and notification ownership checks, deterministic seeded allocation tests, failed-run zero-partial-records rollback, approval governance enforcement, and template dead-link verification.
