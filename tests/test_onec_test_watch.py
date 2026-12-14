import io
from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.booking.models import Booking
from apps.booking.services import booking as booking_service
from apps.onec.management.commands import onec_test_watch as watch
from apps.onec.models import BookingSync
from apps.onec.services import direct, sync
from tests.test_onec_direct import FakeOneC

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def automation(settings, monkeypatch, booking, master_user):
    settings.ONEC = {**settings.ONEC, "USER_PHONE": master_user.phone,
                     "DIRECT_URL": "http://onec-tunnel:18080/AutoService/hs/moi-service"}
    monkeypatch.setattr(watch, "database_name", lambda: watch.TEST_DATABASE)
    monkeypatch.setattr(watch, "POLEVAYA_POINT", booking.service_point_id)
    fake = FakeOneC()
    fake.get = lambda path: {"protocol": 2, "test_database": True, "employee_defaults": True}
    monkeypatch.setattr(watch, "Client", lambda: fake)
    monkeypatch.setattr(direct, "Client", lambda: fake)
    payload = sync.snapshot(booking)
    receipt = fake.post("/bookings", {"booking": payload})
    BookingSync.objects.create(
        booking=booking, exported_at=timezone.now(), exported_version=booking.updated_at,
        direct_confirmed_version=booking.updated_at, request_number=receipt["request_number"],
        request_version=receipt["request_version"],
    )
    fake.calls.clear()
    settings.SETTINGS_MODULE = "config.settings.catalog_exchange_test"
    return fake, booking


def new_booking(anchor):
    service = anchor.items.first().service
    return booking_service.create_booking(
        user=anchor.user, point=anchor.service_point, category=service.category,
        services=[service], start_at=anchor.start_at + timedelta(days=1),
        end_at=anchor.end_at + timedelta(days=1), client_name="Тест",
        car_model="", car_plate="", actor=anchor.user, log_comment="Проверка автообмена",
    )


def test_check_does_not_run_exchange(automation, monkeypatch):
    fake, anchor = automation
    sender = Mock()
    monkeypatch.setattr(watch, "exchange", sender)
    output = io.StringIO()
    call_command("onec_test_watch", anchor_code=anchor.code, check=True, stdout=output)
    sender.assert_not_called()
    assert fake.calls == []
    assert '"status": "ready"' in output.getvalue()


@pytest.mark.parametrize("failure", ["settings", "database", "actor", "protocol", "anchor"])
def test_startup_refuses_invalid_scope(automation, settings, monkeypatch, failure):
    fake, anchor = automation
    code = anchor.code
    if failure == "settings":
        settings.SETTINGS_MODULE = "config.settings.prod"
    elif failure == "database":
        monkeypatch.setattr(watch, "database_name", lambda: "autoservice")
    elif failure == "actor":
        settings.ONEC = {**settings.ONEC, "USER_PHONE": "+79000000098"}
        settings.SETTINGS_MODULE = "config.settings.catalog_exchange_test"
    elif failure == "protocol":
        fake.get = lambda path: {"protocol": 2, "test_database": False, "employee_defaults": True}
    else:
        code = "ABSENT"
    with pytest.raises(CommandError):
        watch.prepare(code)
    assert fake.calls == []


def test_scope_excludes_other_points_and_preexisting_bookings(automation, second_point):
    _, anchor = automation
    current = new_booking(anchor)
    old = Booking.objects.create(
        user=anchor.user, service_point=anchor.service_point,
        start_at=anchor.start_at + timedelta(days=2), end_at=anchor.end_at + timedelta(days=2),
        oil_price=0, work_price=0, total_price=0,
    )
    Booking.objects.filter(pk=old.pk).update(created_at=anchor.created_at - timedelta(days=1))
    foreign = Booking.objects.create(
        user=anchor.user, service_point=second_point,
        start_at=anchor.start_at + timedelta(days=3), end_at=anchor.end_at + timedelta(days=3),
        oil_price=0, work_price=0, total_price=0,
    )
    watch.prepare(anchor.code)
    visible = set(sync._visible(sync.actor()).values_list("pk", flat=True))
    assert anchor.pk in visible and current.pk in visible
    assert old.pk not in visible and foreign.pk not in visible


def test_new_booking_is_exported_automatically_once(automation):
    fake, anchor = automation
    current = new_booking(anchor)
    watch.prepare(anchor.code)
    assert direct.exchange()["sent"] == 1
    assert direct.exchange()["sent"] == 0
    writes = [data for path, data in fake.calls if path == "/bookings"]
    assert len(writes) == 1
    assert writes[0]["booking"]["id"] == str(current.pk)


def test_lost_reply_is_recovered_without_another_write(automation):
    fake, anchor = automation
    current = new_booking(anchor)
    watch.prepare(anchor.code)
    fake.lose_reply = True
    assert direct.exchange()["errors"] == 1
    BookingSync.objects.filter(booking=current).update(direct_retry_at=timezone.now())
    direct.exchange()
    assert BookingSync.objects.get(booking=current).direct_confirmed_version is not None
    assert len([path for path, _ in fake.calls if path == "/bookings"]) == 1
