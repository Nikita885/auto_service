import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from apps.catalog.models import CarMake, CarModel, Service
from apps.garage.models import Car
from apps.onec.models import BookingServiceChoice, CatalogRecord
from apps.onec.services.catalogs import reconcile_catalogs, store_page
from apps.onec.services.direct import DirectError
from apps.onec.services.public_catalog import (
    INITIAL_SERVICES,
    configure_initial_services,
    publish_choice,
)

pytestmark = pytest.mark.django_db


def test_strict_catalog_search_excludes_legacy_and_suppressed_models(settings):
    from apps.catalog.services.cars import search_everything, search_makes

    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": True}
    group, model = seed_models()
    legacy_make = CarMake.objects.create(name="Legacy")
    CarModel.objects.create(make=legacy_make, name="Explorer old")
    found = list(search_everything("Explorer"))
    assert [str(row) for row in found] == ["212 Explorer 01"]
    assert [row.name for row in search_makes()] == ["212"]
    CatalogRecord.objects.filter(ref=model["ref"]).update(suppressed=True)
    assert not search_everything("Explorer").exists()


def test_strict_car_creation_requires_synced_model_and_canonical_name(settings, client_user):
    from apps.common.exceptions import ValidationError as DomainValidationError
    from apps.garage.services.cars import create_car

    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": True}
    _, source = seed_models()
    with pytest.raises(DomainValidationError) as error:
        create_car(client_user, title="Свободный ввод", plate="А123ВС174")
    assert error.value.code == "car_model_required"
    legacy = CarModel.objects.create(make=CarMake.objects.create(name="Legacy"), name="Old")
    with pytest.raises(DomainValidationError):
        create_car(client_user, model_id=legacy.pk)
    model = CatalogRecord.objects.get(ref=source["ref"]).model
    car = create_car(client_user, model_id=model.pk, title="Чужое название")
    assert car.title == "212 Explorer 01"
    assert car.model_id == model.pk
    assert car.make_id == model.make_id


@pytest.mark.parametrize("blocked", ["deleted", "suppressed", "issue", "inactive"])
def test_strict_creation_rejects_hidden_or_unresolved_model(settings, client_user, blocked):
    from apps.common.exceptions import ValidationError as DomainValidationError
    from apps.garage.services.cars import create_car

    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": True}
    _, source = seed_models()
    record = CatalogRecord.objects.get(ref=source["ref"])
    if blocked == "inactive":
        CarModel.objects.filter(pk=record.model_id).update(is_active=False)
    else:
        CatalogRecord.objects.filter(pk=record.pk).update(**{
            blocked: "model_requires_review" if blocked == "issue" else True,
        })
    with pytest.raises(DomainValidationError):
        create_car(client_user, model_id=record.model_id)


def test_strict_edit_keeps_model_identity_and_allows_vin_fix_on_old_car(settings, client_user):
    from apps.common.exceptions import ValidationError as DomainValidationError
    from apps.garage.services.cars import create_car, update_car

    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": False}
    old = create_car(client_user, title="Старая карточка")
    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": True}
    updated = update_car(client_user, old.pk, vin="WVWZZZ1JZXW000001")
    assert updated.vin == "WVWZZZ1JZXW000001"
    with pytest.raises(DomainValidationError):
        update_car(client_user, old.pk, title="Новая произвольная модель")
    _, source = seed_models()
    model = CatalogRecord.objects.get(ref=source["ref"]).model
    updated = update_car(client_user, old.pk, model_id=model.pk, title="Подмена названия")
    assert updated.title == "212 Explorer 01"
    updated = update_car(client_user, old.pk, title="Ещё одна подмена")
    assert updated.title == "212 Explorer 01"
    with pytest.raises(DomainValidationError):
        update_car(client_user, old.pk, model_id=None)


