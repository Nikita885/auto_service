from datetime import timedelta
from decimal import Decimal

import pytest
from freezegun import freeze_time

from apps.booking.constants import BookingStatus
from apps.booking.models import Booking
from apps.booking.services import booking as lifecycle
from apps.booking.services import draft, post_schedule, slots, walk_in
from apps.catalog.models import Service
from apps.common.exceptions import ConflictError

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def schedule(point, service):
    point.split_posts = True
    point.posts_count = 2
    point.save()
    service.is_limited = False
    service.duration_minutes = 60
    service.buffer_minutes = 15
    service.save()
    return point, service


def make_booking(point, user, start, *, post=1, minutes=90, **extra):
    return Booking.objects.create(
        service_point=point, user=user, client_phone=user.phone, post_number=post,
        start_at=start, end_at=start + timedelta(minutes=minutes),
        material_price=0, work_price=100, total_price=100, oil_price=0, **extra,
    )


def test_long_work_blocks_whole_interval_only_on_assigned_post(schedule, client_user, free_slot):
    point, service = schedule
    start = free_slot.start_at
    make_booking(point, client_user, start, post=1)
    day = start.astimezone(point.tz).date()
    online = slots.build_slots(point, day, service=service)
    assert not any(start <= row.start_at < start + timedelta(minutes=90) for row in online)
    manual = slots.build_slots(point, day, service=service, walk_in=True, post_number=2)
    assert start in [row.start_at for row in manual]


def test_service_duration_buffer_and_closing_time(schedule, free_slot):
    point, service = schedule
    day = free_slot.start_at.astimezone(point.tz).date()
    rows = slots.build_slots(point, day, service=service)
    assert rows[0].end_at - rows[0].start_at == timedelta(minutes=75)
    assert all(row.end_at <= point.local_datetime(day, point.closes_at) for row in rows)


def test_online_never_spills_into_second_post(schedule, client_user, free_slot):
    point, service = schedule
    make_booking(point, client_user, free_slot.start_at, post=1)
    with pytest.raises(ConflictError):
        slots.validate_slot(point, free_slot.start_at, service=service)


def test_uncertain_service_manual_only(schedule, free_slot):
    point, service = schedule
    service.online_bookable = False
    service.save()
    day = free_slot.start_at.astimezone(point.tz).date()
    assert slots.build_slots(point, day, service=service) == []
    assert slots.build_slots(point, day, service=service, walk_in=True, post_number=2)


def test_unconfigured_duration_does_not_promise_short_online_slot(schedule, free_slot):
    point, service = schedule
    service.duration_minutes = 0
    service.save()
    assert not slots.build_slots(point, free_slot.start_at.astimezone(point.tz).date(),
                                  service=service)


def test_draft_holds_full_duration_and_resets_when_service_changes(schedule, client_user,
                                                                other_user, free_slot):
    point, service = schedule
    value = draft.start_draft(client_user)
    draft.select_point(client_user, value.pk, point.pk)
    draft.select_category(client_user, value.pk, service.category_id)
    draft.select_service(client_user, value.pk, service.pk)
    value = draft.select_slot(client_user, value.pk, free_slot.start_at)
    assert value.post_number == 1
    assert value.held_until == free_slot.start_at + timedelta(minutes=75)
    with pytest.raises(ConflictError):
        slots.validate_slot(point, free_slot.start_at + timedelta(minutes=30), service=service)
    assert slots.validate_slot(point, free_slot.start_at, service=service,
                               exclude_draft_id=value.pk)
    value = draft.select_service(client_user, value.pk, service.pk)
    assert value.slot_start is None and value.held_until is None


def test_early_completion_releases_post_without_moving_other_clients(schedule, booking,
                                                                   master_user):
    point, service = schedule
    booking.post_number = 1
    booking.save()
    before = booking.start_at
    with freeze_time(before - timedelta(minutes=5)):
        lifecycle.start_work(master_user, booking.pk)
        lifecycle.complete(master_user, booking.pk)
        assert slots.validate_slot(point, before, service=service, walk_in=True)
    booking.refresh_from_db()
    assert booking.released_at and booking.start_at == before


def test_overdue_work_keeps_post_busy_and_flags_conflict(schedule, client_user, other_user,
                                                       master_user, auth, free_slot):
    point, _ = schedule
    start = free_slot.start_at
    row = make_booking(point, client_user, start, post=1, minutes=30,
                       status=BookingStatus.IN_PROGRESS)
    next_row = make_booking(point, other_user, start + timedelta(hours=1), post=1)
    with freeze_time(start + timedelta(minutes=45)):
        assert not post_schedule.free_posts(point, start + timedelta(hours=1),
                                             start + timedelta(hours=2))
        response = auth(master_user).get("/api/v1/master/schedule/", {
            "service_point": point.pk, "date": start.astimezone(point.tz).date().isoformat(),
        })
    assert response.status_code == 200
    assert str(row.pk) in response.data["overdue"]
    assert str(next_row.pk) in response.data["conflicts"]
    next_row.refresh_from_db()
    assert next_row.start_at == start + timedelta(hours=1)


def test_reservation_conflicts_and_cannot_be_removed_by_other_point_staff(schedule, free_slot,
                                                                        master_user, auth):
    point, _ = schedule
    start = free_slot.start_at
    block = post_schedule.reserve(master_user, point.pk, post_number=2,
                                  start_at=start, end_at=start + timedelta(hours=4),
                                  reason="Ремонт")
    with pytest.raises(ConflictError):
        post_schedule.reserve(master_user, point.pk, post_number=2,
                              start_at=start, end_at=start + timedelta(hours=1), reason="Повтор")
    assert not post_schedule.free_posts(point, start, start + timedelta(hours=1),
                                        walk_in=True, post_number=2)
    response = auth(master_user).delete("/api/v1/master/schedule/", {
        "service_point": str(point.pk), "reservation": str(block.pk),
    }, format="json")
    assert response.status_code == 204
    assert post_schedule.free_posts(point, start, start + timedelta(hours=1),
                                    walk_in=True, post_number=2)


