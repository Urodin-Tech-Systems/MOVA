"""Read-only legacy delegation inventory (D3.3).

Usage:
    uv run python apps/api/manage.py inventory_legacy_delegations
    uv run python apps/api/manage.py inventory_legacy_delegations --output inventory.json

Output is sensitive operational data (tenant/user/assignment IDs and
permission codes): write it only to access-controlled storage, never
commit it, and delete it when the conversion review is complete. The
command performs SELECTs only; re-running it changes no data and creates
no DelegationGrant rows.
"""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from platform_core.authorization.legacy_inventory import classify_legacy_delegations


class Command(BaseCommand):
    help = "Print a read-only JSON inventory classifying legacy delegations."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            "-o",
            default=None,
            help="Write JSON to this file instead of stdout (sensitive: protect it).",
        )

    def handle(self, *args, **options):
        report = classify_legacy_delegations()
        payload = json.dumps(report, indent=2, sort_keys=True)
        if options["output"]:
            with open(options["output"], "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            self.stdout.write(
                f"Wrote inventory of {report['total']} legacy delegation(s) to {options['output']} "
                f"(counts: {report['counts']}). Treat the file as sensitive."
            )
        else:
            self.stdout.write(payload)
