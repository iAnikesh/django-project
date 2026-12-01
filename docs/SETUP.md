# Setup & Local Running Instructions (`docs/SETUP.md`)

## Prerequisites
- Python 3.13
- Virtual environment `.venv`
- Optional for native WeasyPrint PDF output on macOS: `brew install pango` (if Pango is absent, PDF preview falls back cleanly to a printable HTML allotment letter page)

## Setup Steps
```bash
# 1. Activate environment
source .venv/bin/activate

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Copy optional environment config
cp .env.example .env

# 4. Create SQLite schema
python manage.py migrate

# 5. Create Hostel Admin account (maps to HOSTEL_ADMIN role)
python manage.py createsuperuser

# 6. Verify configuration and test suite
python manage.py check
python manage.py test -v 2

# 7. Run local development server
python manage.py runserver
```

## CLI Allocation Execution
For larger cycles outside an HTTP request:
```bash
python manage.py run_allocation --cycle-id <CYCLE_ID> --seed 42
```

## Email & PDF Notes
- **Email:** Defaults to `django.core.mail.backends.console.EmailBackend` so email output prints in the terminal during demonstrations. Configure SMTP environment variables if real email delivery is needed.
- **PDF Allocation Letters:** Generated via `apps/allocation/pdf.py` (`weasyprint`) exclusively for published assignments and stored under `media/letters/`.
