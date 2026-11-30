"""Application configuration for accounts."""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """AppConfig that also registers SQLite PRAGMA initialization."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        import config.db  # noqa: F401
