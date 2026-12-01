"""App configuration for student applications, documents, eligibility, preferences, and compatibility."""
from django.apps import AppConfig


class ApplicationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.applications"
    verbose_name = "Applications, Preferences & Compatibility"
