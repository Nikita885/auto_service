"""Send one explicitly selected booking between the two isolated rehearsal databases."""
import argparse
import json
import os
import sys


def _database_name():
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        return cursor.fetchone()[0]


def send_one(code, *, apply=False, recover=False):
    from django.conf import settings
    from django.core.management.base import CommandError
    from django.db import transaction
    from django.utils import timezone

    from apps.booking.constants import ACTIVE_BOOKING_STATUSES
    from apps.booking.models import Booking
    from apps.garage.services.cars import normalize_vin
    from apps.onec.models import BookingSync, DirectExchange
    from apps.onec.serializers import AckItemSerializer
    from apps.onec.services.direct import Client, DirectError, _validate, _version
    from apps.onec.services.sync import snapshot

    if apply and recover:
        raise CommandError("Выберите отправку или восстановление квитанции")
    if _database_name() != "autoservice_onec_test_20261127":
        raise CommandError("STOP: требуется тестовая база сайта; ничего не отправлено")
    settings.ONEC = {
        **settings.ONEC,
        "DIRECT_URL": "http://onec-tunnel:18080/AutoService/hs/moi-service",
    }
    with transaction.atomic():
        DirectExchange.objects.get_or_create(pk=1)
        exchange = DirectExchange.objects.select_for_update().get(pk=1)
        if exchange.lease_until and exchange.lease_until > timezone.now():
            raise CommandError("Обмен уже выполняется. Дождитесь его завершения")
        try:
            booking = Booking.objects.select_for_update(of=("self",)).select_related(
                "car", "service_point", "service_category", "user",
            ).get(code=code.strip().upper())
        except Booking.DoesNotExist:
            raise CommandError("Запись с таким кодом в тестовой базе не найдена") from None
        if booking.status not in ACTIVE_BOOKING_STATUSES:
            raise CommandError("Нужна действующая тестовая запись")
        payload = snapshot(booking)
        car = payload["car"]
        if not car["id"] or not car["model_ref"]:
            raise CommandError("Для этой проверки нужны автомобиль и модель из 1С")
        normalize_vin(car["vin"])
        if not payload["services"] or any(not row["ref"] for row in payload["services"]):
            raise CommandError(
                "Нет сохранённой связи услуги с 1С. Создайте новую запись на Шиномонтаж",
            )
        client = Client()
        capability = client.get("/ping")
        if capability.get("protocol") != 2 or capability.get("test_database") is not True:
            raise CommandError("STOP: 1С не подтвердила протокол 2 и тестовую базу")
        report = {"code": booking.code, "applied": apply or recover,
                  "services": len(payload["services"])}
        if not apply and not recover:
            transaction.set_rollback(True)
            return report
        state, _ = BookingSync.objects.select_for_update().get_or_create(booking=booking)
        if recover:
            rows = client.post("/states", {"ids": [str(booking.pk)]}).get("items", [])
            if len(rows) != 1 or rows[0].get("id") != str(booking.pk):
                raise CommandError("Не найдено однозначное состояние выбранной заявки")
            row = rows[0]
            reply = row.get("exported")
            request = row.get("request") or {}
            if not reply or not isinstance(reply, dict):
                raise CommandError("Квитанция в тестовой 1С отсутствует")
            if (request.get("deleted") or row.get("order")
                    or request.get("version") != reply.get("request_version")):
                raise CommandError("Заявка уже изменена в 1С: нужна сверка перед подтверждением")
            report["recovered"] = True
        else:
            reply = client.post("/bookings", {
                "booking": payload,
                "expected_request_version": state.request_version,
                "expected_order_version": state.order_version,
                "expected_order_ref": str(state.order_ref or ""),
            })
        receipt = _validate(AckItemSerializer, reply)
        if (
            receipt["id"] != booking.pk or receipt["version"] != payload["version"]
            or not receipt.get("request_version") or receipt.get("error")
        ):
            raise DirectError("1С не подтвердила отправленную запись; нужна сверка")
        state.exported_version = _version(payload["version"])
        state.direct_confirmed_version = state.exported_version
        state.exported_at = timezone.now()
        state.request_number = receipt.get("request_number", "")
        state.request_version = receipt["request_version"]
        state.direct_attempts = 0
        state.direct_retry_at = None
        state.last_error = ""
        state.error_at = None
        state.save()
        report["request_number"] = state.request_number
        return report


if __name__ == "__main__":
    import django

    sys.path.insert(0, os.getcwd())
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
    django.setup()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--recover", action="store_true")
    options = parser.parse_args()
    print(json.dumps(
        send_one(options.code, apply=options.apply, recover=options.recover), ensure_ascii=False,
    ))
