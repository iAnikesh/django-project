# Repository Engineering Guidelines (`AGENTS.md`)

## Project Overview
Hostel Management System (INT253 – Development With Django) built with a simplified **5-app Django MVT** architecture (`apps/accounts`, `apps/hostel`, `apps/applications`, `apps/allocation`, `apps/notifications`), **SQLite**, **Bootstrap 5**, **Vanilla JavaScript**, **WeasyPrint** (PDF letters), Django email, and **Django `TestCase`**.

## Architectural Constraints
1. **No Redis, Celery, Brokers, or SPA Frameworks:**
   - Do **not** use Redis, Celery, Kombu, message brokers, React, Vite, DRF, or JWT.
   - Standard operations run **synchronously** in Django services/views (`transaction.atomic()` for multi-model state changes).
   - Large batch allocations outside HTTP run synchronously via `python manage.py run_allocation --cycle-id <id>`, recording status, seed, timestamps, and error details in `AllocationRun` without leaving partial allocation records on failure.
2. **Database & SQLite:**
   - Enable `PRAGMA foreign_keys = ON` on SQLite connections via `config/db.py`.
   - Enforce cross-table invariants (e.g., mandatory Warden `Approval` before draft publication) in transactional Python services rather than SQLite cross-table `CHECK` triggers.
3. **Exactly Three User Roles:**
   - `STUDENT`, `WARDEN`, `HOSTEL_ADMIN`. Never introduce additional roles.
   - Enforce RBAC in backend decorators (`apps/accounts/permissions.py`), querysets, and service guards (`403` on unauthorized access).
   - `HOSTEL_ADMIN` cannot self-approve drafts or bypass mandatory Warden approval prior to publication.
4. **Simplicity & Maintainability:**
   - Keep logic clear and undergraduate-readable across the 5 domain apps inside `apps/`.
   - Verify every stage with `manage.py check`, `manage.py makemigrations --check --dry-run`, `manage.py migrate`, and `manage.py test`.
