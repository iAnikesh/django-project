# System Architecture (`docs/ARCHITECTURE.md`)

## 1. Architectural Style
The Hostel Management System follows a **modular Django MVT (Model–View–Template)** architecture with explicit service, engine, and permission layers:

- **Models (`models.py`)**: SQLite-compatible entities, field validation, and relational/check/unique constraints.
- **Forms (`forms.py`)**: Input parsing, CSRF-protected form validation, and field sanitization.
- **Views (`views.py`)**: Thin HTTP controllers delegating authorization to `config/permissions.py` and business state transitions to `services.py`.
- **Services (`services.py`)**: Synchronous transactional business logic (`transaction.atomic()`), audit emission, and notification dispatch.
- **Engines (`eligibility/`, `allocation/`)**: Pure Python policy evaluation and deterministic seeded allocation logic isolated from HTTP layers.
- **Templates & Static Assets (`templates/`, `static/`)**: Server-rendered HTML5 + Bootstrap 5 + progressive Vanilla JS.

## 2. Synchronous Execution Policy (No Redis / No Celery)
- All interactive operations—including standard demonstration allocation runs—execute **synchronously** within Django service functions.
- Large-dataset allocation runs executed outside HTTP request timeouts are triggered via Django management commands (`python manage.py run_allocation --cycle-id <id>`).
- Execution metadata (progress, status, errors, completion timestamps) is persisted in the `AllocationRun` SQLite model.
- Draft persistence happens strictly inside `transaction.atomic()`, ensuring failed runs never leave partial draft or assignment rows.
- Service boundaries remain decoupled from HTTP views so background execution could be introduced later without rewriting domain engines, while keeping current deployment simple and free of Redis, Celery, or message brokers.

## 3. Notification Architecture
- **In-app notifications**: Persisted in SQLite (`notifications.Notification`) and rendered in each role's dashboard/inbox.
- **Email notifications**: Dispatched synchronously via `django.core.mail` using Django's configurable `EMAIL_BACKEND` (`console` for local development, SMTP for deployment).

## 4. Role-Based Access Control (RBAC)
Exactly three roles exist in `accounts.UserRole`:
1. `STUDENT` — Personal applications, documents, preferences, consent-gated compatibility questionnaire, own allocation result, waitlist position, PDF letter download, own notifications.
2. `WARDEN` — Assigned-hostel inventory visibility/management, draft inspection, bed reassignments with mandatory override reasons, draft approval, publication of approved drafts, waitlist management/promotion, scoped occupancy reports and audit history.
3. `HOSTEL_ADMIN` — Global user/role administration, hostel inventory setup, warden assignment, cycle & policy configuration, document verification, allocation runs, system settings, global analytics & audit logs. Cannot bypass mandatory warden approval to publish a draft.

## 5. Modular Application Map (14 Apps)
- **Phase 1:** `accounts`, `audit`
- **Phase 2:** `inventory`
- **Phase 3:** `cycles`, `applications`, `eligibility`
- **Phase 4:** `preferences`, `compatibility`
- **Phase 5:** `allocation`
- **Phase 6:** `review`, `waitlist`, `publication`
- **Phase 7:** `notifications`, `analytics`
