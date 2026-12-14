from datetime import time, timedelta

import pytest
from django.utils import timezone
from freezegun import freeze_time

from apps.booking.constants import BookingStatus
from apps.booking.models import PostReservation
from apps.booking.services import booking as lifecycle
from apps.booking.services import post_schedule, slots, walk_in, working_hours
from apps.common.exceptions import ConflictError, ValidationError
from apps.onec.models import BookingSync, WorkplaceOrder
from apps.onec.services.workplace import HOLD_STATES, require_editable

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def calendar(point, service):
    point.split_posts = True
    point.posts_count = 2
    point.calendar_step_minutes = 15
    point.save()
    service.is_limited = False
    service.duration_minutes = 30
    service.save()
    return point, service


def test_call_confirmation_before_work_and_audited_once(calendar, booking, master_user, auth):
    point, _ = calendar
    point.call_confirmation_required = True
    point.save()
    booking.post_number = 1
    booking.save()
    with pytest.raises(ConflictError, match="звонком"):
        lifecycle.start_work(master_user, booking.pk)
    with pytest.raises(ConflictError, match="звонком"):
        lifecycle.complete(master_user, booking.pk)
    client = auth(master_user)
    response = client.post("/api/v1/master/schedule/", {
        "booking": str(booking.pk), "confirm_call": True,
    }, format="json")
    assert response.status_code == 200 and not response.data["confirmation_required"]
    post_schedule.confirm_call(master_user, booking.pk)
    booking.refresh_from_db()
    assert booking.confirmed_by_id == master_user.pk
    assert booking.status_logs.filter(comment__contains="запись подтверждена").count() == 1
    lifecycle.start_work(master_user, booking.pk)


def test_week_shows_completed_and_paused_without_blocking_them(
    calendar, booking, master_user, auth,
):
    point, _ = calendar
    booking.post_number = 2
    booking.status = BookingStatus.IN_PROGRESS
    booking.released_at = timezone.now()
    booking.save()
    response = auth(master_user).get("/api/v1/master/schedule/", {
        "service_point": point.pk, "date": booking.start_at.astimezone(point.tz).date(), "days": 7,
    })
    assert response.status_code == 200
    assert response.data["paused"][0]["id"] == str(booking.pk)
    assert not any(row["id"] == str(booking.pk) for row in response.data["busy"])
    booking.status = BookingStatus.COMPLETED
    booking.save()
    response = auth(master_user).get("/api/v1/master/schedule/", {
        "service_point": point.pk, "date": booking.start_at.astimezone(point.tz).date(), "days": 7,
    })
    assert response.data["bookings"][0]["status"] == "completed"
    assert response.data["paused"] == []


def test_partial_reservation_becomes_manual_booking_and_preserves_remainder(calendar, master_user,
                                                                          client_user, free_slot):
    point, service = calendar
    start = free_slot.start_at
    reserve = post_schedule.reserve(master_user, point.pk, post_number=2,
                                    start_at=start, end_at=start + timedelta(hours=2),
                                    reason="Резерв")
    row = walk_in.book(master_user, phone=client_user.phone, full_name="Тест",
                       service_point_id=point.pk, service_id=service.pk,
                       post_number=2, start_at=start + timedelta(minutes=15), duration_minutes=45,
                       reservation_id=reserve.pk)
    assert row.confirmed_by_id == master_user.pk
    reserve.refresh_from_db()
    assert not reserve.is_active
    parts = list(PostReservation.objects.filter(is_active=True).order_by("start_at"))
    assert len(parts) == 2
    assert parts[0].end_at == row.start_at and parts[1].start_at == row.end_at


def test_failed_reservation_conversion_rolls_back(calendar, master_user, free_slot):
    point, service = calendar
    start = free_slot.start_at
    reserve = post_schedule.reserve(master_user, point.pk, post_number=2,
                                    start_at=start, end_at=start + timedelta(hours=1),
                                    reason="Резерв")
    with pytest.raises(ValidationError):
        walk_in.book(master_user, phone="invalid", full_name="Тест",
                     service_point_id=point.pk, service_id=service.pk,
                     post_number=2, start_at=start, duration_minutes=30, reservation_id=reserve.pk)
    reserve.refresh_from_db()
    assert reserve.is_active and PostReservation.objects.count() == 1


