-- Bootstrap database roles for a fresh MOVA PostgreSQL volume.
-- Runs once, from /docker-entrypoint-initdb.d, as the POSTGRES_USER superuser.
-- Passwords are read from the container environment via psql \getenv.

\getenv migrator_password MIGRATOR_DB_PASSWORD
\getenv app_password APP_DB_PASSWORD
\getenv db_name POSTGRES_DB

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_migrator') THEN
        CREATE ROLE mova_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_app') THEN
        CREATE ROLE mova_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

ALTER ROLE mova_migrator WITH PASSWORD :'migrator_password';
ALTER ROLE mova_app WITH PASSWORD :'app_password';

GRANT CONNECT ON DATABASE :"db_name" TO mova_migrator, mova_app;
GRANT USAGE, CREATE ON SCHEMA public TO mova_migrator;
GRANT USAGE ON SCHEMA public TO mova_app;

-- Future tables created by the migration role are usable by the runtime role.
-- Append-only tables (audit_events) are tightened by the RLS migration.
ALTER DEFAULT PRIVILEGES FOR ROLE mova_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mova_app;
ALTER DEFAULT PRIVILEGES FOR ROLE mova_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO mova_app;