def test_booking_with_legacy_car_requires_selecting_synced_model(settings, client_user):
    from apps.common.exceptions import ValidationError as DomainValidationError
    from apps.garage.services.cars import car_for_booking, create_car, update_car

    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": False}
    car = create_car(client_user, title="Произвольный автомобиль")
    settings.GARAGE = {**settings.GARAGE, "ONEC_MODELS_ONLY": True}
    with pytest.raises(DomainValidationError):
        car_for_booking(client_user, car.pk)
    _, source = seed_models()
    model = CatalogRecord.objects.get(ref=source["ref"]).model
    update_car(client_user, car.pk, model_id=model.pk)
    assert car_for_booking(client_user, car.pk).pk == car.pk


def test_booking_payload_carries_synced_model_and_car_identity(booking):
    from apps.onec.services.sync import snapshot

    _, source = seed_models()
    model = CatalogRecord.objects.get(ref=source["ref"]).model
    car = Car.objects.create(
        user=booking.user, title=str(model), make=model.make, model=model,
        vin="WVWZZZ1JZXW000001", plate="А123ВС174",
    )
    booking.car = car
    booking.save(update_fields=["car"])
    payload = snapshot(booking)
    assert payload["car"]["model_ref"] == source["ref"]
    assert payload["car"]["id"] == str(car.pk)
    assert payload["car"]["vin"] == car.vin
    assert payload["car"]["ref"] == ""


def test_flat_landing_respects_visibility_and_hides_internal_category(api, point, settings):
    settings.BOOKING = {**settings.BOOKING, "FLAT_SERVICES": True}
    configure_initial_services()
    Service.objects.update(is_active=True, show_on_landing=True)
    BookingServiceChoice.objects.filter(name="Диагностика").update(is_active=False)
    html = api.get("/").content.decode()
    assert "<b>Шиномонтаж</b>" in html
    assert "<b>Диагностика</b>" not in html
    assert "Услуги 1С" not in html


def test_all_requested_services_are_supported_without_fake_1c_entries(point):
    sources = [item(name=name, code=code, data={"service_kind": "service"})
               for name, code, expected in INITIAL_SERVICES if code
               for name in [expected]]
    store_page("service", sources)
    report = configure_initial_services()
    assert report["created"] == 11
    assert len(report["mapped"]) == 4
    assert len(report["unmapped"]) == 7
    assert CatalogRecord.objects.count() == 4
    assert BookingServiceChoice.objects.count() == 11
    assert Service.objects.count() == 11
    assert not Service.objects.filter(is_active=True).exists()
    assert not Service.objects.exclude(price=0).exists()
    transmission = BookingServiceChoice.objects.get(name="Замена масла в трансмиссии")
    assert transmission.source_id is None
    antifreeze = BookingServiceChoice.objects.get(name="Замена антифриза")
    assert antifreeze.source.name == "Замена охлаждающей жидкости"
    service = Service.objects.get(booking_choice=transmission)
    service.price = Decimal("2000")
    service.is_active = True
    service.save()
    transmission.is_featured = False
    transmission.sort_order = 17
    transmission.save()
    configure_initial_services()
    service.refresh_from_db()
    transmission.refresh_from_db()
    assert service.price == Decimal("2000") and service.is_active
    assert not transmission.is_featured and transmission.sort_order == 17
    assert BookingServiceChoice.objects.count() == 11


def test_public_choices_can_hide_and_restore_without_losing_point_configuration(api, point):
    configure_initial_services()
    Service.objects.update(is_active=True, price=1000)
    balance = BookingServiceChoice.objects.get(name="Балансировка")
    balance.is_featured = False
    balance.sort_order = 1
    balance.save()
    endpoint = f"/api/v1/service-points/{point.pk}/booking-services/"
    response = api.get(endpoint)
    assert len(response.data) == 11
    assert response.data[-1]["name"] == "Балансировка"
    assert response.data[-1]["featured"] is False
    balance.is_active = False
    balance.save()
    publish_choice(balance)
    assert len(api.get(endpoint).data) == 10
    balance.is_active = True
    balance.save()
    publish_choice(balance)
    assert len(api.get(endpoint).data) == 11
    assert Service.objects.get(booking_choice=balance).price == 1000


