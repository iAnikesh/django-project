"""Application configuration for audit."""
from django.apps import AppConfig


class AuditConfig(AppConfig):
    """AppConfig for audit logging."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "audit"
