"""Reconcile and clean the garage of the isolated 1C rehearsal."""

import json
import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.accounts.models import User
from apps.booking.constants import ACTIVE_BOOKING_STATUSES, BookingStatus
from apps.booking.services.booking import cancel_by_master
from apps.common.exceptions import DomainError
from apps.garage.models import Car
from apps.garage.services.cars import archive_car
from apps.onec.management.commands.onec_test_watch import prepare
from apps.onec.models import CatalogRecord, DirectExchange
from apps.onec.services.catalogs import pull_catalogs
from apps.onec.services.direct import Client, DirectError
from apps.onec.services.sync import _visible, actor


class Command(BaseCommand):
    help = "Сверка гаража с тестовой 1С. Без --apply изменения откатываются."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--cancel-29c3b3", action="store_true")
        parser.add_argument("--archive-car", action="append", type=uuid.UUID, default=[])
        parser.add_argument("--show-vehicles", action="store_true")

    def handle(self, *args, **options):
        try:
            prepare("UXUEHP")
            client = Client()
            with transaction.atomic():
                DirectExchange.objects.get_or_create(pk=1)
                state = DirectExchange.objects.select_for_update().get(pk=1)
                if state.lease_until and state.lease_until > timezone.now():
                    raise CommandError("Идёт обмен записями. Повторите после завершения цикла.")
                catalog = pull_catalogs(client, kinds=["model", "client", "vehicle"])
                cancelled = _cancel_failed_booking(client) if options["cancel_29c3b3"] else None
                archived = _archive_unlinked(options["archive_car"])
                result = {
                    "applied": options["apply"], "catalog": catalog,
                    "booking": cancelled, "archived_car_ids": archived,
                    **_garage_report(show_vehicles=options["show_vehicles"]),
                }
                if not options["apply"]:
                    transaction.set_rollback(True)
        except (DirectError, DomainError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))


def _cancel_failed_booking(client):
    master = actor()
    booking = _visible(master).select_for_update().filter(code="29C3B3").first()
    if booking is None:
        raise CommandError("Запись 29C3B3 не найдена в области тестового обмена")
    if booking.status == BookingStatus.CANCELLED_BY_MASTER:
        return booking.code
    sync = getattr(booking, "onec_sync", None)
    if (
        booking.status != BookingStatus.PENDING
        or getattr(booking, "workplace_order", None)
        or sync and (sync.exported_at or sync.request_number or sync.order_ref)
    ):
        raise CommandError("У записи уже есть работа, расчёт или связь с 1С. Нужна ручная сверка.")
    response = client.post("/states", {"ids": [str(booking.pk)]})
    if response.get("items") != []:
        raise CommandError("Отсутствие заявки 29C3B3 в 1С не подтверждено")
    cancel_by_master(master, booking.pk, reason="Тестовая запись: конфликт владельца авто в 1С")
    return booking.code


def _archive_unlinked(car_ids):
    archived = []
    for car_id in sorted(set(car_ids)):
        car = Car.objects.select_related("user").filter(pk=car_id).first()
        if car is None:
            raise CommandError(f"Автомобиль {car_id} не найден")
        # Match the lock order of garage edits.
        User.objects.select_for_update().get(pk=car.user_id)
        car = Car.objects.select_for_update().get(pk=car_id)
        if CatalogRecord.objects.filter(car=car).exists():
            raise CommandError(f"Автомобиль {car_id} связан с карточкой 1С")
        if car.bookings.filter(status__in=ACTIVE_BOOKING_STATUSES).exists():
            raise CommandError(f"У автомобиля {car_id} есть активная запись")
        if not car.is_archived:
            archive_car(car.user, car_id)
        archived.append(str(car_id))
    return archived


def _garage_report(*, show_vehicles=False):
    active = Car.objects.active()
    source = CatalogRecord.objects.filter(
        kind="vehicle", is_group=False, available=True, deleted=False, suppressed=False,
    )
    linked = active.filter(
        onec_record__kind="vehicle", onec_record__available=True,
        onec_record__deleted=False, onec_record__suppressed=False, onec_record__issue="",
    )
    unlinked = active.filter(onec_record__isnull=True).annotate(
        active_bookings=Count("bookings", filter=Q(bookings__status__in=ACTIVE_BOOKING_STATUSES)),
        history=Count("bookings"),
        failed_bookings=Count("bookings", filter=Q(bookings__code="29C3B3")),
    ).order_by("created_at", "pk")
    result = {
        "active_vehicles_in_1c": source.count(),
        "site_active_linked": linked.count(),
        "site_links_to_review": active.exclude(pk__in=linked).exclude(onec_record=None).count(),
        "site_unlinked_total": unlinked.count(),
        "site_unlinked_first_100": [
            {"id": str(car.pk), "created_at": car.created_at.isoformat(),
             "active_bookings": car.active_bookings, "history": car.history,
             "failed_booking_car": bool(car.failed_bookings)}
            for car in unlinked[:100]
        ],
    }
    if show_vehicles:
        models = dict(CatalogRecord.objects.filter(kind="model").values_list("ref", "name"))
        result["vehicles_in_1c_first_100"] = [
            {"code": row.code, "model": models.get(uuid.UUID(row.data["model"]))
             if row.data.get("model") else None, "issue": row.issue or None}
            for row in source.order_by("code", "ref")[:100]
        ]
    return result
