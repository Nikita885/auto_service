"""Validated 1C catalog snapshots and conservative projections into app models.

1C refs, codes, folders and full names are retained. No tokens are issued and
no customer is notified during import. Conflicting identities are quarantined.
"""
import re
import uuid
from collections import Counter

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import User
from apps.catalog.models import CarMake, CarModel, Service
from apps.common.exceptions import DomainError
from apps.common.phone import normalize_phone
from apps.garage.models import Car
from apps.garage.services.cars import normalize_plate, normalize_vin
from apps.onec.models import CatalogRecord
from apps.onec.services.direct import DirectError


class ClientData(serializers.Serializer):
    phone = serializers.CharField(max_length=100, allow_blank=True, default="")
    is_person = serializers.BooleanField(default=False)
    inactive = serializers.BooleanField(default=False)


class VehicleData(serializers.Serializer):
    owner = serializers.UUIDField(allow_null=True, default=None)
    model = serializers.UUIDField(allow_null=True, default=None)
    vin = serializers.CharField(max_length=100, allow_blank=True, default="")
    plate = serializers.CharField(max_length=100, allow_blank=True, default="")
    year = serializers.IntegerField(min_value=1900, max_value=2100, allow_null=True, default=None)
    mileage = serializers.IntegerField(min_value=0, allow_null=True, default=None)


class ServiceData(serializers.Serializer):
    service_kind = serializers.ChoiceField(choices=["service", "work", "group"])


class RecordSerializer(serializers.Serializer):
    ref = serializers.UUIDField()
    version = serializers.CharField(max_length=64)
    code = serializers.CharField(max_length=32, allow_blank=True)
    name = serializers.CharField(max_length=200)
    full_name = serializers.CharField(max_length=250, allow_blank=True, default="")
    parent_ref = serializers.UUIDField(allow_null=True, default=None)
    is_group = serializers.BooleanField()
    deleted = serializers.BooleanField()
    data = serializers.DictField(default=dict)


class CatalogConflict(Exception):
    pass


def _json_data(kind, value, is_group):
    schema = {"client": ClientData, "vehicle": VehicleData, "service": ServiceData}.get(kind)
    if is_group or schema is None:
        return {}
    checked = schema(data=value)
    checked.is_valid(raise_exception=True)
    return {
        key: str(value) if key in {"owner", "model"} and value else value
        for key, value in checked.validated_data.items()
    }


@transaction.atomic
def store_page(kind, items):
    """Validate a whole page before writing any of it; no implicit deletions."""
    if kind not in CatalogRecord.Kind.values or not isinstance(items, list) or len(items) > 100:
        raise DirectError("Некорректная страница справочника 1С")
    checked = RecordSerializer(data=items, many=True)
    try:
        checked.is_valid(raise_exception=True)
        rows = checked.validated_data
        if len({row["ref"] for row in rows}) != len(rows):
            raise serializers.ValidationError("duplicate")
        for row in rows:
            if row["ref"] == row["parent_ref"]:
                raise serializers.ValidationError("self_parent")
            row["data"] = _json_data(kind, row["data"], row["is_group"])
    except serializers.ValidationError:
        raise DirectError("Ответ справочника 1С не соответствует протоколу") from None
    for row in rows:
        ref = row.pop("ref")
        if kind in {"service", "vehicle"}:
            row["available"] = True
        if CatalogRecord.objects.filter(kind=kind, ref=ref, suppressed=True).exists():
            continue
        CatalogRecord.objects.update_or_create(kind=kind, ref=ref, defaults=row)
    return len(rows)


def _merge(obj, incoming, baseline):
    for field, value in incoming.items():
        current = getattr(obj, field)
        # Never overwrite an independently edited local field, even on a rescan.
        if baseline and current != baseline.get(field) and current != value:
            raise CatalogConflict("local_changes_pending")
        setattr(obj, field, value)
    obj.save()
    return incoming


def _root(record):
    seen = {record.ref}
    parent = record.parent_ref
    result = record
    while parent:
        if parent in seen or len(seen) > 32:
            raise CatalogConflict("invalid_model_hierarchy")
        seen.add(parent)
        result = CatalogRecord.objects.filter(kind="model", ref=parent).first()
        if result is None or not result.is_group:
            raise CatalogConflict("model_parent_missing")
        if result.deleted:
            raise CatalogConflict("model_parent_deleted")
        parent = result.parent_ref
    if not result.is_group:
        raise CatalogConflict("model_brand_missing")
    return result


