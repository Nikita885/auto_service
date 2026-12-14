"""Прямой транспорт: потерянный ответ, гонки версий и повтор после сбоя."""

from copy import deepcopy
from datetime import timedelta
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from django.utils import timezone

from apps.booking.services import booking as booking_service
from apps.onec.models import BookingSync, DirectExchange
from apps.onec.services import sync
from apps.onec.services.direct import Client, DirectError, VersionConflict, exchange

pytestmark = pytest.mark.django_db(transaction=True)


class FakeOneC:
    """Минимальный протокол HTTP-сервиса, с постоянной квитанцией на запись."""

    def __init__(self):
        self.rows = {}
        self.calls = []
        self.fail = False
        self.lose_reply = False
        self.conflict = False
        self.reject_ids = set()
        self.state_reply = None

    def get(self, path):
        assert path == "/ping"
        return {"ok": True, "protocol": 2, "test_database": True}

    def post(self, path, data):
        self.calls.append((path, deepcopy(data)))
        if self.fail:
            raise DirectError("Нет связи с 1С")
        if path == "/states":
            if self.state_reply is not None:
                return self.state_reply
            return {"items": [deepcopy(self.rows[pk]) for pk in data["ids"] if pk in self.rows]}
        row = data["booking"]
        identifier = row["id"]
        if identifier in self.reject_ids:
            raise DirectError("HTTP-сервис 1С ответил кодом 500")
        old = self.rows.get(identifier)
        if old and old["exported"]["version"] == row["version"]:
            current = old["request"]["version"]
            if (
                current == old["exported"]["request_version"]
                or current != data["expected_request_version"]
            ):
                return deepcopy(old["exported"])
        if self.conflict or (old and old["request"]["version"] != data["expected_request_version"]):
            raise VersionConflict("conflict")
        number = old["request"]["number"] if old else "АС-1"
        version = f"v{len(self.calls)}"
        receipt = {
            "id": identifier, "version": row["version"],
            "request_number": number, "request_version": version,
        }
        self.rows[identifier] = {
            "id": identifier, "request": {
                "number": number, "version": version, "start": row["start"], "deleted": False,
            }, "exported": receipt,
        }
        if self.lose_reply:
            self.lose_reply = False
            raise DirectError("Ответ потерян")
        return deepcopy(receipt)


@pytest.fixture
def direct(settings, master_user):
    settings.ONEC = {
        **settings.ONEC, "DIRECT_URL": "https://onec.example/base/hs/moi-service",
        "DIRECT_TOKEN": "s" * 40, "USER_PHONE": master_user.phone,
    }
    return FakeOneC()


def run(direct):
    return exchange(client=direct)


def test_disabled_does_not_touch_transport(settings):
    settings.ONEC = {**settings.ONEC, "DIRECT_URL": ""}
    assert exchange() == {"status": "disabled"}
    assert not DirectExchange.objects.exists()


@pytest.mark.parametrize("protocol,test_database", [(1, True), (2, False)])
def test_refuses_old_protocol_or_wrong_database_before_writing(
    direct, booking, settings, protocol, test_database,
):
    settings.ONEC = {**settings.ONEC, "DIRECT_TEST_ONLY": True}
    direct.get = lambda path: {"protocol": protocol, "test_database": test_database}
    with pytest.raises(DirectError):
        run(direct)
    assert direct.calls == []
    assert not BookingSync.objects.filter(booking=booking).exists()


def test_service_identity_is_a_booking_snapshot(direct, booking):
    import uuid

    from apps.onec.models import CatalogRecord

    line = booking.items.get()
    original = uuid.uuid4()
    line.onec_ref = original
    line.save(update_fields=["onec_ref"])
    replacement = CatalogRecord.objects.create(
        kind="service", ref=uuid.uuid4(), code="other", name="Другая услуга", version="v1",
        data={"service_kind": "service"},
    )
    line.service.onec_source = replacement
    line.service.save(update_fields=["onec_source"])
    payload = sync.snapshot(booking)
    assert payload["catalog_protocol"] == 2
    assert payload["services"][0]["ref"] == str(original)
    assert payload["services"][0]["ref"] != str(replacement.ref)