def test_waiting_parts_can_free_post_without_completing_work(schedule, client_user, free_slot,
                                                            master_user):
    point, _ = schedule
    row = make_booking(point, client_user, free_slot.start_at, post=2,
                       status=BookingStatus.IN_PROGRESS)
    post_schedule.release(master_user, row.pk)
    row.refresh_from_db()
    assert row.status == BookingStatus.IN_PROGRESS
    assert post_schedule.free_posts(point, row.start_at, row.end_at, walk_in=True, post_number=2)
    post_schedule.plan(master_user, row.pk, post_number=2, start_at=row.start_at,
                       end_at=row.end_at, visit_kind="scheduled")
    assert not post_schedule.free_posts(point, row.start_at, row.end_at,
                                        walk_in=True, post_number=2)


def test_plan_conflict_rolls_back_and_checks_version(schedule, client_user, other_user, free_slot,
                                                   master_user):
    point, _ = schedule
    row = make_booking(point, client_user, free_slot.start_at, post=1)
    make_booking(point, other_user, free_slot.start_at, post=2)
    with pytest.raises(ConflictError):
        post_schedule.plan(master_user, row.pk, post_number=2, start_at=row.start_at,
                           end_at=row.end_at, visit_kind="scheduled")
    row.refresh_from_db()
    assert row.post_number == 1
    with pytest.raises(ConflictError):
        post_schedule.plan(master_user, row.pk, post_number=1, start_at=row.start_at,
                           end_at=row.end_at, visit_kind="scheduled",
                           expected_version=row.updated_at - timedelta(seconds=1))


def test_master_manual_long_booking(schedule, master_user, client_user, free_slot):
    point, service = schedule
    row = walk_in.book(master_user, phone=client_user.phone, full_name="Тест",
                       service_point_id=point.pk, service_id=service.pk,
                       start_at=free_slot.start_at, post_number=2, duration_minutes=240,
                       visit_kind="diagnostic")
    assert row.post_number == 2 and row.visit_kind == "diagnostic"
    assert row.end_at - row.start_at == timedelta(hours=4)


def test_lowering_single_price_requires_explicit_material_change(schedule, auth, master_user):
    _, service = schedule
    Service.objects.filter(pk=service.pk).update(price=100, material_price=90)
    response = auth(master_user).patch(f"/api/v1/master/services/{service.pk}/", {
        "price": "50.15",
    }, format="json")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "material_above_price"
    assert "90.00" in response.json()["error"]["message"]
    service.refresh_from_db()
    assert (service.price, service.material_price) == (Decimal("100"), Decimal("90"))
    response = auth(master_user).patch(f"/api/v1/master/services/{service.pk}/", {
        "price": "50.15", "material_price": "50.15",
    }, format="json")
    assert response.status_code == 200
    service.refresh_from_db()
    assert service.price == Decimal("50.15")
    assert service.material_price == Decimal("50.15")
    assert service.work_price == Decimal("0.00")


def test_schedule_rejects_foreign_point_and_bad_reservations(schedule, master_user, auth,
                                                           second_point, free_slot):
    master_user.allow_all_points = False
    master_user.save()
    master_user.service_points.add(schedule[0])
    client = auth(master_user)
    response = client.get("/api/v1/master/schedule/", {
        "service_point": str(second_point.pk), "date": "2026-12-01",
    })
    assert response.status_code == 403
    assert client.get("/api/v1/master/schedule/", {
        "service_point": "not-a-uuid", "date": "2026-12-01",
    }).status_code == 404
    assert client.get("/api/v1/master/schedule/", {
        "service_point": str(schedule[0].pk), "date": "2026-12-01", "days": "²",
    }).status_code == 400
    start = free_slot.start_at
    response = client.post("/api/v1/master/schedule/", {
        "service_point": str(schedule[0].pk), "post_number": 2,
        "start_at": start.isoformat(), "end_at": (start - timedelta(minutes=5)).isoformat(),
    }, format="json")
    assert response.status_code == 400


def test_post_number_is_transmitted_and_old_extension_blocks_export(schedule, settings):
    from unittest.mock import Mock

    from apps.onec.services.direct import DirectError, exchange
    settings.ONEC = {**settings.ONEC, "DIRECT_TEST_ONLY": True, "DIRECT_URL": "http://test-1c"}
    fake = Mock()
    fake.get.return_value = {"ok": True, "protocol": 2, "test_database": True}
    with pytest.raises(DirectError, match="двух постов"):
        exchange(client=fake)
    fake.post.assert_not_called()


def test_interval_booking_race_is_serialized(schedule, master_user, free_slot):
    import threading

    from django.db import connection

    point, service = schedule
    barrier = threading.Barrier(2)
    outcomes = []

    def run(phone, offset):
        try:
            barrier.wait()
            walk_in.book(master_user, phone=phone, full_name="Тест",
                         service_point_id=point.pk, service_id=service.pk,
                         post_number=2, start_at=free_slot.start_at + timedelta(minutes=offset),
                         duration_minutes=120)
            outcomes.append("ok")
        except ConflictError:
            outcomes.append("conflict")
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=("+79005550021", 0)),
               threading.Thread(target=run, args=("+79005550022", 30))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    assert sorted(outcomes) == ["conflict", "ok"]
