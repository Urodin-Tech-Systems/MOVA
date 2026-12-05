# Windows Development

Primary environment: Windows 11, PowerShell 5.1, OpenCode. Docker Desktop provides
Linux containers. Production targets Ubuntu/Linux; do not introduce Windows-only
assumptions into production code.

## Prerequisites

- Git for Windows
- Python 3.13
- uv
- Node.js 24 and npm
- Docker Desktop with Linux containers

Run the environment check:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/powershell/env-check.ps1
```

## First run

1. Copy `.env.example` to `.env` and replace every placeholder with a local-only
   random value. Never commit `.env`.
2. Start PostgreSQL. MOVA uses host port `5433` by default so it can run beside
   other local PostgreSQL containers:

   ```powershell
   docker compose up -d db
   ```

3. Provision the `mova_migrator` and `mova_app` roles:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 db-provision
   ```

4. Install backend dependencies and run migrations as the schema owner:

   ```powershell
   uv sync --extra dev
   powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 migrate
   ```

5. Seed local development fixtures:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 seed
   ```

6. Start the API and frontend in separate terminals:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 backend
   powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 frontend
   ```

The API is at `http://127.0.0.1:8000`; the frontend is at
`http://localhost:3000`.

## Shell notes

- Use `127.0.0.1` rather than `localhost` in database URLs. Docker publishes the
  port on IPv4 only; deferring IPv6 fallback can delay connections on Windows.
- Console-script shims such as `pytest.exe` and `ruff.exe` may be blocked by
  Application Control. Use `uv run python -m pytest` and
  `uv run python -m ruff`.
- Do not move the project into WSL without approval.
- Docker Desktop WSL integration is optional. If it is disabled, run Docker
  commands from PowerShell.
