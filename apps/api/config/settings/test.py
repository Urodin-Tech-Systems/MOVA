"""Test settings.

Default unit tests use SQLite in memory so they run without PostgreSQL.
Database/RLS integration tests use raw psycopg connections and are gated by
RUN_RLS_INTEGRATION=1; SQLite is never proof of RLS behaviour.
"""
import os

from .base import *  # noqa: F401,F403

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

if os.environ.get("TEST_DATABASE_URL"):
    DATABASES = {"default": parse_database_url(os.environ["TEST_DATABASE_URL"])}  # noqa: F405
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
