"""Enable the two-post rehearsal only; never reset or change the live database."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.catalog_exchange_test")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402

from apps.booking.constants import ACTIVE_BOOKING_STATUSES  # noqa: E402
from apps.booking.models import Booking, BookingDraft  # noqa: E402
from apps.catalog.models import ServicePoint  # noqa: E402
from apps.onec.management.commands.onec_test_watch import POLEVAYA_POINT  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    if cursor.fetchone()[0] != "autoservice_onec_test_20261127":
        raise SystemExit("STOP: exact isolated TEST database required")
call_command("migrate", interactive=False)

with transaction.atomic():
    anchor = Booking.objects.select_related("onec_sync").filter(code="UXUEHP").first()
    sync = getattr(anchor, "onec_sync", None)
    if (not anchor or anchor.service_point_id != POLEVAYA_POINT or not sync
            or not sync.direct_confirmed_version or not sync.request_number):
        raise SystemExit("STOP: confirmed TEST anchor UXUEHP and its configured point required")
    point = ServicePoint.objects.select_for_update().get(pk=anchor.service_point_id)
    print(f"TEST_POINT: {point.pk}; {point.name}; {point.address}", flush=True)
    rows = list(Booking.objects.select_for_update().filter(
        service_point=point, status__in=ACTIVE_BOOKING_STATUSES,
    ).order_by("start_at", "created_at"))
    assigned = []
    for row in rows:
        choices = [row.post_number] if row.post_number else [1, 2]
        available = [number for number in choices if number in (1, 2) and not any(
            other.post_number == number and other.start_at < row.end_at
            and other.end_at > row.start_at and other.released_at is None for other in assigned
        )]
        if not available:
            raise SystemExit(f"STOP: resolve overlapping TEST booking {row.code}; nothing enabled")
        if row.post_number is None:
            row.post_number = available[0]
            row.save(update_fields=["post_number", "updated_at"])
        assigned.append(row)
    # Expired holds need no changes; current holds are not moved or silently cancelled.
    if BookingDraft.objects.alive().filter(service_point=point, slot_start__isnull=False).exists():
        raise SystemExit("STOP: wait for current TEST booking drafts to expire, then retry")
    point.posts_count = 2
    point.split_posts = True
    point.save(update_fields=["posts_count", "split_posts", "updated_at"])
print("TEST_POST_SCHEDULE_READY; native 1C post mapping must be configured before exchange")
