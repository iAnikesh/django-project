"""Database helpers enforcing SQLite foreign key constraints."""
from django.db.backends.signals import connection_created
from django.dispatch import receiver


@receiver(connection_created)
def enforce_sqlite_foreign_keys(sender, connection, **kwargs):
    """Enable SQLite PRAGMA foreign_keys = ON on every database connection."""
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA foreign_keys = ON;")
