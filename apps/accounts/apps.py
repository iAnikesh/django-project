"""App configuration for accounts (ensuring SQLite foreign key hook loads cleanly)."""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    verbose_name = "Accounts & Roles"

    def ready(self):
        import config.db  # noqa: F401
