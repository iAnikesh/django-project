# Hostel Management System — Django MVT

Academic project for **INT253 – Development With Django**: a policy-driven hostel allocation engine with roommate compatibility matching, warden review/approval governance, ordered waiting lists, and WeasyPrint PDF allocation letters.

## Architecture Decisions
- **Backend:** Python 3.13, Django 5.2 (MVT), Django ORM, Django Forms, Django session-based authentication.
- **Database:** SQLite (with `PRAGMA foreign_keys=ON` and SQLite-compatible check/unique constraints).
- **Execution Model:** **Synchronous Django services** for normal operations and demonstration allocation runs; **Django management command** (`python manage.py run_allocation --cycle-id <id>`) for large-dataset allocation runs outside HTTP requests. **No Redis, Celery, or message brokers** are used.
- **Notifications:** SQLite-backed in-app notifications paired with Django's built-in email functionality (`django.core.mail`).
- **Frontend:** Django Templates, HTML5, CSS3, Bootstrap 5, Vanilla JS (no React, Vite, DRF, or JWT).
- **PDFs:** WeasyPrint (Phase 6).
- **Testing:** `pytest` and `pytest-django`.

## Implemented Phases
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
```
