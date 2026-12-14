"""Prepare the existing rehearsal database, never the live website or 1C."""
import os
import sys
from pathlib import Path

import django

EXPECTED_DATABASE = "autoservice_onec_test_20261127"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    actual_database = cursor.fetchone()[0]
if actual_database != EXPECTED_DATABASE:
    raise SystemExit("STOP: expected the rehearsal database; no changes made")

print(f"TEST_DATABASE_CONFIRMED: {actual_database}", flush=True)
call_command("migrate", interactive=False)
call_command("onec_setup_services", apply=True, shared_client_code="НФ-000012")
print("TEST_PUBLIC_SERVICES_READY; 1C was not modified", flush=True)
