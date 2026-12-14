"""Единые рабочие интервалы для календаря мастера и онлайн-записи."""

import re

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.booking.constants import ACTIVE_BOOKING_STATUSES
from apps.booking.models import Booking, BookingDraft, PostReservation
from apps.common.exceptions import ConflictError, ValidationError

CALENDAR_COLORS = {
    "reserve": "#e2e8f0", "pending": "#fef3c7", "confirmed": "#dbeafe",
    "in_progress": "#d1fae5", "completed": "#e5e7eb", "today": "#ede9fe",
}


def fits(point, start, end, *, allow_cross_break=False):
    day = start.astimezone(point.tz).date()
    if (end <= start or not point.is_workday(day)
            or start < point.local_datetime(day, point.opens_at)
            or end > point.local_datetime(day, point.closes_at)):
        return False
    if not (point.break_start and point.break_end):
        return True
    break_start = point.local_datetime(day, point.break_start)
    break_end = point.local_datetime(day, point.break_end)
    return end <= break_start or start >= break_end or (
        allow_cross_break and start < break_start and end >= break_end
    )


def settings_data(point):
    return {
        "id": str(point.pk), "name": point.name, "address": point.address,
        "timezone": point.timezone, "opens_at": point.opens_at, "closes_at": point.closes_at,
        "workdays": point.workdays, "calendar_step_minutes": point.calendar_step_minutes,
        "break_start": point.break_start, "break_end": point.break_end,
        "call_confirmation_required": point.call_confirmation_required,
        "calendar_colors": {**CALENDAR_COLORS, **point.calendar_colors},
        "version": point.updated_at,
    }


@transaction.atomic
def update(master, point_id, *, expected_version, **fields):
    from apps.booking.services.walk_in import point_for_master
    point = point_for_master(master, point_id, lock=True)
    if point.updated_at != expected_version:
        raise ConflictError("Настройки изменились. Обновите страницу.", code="settings_conflict")
    allowed = ("opens_at", "closes_at", "workdays", "calendar_step_minutes",
               "break_start", "break_end", "call_confirmation_required", "calendar_colors")
    schedule_changed = any(
        key in fields and fields[key] != getattr(point, key)
        for key in ("opens_at", "closes_at", "workdays", "break_start", "break_end")
    )
    if "calendar_colors" in fields:
        colors = fields["calendar_colors"]
        if not isinstance(colors, dict) or set(colors) - CALENDAR_COLORS.keys() or any(
            not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value)
            for value in colors.values()
        ):
            raise ValidationError("Выберите цвета в формате #RRGGBB",
                                  code="calendar_colors_invalid")
    for key in allowed:
        if key in fields:
            setattr(point, key, fields[key])
    if point.opens_at >= point.closes_at:
        raise ValidationError("Закрытие должно быть позже открытия", code="working_hours_invalid")
    if bool(point.break_start) != bool(point.break_end) or (
        point.break_start
        and not point.opens_at < point.break_start < point.break_end < point.closes_at
    ):
        raise ValidationError("Перерыв должен находиться внутри смены", code="break_invalid")
    now = timezone.now()
    if not schedule_changed:
        point.save(update_fields=[*allowed, "updated_at"])
        return point
    conflicts = []
    bookings = Booking.objects.filter(
        service_point=point, status__in=ACTIVE_BOOKING_STATUSES, released_at__isnull=True,
    ).filter(Q(end_at__gt=now) | Q(status="in_progress"))
    for row in bookings:
        if not fits(point, row.start_at, row.end_at, allow_cross_break=point.split_posts):
            conflicts.append(row.code)
    blocks = PostReservation.objects.filter(service_point=point, is_active=True, end_at__gt=now)
    for row in blocks:
        if not fits(point, row.start_at, row.end_at):
            conflicts.append("Резерв " + row.start_at.astimezone(point.tz).strftime("%d.%m %H:%M"))
    for draft in BookingDraft.objects.alive().filter(
        service_point=point, slot_start__isnull=False,
    ).select_related("service", "service_point"):
        if not fits(point, draft.slot_start, draft.slot_end):
            conflicts.append("Текущая запись из приложения")
    if conflicts:
        raise ConflictError(
            "Новый график затрагивает существующие записи. Сначала перенесите их.",
            code="working_hours_conflict", details={"bookings": conflicts[:20]},
        )
    point.save(update_fields=[*allowed, "updated_at"])
    return point
