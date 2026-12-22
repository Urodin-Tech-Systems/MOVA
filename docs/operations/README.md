# Development and operations documentation

This section covers the local engineering environment and the commands used to run and check MOVA. It is not a production operations manual: MOVA has not been deployed, and production hosting, monitoring, backup/recovery and customer operations have not yet been qualified.

## Start here

| Task | Document |
|---|---|
| Prepare a Windows workstation | [Windows Development](WINDOWS-DEVELOPMENT.md) |
| Find common commands | [Command Catalogue](COMMANDS.md) |
| Understand the architecture | [Architecture overview](../architecture/README.md) |
| Understand tenant isolation | [Tenant Isolation](../security/TENANT-ISOLATION.md) |
| Check test and database evidence | [Testing Strategy](../testing/STRATEGY.md) |

## Local development environment

The current development workflow uses:

- Windows 11 and PowerShell for the primary workstation.
- Python 3.13 and `uv` for backend dependencies and commands.
- Django and Django REST Framework for the API.
- Node.js and npm for the Next.js frontend.
- Docker Desktop with Linux containers for PostgreSQL.
- PostgreSQL 16 for database and RLS validation.

Use `.env.example` as the starting point for local configuration. The real `.env` file is local-only and must not be committed. Use synthetic records and local credentials.

## Database and migration handling

Migrations must run through the existing migrator configuration and role. The application runtime role is not the schema owner. PostgreSQL security checks must use the restricted runtime role when the purpose is to prove RLS behaviour.

Do not reset persistent Docker volumes or local databases as a shortcut. Use the disposable validation environment for tests that need a clean PostgreSQL database, and confirm the target database before running any reset or destructive command.

## Current operational boundary

The repository includes local setup and development commands. It does not yet provide a production operations runbook or evidence for:

- production deployment and upgrade procedures;
- production secret management and key rotation;
- production monitoring, alerting and incident response;
- backup restoration and disaster-recovery objectives;
- customer-hosted installation and support;
- production capacity, availability or security certification.

These are future delivery requirements, not current service capabilities.