def _project_model(record):
    if record.is_group:
        if record.deleted:
            if record.make_id:
                CarMake.objects.filter(pk=record.make_id).update(is_active=False)
                record.baseline = {**record.baseline, "is_active": False}
            return
        if record.parent_ref:
            return
        make = record.make or CarMake.objects.get_or_create(name=record.name)[0]
        if CatalogRecord.objects.filter(make=make).exclude(pk=record.pk).exists():
            raise CatalogConflict("duplicate_make_identity")
        _merge(make, {"name": record.name, "is_active": True}, record.baseline)
        record.make = make
        record.baseline = {"name": make.name, "is_active": True}
        return
    if record.deleted:
        if record.model_id:
            CarModel.objects.filter(pk=record.model_id).update(is_active=False)
            record.baseline = {**record.baseline, "is_active": False}
        return
    try:
        root = _root(record)
    except CatalogConflict as exc:
        if str(exc) != "model_parent_deleted":
            raise
        if record.model_id:
            CarModel.objects.filter(pk=record.model_id).update(is_active=False)
            record.baseline = {**record.baseline, "is_active": False}
        return
    if not root.make_id:
        raise CatalogConflict("model_brand_not_projected")
    model = record.model
    if model is None:
        model, _ = CarModel.objects.get_or_create(make=root.make, name=record.name)
        if CatalogRecord.objects.filter(model=model).exclude(pk=record.pk).exists():
            raise CatalogConflict("duplicate_model_identity")
    incoming = {
        "name": record.name, "full_name": record.full_name or record.name,
        "is_active": not record.deleted, "make_id": root.make_id,
    }
    # JSON stores FK UUIDs as strings; compare them consistently.
    baseline = dict(record.baseline)
    if baseline.get("make_id"):
        baseline["make_id"] = uuid.UUID(baseline["make_id"])
    _merge(model, incoming, baseline)
    record.model = model
    record.baseline = {**incoming, "make_id": str(root.make_id)}


def _project_client(record):
    if record.is_shared:
        raise CatalogConflict("shared_client_requires_real_owners")
    if record.is_group or record.deleted or not record.data.get("is_person"):
        return
    if record.data.get("inactive"):
        raise CatalogConflict("client_inactive_in_1c")
    try:
        phone = normalize_phone(record.data.get("phone", ""))
    except DomainError:
        raise CatalogConflict("client_phone_missing_or_ambiguous") from None
    user = record.user
    if len(record.full_name or record.name) > 150:
        raise CatalogConflict("client_name_exceeds_app_limit")
    if user and phone != user.phone:
        # Changing an account's login can expose another person's history.
        raise CatalogConflict("client_phone_changed_review_required")
    if user is None:
        user = User.objects.filter(phone=phone).first()
        if user and (
            not user.is_client or user.is_staff or user.is_superuser or not user.is_active
        ):
            raise CatalogConflict("client_phone_belongs_to_protected_account")
        if user and CatalogRecord.objects.filter(user=user).exclude(pk=record.pk).exists():
            raise CatalogConflict("duplicate_client_phone")
        name = record.full_name or record.name
        if user and user.full_name and user.full_name != name:
            raise CatalogConflict("existing_client_name_requires_review")
        if user is None:
            user = User.objects.create_user(phone=phone, full_name=name)
    incoming = {"full_name": record.full_name or record.name}
    record.baseline = _merge(user, incoming, record.baseline)
    record.user = user


def _project_vehicle(record):
    if record.is_group:
        return
    if record.deleted:
        if record.car_id:
            Car.objects.filter(pk=record.car_id, archived_at__isnull=True).update(
                archived_at=timezone.now(),
            )
        return
    if not record.available:
        return
    owner = CatalogRecord.objects.filter(kind="client", ref=record.data.get("owner")).first()
    if owner is None or not owner.user_id or owner.is_shared or owner.issue or owner.deleted:
        raise CatalogConflict("vehicle_owner_unresolved")
    if record.car_id and record.car.user_id != owner.user_id:
        raise CatalogConflict("vehicle_owner_changed_review_required")
    model_record = CatalogRecord.objects.filter(
        kind="model", ref=record.data.get("model"), model__isnull=False,
    ).select_related("model").first()
    if model_record is None or model_record.deleted or model_record.issue:
        raise CatalogConflict("vehicle_model_unresolved")
    car = record.car
    vin = normalize_vin(record.data.get("vin", ""))
    if len(re.sub(r"[\s\-]", "", record.data.get("plate", ""))) > 16:
        raise CatalogConflict("vehicle_plate_exceeds_app_limit")
    plate = normalize_plate(record.data.get("plate", ""))
    if car is None and (vin or plate):
        identity = Q(vin=vin) if vin else Q(plate=plate)
        if vin and plate:
            identity |= Q(plate=plate)
        matches = list(Car.objects.active().filter(identity, user_id=owner.user_id)[:2])
        if len(matches) > 1:
            raise CatalogConflict("duplicate_vehicle_identity")
        if matches:
            car = matches[0]
            verified_vin = bool(vin and car.vin == vin)
            if car.vin and not verified_vin:
                raise CatalogConflict("vehicle_vin_requires_review")
            if (car.model_id and car.model_id != model_record.model_id) or (
                not verified_vin and car.model_id is None
            ):
                raise CatalogConflict("vehicle_model_requires_review")
            if CatalogRecord.objects.filter(car=car).exclude(pk=record.pk).exists():
                raise CatalogConflict("vehicle_already_linked")
    if car is None:
        User.objects.select_for_update().get(pk=owner.user_id)
        car = Car(user_id=owner.user_id)
        car.is_primary = not Car.objects.filter(
            user_id=owner.user_id, archived_at__isnull=True, is_primary=True,
        ).exists()
    elif car.archived_at is not None:
        raise CatalogConflict("vehicle_archived_locally_review_required")
    model = model_record.model
    if len(str(model)) > 120:
        raise CatalogConflict("vehicle_title_exceeds_app_limit")
    incoming = {
        "title": str(model), "plate": plate, "vin": vin,
        "year": record.data.get("year"), "mileage": record.data.get("mileage"),
    }
    record.baseline = _merge(car, incoming, record.baseline)
    car.make_id, car.model_id = model.make_id, model.pk
    car.save(update_fields=["make", "model", "updated_at"])
    record.car = car


