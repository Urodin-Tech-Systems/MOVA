"""Read-only legacy delegation inventory (D3.3, hardened D3.6a).

Usage:
    uv run python apps/api/manage.py inventory_legacy_delegations
    uv run python apps/api/manage.py inventory_legacy_delegations --tenant-id <uuid>
    uv run python apps/api/manage.py inventory_legacy_delegations --output inventory.json

Under PostgreSQL FORCE RLS the restricted runtime role cannot enumerate
the ``tenants`` table (its policy is ``id = mova_current_tenant()``), so
without ``--tenant-id`` the command enumerates only when the current
role can see tenants; otherwise it reports an *incomplete* inventory
(``complete: false``) and exits non-zero instead of silently reporting
zero records. Supply ``--tenant-id`` (repeatable) for production runs:
each tenant is inventoried inside its own transaction-local tenant
context, per organization where required.

Output is sensitive operational data (tenant/user/assignment IDs and
permission codes): write it only to access-controlled storage, never
commit it, and delete it when the conversion review is complete. The
command performs SELECTs only; re-running it changes no data and creates
no DelegationGrant rows.

The SHA-256 printed after a run is over the canonical JSON payload
bytes (``json.dumps(report, indent=2, sort_keys=True)`` encoded UTF-8,
excluding the trailing newline added when writing to ``--output``).
"""

from __future__ import annotations

import hashlib
import json

from django.core.management.base import BaseCommand, CommandError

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
        parser.add_argument(
            "--tenant-id",
            action="append",
            dest="tenant_ids",
            default=None,
            metavar="UUID",
            help=(
                "Restrict inventory to this tenant (repeatable). Required "
                "when the database role cannot enumerate tenants under RLS."
            ),
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=500,
            help="Delegation fetch chunk size per tenant (default 500).",
        )

    def handle(self, *args, **options):
        try:
            report = classify_legacy_delegations(
                tenant_ids=options["tenant_ids"],
                batch_size=options["batch_size"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        payload = json.dumps(report, indent=2, sort_keys=True)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        if options["output"]:
            with open(options["output"], "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            self.stdout.write(
                f"Wrote inventory of {report['total']} legacy delegation(s) to "
                f"{options['output']} (counts: {report['counts']}). "
                f"SHA-256: {digest}. Treat the file as sensitive."
            )
        else:
            self.stdout.write(payload)
            self.stderr.write(f"SHA-256: {digest}")
        if not report["complete"]:
            raise CommandError(
                "Legacy delegation inventory is INCOMPLETE "
                f"(failures: {report['failures']}). Do not treat this "
                f"output as a zero-record inventory. SHA-256: {digest}"
            )
