from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Service
from apps.catalog.services import services
from apps.onec.models import BookingServiceChoice, CatalogRecord, DirectExchange, ServiceCatalogSync
from apps.onec.services import service_catalog
from apps.onec.services.direct import DirectError
from apps.onec.services.public_catalog import publish_choice
from tests.test_onec_catalogs import item

pytestmark = pytest.mark.django_db


@pytest.fixture
def feed(monkeypatch, point):
    class Feed:
        rows = [item(name="Новая работа 1С", code="WORK-42", data={"service_kind": "service"})]
        failure = False
        calls = 0

        def get(self, path):
            return {"protocol": 2, "test_database": True}

        def post(self, path, body):
            assert path == "/catalogs" and body["kind"] == "service"
            self.calls += 1
            if self.failure:
                raise DirectError("Нет связи с 1С")
            return {"kind": "service", "items": self.rows, "more": False, "cursor": ""}

    source = Feed()
    monkeypatch.setattr(service_catalog, "Client", lambda: source)
    return source


def test_new_1c_service_is_in_workshop_disabled_without_publication(feed, api, master_user):
    result = service_catalog.refresh()
    assert result["status"] == "ok"
    row = Service.objects.get()
    assert row.onec_source.code == "WORK-42"
    assert not row.is_active and row.price == 0 and row.booking_choice_id is None
    assert not BookingServiceChoice.objects.exists()
    api.force_authenticate(master_user)
    catalog = api.get("/api/v1/master/service-categories/").data
    returned = catalog["categories"][0]["services"][0]
    assert returned["is_active"] is False and returned["onec_managed"] is True
    assert returned["onec_code"] == "WORK-42"
    assert catalog["service_sync"]["last_success_at"]


def test_repeated_sync_preserves_price_stock_and_activation_and_updates_name(feed, master_user):
    service_catalog.refresh()
    row = Service.objects.get()
    services.update_service(
        master_user, row.pk, is_active=True, price=Decimal("1250.99"),
        material_price=Decimal("50.15"), is_limited=True, quantity=7,
    )
    feed.rows[0]["name"] = "Работа переименована в 1С"
    service_catalog.refresh()
    row.refresh_from_db()
    assert row.name == feed.rows[0]["name"]
    assert row.price == Decimal("1250.99") and row.material_price == Decimal("50.15")
    assert row.is_active and row.is_limited and row.quantity == 7
    assert Service.objects.count() == 1
    services.update_service(master_user, row.pk, is_active=False)
    service_catalog.refresh()
    row.refresh_from_db()
    assert not row.is_active


def test_deleted_source_remains_visible_and_cannot_be_enabled(feed, api, master_user):
    service_catalog.refresh()
    Service.objects.update(is_active=True)
    feed.rows[0]["deleted"] = True
    service_catalog.refresh()
    row = Service.objects.get()
    assert not row.is_active
    api.force_authenticate(master_user)
    data = api.get("/api/v1/master/service-categories/").data["categories"][0]["services"][0]
    assert data["onec_deleted"] is True
    response = api.patch(f"/api/v1/master/services/{row.pk}/", {"is_active": True})
    assert response.status_code == 400


def test_source_name_is_readonly_but_price_is_editable(feed, api, master_user):
    service_catalog.refresh()
    api.force_authenticate(master_user)
    row = Service.objects.get()
    url = f"/api/v1/master/services/{row.pk}/"
    assert api.patch(url, {"name": "Локальная подмена"}).status_code == 400
    assert api.patch(url, {"price": "1250.99"}).status_code == 200
    row.refresh_from_db()
    assert row.price == Decimal("1250.99")


def test_connection_failure_preserves_catalog_and_reports_status(feed):
    service_catalog.refresh()
    before = ServiceCatalogSync.objects.get().last_success_at
    feed.failure = True
    with pytest.raises(DirectError):
        service_catalog.refresh()
    assert Service.objects.count() == 1
    state = ServiceCatalogSync.objects.get()
    assert state.last_success_at == before and state.last_error


def test_catalog_does_not_run_during_a_booking_exchange(feed):
    DirectExchange.objects.create(pk=1, lease_until=timezone.now() + timezone.timedelta(seconds=30))
    assert service_catalog.refresh()["status"] == "busy"
    assert feed.calls == 0


def test_automatic_catalog_only_changes_configured_point(feed, second_point, point, settings):
    settings.ONEC = {**settings.ONEC, "POINT_IDS": [point.pk]}
    service_catalog.refresh()
    assert list(Service.objects.values_list("category__service_point_id", flat=True)) == [point.pk]


def test_mapping_public_card_to_newly_imported_service_keeps_existing_price(feed, point):
    choice = BookingServiceChoice.objects.create(name="Новая работа 1С")
    publish_choice(choice)
    original = Service.objects.get()
    original.price = Decimal("1250.99")
    original.is_active = True
    original.save()
    service_catalog.refresh()
    assert Service.objects.count() == 2
    choice.source = CatalogRecord.objects.get(kind="service", is_group=False)
    choice.full_clean()
    choice.save()
    publish_choice(choice)
    assert Service.objects.count() == 1
    original.refresh_from_db()
    assert original.price == Decimal("1250.99") and original.is_active
    assert original.onec_source_id == choice.source_id


def test_mapping_refuses_to_discard_a_separately_configured_price(feed, point):
    from django.core.exceptions import ValidationError

    choice = BookingServiceChoice.objects.create(name="Новая работа 1С")
    publish_choice(choice)
    service_catalog.refresh()
    imported = Service.objects.get(onec_source__isnull=False)
    imported.price = Decimal("999")
    imported.save()
    choice.source = imported.onec_source
    with pytest.raises(ValidationError):
        choice.full_clean()
    assert Service.objects.count() == 2


def test_service_removed_from_complete_feed_is_disabled_not_deleted(feed):
    service_catalog.refresh()
    Service.objects.update(is_active=True, price=Decimal("1000"))
    record = CatalogRecord.objects.get(kind="service")
    previous_rows = feed.rows
    feed.rows = []
    service_catalog.refresh()
    row = Service.objects.get()
    record.refresh_from_db()
    assert not row.is_active and row.price == Decimal("1000")
    assert not record.available and not record.deleted
    feed.rows = previous_rows
    service_catalog.refresh()
    record.refresh_from_db()
    row.refresh_from_db()
    assert record.available and not row.is_active


def test_incomplete_feed_never_marks_existing_services_missing(feed, monkeypatch):
    service_catalog.refresh()
    Service.objects.update(is_active=True)
    fresh = item(name="Ещё одна услуга", code="NEW-99", data={"service_kind": "service"})

    def incomplete(path, body):
        if body["cursor"]:
            raise DirectError("Прервано чтение второй страницы")
        return {"kind": "service", "items": [fresh], "more": True, "cursor": fresh["ref"]}

    monkeypatch.setattr(feed, "post", incomplete)
    with pytest.raises(DirectError):
        service_catalog.refresh()
    assert Service.objects.get().is_active
    assert CatalogRecord.objects.get(kind="service").available
    assert not CatalogRecord.objects.filter(code="NEW-99").exists()