def test_unmapped_historical_line_does_not_gain_a_later_mapping(direct, booking):
    import uuid

    from apps.onec.models import CatalogRecord

    line = booking.items.get()
    replacement = CatalogRecord.objects.create(
        kind="service", ref=uuid.uuid4(), code="later", name="Новая связь", version="v1",
    )
    line.service.onec_source = replacement
    line.service.save(update_fields=["onec_source"])
    assert sync.snapshot(booking)["services"][0]["ref"] == ""


def test_new_booking_freezes_the_selected_service_reference(client_user, point, service, free_slot):
    import uuid

    from apps.onec.models import CatalogRecord

    source = CatalogRecord.objects.create(
        kind="service", ref=uuid.uuid4(), code="sku", name="Услуга 1С", version="v1",
    )
    service.onec_source = source
    service.save(update_fields=["onec_source"])
    current = booking_service.create_booking(
        user=client_user, point=point, category=service.category, services=[service],
        start_at=free_slot.start_at, end_at=free_slot.end_at,
        client_name="Тест", car_model="", car_plate="", actor=client_user, log_comment="Тест",
    )
    assert current.items.get().onec_ref == source.ref


def test_creates_request_once_and_does_not_echo(direct, booking):
    assert run(direct)["sent"] == 1
    assert run(direct)["sent"] == 0
    assert BookingSync.objects.get(booking=booking).request_number == "АС-1"
    assert sum(path == "/bookings" for path, _ in direct.calls) == 1


def test_server_change_is_sent_with_expected_1c_version(direct, booking, master_user):
    run(direct)
    version = direct.rows[str(booking.pk)]["request"]["version"]
    booking_service.edit_by_master(master_user, booking.pk, comment="Позвонить")
    assert run(direct)["sent"] == 1
    payload = direct.calls[-1][1]
    assert payload["expected_request_version"] == version
    assert payload["booking"]["comment"] == "Позвонить"


def test_1c_moves_booking_without_echo(direct, booking):
    run(direct)
    row = direct.rows[str(booking.pk)]
    row["request"]["version"] = "operator-v2"
    row["request"]["start"] = sync.local(booking, booking.start_at + timedelta(minutes=30))
    result = run(direct)
    assert result["received"] == 1
    booking.refresh_from_db()
    assert sync.local(booking, booking.start_at) == row["request"]["start"]
    assert run(direct)["received"] == 0


