# Hostel Management System — Django MVT

Academic project for **INT253 – Development With Django**: a policy-driven hostel allocation engine with roommate compatibility matching, warden review/approval governance, and ordered waiting lists.

## Architecture Decisions
- **Backend:** Python 3.13, Django 5.2 (MVT), Django ORM, Django Forms, Django session-based authentication.
- **Database:** SQLite (with `PRAGMA foreign_keys=ON` and SQLite-compatible check/unique constraints).
- **Execution Model:** **Synchronous Django services** for normal operations and demonstration allocation runs; **Django management command** (`python manage.py run_allocation --cycle-id <id>`) for large-dataset allocation runs outside HTTP requests. **No Redis, Celery, or message brokers** are used.
- **Notifications:** SQLite-backed in-app notifications paired with Django's built-in email functionality (`django.core.mail`).
- **Frontend:** Django Templates, HTML5, CSS3, Bootstrap 5, Vanilla JS (no React, Vite, DRF, or JWT).
- **Testing:** `pytest` and `pytest-django`.

## Implemented Phases
- **Phase 6 (Completed):**
  - Warden draft review (`DRAFT -> UNDER_REVIEW -> APPROVED -> PUBLISHED`), bed reassignment overrides with mandatory reasons and hard-constraint enforcement (`review`), and recorded Warden `Approval` governance.
  - Approval-enforced allocation publication (`publication`), published-allocation immutability, student published allocation results view, and role-scoped ordered waiting list view (`waitlist`). *(WeasyPrint PDF letters and Waitlist Promotion were excluded per project scope update.)*
- **Phase 5 (Completed):**
  - Synchronous policy-driven allocation engine (`allocation/engine.py`, `allocation/constraints.py`, `allocation/scoring.py`, `allocation/services.py`) enforcing all 7 hard constraints and normalized weighted soft constraints with deterministic `random.Random(seed)` tie-breaking.
  - `AllocationRun`, `AllocationDraft`, `AllocationAssignment`, and initial `WaitlistEntry` / `WaitlistMovement` persistence inside `transaction.atomic()`, guaranteeing zero partial records on failure.
  - Management command `python manage.py run_allocation --cycle-id <id>` for large-dataset execution outside HTTP requests (no Redis or Celery).
  - Algorithm documentation in [docs/ALLOCATION_ALGORITHM.md](docs/ALLOCATION_ALGORITHM.md).
- **Phase 4 (Completed):**
  - Ranked hostel, room-type, and optional roommate preferences in `preferences`, with cycle-close automatic locking and preference-aware Warden application scoping.
  - Explicit-consent lifestyle compatibility questionnaire in `compatibility`, encrypted at rest with Fernet (`cryptography`), normalized `[0, 1]` pairwise & room-group scoring, strict privacy isolation, and permanent data deletion workflow.
- **Phase 3 (Completed):**
  - Allocation cycles, application windows, reservation quotas, and configurable eligibility rules in `cycles`.
  - Student application submission, duplicate prevention, secure validated document upload/download, and Admin document verification in `applications`.
  - Pure rule-based `eligibility` engine evaluating programme, year of study, fee category, quota category, accessibility, and document verification while storing rule-level results, explanations, and timestamps.
- **Phase 2 (Completed):**
  - Hierarchical physical inventory (`Hostel -> Block -> Floor -> Room -> Bed`) in `inventory` with SQLite unique/check constraints and room-capacity validation.
  - `WardenAssignment` management for Hostel Admin and strict object-level scoping for Wardens across inventory views, services, dashboards, and `hostel_id`-scoped audit history.
- **Phase 1 (Completed):**
  - Python 3.13 `.venv`, modular 14-app Django layout, SQLite `PRAGMA foreign_keys=ON`.
  - Custom `User` with exact 3 roles (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`), `StudentProfile`, `WardenProfile`, and `SystemSetting`.
  - Session authentication, student self-registration forced to `STUDENT`, Hostel Admin user/role management & system settings, and backend RBAC enforcement (`config/permissions.py`).
  - Immutable `AuditEntry` logging (`audit`) with role-scoped search and pagination.
  - Accessible Bootstrap 5 base template, role-specific navigation, and the 3 role dashboards.
  - Documentation baseline (`AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE.md`).

## Local Setup & Running

```bash
# 1. Create and activate Python 3.13 virtual environment
python3.13 -m venv .venv
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy environment defaults (optional)
cp .env.example .env

# 4. Run database migrations
python manage.py migrate

# 5. Create an initial Hostel Admin account (maps automatically to HOSTEL_ADMIN)
python manage.py createsuperuser

# 6. Run Django system checks
python manage.py check

# 7. Run automated test suite
python -m pytest

# 8. Start the development server
python manage.py runserver

# Optional: Run large-dataset allocation synchronously via CLI management command
python manage.py run_allocation --cycle-id <CYCLE_ID> --seed 42
```

## Implemented Modules (Phases 1–7 Complete)
1. **Core, Auth, RBAC & Audit:** `accounts` (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`), `audit` (append-only `AuditEntry`), `config`
2. **Hostel Inventory:** `inventory` (`Hostel` -> `Block` -> `Floor` -> `Room` -> `Bed`, `WardenAssignment`)
3. **Cycles, Applications & Eligibility:** `cycles`, `applications` (validated uploads & object-authorized downloads), `eligibility`
4. **Preferences & Compatibility:** `preferences` (cycle-close locking), `compatibility` (Fernet-encrypted responses, consent constraint, deletion log)
5. **Allocation Engine & Waiting List:** `allocation` (`HTTP_SYNC` + `run_allocation` CLI, 7 hard constraints, 4 soft weights, deterministic seed), `waitlist`
6. **Governance Review & Publication:** `review` (`Override`, `Approval`), `publication` (`HostelPublication`, immutable results)
7. **Notifications & Analytics:** `notifications` (SQLite inbox + synchronous Django email + unread context badge), `analytics` (role-scoped occupancy & cycle funnel)

## Project Documentation
- Architecture & Constraints: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- SQLite Schema & Constraints: [`docs/DATABASE.md`](docs/DATABASE.md)
- Allocation Engine Details: [`docs/ALLOCATION_ALGORITHM.md`](docs/ALLOCATION_ALGORITHM.md)
- Presentation & Viva Guide: [`docs/PRESENTATION_VIVA.md`](docs/PRESENTATION_VIVA.md)