def test_shared_counterparty_never_creates_one_account_for_multiple_owners():
    row = item(name="Частный клиент", code="НФ-000012", data={
        "phone": "+79001112233", "is_person": True,
    })
    store_page("client", [row])
    CatalogRecord.objects.filter(ref=row["ref"]).update(is_shared=True)
    reconcile_catalogs()
    record = CatalogRecord.objects.get(ref=row["ref"])
    assert record.user_id is None
    assert record.issue == "shared_client_requires_real_owners"
    assert not User.objects.filter(phone="+79001112233").exists()
    store_page("client", [row])
    reconcile_catalogs()
    record.refresh_from_db()
    assert record.is_shared and record.user_id is None


def test_already_linked_person_cannot_be_marked_shared_without_access_review():
    row = seed_client()
    record = CatalogRecord.objects.get(ref=row["ref"])
    record.is_shared = True
    with pytest.raises(ValidationError):
        record.clean()


def test_setup_services_is_preview_by_default(point):
    import io

    from django.core.management import call_command

    output = io.StringIO()
    call_command("onec_setup_services", stdout=output)
    assert '"applied": false' in output.getvalue()
    assert not BookingServiceChoice.objects.exists()
    assert not Service.objects.exists()


def item(**values):
    return {
        "ref": str(uuid.uuid4()), "version": "v1", "code": "001", "name": "Пример",
        "parent_ref": None, "is_group": False, "deleted": False, "data": {}, **values,
    }


def seed_models():
    group = item(name="212", is_group=True, code="НФ-0000003")
    model = item(
        name="212 Explorer 01", full_name="212 Explorer 01", parent_ref=group["ref"],
        code="НФ-0000004",
    )
    store_page("model", [model, group])
    reconcile_catalogs()
    return group, model


def seed_client(name="Клиент", phone="+79001112233"):
    row = item(name=name, data={"phone": phone, "is_person": True})
    store_page("client", [row])
    reconcile_catalogs()
    return row


def test_models_preserve_source_identity_and_full_name():
    group, model = seed_models()
    store_page("model", [model, group])
    reconcile_catalogs()
    assert CarMake.objects.count() == CarModel.objects.count() == 1
    assert str(CarModel.objects.get()) == "212 Explorer 01"
    record = CatalogRecord.objects.get(kind="model", ref=model["ref"])
    assert record.code == "НФ-0000004"
    assert str(record.parent_ref) == group["ref"]


def test_nested_model_folders_remain_in_source_tree():
    group, model = seed_models()
    middle = item(name="Внедорожники", is_group=True, parent_ref=group["ref"])
    model["parent_ref"] = middle["ref"]
    store_page("model", [middle, model])
    reconcile_catalogs()
    assert CarMake.objects.count() == 1
    assert CatalogRecord.objects.get(ref=model["ref"]).parent_ref == uuid.UUID(middle["ref"])


def test_deleted_model_is_hidden_without_erasing_history():
    _, model = seed_models()
    model["deleted"] = True
    store_page("model", [model])
    reconcile_catalogs()
    assert not CarModel.objects.get().is_active
    model["deleted"] = False
    store_page("model", [model])
    reconcile_catalogs()
    assert CarModel.objects.get().is_active


def test_repeated_client_import_creates_one_account_without_password():
    row = seed_client()
    store_page("client", [row])
    reconcile_catalogs()
    user = User.objects.get()
    assert not user.has_usable_password()
    assert not user.is_staff
    assert user.is_client
    assert CatalogRecord.objects.get(ref=row["ref"]).user_id == user.pk


@pytest.mark.parametrize("phone", ["", "не указан", "+79001112233, +79004445566"])
def test_invalid_phone_does_not_create_fictitious_login(phone):
    row = seed_client(phone=phone)
    assert not User.objects.exists()
    assert CatalogRecord.objects.get(ref=row["ref"]).issue


def test_staff_account_is_never_taken_over():
    user = User.objects.create_master(phone="+79001112233", full_name="Мастер")
    row = seed_client()
    user.refresh_from_db()
    assert user.full_name == "Мастер"
    assert CatalogRecord.objects.get(ref=row["ref"]).user_id is None


