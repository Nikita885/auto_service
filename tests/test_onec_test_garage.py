from unittest.mock import Mock

import pytest
from django.core.management.base import CommandError

from apps.booking.constants import BookingStatus
from apps.onec.management.commands.onec_test_garage import (
    _archive_unlinked,
    _cancel_failed_booking,
    _garage_report,
)


def test_archive_keeps_site_history(booking, client_car):
    booking.car = client_car
    booking.save(update_fields=["car"])
    with pytest.raises(CommandError, match="активная запись"):
        _archive_unlinked([client_car.pk])
    booking.status = BookingStatus.CANCELLED_BY_MASTER
    booking.save(update_fields=["status"])
    assert _archive_unlinked([client_car.pk]) == [str(client_car.pk)]
    client_car.refresh_from_db()
    booking.refresh_from_db()
    assert client_car.is_archived
    assert booking.car_id == client_car.pk
    assert _garage_report()["site_unlinked_total"] == 0


def test_cancel_checks_the_request_in_1c_first(booking, master_user, monkeypatch):
    booking.code = "29C3B3"
    booking.save(update_fields=["code"])
    monkeypatch.setattr(
        "apps.onec.management.commands.onec_test_garage.actor", lambda: master_user,
    )
    client = Mock()
    client.post.return_value = {"items": [{"id": str(booking.pk)}]}
    with pytest.raises(CommandError, match="не подтверждено"):
        _cancel_failed_booking(client)
    booking.refresh_from_db()
    assert booking.status == BookingStatus.PENDING
    client.post.return_value = {"items": []}
    assert _cancel_failed_booking(client) == "29C3B3"
    assert client.post.call_args.args == ("/states", {"ids": [str(booking.pk)]})
    booking.refresh_from_db()
    assert booking.status == BookingStatus.CANCELLED_BY_MASTER
