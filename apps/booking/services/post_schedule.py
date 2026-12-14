"""Физические посты: интервалы занятости и ручное планирование под блокировкой точки."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.booking.constants import ACTIVE_BOOKING_STATUSES, BookingStatus
from apps.booking.models import Booking, BookingDraft, BookingStatusLog, PostReservation
from apps.common.exceptions import ConflictError, ValidationError


def duration(point, service=None):
    return timedelta(minutes=(service.duration_minutes or point.slot_minutes)
                     + service.buffer_minutes) if service else timedelta(minutes=point.slot_minutes)


def intervals(point, since, until, *, exclude_booking=None, exclude_draft=None):
    rows = []
    bookings = Booking.objects.filter(
        service_point=point, status__in=ACTIVE_BOOKING_STATUSES, start_at__lt=until,
        released_at__isnull=True,
    ).exclude(pk=exclude_booking)
    close = point.local_datetime((until - timedelta(seconds=1)).astimezone(point.tz).date(),
                                 point.closes_at)
    now = timezone.now()
    for booking in bookings:
        end = booking.end_at
        # Незакрытая работа не превращается в свободный подъёмник по таймеру.
        if booking.status == BookingStatus.IN_PROGRESS and end <= now:
            end = max(close, now + timedelta(minutes=point.slot_minutes))
        if end > since:
            rows.append((booking.post_number, booking.start_at, end, booking.pk))
    for draft in BookingDraft.objects.alive().filter(
        service_point=point, slot_start__lt=until,
    ).exclude(pk=exclude_draft).select_related("service"):
        end = draft.slot_end or draft.slot_start + duration(point, draft.service)
        if end > since:
            rows.append((draft.post_number, draft.slot_start, end, draft.pk))
    for block in PostReservation.objects.filter(
        service_point=point, is_active=True, start_at__lt=until, end_at__gt=since,
    ):
        rows.append((block.post_number, block.start_at, block.end_at, block.pk))
    return rows


def free_posts(point, start, end, *, walk_in=False, post_number=None,
               exclude_booking=None, exclude_draft=None, busy=None):
    candidates = list(range(1, point.posts_count + 1)) if walk_in else [1]
    if post_number is not None:
        if post_number not in candidates:
            raise ValidationError("Этот пост недоступен для записи", code="invalid_post")
        candidates = [post_number]
    busy = busy if busy is not None else intervals(
        point, start, end, exclude_booking=exclude_booking, exclude_draft=exclude_draft,
    )
    for number, left, right, _ in busy:
        if left < end and right > start:
            # Старые записи без номера занимают все посты до ручного распределения.
            candidates = [p for p in candidates if number is not None and p != number]
    return candidates


def ensure_interval(point, start, end, *, allow_cross_break=False):
    from apps.booking.services.working_hours import fits
    if timezone.is_naive(start) or timezone.is_naive(end) or end <= start:
        raise ValidationError("Проверьте начало и окончание", code="bad_interval")
    if not fits(point, start, end, allow_cross_break=allow_cross_break):
        raise ValidationError("Интервал должен быть в пределах смены", code="outside_shift")


def require_free(point, post, start, end, *, exclude_booking=None, allow_cross_break=False):
    ensure_interval(point, start, end, allow_cross_break=allow_cross_break)
    if not free_posts(point, start, end, walk_in=True, post_number=post,
                      exclude_booking=exclude_booking):
        raise ConflictError("Пост занят в этом интервале. Сначала согласуйте перенос.",
                            code="post_conflict")


@transaction.atomic
def reserve(master, point_id, *, post_number, start_at, end_at, reason):
    from apps.booking.services.walk_in import point_for_master
    point = point_for_master(master, point_id, lock=True)
    if not point.split_posts:
        raise ValidationError("Раздельное расписание ещё не включено", code="schedule_disabled")
    require_free(point, post_number, start_at, end_at)
    if end_at <= timezone.now():
        raise ValidationError("Интервал уже закончился", code="past_reservation")
    return PostReservation.objects.create(
        service_point=point, post_number=post_number, start_at=start_at, end_at=end_at,
        reason=reason, actor=master,
    )


@transaction.atomic
def plan(master, booking_id, *, post_number, start_at, end_at, visit_kind, expected_version=None,
         reservation_id=None):
    from apps.booking import events
    from apps.booking.services.booking import get_for_master
    from apps.booking.services.walk_in import point_for_master
    from apps.onec.services.workplace import require_editable
    original = get_for_master(master, booking_id)
    booking = Booking.objects.select_for_update().get(pk=original.pk)
    point = point_for_master(master, booking.service_point_id, lock=True)
    require_editable(booking)
    if expected_version is not None and booking.updated_at != expected_version:
        raise ConflictError("Запись изменена. Обновите расписание.",
                            code="booking_version_conflict")
    if not point.split_posts or booking.status not in ACTIVE_BOOKING_STATUSES:
        raise ConflictError("Эту запись уже нельзя планировать", code="booking_final")
    if booking.status == BookingStatus.IN_PROGRESS and (
        (start_at != booking.start_at or post_number != booking.post_number)
        and booking.released_at is None
    ):
        raise ConflictError("Для работы на посту меняется только окончание", code="work_started")
    if visit_kind == "diagnostic" and post_number != 2:
        raise ValidationError("Для диагностики используйте пост 2", code="diagnostic_post")
    if reservation_id:
        consume_reservation(master, point, reservation_id, post_number, start_at, end_at)
    require_free(
        point, post_number, start_at, end_at, exclude_booking=booking.pk, allow_cross_break=True,
    )
    booking.post_number, booking.start_at, booking.end_at = post_number, start_at, end_at
    booking.visit_kind = visit_kind
    booking.released_at = None
    booking.reminder_sent_at = None
    booking.save(update_fields=["post_number", "start_at", "end_at", "visit_kind",
                                "released_at", "reminder_sent_at", "updated_at"])
    BookingStatusLog.objects.create(
        booking=booking, actor=master, from_status=booking.status, to_status=booking.status,
        comment=f"Пост {post_number}: {start_at.astimezone(point.tz):%d.%m %H:%M} — "
                f"{end_at.astimezone(point.tz):%H:%M}",
    )
    transaction.on_commit(lambda: events.publish_booking(booking))
    return booking


@transaction.atomic
def confirm_call(master, booking_id):
    from apps.booking import events
    from apps.booking.services.booking import get_for_master
    booking = Booking.objects.select_for_update().get(pk=get_for_master(master, booking_id).pk)
    if booking.status != BookingStatus.PENDING:
        raise ConflictError("Подтверждать можно только ожидающую запись",
                            code="booking_not_pending")
    if booking.confirmed_at:
        return booking
    booking.confirmed_at = timezone.now()
    booking.confirmed_by = master
    booking.save(update_fields=["confirmed_at", "confirmed_by", "updated_at"])
    BookingStatusLog.objects.create(
        booking=booking, actor=master, from_status=booking.status, to_status=booking.status,
        comment="Мастер связался с клиентом по телефону; запись подтверждена",
    )
    transaction.on_commit(lambda: events.publish_booking(booking))
    return booking


def consume_reservation(master, point, identifier, post, start, end):
    """Внутри транзакции записи: занять часть резерва, сохранив остатки."""
    block = PostReservation.objects.select_for_update().filter(
        pk=identifier, service_point=point, is_active=True, post_number=post,
        start_at__lte=start, end_at__gte=end,
    ).first()
    if not block:
        raise ConflictError("Резерв изменился или выбран другой интервал",
                            code="reservation_changed")
    block.is_active = False
    block.save(update_fields=["is_active", "updated_at"])
    for left, right in ((block.start_at, start), (end, block.end_at)):
        if right > left:
            PostReservation.objects.create(
                service_point=point, post_number=post, start_at=left, end_at=right,
                reason=block.reason, actor=master,
            )


@transaction.atomic
def release(master, booking_id):
    """Машина убрана с поста, но работа ещё не выполнена и чек не закрыт."""
    from apps.booking import events
    from apps.booking.services.booking import get_for_master
    from apps.booking.services.walk_in import point_for_master
    original = get_for_master(master, booking_id)
    booking = Booking.objects.select_for_update().get(pk=original.pk)
    point_for_master(master, booking.service_point_id, lock=True)
    # Physical removal does not edit the order, payment or held points.
    # Keep checkout guards on rescheduling and financial completion.
    if booking.status != BookingStatus.IN_PROGRESS:
        raise ConflictError("Освободить пост можно для текущей работы", code="work_not_started")
    booking.released_at = timezone.now()
    booking.save(update_fields=["released_at", "updated_at"])
    BookingStatusLog.objects.create(
        booking=booking, actor=master, from_status=booking.status, to_status=booking.status,
        comment="Автомобиль убран с поста; работа не завершена",
    )
    transaction.on_commit(lambda: events.publish_booking(booking))
    return booking