def _project_service(record):
    if record.deleted or record.is_group or not record.available:
        Service.objects.filter(onec_source=record).update(is_active=False)
        return
    if len(record.name) > 160:
        raise CatalogConflict("service_name_exceeds_app_limit")
    from apps.onec.services.public_catalog import publish_source_service

    publish_source_service(record)


def reconcile_catalogs(progress=None, kinds=None):
    counts = Counter()
    projectors = {
        "model": _project_model, "client": _project_client,
        "vehicle": _project_vehicle, "service": _project_service,
    }
    for kind, projector in projectors.items():
        if kinds is not None and kind not in kinds:
            continue
        rows = CatalogRecord.objects.filter(kind=kind, suppressed=False).order_by(
            "-is_group", "code", "ref",
        )
        total = rows.count()
        for index, identifier in enumerate(
            rows.values_list("pk", flat=True).iterator(chunk_size=200), start=1,
        ):
            try:
                with transaction.atomic():
                    record = CatalogRecord.objects.select_for_update().get(pk=identifier)
                    projector(record)
                    record.issue = ""
                    record.save()
                counts[kind] += 1
            except (CatalogConflict, DomainError, IntegrityError) as exc:
                issue = (
                    str(exc) if isinstance(exc, CatalogConflict) else "projection_requires_review"
                )
                CatalogRecord.objects.filter(pk=identifier).update(issue=issue)
                counts["issues"] += 1
            if progress and (index == 1 or index % 250 == 0 or index == total):
                progress({"stage": "project", "kind": kind, "processed": index, "total": total})
    return dict(counts)


def catalog_report():
    """Counts and reason codes only; never include phones, names, VINs or refs."""
    active = CatalogRecord.objects.filter(suppressed=False)
    issues = {}
    for row in active.exclude(issue="").values("kind", "issue").annotate(total=Count("pk")):
        issues.setdefault(row["kind"], {})[row["issue"]] = row["total"]
    linked = active.aggregate(
        clients=Count("user"), vehicles=Count("car"), makes=Count("make"), models=Count("model"),
    )
    return {"linked_total": linked, "issues_by_reason": issues}


@transaction.atomic
def pull_catalogs(client, progress=None, kinds=None):
    """Bounded complete scans. Only explicit deletion marks deactivate objects."""
    total = Counter()
    selected = list(CatalogRecord.Kind.values) if kinds is None else list(kinds)
    if not selected or any(kind not in CatalogRecord.Kind.values for kind in selected):
        raise DirectError("Неизвестный вид справочника")
    for kind in selected:
        cursor = ""
        seen = set()
        current_refs = set()
        for page in range(1, 1001):
            response = client.post("/catalogs", {"kind": kind, "cursor": cursor, "limit": 100})
            if response.get("kind") != kind or not isinstance(response.get("more"), bool):
                raise DirectError("Некорректная страница справочника 1С")
            items = response.get("items")
            total[kind] += store_page(kind, items)
            if kind in {"service", "vehicle"}:
                current_refs.update(uuid.UUID(str(item["ref"])) for item in items)
            if progress and (page == 1 or page % 10 == 0 or not response["more"]):
                progress({"stage": "read", "kind": kind, "received": total[kind]})
            if not response["more"]:
                break
            next_cursor = response.get("cursor")
            if not items or next_cursor != str(items[-1].get("ref")) or next_cursor in seen:
                raise DirectError("Некорректный курсор справочника 1С")
            seen.add(next_cursor)
            cursor = next_cursor
        else:
            raise DirectError("Превышен предел размера справочника 1С")
        if kind in {"service", "vehicle"}:
            CatalogRecord.objects.filter(kind=kind).exclude(ref__in=current_refs).update(
                available=False,
            )
    processed = reconcile_catalogs(progress=progress, kinds=set(selected))
    return {"received": dict(total), "processed": processed, **catalog_report()}
