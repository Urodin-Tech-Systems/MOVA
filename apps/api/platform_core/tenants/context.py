"""Transaction-scoped tenant, organization and user context.

PostgreSQL context is set with set_config(..., is_local=true) so it is scoped to
the current transaction and cannot leak through a reused pooled connection.
On non-PostgreSQL vendors (isolated unit tests only) the contextvars are still
set, but no database-level isolation is implied.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

from django.db import connection, transaction

_current_tenant: ContextVar[str | None] = ContextVar("mova_current_tenant", default=None)
_current_organization: ContextVar[str | None] = ContextVar(
    "mova_current_organization", default=None
)
_current_user: ContextVar[str | None] = ContextVar("mova_current_user", default=None)


def get_current_tenant_id() -> str | None:
    return _current_tenant.get()


def get_current_organization_id() -> str | None:
    return _current_organization.get()


def get_current_user_id() -> str | None:
    return _current_user.get()


def _set_pg_config(key: str, value: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config(%s, %s, true)", [key, value])


@contextmanager
def tenant_context(tenant_id, organization_id=None):
    tenant_value = str(tenant_id) if tenant_id else ""
    organization_value = str(organization_id) if organization_id else ""
    token_tenant = _current_tenant.set(tenant_value or None)
    token_org = _current_organization.set(organization_value or None)
    try:
        if connection.vendor == "postgresql":
            with transaction.atomic():
                _set_pg_config("app.current_tenant", tenant_value)
                _set_pg_config("app.current_organization", organization_value)
                yield
        else:
            yield
    finally:
        _current_organization.reset(token_org)
        _current_tenant.reset(token_tenant)


@contextmanager
def user_context(user_id):
    user_value = str(user_id) if user_id else ""
    token_user = _current_user.set(user_value or None)
    try:
        if connection.vendor == "postgresql":
            with transaction.atomic():
                _set_pg_config("app.current_user", user_value)
                yield
        else:
            yield
    finally:
        _current_user.reset(token_user)
