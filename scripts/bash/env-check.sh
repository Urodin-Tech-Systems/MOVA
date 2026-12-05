#!/usr/bin/env bash
# MOVA environment check for Linux/WSL. Read-only.
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "== MOVA environment (Linux/WSL) =="
echo "Workspace: $ROOT"
echo "Kernel: $(uname -srm)"
echo "Python: $(python3 --version 2>&1)"
echo "uv: $(uv --version 2>&1 || echo 'uv: absent')"
echo "Node: $(node --version 2>&1 || echo 'node: absent')"
echo "npm: $(npm --version 2>&1 || echo 'npm: absent')"
echo "Git: $(git --version 2>&1)"
echo "Docker: $(docker --version 2>&1 || echo 'docker: absent')"
echo "Compose: $(docker compose version 2>&1 || echo 'compose: absent')"

if [ -f .env ]; then
  echo ".env: present (gitignored)"
else
  echo ".env: MISSING - copy .env.example and replace placeholders"
fi
