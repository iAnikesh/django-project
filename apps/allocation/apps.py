"""App configuration for allocation engine, governance, waitlist, PDF letters, and audit log."""
from django.apps import AppConfig


class AllocationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.allocation"
    verbose_name = "Allocation Engine & Governance"
