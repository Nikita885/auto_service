"""Migrate the rehearsal database and verify the read-only 1C handshake."""
import os
import sys
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

from apps.onec.services.direct import Client  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    actual = cursor.fetchone()[0]
if actual != "autoservice_onec_test_20261127":
    raise SystemExit("STOP: rehearsal database required; no changes made")
call_command("migrate", interactive=False)
settings.ONEC = {
    **settings.ONEC,
    "DIRECT_URL": "http://onec-tunnel:18080/AutoService/hs/moi-service",
}
reply = Client().get("/ping")
if reply.get("protocol") != 2 or reply.get("test_database") is not True:
    raise SystemExit("STOP: 1C must confirm protocol 2 and the TEST database; no booking sent")
print("TEST_IDENTITY_PROTOCOL_READY; GET /ping only; no booking sent", flush=True)