def test_duplicate_counterparties_are_quarantined():
    seed_client()
    second = seed_client()
    assert User.objects.count() == 1
    assert CatalogRecord.objects.get(ref=second["ref"]).issue == "duplicate_client_phone"


def test_phone_change_cannot_move_account_history():
    row = seed_client()
    row["data"]["phone"] = "+79004445566"
    row["version"] = "v2"
    store_page("client", [row])
    reconcile_catalogs()
    assert User.objects.get().phone == "+79001112233"
    assert CatalogRecord.objects.get(ref=row["ref"]).issue


def test_local_profile_edit_is_not_overwritten():
    row = seed_client()
    User.objects.update(full_name="Изменено пользователем")
    row["name"] = "Изменено в 1С"
    store_page("client", [row])
    reconcile_catalogs()
    assert User.objects.get().full_name == "Изменено пользователем"
    assert CatalogRecord.objects.get(ref=row["ref"]).issue == "local_changes_pending"


def test_vehicle_register_changes_apply_even_with_same_catalog_version():
    _, model = seed_models()
    owner = seed_client()
    row = item(name="Автомобиль", data={
        "owner": owner["ref"], "model": model["ref"], "mileage": 45000,
        "plate": "А123АА74", "vin": "XTA21099012345678", "year": 2021,
    })
    store_page("vehicle", [row])
    reconcile_catalogs()
    assert Car.objects.get().is_primary
    assert Car.objects.get().title == "212 Explorer 01"
    row["data"]["mileage"] = 45100
    store_page("vehicle", [row])
    reconcile_catalogs()
    assert Car.objects.count() == 1
    assert Car.objects.get().mileage == 45100


def test_vehicle_without_resolved_owner_is_not_exposed():
    seed_models()
    store_page("vehicle", [item(data={"owner": str(uuid.uuid4())})])
    reconcile_catalogs()
    assert not Car.objects.exists()


def test_vehicle_plate_does_not_replace_a_different_model_of_the_same_owner():
    _, model = seed_models()
    owner = seed_client()
    reconcile_catalogs()
    user = CatalogRecord.objects.get(ref=owner["ref"]).user
    old_model = CarModel.objects.create(make=CarMake.objects.create(name="Kia"), name="Sedona")
    car = Car.objects.create(user=user, title="Kia Sedona", model=old_model, plate="А123АА123")
    row = item(data={"owner": owner["ref"], "model": model["ref"], "plate": "A123AA123"})
    store_page("vehicle", [row])
    reconcile_catalogs(kinds={"vehicle"})
    car.refresh_from_db()
    source = CatalogRecord.objects.get(ref=row["ref"])
    assert car.model == old_model
    assert source.car_id is None
    assert source.issue == "vehicle_model_requires_review"


def test_corrupt_page_is_atomic():
    with pytest.raises(DirectError):
        store_page("model", [item(), item(ref="invalid")])
    assert not CatalogRecord.objects.exists()


def test_duplicate_ids_and_self_parent_are_rejected():
    row = item()
    with pytest.raises(DirectError):
        store_page("model", [row, row])
    row["parent_ref"] = row["ref"]
    with pytest.raises(DirectError):
        store_page("model", [row])


def test_service_selection_preserves_price_on_repeated_import(point):
    row = item(name="Замена масла в ДВС", data={"service_kind": "service"})
    store_page("service", [row])
    source = CatalogRecord.objects.get(ref=row["ref"])
    BookingServiceChoice.objects.create(position=1, source=source)
    reconcile_catalogs()
    assert not Service.objects.get().is_active
    Service.objects.update(price=Decimal("1500.00"))
    reconcile_catalogs()
    assert Service.objects.get().price == Decimal("1500.00")


def test_selection_rejects_non_service_reference():
    row = seed_client()
    choice = BookingServiceChoice(position=1, source=CatalogRecord.objects.get(ref=row["ref"]))
    with pytest.raises(ValidationError):
        choice.full_clean()


