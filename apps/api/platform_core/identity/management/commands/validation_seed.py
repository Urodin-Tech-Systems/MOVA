"""Seed the versioned Internal Validation scenario (default v1)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand


def _import_scenario():
    repo_root = str(Path(__file__).resolve().parents[6])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from tests.validation.scenarios import v1

    return v1


class Command(BaseCommand):
    help = "Seed the Internal Validation demo scenario (fictional data only)."

    def add_arguments(self, parser):
        parser.add_argument("--scenario", default="v1", choices=["v1"])

    def handle(self, *args, scenario, **options):
        module = _import_scenario()
        summary = module.seed_v1()
        self.stdout.write(json.dumps(summary, indent=2, sort_keys=True))
