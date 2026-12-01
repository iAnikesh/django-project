# Hostel Management System — Simplified Django MVT

Academic project for **INT253 – Development With Django**, rebuilt into a clean **5-app Django 5.2 MVT** architecture using **SQLite**, **Bootstrap 5**, **Vanilla JS**, **WeasyPrint**, synchronous **Django email**, and **`django.test.TestCase`**.

## Architecture (5 Domain Apps)
1. **`apps/accounts`** — Custom `User` (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`), `StudentProfile`, session auth, self-registration, profile editing, Admin user management, and role dashboards.
2. **`apps/hostel`** — `Hostel -> Block -> Floor -> Room -> Bed`, `WardenAssignment`, `AllocationCycle` (with built-in eligibility criteria & quota caps), and shared Warden scoping/occupancy helpers.
3. **`apps/applications`** — `Application`, `ApplicationDocument` (extension/size/magic-byte validation & authorized `FileResponse` download), `EligibilityResult`, `Preference` (hostels, room type, optional roommate), and consent-gated `CompatibilityResponse` (`1–5` lifestyle scoring).
4. **`apps/allocation`** — Deterministic allocation (`engine.py`, `scoring.py`, `services.py`), `run_allocation` CLI command, `AllocationRun`, `AllocationDraft` (`DRAFT -> UNDER_REVIEW -> APPROVED -> PUBLISHED`), `Override`, mandatory Warden `Approval`, `WaitlistEntry` management, `AllocationLetter` (WeasyPrint PDF in `pdf.py`), and `AuditLog`.
5. **`apps/notifications`** — SQLite-persisted `Notification` inbox, unread context badge, Admin broadcasts, and synchronous Django email delivery (`console` backend in dev).

## Quick Setup & Commands
```bash
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # optional
python manage.py migrate
python manage.py createsuperuser     # automatically sets role = HOSTEL_ADMIN
python manage.py check
python manage.py test -v 2
python manage.py runserver
```

Optional CLI allocation execution for larger cycles:
```bash
python manage.py run_allocation --cycle-id <CYCLE_ID> --seed 42
```

> **Note on WeasyPrint PDF Letters on macOS:** Ensure Homebrew Pango is installed (`brew install pango`) for native binary `.pdf` rendering. When `libpango` is absent in local dev, `pdf.py` raises `WeasyPrintUnavailableError` and falls back to a print-ready HTML allocation letter preview (`window.print()`).

## Documentation
- [Project Overview](docs/PROJECT_OVERVIEW.md)
- [Database Design](docs/DATABASE_DESIGN.md)
- [Allocation Algorithm](docs/ALLOCATION_ALGORITHM.md)
- [Setup & Running](docs/SETUP.md)
- [Presentation & Viva Q&A](docs/PRESENTATION_QNA.md)
