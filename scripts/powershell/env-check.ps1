# MOVA environment check (Windows-first). Read-only.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

Write-Host "== MOVA environment =="
Write-Host "Workspace: $root"
Write-Host "PowerShell: $($PSVersionTable.PSVersion)"
Write-Host "Python: $(python --version 2>&1)"
Write-Host "uv: $(uv --version 2>&1)"
Write-Host "Node: $(node --version 2>&1)"
Write-Host "npm: $(npm --version 2>&1)"
Write-Host "Git: $(git --version 2>&1)"
Write-Host "Docker: $(docker --version 2>&1)"
Write-Host "Compose: $(docker compose version 2>&1)"

Write-Host "`n== Docker =="
docker info --format 'Server {{.ServerVersion}} | CPUs {{.NCPU}} | Mem {{.MemTotal}}' 2>&1

Write-Host "`n== Local config =="
if (Test-Path -LiteralPath ".env") {
    Write-Host ".env: present (gitignored)"
} else {
    Write-Host ".env: MISSING - copy .env.example and replace placeholders"
}

Write-Host "`n== Git =="
git rev-parse --is-inside-work-tree 2>&1 | ForEach-Object { "git repository: $_" }
