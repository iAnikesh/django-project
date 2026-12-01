# Project Overview (`docs/PROJECT_OVERVIEW.md`)

## 1. Purpose
Policy-driven Hostel Management System built cleanly with **Django 5.2 MVT + SQLite + Bootstrap 5** for **INT253**, designed for clarity, maintainability, and demonstration during an undergraduate viva.

## 2. Five-App Architecture
- **`apps/accounts`:** Authentication, `User` (`STUDENT`, `WARDEN`, `HOSTEL_ADMIN`), `StudentProfile`, permission decorators (`config` free of business logic bloat), and the three role dashboards with live ORM metrics.
- **`apps/hostel`:** `Hostel -> Block -> Floor -> Room -> Bed` physical inventory hierarchy, `WardenAssignment`, `AllocationCycle` (opening/closing dates, required documents, eligible programmes/years, reservation quota caps), and shared Warden authorization helpers.
- **`apps/applications`:** Student applications, validated PDF/JPG/PNG uploads (`5 MB`, magic bytes) served through object-authorized downloads, deterministic eligibility evaluation (`EligibilityResult`), `Preference`, and privacy-guarded `CompatibilityResponse`.
- **`apps/allocation`:** Deterministic seeded allocation engine (`engine.py`, `scoring.py`), atomic draft creation (`services.py`), CLI batch command (`run_allocation`), Warden review & justified bed `Override`, mandatory Warden `Approval`, publication governance, `WaitlistEntry` promotion/removal, `AllocationLetter` PDF generation (`pdf.py`), and `AuditLog`.
- **`apps/notifications`:** In-app SQLite notifications (`Notification`), unread count badge context processor, and synchronous Django email dispatch.

## 3. Core 16-Step Workflow
1. Hostel Admin creates hostels, blocks, floors, rooms, and beds.
2. Hostel Admin assigns Wardens and creates an `AllocationCycle`.
3. Student registers (forced role `STUDENT`) and submits an `Application`.
4. Student uploads required documents (validated by extension, size, and file signature).
5. Hostel Admin verifies or rejects documents.
6. System evaluates eligibility (`EligibilityResult`).
7. Student submits ranked hostel, room-type, and optional roommate preferences.
8. Student completes the 5-question consent-gated compatibility questionnaire.
9. Hostel Admin triggers allocation via UI or `manage.py run_allocation --cycle-id <id>`.
10. Engine persists `AllocationDraft(status="DRAFT")` and `WaitlistEntry` rows atomically.
11. Assigned Warden reviews the draft (`UNDER_REVIEW`) strictly for assigned hostels.
12. Warden can reassign beds (`Override`) with mandatory justification and hard-constraint checks.
13. Warden approves the hostel slice (`Approval`, updating draft to `APPROVED`).
14. Warden (or Admin, strictly after Approval) publishes the hostel allocation (`PUBLISHED`).
15. Students receive SQLite + synchronous email notifications.
16. Allocated students download their official PDF allocation letter (`WeasyPrint`).
