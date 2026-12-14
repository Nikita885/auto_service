"""Apply workshop schema only in the rehearsal DB, then pull services read-only from 1C."""
import json
import os
import sys
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.catalog_exchange_test")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

from apps.onec.management.commands.onec_test_watch import prepare  # noqa: E402
from apps.onec.services.service_catalog import refresh  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    actual = cursor.fetchone()[0]
if actual != "autoservice_onec_test_20261127":
    raise SystemExit("STOP: isolated TEST database required; no changes made")
call_command("migrate", interactive=False)
print(json.dumps(prepare("UXUEHP"), ensure_ascii=False), flush=True)
print(json.dumps({"service_catalog": refresh()}, ensure_ascii=False), flush=True)
print("TEST_MASTER_WORKSHOP_READY; service catalog read-only in 1C", flush=True)