def test_work_interval_cannot_end_inside_the_break(calendar, free_slot):
    point, service = calendar
    point.break_start, point.break_end = time(12), time(13)
    point.save()
    day = free_slot.start_at.astimezone(point.tz).date()
    start = point.local_datetime(day, time(11, 45))
    assert not working_hours.fits(point, start, start + timedelta(minutes=30))
    with pytest.raises(ConflictError):
        slots.validate_slot(point, start, walk_in=True, service=service, post_number=2)
    with pytest.raises(ValidationError):
        post_schedule.ensure_interval(point, start, start + timedelta(minutes=30))


def test_master_can_book_and_extend_across_break(
    calendar, free_slot, master_user, client_user, auth,
):
    point, service = calendar
    point.break_start, point.break_end = time(15), time(16)
    point.save()
    day = free_slot.start_at.astimezone(point.tz).date()
    start = point.local_datetime(day, time(12))
    end = point.local_datetime(day, time(19))
    assert start not in {slot.start_at for slot in slots.build_slots(
        point, day, service=service, minutes=420,
    )}
    assert slots.validate_slot(
        point, start, walk_in=True, service=service, post_number=2, minutes=420,
    ) == (start, end)
    row = walk_in.book(
        master_user, service_point_id=point.pk, service_id=service.pk,
        phone=client_user.phone, full_name="Тест", post_number=2,
        start_at=start, duration_minutes=360,
    )
    response = auth(master_user).post("/api/v1/master/schedule/", {
        "booking": str(row.pk), "post_number": 2, "start_at": start.isoformat(),
        "end_at": end.isoformat(), "visit_kind": "scheduled",
    }, format="json")
    assert response.status_code == 200
    row.refresh_from_db()
    assert (row.start_at, row.end_at) == (start, end)
    assert not post_schedule.free_posts(
        point, point.local_datetime(day, time(16)), end, walk_in=True, post_number=2,
    )
    working_hours.update(master_user, point.pk, expected_version=point.updated_at,
                         break_start=time(15, 15), break_end=time(16))
    with pytest.raises(ValidationError):
        post_schedule.reserve(master_user, point.pk, post_number=1,
                              start_at=start, end_at=end, reason="Перерыв")


def test_paused_repair_resumes_in_reservation_without_creating_booking(
    calendar, booking, master_user, auth,
):
    point, _ = calendar
    booking.status = BookingStatus.IN_PROGRESS
    booking.post_number = 1
    booking.released_at = timezone.now()
    booking.save()
    start = booking.start_at
    reserve = post_schedule.reserve(
        master_user, point.pk, post_number=2, start_at=start,
        end_at=start + timedelta(hours=2), reason="Продолжение ремонта",
    )
    response = auth(master_user).post("/api/v1/master/schedule/", {
        "booking": str(booking.pk), "expected_version": booking.updated_at.isoformat(),
        "post_number": 2, "start_at": start.isoformat(),
        "end_at": (start + timedelta(minutes=30)).isoformat(),
        "visit_kind": "scheduled", "reservation_id": str(reserve.pk),
    }, format="json")
    assert response.status_code == 200
    assert response.data["id"] == str(booking.pk)
    booking.refresh_from_db()
    reserve.refresh_from_db()
    assert booking.released_at is None and booking.post_number == 2
    assert not reserve.is_active
    remainder = PostReservation.objects.get(is_active=True)
    assert remainder.start_at == booking.end_at


def test_settings_cannot_hide_existing_booking(calendar, booking, master_user):
    point, _ = calendar
    original = point.opens_at
    with pytest.raises(ConflictError) as error:
        working_hours.update(master_user, point.pk, expected_version=point.updated_at,
                             opens_at=time(20), closes_at=time(23))
    assert booking.code in error.value.details["bookings"]
    point.refresh_from_db()
    assert point.opens_at == original


def test_hours_save_and_version_protection(calendar, master_user, auth):
    point, _ = calendar
    payload = {"service_point": str(point.pk), "expected_version": point.updated_at.isoformat(),
               "opens_at": "10:00", "closes_at": "19:00", "workdays": [0, 1, 2, 3, 4],
               "calendar_step_minutes": 15, "break_start": "13:00", "break_end": "14:00",
               "call_confirmation_required": True}
    response = auth(master_user).post("/api/v1/master/workshop-settings/", payload, format="json")
    assert response.status_code == 200
    point.refresh_from_db()
    assert point.break_start == time(13) and point.call_confirmation_required
    response = auth(master_user).post("/api/v1/master/workshop-settings/", payload, format="json")
    assert response.status_code == 409


