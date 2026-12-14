"""Сервер инициирует обмен с опубликованным HTTP-сервисом 1С, без формы.

Сначала читаем состояние 1С, затем отправляем снимки сайта с ожидаемыми
версиями документов. Реестр в 1С хранит подтверждение вместе с заявкой:
потерянный HTTP-ответ не превращает собственную правку сайта в правку 1С.
"""

from __future__ import annotations

import base64
import json
import logging
import uuid
from datetime import timedelta
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework import serializers

from apps.booking.constants import ACTIVE_BOOKING_STATUSES
from apps.common.exceptions import DomainError
from apps.onec.models import BookingSync, CatalogRecord, DirectExchange
from apps.onec.serializers import AckItemSerializer, ChangeItemSerializer
from apps.onec.services import sync
from apps.onec.services.order_snapshots import observe

MAX_RESPONSE = 2 * 1024 * 1024
LEASE_SECONDS = 90
logger = logging.getLogger(__name__)


class DirectError(Exception):
    pass


class DirectHTTPError(DirectError):
    def __init__(self, path, status, trace, *, detail=""):
        self.status = status
        self.path = path
        self.trace = trace
        message = f"HTTP-сервис 1С {path} ответил кодом {status}; запрос {trace}"
        super().__init__(f"{detail}. {message}" if detail else message)


class VersionConflict(DirectError):
    pass


def _safe_detail(error, path):
    # Never echo arbitrary IIS/1C error text or fields from the response.
    if error.code == 401:
        return "Не пройдена авторизация в 1С"
    if error.code not in {403, 422, 500}:
        return ""
    try:
        body = json.loads(error.read(1024))
    except (OSError, HTTPException, ValueError, RecursionError):
        return ""
    code = body.get("error") if isinstance(body, dict) else None
    if error.code == 500 and code == "onec_write_failed":
        return "Ошибка модуля обмена (onec_write_failed), проверьте журнал 1С"
    if path == "/bookings" and error.code == 403 and code == "test_database_required":
        return "Запись разрешена только в тестовой базе 1С"
    if path == "/bookings" and error.code == 422 and code == "vehicle_owner_conflict":
        return "Владелец автомобиля в 1С отличается от клиента записи. Нужна ручная сверка"
    return ""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Не пересылать ключ или Basic credentials другому адресу.
        return None


