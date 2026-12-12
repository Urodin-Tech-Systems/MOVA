# MOVA developer command runner (Windows-first).
# Usage: powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 <action>
param(
    [Parameter(Position = 0)]
    [ValidateSet("env", "db-up", "db-down", "db-provision", "migrate", "seed", "backend", "frontend", "test", "test-rls", "lint", "schema", "check")]
    [string]$Action = "env"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Invoke-Python([string[]]$PyArgs) {
    & uv run python @PyArgs
    if ($LASTEXITCODE -ne 0) { throw "Python command failed: uv run python $($PyArgs -join ' ')" }
}

switch ($Action) {
    "env" {
        & powershell -ExecutionPolicy Bypass -File "scripts/powershell/env-check.ps1"
    }
    "db-up" {
        docker compose up -d db
        if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }
        docker compose ps db
    }
    "db-down" {
        docker compose stop db
    }
    "db-provision" {
        docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -f /provision/10_provision_roles.sql'
        if ($LASTEXITCODE -ne 0) { throw "role provisioning failed" }
    }
    "migrate" {
        Invoke-Python @("apps/api/manage.py", "migrate", "--noinput", "--settings=config.settings.migrate")
    }
    "seed" {
        Invoke-Python @("apps/api/manage.py", "seed_development")
    }
    "backend" {
        Invoke-Python @("apps/api/manage.py", "runserver", "0.0.0.0:8000")
    }
    "frontend" {
        Push-Location "apps/web"
        try { npm run dev } finally { Pop-Location }
    }
    "test" {
        Invoke-Python @("-m", "pytest", "tests/unit", "tests/integration", "-q")
    }
    "test-rls" {
        $env:RUN_RLS_INTEGRATION = "1"
        Invoke-Python @("-m", "pytest", "tests/security", "-q", "-rs")
    }
    "lint" {
        & uv run python -m ruff check apps/api tests
        if ($LASTEXITCODE -ne 0) { throw "backend lint failed" }
        Push-Location "apps/web"
        try {
            npm run lint
            if ($LASTEXITCODE -ne 0) { throw "frontend lint failed" }
            npm run typecheck
            if ($LASTEXITCODE -ne 0) { throw "frontend typecheck failed" }
        } finally { Pop-Location }
    }
    "schema" {
        $schemaFile = Join-Path $env:TEMP "mova-schema.yaml"
        Invoke-Python @("apps/api/manage.py", "spectacular", "--validate", "--file", $schemaFile)
    }
    "check" {
        & uv run python -m ruff check apps/api tests
        if ($LASTEXITCODE -ne 0) { throw "backend lint failed" }
        $schemaFile = Join-Path $env:TEMP "mova-schema.yaml"
        Invoke-Python @("apps/api/manage.py", "spectacular", "--validate", "--file", $schemaFile)
        Invoke-Python @("apps/api/manage.py", "check", "--settings=config.settings.test")
        Invoke-Python @("apps/api/manage.py", "makemigrations", "--check", "--dry-run", "--settings=config.settings.migrate")
        Invoke-Python @("-m", "pytest", "-q")
        Push-Location "apps/web"
        try {
            npm run lint
            npm run typecheck
            npm run build
        } finally { Pop-Location }
    }
}
