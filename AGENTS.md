# Repository Engineering Guidelines (`AGENTS.md`)

## Project Overview
Hostel Management System (INT253 – Development With Django) built using modular **Django MVT**, **SQLite**, **Bootstrap 5**, **Vanilla JavaScript**, **WeasyPrint**, and **pytest / pytest-django**.

## Fixed Architectural Constraints
1. **No Redis, No Celery, No Task Queues:**
   - Do **not** install Redis, Celery, Kombu, or any message broker or task queue.
   - All normal business operations run **synchronously** through Django service modules.
   - Large-dataset allocation runs outside HTTP requests use Django management commands (`python manage.py run_allocation --cycle-id <id>`), tracking progress, status, errors, and completion timestamps in `AllocationRun` and guaranteeing no partial allocation records on failure.
   - Do not claim that synchronous operations are asynchronous. Keep service boundaries clean and modular.
2. **Backend & Database:**
   - Use Python + Django + Django ORM + Django Forms + Django session-based authentication + SQLite.
   - Do **not** introduce React, Vite, Django REST Framework (DRF), or JWT.
   - Respect SQLite limitations (no PostgreSQL-specific locking; enforce `PRAGMA foreign_keys=ON`). Never claim SQLite `CHECK` constraints can inspect related tables (enforce cross-table invariants such as approval-before-publication in backend services).
3. **Frontend & Notifications:**
   - Use Django Templates + HTML5 + CSS3 + Bootstrap 5 + Vanilla JS.
   - Use WeasyPrint for PDF allocation letters.
   - Use Django email (`django.core.mail`) and SQLite-persisted `Notification` models for notifications.
4. **Exactly Three User Roles:**
   - `STUDENT`, `WARDEN`, `HOSTEL_ADMIN`. Never add extra roles (e.g., Chief Warden, Dean, System Administrator).
   - Enforce all authorization in backend views, services, and permission helpers (never rely on UI hiding alone).
   - `HOSTEL_ADMIN` cannot bypass mandatory warden approval when publishing allocation drafts.
5. **Phased Development Workflow:**
   - Implement in approved phases following the 10-step verification cycle (plan, file inventory, code, migrations, `manage.py check`, `pytest`, fixes, integration verification, docs update, report).
   - Never create non-functional buttons or hardcode demo results.
