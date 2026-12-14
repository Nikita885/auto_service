import importlib.util
import uuid
from pathlib import Path

import pytest
from django.core.management.base import CommandError

from apps.garage.models import Car
from apps.onec.models import BookingSync, CatalogRecord
from apps.onec.services import direct

pytestmark = pytest.mark.django_db


@pytest.fixture
def rehearsal(monkeypatch, booking):
    path = Path(__file__).resolve().parents[1] / "output/send-test-booking-20261129.py"
    spec = importlib.util.spec_from_file_location("test_booking_sender", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_database_name", lambda: "autoservice_onec_test_20261127")
    from tests.test_onec_catalogs import seed_models

    _, source = seed_models()
    model = CatalogRecord.objects.get(ref=source["ref"]).model
    car = Car.objects.create(
        user=booking.user, model=model, make=model.make, title=str(model),
        vin="WVWZZZ1JZXW000001",
    )
    booking.car = car
    booking.save(update_fields=["car"])
    booking.items.update(onec_ref=uuid.uuid4())

    class Transport:
        def __init__(self):
            self.posts = []
            self.protocol = 2
            self.is_test = True
            self.wrong_receipt = False
            self.state_reply = None

        def get(self, path):
            assert path == "/ping"
            return {"protocol": self.protocol, "test_database": self.is_test}

        def post(self, path, data):
            self.posts.append((path, data))
            if path == "/states":
                return self.state_reply
            row = data["booking"]
            return {"id": str(uuid.uuid4()) if self.wrong_receipt else row["id"],
                    "version": row["version"], "request_number": "ТЕСТ-001",
                    "request_version": "v1"}

    transport = Transport()
    monkeypatch.setattr(direct, "Client", lambda: transport)
    return module, transport, booking


def test_preview_never_posts_or_records_an_export(rehearsal):
    module, transport, booking = rehearsal
    assert module.send_one(booking.code)["applied"] is False
    assert transport.posts == []
    assert not BookingSync.objects.filter(booking=booking).exists()


def test_apply_sends_only_the_named_booking_and_saves_receipt(rehearsal):
    module, transport, booking = rehearsal
    report = module.send_one(booking.code, apply=True)
    assert report["request_number"] == "ТЕСТ-001"
    assert len(transport.posts) == 1
    assert transport.posts[0][1]["booking"]["id"] == str(booking.pk)
    assert BookingSync.objects.get(booking=booking).request_number == "ТЕСТ-001"


def test_empty_vin_is_optional_and_not_replaced_with_a_fake_value(rehearsal):
    module, transport, booking = rehearsal
    booking.car.vin = ""
    booking.car.save(update_fields=["vin"])
    assert module.send_one(booking.code, apply=True)["applied"] is True
    assert transport.posts[0][1]["booking"]["car"]["vin"] == ""


def test_filled_vin_is_still_validated_before_sending(rehearsal):
    from apps.common.exceptions import ValidationError

    module, transport, booking = rehearsal
    booking.car.vin = "INVALID"
    booking.car.save(update_fields=["vin"])
    with pytest.raises(ValidationError):
        module.send_one(booking.code, apply=True)
    assert transport.posts == []


@pytest.mark.parametrize("failure", ["database", "protocol", "target", "mapping", "missing"])
def test_invalid_target_or_record_never_posts(rehearsal, monkeypatch, failure):
    module, transport, booking = rehearsal
    code = booking.code
    if failure == "database":
        monkeypatch.setattr(module, "_database_name", lambda: "autoservice")
    elif failure == "protocol":
        transport.protocol = 1
    elif failure == "target":
        transport.is_test = False
    elif failure == "mapping":
        booking.items.update(onec_ref=None)
    else:
        code = "ABSENT"
    with pytest.raises(CommandError):
        module.send_one(code, apply=True)
    assert transport.posts == []


def test_foreign_receipt_is_not_saved(rehearsal):
    module, transport, booking = rehearsal
    transport.wrong_receipt = True
    with pytest.raises(direct.DirectError):
        module.send_one(booking.code, apply=True)
    assert not BookingSync.objects.filter(booking=booking).exists()


@pytest.mark.parametrize("changed", ["none", "document", "booking", "receipt", "order"])
def test_recover_reads_only_one_state_and_never_resends(rehearsal, changed):
    from apps.onec.services.sync import version_of

    module, transport, booking = rehearsal
    receipt = {"id": str(booking.pk), "version": version_of(booking),
               "request_number": "НФНФ-000005", "request_version": "v1"}
    row = {"id": str(booking.pk), "request": {"version": "v1", "deleted": False},
           "exported": receipt}
    if changed == "document":
        row["request"]["version"] = "v2"
    elif changed == "booking":
        receipt["version"] = "2000-01-01T00:00:00+00:00"
    elif changed == "receipt":
        receipt["id"] = str(uuid.uuid4())
    elif changed == "order":
        row["order"] = {"version": "v1"}
    transport.state_reply = {"items": [row]}
    if changed == "none":
        report = module.send_one(booking.code, recover=True)
        assert report["recovered"] is True
        assert BookingSync.objects.get(booking=booking).request_number == "НФНФ-000005"
    else:
        with pytest.raises((CommandError, direct.DirectError)):
            module.send_one(booking.code, recover=True)
        assert not BookingSync.objects.filter(booking=booking).exists()
    assert transport.posts == [("/states", {"ids": [str(booking.pk)]})]
