"""PostgreSQL row-level security foundation.

RLS is defence in depth. Application authorization and verified tenant context
remain the primary controls. Policies fail closed when no tenant context is set.
"""
from django.db import migrations

FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION mova_current_tenant() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT NULLIF(current_setting('app.current_tenant', true), '')::uuid
    $$;
    """,
    """
    CREATE OR REPLACE FUNCTION mova_current_user() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT NULLIF(current_setting('app.current_user', true), '')::uuid
    $$;
    """,
    "ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE tenants FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS tenants_isolation ON tenants;",
    """
    CREATE POLICY tenants_isolation ON tenants
        USING (id = mova_current_tenant())
        WITH CHECK (id = mova_current_tenant());
    """,
    "ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE organizations FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS organizations_isolation ON organizations;",
    """
    CREATE POLICY organizations_isolation ON organizations
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    "ALTER TABLE sites ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE sites FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS sites_isolation ON sites;",
    """
    CREATE POLICY sites_isolation ON sites
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    "ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE tenant_memberships FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS tenant_memberships_select ON tenant_memberships;",
    """
    CREATE POLICY tenant_memberships_select ON tenant_memberships
        FOR SELECT
        USING (
            tenant_id = mova_current_tenant()
            OR user_id = mova_current_user()
        );
    """,
    "DROP POLICY IF EXISTS tenant_memberships_modify ON tenant_memberships;",
    """
    CREATE POLICY tenant_memberships_modify ON tenant_memberships
        FOR ALL
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    "ALTER TABLE organization_memberships ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE organization_memberships FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS organization_memberships_select ON organization_memberships;",
    """
    CREATE POLICY organization_memberships_select ON organization_memberships
        FOR SELECT
        USING (
            tenant_id = mova_current_tenant()
            OR user_id = mova_current_user()
        );
    """,
    "DROP POLICY IF EXISTS organization_memberships_modify ON organization_memberships;",
    """
    CREATE POLICY organization_memberships_modify ON organization_memberships
        FOR ALL
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    "ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS audit_events_isolation ON audit_events;",
    """
    CREATE POLICY audit_events_isolation ON audit_events
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    "ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE outbox_events FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS outbox_events_isolation ON outbox_events;",
    """
    CREATE POLICY outbox_events_isolation ON outbox_events
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_app') THEN
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE '
                || 'tenants, organizations, sites, tenant_memberships, '
                || 'organization_memberships, outbox_events TO mova_app';
            EXECUTE 'GRANT SELECT, INSERT ON TABLE audit_events TO mova_app';
            EXECUTE 'REVOKE UPDATE, DELETE ON TABLE audit_events FROM mova_app';
        END IF;
    END
    $$;
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS outbox_events_isolation ON outbox_events;",
    "ALTER TABLE outbox_events DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS audit_events_isolation ON audit_events;",
    "ALTER TABLE audit_events DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS organization_memberships_modify ON organization_memberships;",
    "DROP POLICY IF EXISTS organization_memberships_select ON organization_memberships;",
    "ALTER TABLE organization_memberships DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS tenant_memberships_modify ON tenant_memberships;",
    "DROP POLICY IF EXISTS tenant_memberships_select ON tenant_memberships;",
    "ALTER TABLE tenant_memberships DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS sites_isolation ON sites;",
    "ALTER TABLE sites DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS organizations_isolation ON organizations;",
    "ALTER TABLE organizations DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS tenants_isolation ON tenants;",
    "ALTER TABLE tenants DISABLE ROW LEVEL SECURITY;",
    "DROP FUNCTION IF EXISTS mova_current_user();",
    "DROP FUNCTION IF EXISTS mova_current_tenant();",
]


def enable_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in FORWARD_SQL:
        schema_editor.execute(statement)


def disable_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in REVERSE_SQL:
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("tenants", "0001_initial"),
        ("organizations", "0001_initial"),
        ("identity", "0001_initial"),
        ("audit", "0002_initial"),
        ("events", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
