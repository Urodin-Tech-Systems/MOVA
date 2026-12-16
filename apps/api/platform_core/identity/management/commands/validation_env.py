"""Disposable Internal Validation environment lifecycle (internal only).

Manages a dedicated PostgreSQL database (default ``mova_validation``)
for the versioned demo scenarios in ``tests/validation/``. Safety:

- Requires the explicit marker ``MOVA_VALIDATION_ENV=1``.
- The target database name must match ``mova_validation[_suffix]`` and
  must never be the ordinary development database.
- The host must be a local/dev-container host; remote hosts and
  production-like names/APP_ENV values are refused.
- ``reset``/``down`` drop only that verified disposable database.
- Never prints credentials.

Base connections come from ``MIGRATION_DATABASE_URL`` (schema owner);
database creation may instead use ``MOVA_VALIDATION_ADMIN_DATABASE_URL``
(local seed/owner URL) when the migrator lacks CREATEDB.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from psycopg import sql

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal", "postgres", "db"}
DB_NAME_RE = re.compile(r"^mova_validation(?:_[a-z0-9]+)?$")


def _target_db_name() -> str:
    name = os.environ.get("MOVA_VALIDATION_DB_NAME", "mova_validation")
    if not DB_NAME_RE.match(name) or "prod" in name.lower():
        raise CommandError(
            f"Refusing unsafe validation database name {name!r}; expected mova_validation[_suffix]."
        )
    return name


def _guard(url: str, *, action: str) -> tuple[str, str, str]:
    if os.environ.get("MOVA_VALIDATION_ENV") != "1":
        raise CommandError(
            "Refusing: set MOVA_VALIDATION_ENV=1 to acknowledge this is the "
            f"disposable validation environment ({action})."
        )
    if os.environ.get("APP_ENV", "").lower() in {"prod", "production"}:
        raise CommandError("Refusing: APP_ENV looks like production.")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if host not in ALLOWED_HOSTS:
        raise CommandError(f"Refusing: validation host {host!r} is not a local/dev host.")
    current_db = parsed.path.lstrip("/")
    target = _target_db_name()
    if current_db == target:
        raise CommandError("Refusing: base URL already points at the validation DB.")
    return host, parsed.username or "", target


def _with_db(url: str, db_name: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit((parsed.scheme, parsed.netloc, f"/{db_name}", parsed.query, parsed.fragment))


def _admin_url() -> str:
    url = os.environ.get("MOVA_VALIDATION_ADMIN_DATABASE_URL") or os.environ.get(
        "MIGRATION_DATABASE_URL", ""
    )
    if not url:
        raise CommandError(
            "MIGRATION_DATABASE_URL (or MOVA_VALIDATION_ADMIN_DATABASE_URL) is required."
        )
    return url


def _migrator_url() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL", "")
    if not url:
        raise CommandError("MIGRATION_DATABASE_URL is required.")
    return url


def _connect(url: str):
    return psycopg.connect(url, autocommit=True, connect_timeout=10)


def _exists(admin_url: str, db_name: str) -> bool:
    with _connect(_with_db(admin_url, "postgres")) as conn:
        row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
    return row is not None


def _create_db(admin_url: str, db_name: str) -> None:
    with _connect(_with_db(admin_url, "postgres")) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
        if exists is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))


def _drop_db(admin_url: str, db_name: str) -> None:
    with _connect(_with_db(admin_url, "postgres")) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name)))


def _transfer_ownership(admin_url: str, migrator_url: str, db_name: str) -> None:
    """A database created by the seed/superuser admin must be owned by the
    migrator role so migrations run as schema owner (local dev clusters
    where the migrator lacks CREATEDB). No-op when already migrator-owned."""
    migrator_user = urlsplit(migrator_url).username
    admin_user = urlsplit(admin_url).username
    if not migrator_user or migrator_user == admin_user:
        return
    with _connect(_with_db(admin_url, "postgres")) as conn:
        conn.execute(
            sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                sql.Identifier(db_name), sql.Identifier(migrator_user)
            )
        )


def _run_manage(args: list[str], env_updates: dict[str, str]) -> None:
    manage_py = str(Path(settings.BASE_DIR) / "apps" / "api" / "manage.py")
    env = dict(os.environ)
    env.update(env_updates)
    subprocess.run([sys.executable, manage_py, *args], env=env, check=True)


def _grant_app_role(migrator_target_url: str) -> None:
    """Mirror the migration-managed ``mova_app`` grants on fresh databases.

    Migrations grant table privileges only where they create RLS policies;
    tables created earlier (e.g. ``users``, ``django_session``) rely on the
    developer cluster's pre-existing grants. On a fresh disposable database
    those are absent, so grant ordinary DML to ``mova_app`` and then
    re-apply the restrictive exceptions (append-only audit, read-only
    catalogue/platform tables). RLS remains the isolation boundary.
    """
    with _connect(migrator_target_url) as conn:
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'mova_app'").fetchone() is None:
            return
        conn.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mova_app"
        )
        conn.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mova_app")
        conn.execute("REVOKE UPDATE, DELETE ON TABLE audit_events FROM mova_app")
        conn.execute(
            "REVOKE INSERT, UPDATE, DELETE ON TABLE "
            "permissions, platform_admin_assignments, organization_unit_types FROM mova_app"
        )


class Command(BaseCommand):
    help = "Manage the disposable Internal Validation PostgreSQL environment."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["up", "reset", "down", "status"])

    def handle(self, *args, action, **options):
        admin_url = _admin_url()
        host, admin_user, target = _guard(admin_url, action=action)
        migrator_target = _with_db(_migrator_url(), target)

        if action == "status":
            exists = _exists(admin_url, target)
            payload = {"database": target, "host": host, "admin_user": admin_user, "exists": exists}
            if exists:
                with _connect(migrator_target) as conn:
                    # tenants is under FORCE RLS: a context-free count would
                    # misleadingly report 0. Count inside each scenario-v1
                    # tenant's own context (deterministic IDs mirror uid()).
                    import uuid as _uuid

                    _ns = _uuid.UUID("6d6f7661-7661-7661-7661-76616c696461")
                    tenant_count = 0
                    for _key in ("tenant:alpha", "tenant:beta"):
                        _tid = str(_uuid.uuid5(_ns, f"validation-v1/{_key}"))
                        conn.execute("SELECT set_config('app.current_tenant', %s, false)", (_tid,))
                        tenant_count += conn.execute(
                            "SELECT count(*) FROM tenants WHERE slug LIKE 'validation-%'"
                        ).fetchone()[0]
                    conn.execute("SELECT set_config('app.current_tenant', '', false)")
                    payload["validation_tenants"] = tenant_count
                    payload["validation_users"] = conn.execute(
                        "SELECT count(*) FROM users "
                        "WHERE email LIKE 'validation.%@validation.local'"
                    ).fetchone()[0]
            self.stdout.write(json.dumps(payload, indent=2, sort_keys=True))
            return

        if action == "down":
            _drop_db(admin_url, target)
            self.stdout.write(self.style.SUCCESS(f"Validation database {target} dropped."))
            return

        if action == "reset":
            _drop_db(admin_url, target)
            self.stdout.write(f"Reset: dropped disposable database {target}.")

        _create_db(admin_url, target)
        _transfer_ownership(admin_url, _migrator_url(), target)
        self.stdout.write(f"Ensured disposable database {target} on {host}.")
        self.stdout.write("Applying migrations as schema owner...")
        _run_manage(
            ["migrate", "--noinput"],
            {
                "MIGRATION_DATABASE_URL": migrator_target,
                "DJANGO_SETTINGS_MODULE": "config.settings.migrate",
            },
        )
        self.stdout.write("Granting restricted app-role (mova_app) table privileges...")
        _grant_app_role(migrator_target)
        self.stdout.write("Seeding validation scenario v1...")
        _run_manage(
            ["validation_seed"],
            {
                "DATABASE_URL": migrator_target,
                "DJANGO_SETTINGS_MODULE": "config.settings.dev",
            },
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Validation environment up: database={target} host={host}. "
                "Run scenario as restricted app role with DATABASE_URL pointing "
                "at the mova_app user for the same disposable database."
            )
        )