def test_calendar_and_settings_are_scoped_to_staff_points(
    calendar, master_user, auth, second_point,
):
    master_user.allow_all_points = False
    master_user.save()
    master_user.service_points.add(calendar[0])
    client = auth(master_user)
    for path in ("schedule", "workshop-settings"):
        response = client.get(f"/api/v1/master/{path}/", {
            "service_point": second_point.pk, "date": "2026-12-01",
        })
        assert response.status_code == 403


def test_colors_persist_and_invalid_palette_is_rejected(calendar, master_user):
    point, _ = calendar
    updated = working_hours.update(master_user, point.pk, expected_version=point.updated_at,
                                   calendar_colors={"reserve": "#aabbcc"})
    assert working_hours.settings_data(updated)["calendar_colors"]["reserve"] == "#aabbcc"
    with pytest.raises(ValidationError):
        working_hours.update(master_user, point.pk, expected_version=updated.updated_at,
                             calendar_colors={"reserve": "url(https://example.com)"})


def test_expired_reserve_does_not_block_late_start(calendar, booking, master_user):
    point, _ = calendar
    booking.post_number = 1
    booking.save()
    PostReservation.objects.create(
        service_point=point, post_number=1, start_at=booking.start_at,
        end_at=booking.start_at + timedelta(minutes=10), reason="Перерыв", actor=master_user,
    )
    with freeze_time(booking.start_at + timedelta(minutes=15)):
        lifecycle.start_work(master_user, booking.pk)
    booking.refresh_from_db()
    assert booking.status == BookingStatus.IN_PROGRESS


@pytest.mark.parametrize("checkout_state", HOLD_STATES)
def test_physical_release_preserves_checkout_and_financial_guard(
    calendar, booking, master_user, checkout_state,
):
    booking.status = BookingStatus.IN_PROGRESS
    booking.post_number = 1
    booking.save()
    order = WorkplaceOrder.objects.create(booking=booking, state=checkout_state,
                                          total="900.00", cash="900.00")
    before = WorkplaceOrder.objects.filter(pk=order.pk).values().get()
    with pytest.raises(ConflictError):
        require_editable(booking)

    post_schedule.release(master_user, booking.pk)
    booking.refresh_from_db()
    assert booking.released_at and booking.status == BookingStatus.IN_PROGRESS
    assert WorkplaceOrder.objects.filter(pk=order.pk).values().get() == before
    with pytest.raises(ConflictError):
        require_editable(booking)


def test_dispatcher_reports_actual_delivery_and_checkout(calendar, booking, master_user, auth):
    point, _ = calendar
    sync = BookingSync.objects.create(booking=booking, request_number="TEST-1",
                                     direct_confirmed_version=booking.updated_at)
    WorkplaceOrder.objects.create(booking=booking, state=WorkplaceOrder.State.PREPARED)
    client = auth(master_user)

    def row():
        response = client.get("/api/v1/master/schedule/", {
            "service_point": point.pk, "date": booking.start_at.astimezone(point.tz).date(),
        })
        assert response.status_code == 200
        return response.data["bookings"][0]

    assert row()["onec"]["delivery"] == "confirmed"
    assert row()["checkout_state"] == "prepared"
    sync.direct_confirmed_version = booking.updated_at - timedelta(seconds=1)
    sync.save()
    assert row()["onec"]["delivery"] == "pending"
    sync.last_error = "Версия изменилась в 1С"
    sync.save()
    assert row()["onec"]["delivery"] == "error"


def test_cancelled_booking_stays_in_exchange_review(calendar, booking, master_user, auth):
    point, _ = calendar
    booking.status = BookingStatus.CANCELLED_BY_MASTER
    booking.save()
    response = auth(master_user).get("/api/v1/master/schedule/", {
        "service_point": point.pk, "date": booking.start_at.astimezone(point.tz).date(),
    })
    assert response.status_code == 200
    assert response.data["bookings"] == []
    assert response.data["exchange"][0]["id"] == str(booking.pk)
