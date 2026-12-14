"""Migrate and enable call confirmation only in the existing isolated rehearsal."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.catalog_exchange_test")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402

from apps.booking.models import Booking  # noqa: E402
from apps.booking.services.walk_in import LOG_COMMENT  # noqa: E402
from apps.catalog.models import ServicePoint  # noqa: E402
from apps.onec.management.commands.onec_test_watch import POLEVAYA_POINT  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    if cursor.fetchone()[0] != "autoservice_onec_test_20261127":
        raise SystemExit("STOP: exact isolated TEST database required")
call_command("migrate", interactive=False)
with transaction.atomic():
    anchor = Booking.objects.filter(code="UXUEHP", service_point_id=POLEVAYA_POINT).first()
    if anchor is None:
        raise SystemExit("STOP: verified test anchor UXUEHP is missing")
    point = ServicePoint.objects.select_for_update().get(pk=anchor.service_point_id)
    if not point.split_posts or point.posts_count != 2:
        raise SystemExit("STOP: existing two-post test setup required")
    # Manual reception already implies agreement with the client. Do not invent phone calls.
    for row in Booking.objects.filter(service_point=point, confirmed_at__isnull=True,
                                       status_logs__comment=LOG_COMMENT).distinct():
        log = row.status_logs.filter(comment=LOG_COMMENT, actor__role__in=("master", "admin"))
        first = log.order_by("created_at").first()
        if first:
            row.confirmed_at, row.confirmed_by_id = first.created_at, first.actor_id
            row.save(update_fields=["confirmed_at", "confirmed_by", "updated_at"])
    point.call_confirmation_required = True
    point.save(update_fields=["call_confirmation_required", "updated_at"])
print("TEST_WEEK_CALENDAR_READY; existing working hours preserved; no 1C changes", flush=True)