def test_cancellation_from_1c(direct, booking):
    run(direct)
    direct.rows[str(booking.pk)]["request"].update(version="deleted-v2", deleted=True)
    assert run(direct)["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "cancelled_by_master"


def test_lost_reply_recovers_receipt_without_duplicate_or_false_cancel(direct, booking):
    direct.lose_reply = True
    assert run(direct)["errors"] == 1
    # После неуспешного POST квитанция должна быть прочитана даже в backoff.
    BookingSync.objects.filter(booking=booking).update(direct_retry_at=timezone.now())
    assert run(direct)["sent"] == 0
    assert len(direct.rows) == 1
    assert BookingSync.objects.get(booking=booking).exported_version == booking.updated_at


@pytest.mark.parametrize("crash", [False, True])
def test_cancel_after_uncertain_first_send_recovers_before_writing(
    direct, booking, master_user, crash,
):
    original = direct.post

    def interrupted(path, data):
        response = original(path, data)
        if path == "/bookings":
            raise RuntimeError("worker stopped") if crash else DirectError("timeout")
        return response

    direct.post = interrupted
    if crash:
        with pytest.raises(RuntimeError):
            run(direct)
    else:
        assert run(direct)["errors"] == 1
    booking_service.cancel_by_master(master_user, booking.pk, reason="Отмена")
    direct.post = original
    assert run(direct)["sent"] == 1
    writes = [data for path, data in direct.calls if path == "/bookings"]
    assert [data["booking"]["status"] for data in writes] == ["pending", "cancelled_by_master"]
    assert writes[1]["expected_request_version"] == "v2"
    assert len(direct.rows) == 1
    assert run(direct)["sent"] == 0


def test_cancel_after_unsuccessful_send_never_creates_cancelled_request(
    direct, booking, master_user,
):
    direct.reject_ids.add(str(booking.pk))
    run(direct)
    booking_service.cancel_by_master(master_user, booking.pk, reason="Отмена")
    direct.reject_ids.clear()
    assert run(direct)["sent"] == 0
    assert not direct.rows


def test_queue_change_cannot_skip_state_read(direct, booking, monkeypatch):
    from apps.onec.services import direct as transport

    monkeypatch.setattr(transport, "_pending", Mock(side_effect=[[], [booking]]))
    assert run(direct)["sent"] == 0
    assert direct.calls == []


def test_operator_change_after_lost_reply_is_not_masked(direct, booking):
    direct.lose_reply = True
    run(direct)
    row = direct.rows[str(booking.pk)]
    row["request"].update(version="operator-after-timeout", deleted=True)
    BookingSync.objects.filter(booking=booking).update(direct_retry_at=timezone.now())
    result = run(direct)
    assert result["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "cancelled_by_master"


def test_conflict_does_not_ack_or_overwrite_remote(direct, booking):
    direct.conflict = True
    assert run(direct)["conflicts"] == 1
    assert not BookingSync.objects.filter(booking=booking, exported_at__isnull=False).exists()
    assert not direct.rows


def test_network_failure_preserves_pending_and_releases_lease(direct, booking):
    direct.fail = True
    with pytest.raises(DirectError):
        run(direct)
    assert not DirectExchange.objects.get().lease_token
    direct.fail = False
    assert run(direct)["sent"] == 1


def test_write_error_has_backoff_and_is_not_acked(direct, booking):
    direct.reject_ids.add(str(booking.pk))
    assert run(direct)["errors"] == 1
    state = BookingSync.objects.get(booking=booking)
    assert state.direct_retry_at > timezone.now()
    assert state.exported_at is None
    previous = len(direct.calls)
    run(direct)
    assert not any(path == "/bookings" for path, _ in direct.calls[previous:])
    direct.reject_ids.clear()
    BookingSync.objects.filter(pk=state.pk).update(direct_retry_at=timezone.now())
    assert run(direct)["sent"] == 1


def test_busy_worker_is_not_started_twice(direct, booking):
    DirectExchange.objects.create(lease_until=timezone.now() + timedelta(seconds=90))
    assert run(direct) == {"status": "busy"}
    assert not direct.calls


def test_foreign_state_is_rejected_before_any_write(direct, booking, other_user):
    direct.state_reply = {"items": [{
        "id": str(other_user.pk), "request": {"version": "x", "deleted": True},
    }]}
    with pytest.raises(DirectError):
        run(direct)
    booking.refresh_from_db()
    assert booking.status == "pending"
    assert not BookingSync.objects.exists()


def test_old_known_booking_changes_are_not_lost(direct, booking, master_user):
    run(direct)
    type(booking).objects.filter(pk=booking.pk).update(start_at=timezone.now() - timedelta(days=90))
    booking_service.cancel_by_master(master_user, booking.pk, reason="Отмена")
    assert run(direct)["sent"] == 1


def test_missing_known_request_is_error_not_recreated(direct, booking):
    run(direct)
    direct.rows.clear()
    result = run(direct)
    assert result["errors"] == 1
    assert not direct.rows
    assert "не найдена" in BookingSync.objects.get(booking=booking).last_error


def test_linked_cursor_does_not_starve_later_records(direct, booking, settings):
    settings.ONEC = {**settings.ONEC, "BATCH_SIZE": 1}
    run(direct)
    state = DirectExchange.objects.get()
    # Курсор в конце возвращается к началу, а не оставляет старые записи навсегда.
    state.cursor = booking.pk
    state.save()
    direct.rows[str(booking.pk)]["request"].update(version="cancel-v2", deleted=True)
    assert run(direct)["received"] == 1


@pytest.mark.parametrize("url", ["", "ftp://host", "https://u:p@host", "https://host/?key=x"])
def test_bad_url_is_rejected(settings, url):
    settings.ONEC = {**settings.ONEC, "DIRECT_URL": url, "DIRECT_TOKEN": "s" * 40}
    with pytest.raises(DirectError):
        Client()


def test_http_client_uses_key_and_basic_credentials(direct, settings):
    settings.ONEC = {**settings.ONEC, "DIRECT_USERNAME": "robot", "DIRECT_PASSWORD": "secret"}
    client = Client()
    response = Mock()
    response.read.return_value = b'{"items": []}'
    client.opener = Mock()
    client.opener.open.return_value.__enter__ = Mock(return_value=response)
    client.opener.open.return_value.__exit__ = Mock(return_value=False)
    assert client.post("/states", {"ids": []}) == {"items": []}
    request = client.opener.open.call_args.args[0]
    assert request.get_header("X-onec-key") == "s" * 40
    assert request.get_header("Authorization").startswith("Basic ")
    assert "secret" not in request.full_url


def test_wrong_ack_does_not_hide_unsent_booking(direct, booking):
    original = direct.post

    def wrong_ack(path, data):
        result = original(path, data)
        if path == "/bookings":
            result["version"] = "2020-01-01T00:00:00+00:00"
        return result

    direct.post = wrong_ack
    assert run(direct)["errors"] == 1
    assert BookingSync.objects.get(booking=booking).exported_at is None


def test_operator_change_and_new_site_comment_survive_lost_reply(
    direct, booking, master_user,
):
    direct.lose_reply = True
    run(direct)
    booking_service.edit_by_master(master_user, booking.pk, comment="Новый комментарий")
    direct.rows[str(booking.pk)]["request"].update(version="operator-2", deleted=True)
    BookingSync.objects.filter(booking=booking).update(direct_retry_at=timezone.now())
    assert run(direct)["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "cancelled_by_master"
    assert booking.client_comment == "Новый комментарий"


def test_rejected_remote_change_is_not_recovered_as_old_export(direct, booking):
    run(direct)
    direct.rows[str(booking.pk)]["request"].update(
        version="invalid-time", start="not-a-date",
    )
    assert run(direct)["errors"] == 1
    # Исправление сайтом — новый снимок, а старая квитанция не отменяет resend.
    assert direct.rows[str(booking.pk)]["request"]["start"] == sync.local(booking, booking.start_at)
    assert run(direct)["received"] == 0


def test_unchanged_remote_state_does_not_clear_transport_error(direct, booking, master_user):
    run(direct)
    booking_service.edit_by_master(master_user, booking.pk, comment="Изменение")
    direct.reject_ids.add(str(booking.pk))
    run(direct)
    assert run(direct)["sent"] == 0
    assert BookingSync.objects.get(booking=booking).last_error


def test_old_known_error_does_not_block_fresh_booking(
    direct, booking, other_user, point, service, free_slot, master_user,
):
    from apps.booking.services import walk_in

    direct.reject_ids.add(str(booking.pk))
    assert run(direct)["errors"] == 1
    # Неограниченная новая услуга и следующий слот, чтобы не затронуть остаток масла.
    from apps.catalog.models import Service

    unlimited = Service.objects.create(category=service.category, name="Осмотр", price=500)
    new_booking = walk_in.book(
        master_user, phone=other_user.phone, full_name="Другой клиент",
        service_point_id=point.pk, service_id=unlimited.pk,
        start_at=free_slot.start_at + timedelta(minutes=30),
    )
    assert run(direct)["sent"] == 1
    assert str(new_booking.pk) in direct.rows


def test_payment_metadata_comes_back_from_order(direct, booking):
    import uuid

    run(direct)
    direct.rows[str(booking.pk)]["order"] = {
        "ref": str(uuid.uuid4()), "version": "order-1", "number": "ЗН-1",
        "posted": True, "deleted": False, "state": "Закрыт",
        "total": "4800.00", "paid_total": "4800.00", "receipt_number": "123",
    }
    assert run(direct)["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "completed"
    state = BookingSync.objects.get(booking=booking)
    assert state.receipt_number == "123"
    assert state.order_number == "ЗН-1"
    assert run(direct)["received"] == 0


@pytest.mark.parametrize("posted", [True, False])
def test_explicit_work_state_starts_and_is_idempotent(direct, booking, posted):
    import uuid

    run(direct)
    direct.rows[str(booking.pk)]["order"] = {
        "ref": str(uuid.uuid4()), "version": "work-1", "number": "ЗН-126",
        "posted": posted, "deleted": False, "state": "В работе", "total": "0.00",
    }
    assert run(direct)["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "in_progress"
    assert booking.actual_started_at is not None
    transitions = booking.status_logs.filter(from_status="pending", to_status="in_progress")
    assert transitions.count() == 1
    assert run(direct)["received"] == 0
    assert transitions.count() == 1


def test_previously_read_work_state_is_reconciled_without_remote_change(direct, booking):
    import uuid

    run(direct)
    order = {"ref": str(uuid.uuid4()), "version": "already-read", "number": "ЗН-126",
             "posted": False, "deleted": False, "state": "В работе", "total": "0.00"}
    direct.rows[str(booking.pk)]["order"] = order
    state = BookingSync.objects.get(booking=booking)
    state.order_version, state.order_state = order["version"], order["state"]
    state.order_number = order["number"]
    state.save()
    assert run(direct)["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "in_progress"
    assert run(direct)["received"] == 0


@pytest.mark.parametrize("state,deleted", [("Заявка", False), ("Неизвестно", False),
                                         ("В работе", True)])
def test_other_or_deleted_order_does_not_start_repair(direct, booking, state, deleted):
    import uuid

    run(direct)
    direct.rows[str(booking.pk)]["order"] = {
        "ref": str(uuid.uuid4()), "version": "draft-1", "number": "ЗН-126",
        "posted": True, "deleted": deleted, "state": state, "total": "0.00",
    }
    assert run(direct)["received"] == 0
    booking.refresh_from_db()
    assert booking.status == "pending"


def test_external_work_does_not_invent_phone_confirmation(direct, booking, point):
    import uuid

    run(direct)
    point.call_confirmation_required = True
    point.save()
    direct.rows[str(booking.pk)]["order"] = {
        "ref": str(uuid.uuid4()), "version": "work-1", "number": "ЗН-126",
        "posted": False, "deleted": False, "state": "В работе", "total": "0.00",
    }
    assert run(direct)["errors"] == 1
    booking.refresh_from_db()
    assert booking.status == "pending" and booking.confirmed_at is None
    assert "звонком" in BookingSync.objects.get(booking=booking).last_error
    assert direct.rows[str(booking.pk)]["order"]["state"] == "В работе"
    booking.confirmed_at = timezone.now()
    booking.save()
    assert run(direct)["received"] == 1
    booking.refresh_from_db()
    assert booking.status == "in_progress"


@pytest.mark.parametrize("status", ["completed", "cancelled_by_master"])
def test_work_state_does_not_reopen_final_website_booking(direct, booking, status):
    import uuid

    run(direct)
    type(booking).objects.filter(pk=booking.pk).update(status=status)
    direct.rows[str(booking.pk)]["order"] = {
        "ref": str(uuid.uuid4()), "version": "reopened", "number": "ЗН-126",
        "posted": True, "deleted": False, "state": "В работе", "total": "0.00",
    }
    assert run(direct)["received"] == 0
    booking.refresh_from_db()
    assert booking.status == status


def test_duplicate_state_is_rejected_as_whole_batch(direct, booking):
    run(direct)
    row = deepcopy(direct.rows[str(booking.pk)])
    direct.state_reply = {"items": [row, row]}
    with pytest.raises(DirectError):
        run(direct)


def test_malformed_receipt_does_not_apply_request(direct, booking):
    run(direct)
    row = deepcopy(direct.rows[str(booking.pk)])
    row["exported"]["version"] = "bad-version"
    row["request"].update(version="new", deleted=True)
    direct.state_reply = {"items": [row]}
    with pytest.raises(DirectError):
        run(direct)
    booking.refresh_from_db()
    assert booking.status == "pending"


def test_task_does_not_fail_business_request_on_network_error(direct, monkeypatch):
    from apps.onec.tasks import direct_exchange

    monkeypatch.setattr("apps.onec.tasks.exchange", Mock(side_effect=DirectError("offline")))
    direct_exchange()


def test_http_redirect_is_not_followed(direct):
    from apps.onec.services.direct import NoRedirect

    handler = NoRedirect()
    assert handler.redirect_request(None, None, 302, "redirect", {}, "https://other/") is None


@pytest.mark.parametrize("code,exception", [(401, DirectError), (409, VersionConflict)])
def test_http_errors_are_sanitized(direct, code, exception):
    client = Client()
    client.opener = Mock()
    client.opener.open.side_effect = HTTPError(
        "https://secret-url/", code, "sensitive error", {}, None,
    )
    with pytest.raises(exception) as caught:
        client.post("/states", {"ids": []})
    assert "secret-url" not in str(caught.value)
    assert "sensitive error" not in str(caught.value)


@pytest.mark.parametrize("path,body,expected", [
    ("/bookings", b'{"error":"vehicle_owner_conflict","detail":"private"}', True),
    ("/bookings", b'{"error":"private"}', False),
    ("/bookings", b'{"error":"vehicle_owner_conflict","detail":"' + b"x" * 1024, False),
    ("/states", b'{"error":"vehicle_owner_conflict","detail":"private"}', False),
])
def test_vehicle_owner_rejection_exposes_only_known_message(direct, path, body, expected):
    client = Client()
    client.opener = Mock()
    client.opener.open.side_effect = HTTPError(
        "https://secret-url/", 422, "Unprocessable", {}, BytesIO(body),
    )
    with pytest.raises(DirectError) as caught:
        client.post(path, {})
    assert ("Нужна ручная сверка" in str(caught.value)) is expected
    assert "private" not in str(caught.value)
    assert "кодом 422" in str(caught.value)


def test_http_reply_size_is_bounded(direct):
    from apps.onec.services.direct import MAX_RESPONSE

    client = Client()
    response = Mock()
    response.read.return_value = b"x" * (MAX_RESPONSE + 1)
    client.opener = Mock()
    client.opener.open.return_value.__enter__ = Mock(return_value=response)
    client.opener.open.return_value.__exit__ = Mock(return_value=False)
    with pytest.raises(DirectError, match="большой"):
        client.post("/states", {"ids": []})


@pytest.mark.parametrize("error,expected", [
    (TimeoutError("private"), "время ожидания"),
    (ConnectionError("private"), "Ошибка связи"),
    (None, "Некорректный JSON"),
    (HTTPError("private", 500, "private", {},
               BytesIO(b'{"error":"onec_write_failed","detail":"private"}')), "onec_write_failed"),
])
def test_transport_distinguishes_failures_without_raw_data(direct, error, expected):
    from unittest.mock import MagicMock

    client = Client()
    client.opener = MagicMock()
    client.opener.open.side_effect = error
    client.opener.open.return_value.__enter__.return_value.read.return_value = b"private"
    with pytest.raises(DirectError) as caught:
        client.post("/states", {})
    trace = client.opener.open.call_args.args[0].get_header("X-exchange-trace")
    assert trace and trace in str(caught.value)
    assert expected in str(caught.value) and "/states" in str(caught.value)
    assert "private" not in str(caught.value)