def test_suppressed_record_is_not_restored_by_import():
    row = seed_client()
    CatalogRecord.objects.filter(ref=row["ref"]).update(
        suppressed=True, name="Удалено по запросу", full_name="", data={}, baseline={},
        issue="privacy_suppressed",
    )
    store_page("client", [row])
    reconcile_catalogs()
    record = CatalogRecord.objects.get(ref=row["ref"])
    assert record.data == {}
    assert record.name == "Удалено по запросу"
    assert record.issue == "privacy_suppressed"


def test_flat_service_selection_skips_category_step(client_user, point, settings):
    from apps.booking.services import draft

    settings.BOOKING = {**settings.BOOKING, "FLAT_SERVICES": True}
    row = item(name="Замена масла", data={"service_kind": "service"})
    store_page("service", [row])
    source = CatalogRecord.objects.get(ref=row["ref"])
    BookingServiceChoice.objects.create(position=1, source=source)
    reconcile_catalogs()
    service = Service.objects.get()
    service.price = Decimal("1500")
    service.is_active = True
    service.save()
    current = draft.start_draft(client_user)
    draft.select_point(client_user, current.pk, point.pk)
    selected = draft.select_service(client_user, current.pk, service.pk)
    assert selected.service_id == service.pk
    assert selected.service_category_id == service.category_id
    assert selected.next_action == "select_slot"


def test_flat_list_exposes_only_chosen_services_without_prices(api, point):
    row = item(name="Замена масла", data={"service_kind": "service"})
    store_page("service", [row])
    source = CatalogRecord.objects.get(ref=row["ref"])
    BookingServiceChoice.objects.create(position=1, source=source)
    reconcile_catalogs()
    Service.objects.update(is_active=True)
    response = api.get(f"/api/v1/service-points/{point.pk}/booking-services/")
    assert response.status_code == 200
    assert len(response.data) == 1
    assert response.data[0]["name"] == "Замена масла"
    assert "price" not in response.data[0]
    assert "category" not in response.data[0]


def test_trial_import_rolls_back_all_app_changes():
    import io
    from unittest.mock import patch

    from django.core.management import call_command

    from apps.onec.models import DirectExchange

    group = item(name="212", is_group=True)
    model = item(name="212 Explorer 01", parent_ref=group["ref"])

    class ReadOnlyClient:
        def post(self, path, body):
            assert path == "/catalogs"
            return {
                "kind": body["kind"], "items": [model, group] if body["kind"] == "model" else [],
                "more": False, "cursor": "",
            }

    output = io.StringIO()
    with patch("apps.onec.management.commands.onec_catalogs.Client", return_value=ReadOnlyClient()):
        call_command("onec_catalogs", stdout=output)
    assert '"applied": false' in output.getvalue()
    assert not CatalogRecord.objects.exists()
    assert not CarModel.objects.exists()
    assert not DirectExchange.objects.exists()


def test_deletion_scrubs_snapshot_and_prevents_resurrection():
    from apps.accounts.deletion import process_deletion
    from apps.accounts.models import AccountDeletionRequest

    row = seed_client()
    user = User.objects.get()
    request = AccountDeletionRequest.objects.create(user=user)
    process_deletion(request.pk)
    store_page("client", [row])
    reconcile_catalogs()
    record = CatalogRecord.objects.get(ref=row["ref"])
    assert record.suppressed
    assert record.data == record.baseline == {}
    assert record.name == "Удалено по запросу"
    user.refresh_from_db()
    assert not user.is_active


def test_diagnostics_count_actual_bindings_without_personal_data():
    from apps.onec.services.catalogs import catalog_report

    seed_client(name="Имя не должно попасть в отчёт")
    seed_client(phone="")
    report = catalog_report()
    assert report["linked_total"]["clients"] == 1
    assert report["issues_by_reason"] == {
        "client": {"client_phone_missing_or_ambiguous": 1},
    }
    assert "Имя не должно попасть в отчёт" not in str(report)
    assert "+79001112233" not in str(report)
