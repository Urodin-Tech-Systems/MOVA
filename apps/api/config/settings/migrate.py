"""Settings for running migrations as the schema-owner role.

Usage:
    uv run python apps/api/manage.py migrate --settings=config.settings.migrate

MIGRATION_DATABASE_URL must be set (see .env.example).
"""
from .base import *  # noqa: F401,F403
from .base import MIGRATION_DATABASE_URL, parse_database_url

if not MIGRATION_DATABASE_URL:
    raise RuntimeError("MIGRATION_DATABASE_URL must be set to run migrations")

DATABASES = {"default": parse_database_url(MIGRATION_DATABASE_URL)}