class Client:
    def __init__(self):
        config = settings.ONEC
        self.url = config.get("DIRECT_URL", "").rstrip("/")
        parts = urlsplit(self.url)
        token = config.get("DIRECT_TOKEN", "")
        if (
            parts.scheme not in {"http", "https"} or not parts.hostname
            or parts.username or parts.password or parts.query or parts.fragment
            or len(token) < 32
        ):
            raise DirectError("Проверьте ONEC_DIRECT_URL и ONEC_DIRECT_TOKEN (от 32 символов)")
        self.headers = {"X-OneC-Key": token, "Content-Type": "application/json"}
        username = config.get("DIRECT_USERNAME", "")
        if username:
            password = config.get("DIRECT_PASSWORD", "")
            credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
            self.headers["Authorization"] = f"Basic {credentials}"
        self.timeout = max(1, min(int(config.get("DIRECT_TIMEOUT", 20)), 30))
        self.opener = build_opener(NoRedirect())

    def post(self, path: str, data: dict) -> dict:
        return self._request(path, data)

    def get(self, path: str) -> dict:
        return self._request(path, None)

    def _request(self, path: str, data: dict | None) -> dict:
        trace = str(uuid.uuid4())
        context = f"1С {path}, запрос {trace}"
        request = Request(
            self.url + path,
            data=json.dumps(data, ensure_ascii=False).encode() if data is not None else None,
            headers={**self.headers, "X-Exchange-Trace": trace},
            method="POST" if data is not None else "GET",
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise DirectError(f"Слишком большой ответ HTTP-сервиса {context}")
        except HTTPError as exc:
            status = exc.code
            try:
                detail = _safe_detail(exc, path)
            finally:
                exc.close()
            if status == 409:
                raise VersionConflict(f"Конфликт версий (409), нужна сверка: {context}") from None
            raise DirectHTTPError(path, status, trace, detail=detail) from None
        except (OSError, HTTPException, ValueError) as exc:
            cause = exc.reason if isinstance(exc, URLError) else exc
            reason = "Истекло время ожидания" if isinstance(cause, TimeoutError) else "Ошибка связи"
            raise DirectError(f"{reason}: {context}") from None
        try:
            result = json.loads(raw)
        except (ValueError, RecursionError):
            raise DirectError(f"Некорректный JSON: {context}") from None
        if not isinstance(result, dict):
            raise DirectError(f"Неверный формат ответа: {context}")
        return result


class StateSerializer(ChangeItemSerializer):
    # Версия сайта и версия заявки НА МОМЕНТ её записи сайтом, а не текущая.
    exported = AckItemSerializer(required=False, allow_null=True)


def _validate(serializer, data):
    value = serializer(data=data)
    try:
        value.is_valid(raise_exception=True)
    except serializers.ValidationError:
        raise DirectError("Ответ 1С не соответствует протоколу обмена") from None
    return value.validated_data


def _version(value):
    try:
        return sync._parse_version(value)
    except DomainError:
        raise DirectError("Неверная версия записи в ответе 1С") from None


def _renew(token):
    updated = DirectExchange.objects.filter(pk=1, lease_token=token).update(
        lease_until=timezone.now() + timedelta(seconds=LEASE_SECONDS)
    )
    if not updated:
        raise DirectError("Аренда обмена истекла; продолжит следующий цикл")


def _pending(user, limit):
    since = timezone.now() - timedelta(days=settings.ONEC["EXPORT_DAYS_BACK"])
    never = Q(onec_sync__isnull=True) | Q(onec_sync__exported_at__isnull=True)
    known = Q(onec_sync__exported_at__isnull=False)
    changed = Q(onec_sync__exported_version__isnull=True) | Q(
        updated_at__gt=F("onec_sync__exported_version")
    )
    return list(
        sync._visible(user).filter(
            (never & Q(status__in=ACTIVE_BOOKING_STATUSES, start_at__gte=since))
            | (known & changed)
        ).filter(
            Q(onec_sync__direct_retry_at__isnull=True)
            | Q(onec_sync__direct_retry_at__lte=timezone.now())
        ).select_related(
            "service_point", "service_category", "user", "car", "onec_sync"
        ).prefetch_related("items").order_by("updated_at", "id")[:limit]
    )


def _linked(user, cursor, limit):
    # Даже отменённая во время первого POST запись могла получить заявку.
    # Чтение квитанции не должно зависеть от паузы между попытками записи.
    queryset = sync._visible(user).filter(
        Q(onec_sync__exported_at__isnull=False) | Q(onec_sync__direct_retry_at__isnull=False)
    )
    rows = list(queryset.filter(pk__gt=cursor).order_by("pk")[:limit]) if cursor else []
    if not rows:
        rows = list(queryset.order_by("pk")[:limit])
    return rows


def _failure(booking, message):
    state, _ = BookingSync.objects.get_or_create(booking=booking)
    state.direct_attempts += 1
    delay = min(900, 15 * (2 ** min(state.direct_attempts, 6)))
    state.direct_retry_at = timezone.now() + timedelta(seconds=delay)
    state.last_error = message[:500]
    state.error_at = timezone.now()
    state.save()


@transaction.atomic
def _ack(user, item):
    sync.ack(user, [item])
    BookingSync.objects.filter(booking_id=item["id"]).update(
        direct_attempts=0, direct_retry_at=None,
        direct_confirmed_version=_version(item["version"]),
    )


def _car_requires_review(booking):
    if not booking.car_id:
        return False
    if booking.car.is_archived or booking.car.user_id != booking.user_id:
        return True
    return CatalogRecord.objects.filter(kind="vehicle", car_id=booking.car_id).exclude(
        available=True, deleted=False, suppressed=False, issue="",
    ).exists()


def exchange(*, client=None) -> dict:
    if not settings.ONEC.get("DIRECT_URL"):
        return {"status": "disabled"}
    state, _ = DirectExchange.objects.get_or_create(pk=1)
    token = uuid.uuid4()
    acquired = DirectExchange.objects.filter(pk=1).filter(
        Q(lease_until__isnull=True) | Q(lease_until__lte=timezone.now())
    ).update(lease_token=token, lease_until=timezone.now() + timedelta(seconds=LEASE_SECONDS))
    if not acquired:
        return {"status": "busy"}
    result = {"status": "ok", "sent": 0, "received": 0, "errors": 0, "conflicts": 0}
    try:
        client = client or Client()
        capabilities = client.get("/ping")
        if capabilities.get("protocol") != 2:
            raise DirectError("Нужен HTTP-сервис 1С с протоколом 2; запись не отправлялась")
        if settings.ONEC.get("DIRECT_TEST_ONLY") and capabilities.get("test_database") is not True:
            raise DirectError("HTTP-сервис подключён не к тестовой базе; запись не отправлялась")
        from apps.catalog.models import ServicePoint
        points = ServicePoint.objects.filter(split_posts=True)
        if settings.ONEC.get("POINT_IDS") is not None:
            points = points.filter(pk__in=settings.ONEC["POINT_IDS"])
        if points.exists() and capabilities.get("post_scheduling") is not True:
            raise DirectError(
                "Обновите тестовое расширение 1С для двух постов; отправка остановлена",
            )
        try:
            user = sync.actor()
        except DomainError as exc:
            raise DirectError(exc.message) from None
        limit = max(1, min(settings.ONEC["BATCH_SIZE"], 100))
        if capabilities.get("order_details") == 1:
            limit = min(limit, 8)
        pending = _pending(user, limit)
        linked = _linked(user, state.cursor, limit)
        requested = {str(row.pk): row for row in [*pending, *linked]}
        blocked_work = set()
        if requested:
            _renew(token)
            query = {"ids": list(requested)}
            if capabilities.get("order_details") == 1:
                query["order_details"] = True
            response = client.post("/states", query)
            items = response.get("items")
            if not isinstance(items, list) or len(items) > len(requested):
                raise DirectError("Неверный список состояний в ответе 1С")
            # Проверяем всю пачку ДО применения, чужие id и дубликаты запрещены.
            items = [_validate(StateSerializer, row) for row in items]
            seen = set()
            for row in items:
                identifier = str(row["id"])
                if identifier not in requested or identifier in seen or not row.get("request"):
                    raise DirectError("Ответ 1С содержит чужую или повторную запись")
                seen.add(identifier)
                receipt = row.get("exported")
                if receipt and receipt["id"] != row["id"]:
                    raise DirectError("Подтверждение 1С относится к другой записи")
                if receipt:
                    booking = requested[identifier]
                    version = _version(receipt["version"])
                    if (version > booking.updated_at or receipt.get("error")
                            or not receipt.get("request_version")):
                        raise DirectError("Некорректная подтверждённая версия в 1С")
            for row in items:
                receipt = row.pop("exported", None)
                if receipt:
                    old = BookingSync.objects.filter(booking_id=row["id"]).first()
                    version = _version(receipt["version"])
                    if (
                        old is None or old.direct_confirmed_version is None
                        or version > old.direct_confirmed_version
                    ):
                        _ack(user, receipt)
                old = BookingSync.objects.filter(booking_id=row["id"]).first()
                if (
                    old is not None and row["request"]["version"] == old.request_version
                    and (row.get("order") or {}).get("version", "") == old.order_version
                    and (row.get("order") or {}).get("ref") == old.order_ref
                    and not sync.needs_work_transition(requested[str(row["id"])], row.get("order"))
                    and not sync.needs_completion(requested[str(row["id"])], row.get("order"))
                ):
                    observe(row["id"], row)
                    continue
                outcome = sync.apply_changes(user, [row])[0]
                result["received"] += len(outcome.get("applied", []))
                result["errors"] += int(not outcome["ok"])
                booking = requested[str(row["id"])]
                if not outcome["ok"] and (
                    sync.needs_work_transition(booking, row.get("order"))
                    or sync.needs_completion(booking, row.get("order"))
                ):
                    blocked_work.add(str(row["id"]))
            # Отсутствие ранее известной заявки — ошибка, не создавать её снова молча.
            missing = {
                identifier for identifier, booking in requested.items()
                if BookingSync.objects.filter(
                    booking=booking, exported_at__isnull=False,
                ).exists()
            } - seen
            for identifier in missing:
                _failure(requested[identifier], "Ранее выгруженная заявка не найдена в 1С")
                result["errors"] += 1
        else:
            missing = set()

        # Перечитать после применения переносов и статусов из 1С.
        for booking in _pending(user, limit):
            if str(booking.pk) not in requested:
                # Очередь могла измениться после /states. Сначала сверим квитанцию.
                continue
            if str(booking.pk) in missing or str(booking.pk) in blocked_work:
                continue
            if booking.status in ACTIVE_BOOKING_STATUSES and _car_requires_review(booking):
                _failure(booking, "Связь автомобиля с 1С требует сверки")
                result["errors"] += 1
                continue
            exported = getattr(booking, "onec_sync", None)
            payload = sync.snapshot(booking)
            _renew(token)
            if not exported:
                # Persist the first attempt before I/O, even if the worker dies
                # after commit in 1C but before it can record the response.
                BookingSync.objects.get_or_create(booking=booking, defaults={
                    "direct_retry_at": timezone.now() + timedelta(seconds=LEASE_SECONDS),
                })
            try:
                response = client.post("/bookings", {
                    "booking": payload,
                    "expected_request_version": exported.request_version if exported else "",
                    "expected_order_version": exported.order_version if exported else "",
                    "expected_order_ref": str(exported.order_ref or "") if exported else "",
                })
                receipt = _validate(AckItemSerializer, response)
                if (
                    receipt["id"] != booking.pk or receipt["version"] != payload["version"]
                    or not receipt.get("request_version") or receipt.get("error")
                ):
                    raise DirectError("1С не подтвердила отправленную версию записи")
                _ack(user, receipt)
                result["sent"] += 1
            except VersionConflict:
                result["conflicts"] += 1
            except DirectError as exc:
                if isinstance(exc, DirectHTTPError):
                    logger.warning("Ошибка отправки записи %s: %s", booking.code, exc)
                _failure(booking, str(exc))
                result["errors"] += 1
        updates = {
            "last_success_at": timezone.now(),
            "last_error": (
                "Есть ошибки отдельных записей" if result["errors"]
                else "Конфликт версий; ожидается повторная сверка" if result["conflicts"] else ""
            ),
        }
        if linked:
            updates["cursor"] = linked[-1].pk
        DirectExchange.objects.filter(pk=1, lease_token=token).update(**updates)
        return result
    except Exception as exc:
        message = str(exc) if isinstance(exc, DirectError) else "Ошибка фонового обмена с 1С"
        DirectExchange.objects.filter(pk=1, lease_token=token).update(last_error=message[:500])
        raise
    finally:
        DirectExchange.objects.filter(pk=1, lease_token=token).update(
            lease_until=None, lease_token=None,
        )
