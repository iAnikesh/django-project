"""Database configuration helpers for SQLite integrity."""
from django.db.backends.signals import connection_created
from django.dispatch import receiver


@receiver(connection_created)
def enforce_sqlite_foreign_keys(sender, connection, **kwargs):
    """Ensure SQLite enforces foreign key constraints on every connection."""
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA foreign_keys = ON;")
