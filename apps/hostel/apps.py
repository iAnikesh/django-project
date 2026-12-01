"""App configuration for hostel inventory and allocation cycles."""
from django.apps import AppConfig


class HostelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.hostel"
    verbose_name = "Hostel Inventory & Cycles"
