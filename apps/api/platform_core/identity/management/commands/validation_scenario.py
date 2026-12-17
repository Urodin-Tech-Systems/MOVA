"""Run the Internal Validation v1 API scenario runner."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Exercise real MOVA APIs against the disposable validation scenario."

    def handle(self, *args, **options):
        if os.environ.get("MOVA_VALIDATION_ENV") != "1":
            raise CommandError("Refusing: set MOVA_VALIDATION_ENV=1 for the validation scenario.")
        db_name = settings.DATABASES["default"].get("NAME", "")
        if not str(db_name).startswith("mova_validation"):
            raise CommandError(
                f"Refusing: DATABASE_URL targets {db_name!r}, not a mova_validation database."
            )
        repo_root = str(Path(__file__).resolve().parents[6])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from tests.validation.scenarios.runner import run_all

        results = run_all()
        for result in results:
            mark = "PASS" if result["ok"] else "FAIL"
            self.stdout.write(f"[{mark}] {result['name']}: {result['detail']}")
        failed = [r for r in results if not r["ok"]]
        self.stdout.write(
            json.dumps(
                {
                    "checks": len(results),
                    "failed": len(failed),
                    "failed_names": [r["name"] for r in failed],
                },
                indent=2,
                sort_keys=True,
            )
        )
        if failed:
            raise CommandError(f"{len(failed)} validation scenario check(s) failed.")
