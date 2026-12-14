"""Explicitly scoped rehearsal automation; production execution is refused."""
import json
import signal
import threading
import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, connection

from apps.accounts.constants import UserRole
from apps.accounts.models import User
from apps.booking.models import Booking
from apps.onec.services.direct import Client, DirectError, exchange
from apps.onec.services.service_catalog import refresh as refresh_services

TEST_DATABASE = "autoservice_onec_test_20261127"
POLEVAYA_POINT = uuid.UUID("993a3e5f-afff-4f41-b077-6ef8fa25c9b0")


def database_name():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        return cursor.fetchone()[0]


def prepare(anchor_code):
    if settings.SETTINGS_MODULE != "config.settings.catalog_exchange_test":
        raise CommandError("Нужны изолированные настройки catalog_exchange_test")
    if database_name() != TEST_DATABASE:
        raise CommandError("STOP: автоматический тест разрешён только в тестовой базе сайта")
    try:
        anchor = Booking.objects.get(code=anchor_code.strip().upper())
    except Booking.DoesNotExist:
        raise CommandError("Проверенная начальная запись в тестовой базе не найдена") from None
    if anchor.service_point_id != POLEVAYA_POINT:
        raise CommandError("Начальная запись относится не к настроенной точке Полевая 4")
    anchor_sync = getattr(anchor, "onec_sync", None)
    if (not anchor_sync or not anchor_sync.direct_confirmed_version
            or not anchor_sync.request_number):
        raise CommandError("Начальная запись ещё не подтверждена тестовой 1С")
    actors = User.objects.filter(
        is_active=True, role__in=[UserRole.ADMIN, UserRole.MASTER],
    ).order_by("role", "id")
    explicit_phone = settings.ONEC.get("USER_PHONE")
    if explicit_phone:
        actors = actors.filter(phone=explicit_phone)
    actor = None
    for candidate in actors:
        allowed = candidate.accessible_point_ids()
        if allowed is None or POLEVAYA_POINT in allowed:
            actor = candidate
            break
    if actor is None:
        raise CommandError("В тестовой базе нет активного сотрудника с доступом к Полевая 4")
    settings.ONEC = {
        **settings.ONEC, "USER_PHONE": actor.phone,
        "DIRECT_TEST_ONLY": True,
        "POINT_IDS": [POLEVAYA_POINT], "BOOKINGS_CREATED_FROM": anchor.created_at,
    }
    reply = Client().get("/ping")
    if (reply.get("protocol") != 2 or reply.get("test_database") is not True
            or reply.get("employee_defaults") is not True):
        raise CommandError("STOP: 1С должна подтвердить тестовую базу, протокол 2 и исполнителей")
    return {
        "status": "ready", "database": TEST_DATABASE, "point": "Полевая 4",
        "anchor": anchor.code, "created_from": anchor.created_at.isoformat(),
        "actor_ready": True,
    }


class Command(BaseCommand):
    help = "Автообмен только тестовой базы и новых записей Полевая 4 от выбранной границы"

    def add_arguments(self, parser):
        parser.add_argument("--anchor-code", required=True)
        parser.add_argument("--interval", type=int, default=15)
        parser.add_argument("--check", action="store_true")
        parser.add_argument("--once", action="store_true")

    def emit(self, data):
        self.stdout.write(json.dumps(data, ensure_ascii=False))
        self.stdout.flush()

    def handle(self, *args, **options):
        try:
            self.emit(prepare(options["anchor_code"]))
        except DirectError as exc:
            raise CommandError(str(exc)) from None
        if options["check"]:
            return
        if options["once"]:
            self.emit({"catalog": refresh_services()})
            self.emit(exchange())
            return
        interval = max(5, min(options["interval"], 60))
        stop = threading.Event()
        previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())
        failures = 0
        previous_summary = None
        cycles = 0
        next_catalog = 0
        try:
            while not stop.is_set():
                close_old_connections()
                if time.monotonic() >= next_catalog:
                    try:
                        self.emit({"catalog": refresh_services()})
                    except DirectError as exc:
                        self.emit({"catalog": {"status": "error", "message": str(exc)}})
                    except Exception as exc:
                        self.emit({"catalog": {"status": "error", "kind": type(exc).__name__}})
                    next_catalog = time.monotonic() + 60
                try:
                    result = exchange()
                    failures = 0
                except Exception as exc:
                    failures += 1
                    result = {"status": "error", "kind": type(exc).__name__}
                    if isinstance(exc, DirectError):
                        result["message"] = str(exc)
                cycles += 1
                meaningful = any(
                    result.get(key) for key in ("sent", "received", "errors", "conflicts")
                )
                if result != previous_summary or meaningful or cycles % 40 == 0:
                    self.emit(result)
                previous_summary = result
                stop.wait(min(60, interval * max(1, failures)))
        except KeyboardInterrupt:
            pass
        finally:
            signal.signal(signal.SIGTERM, previous)
            self.emit({"status": "stopped"})
