"""Public service names and optional, explicit 1C SKU mappings."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from apps.catalog.models import Service, ServiceCategory, ServicePoint
from apps.onec.models import BookingServiceChoice, CatalogRecord

# Only mappings explicitly confirmed against the inspected test catalog.
# A broad transmission service must not be silently mapped to just an ATF change.
INITIAL_SERVICES = (
    ("Шиномонтаж", "НФ-00000003", "Шиномонтаж"),
    ("Балансировка", None, None),
    ("Замена масла в ДВС", "НФ-00000004", "Замена масла в ДВС"),
    ("Замена масла в трансмиссии", None, None),
    ("Замена антифриза", "НФ-00000012", "Замена охлаждающей жидкости"),
    ("Замена тормозной жидкости", "НФ-00000011", "Замена тормозной жидкости"),
    ("Замена сальника", None, None),
    ("Замена подшипника", None, None),
    ("Ремонт трансмиссии", None, None),
    ("Диагностика", None, None),
    ("Замена свечей", None, None),
)


def visible_choices():
    return BookingServiceChoice.objects.filter(is_active=True).filter(
        Q(source__isnull=True) | Q(
            source__kind="service", source__deleted=False,
            source__is_group=False, source__suppressed=False, source__available=True,
        ),
    )


def unused_import(row):
    return bool(
        not row.is_active and not row.price and not row.material_price
        and not row.quantity and not row.is_limited and not row.description
        and row.sort_order == 100 and not row.show_on_landing and not row.booking_choice_id
        and not row.booking_items.exists()
    )


def validate_choice_merge(choice):
    if not choice.pk or not choice.source_id:
        return
    for row in Service.objects.filter(booking_choice=choice).select_related("category"):
        collisions = Service.objects.filter(
            category__service_point_id=row.category.service_point_id, onec_source=choice.source,
        ).exclude(pk=row.pk)
        if any(not unused_import(other) for other in collisions):
            raise ValidationError({
                "source": "На точке уже настроена отдельная позиция этой услуги 1С. "
                          "Сначала требуется сверка стоимости и истории.",
            })


@transaction.atomic
def publish_choice(choice):
    """Maintain point rows without inventing prices or enabling unpriced work."""
    choice.full_clean(exclude=["position"] if choice.position is None else None)
    source = choice.source
    for point in service_points():
        row = Service.objects.select_for_update(of=("self",)).filter(
            category__service_point=point, booking_choice=choice,
        ).first()
        if row is not None and source:
            collisions = Service.objects.select_for_update(of=("self",)).filter(
                category__service_point=point, onec_source=source,
            ).exclude(pk=row.pk)
            for other in collisions:
                if not unused_import(other):
                    raise ValidationError("Сначала требуется сверка существующей позиции 1С")
                other.delete()
        if row is None and source:
            row = Service.objects.select_for_update(of=("self",)).filter(
                category__service_point=point, onec_source=source,
            ).first()
        if row is None:
            category, _ = ServiceCategory.objects.get_or_create(
                service_point=point, name="Услуги 1С", defaults={"allow_on_site": False},
            )
        else:
            category = row.category
        if row is None:
            row = Service.objects.filter(
                category=category, name=choice.name,
                onec_source__isnull=True, booking_choice__isnull=True,
            ).first()
        if row is None:
            row = Service(category=category, price=0, is_active=False)
        row.booking_choice = choice
        row.onec_source = source
        row.name = choice.name
        row.save()


@transaction.atomic
def publish_source_service(source):
    """Every real 1C service exists in the workshop; publication is independent."""
    choice = BookingServiceChoice.objects.filter(source=source).first()
    if choice:
        publish_choice(choice)
        return
    for point in service_points():
        row = Service.objects.select_for_update(of=("self",)).filter(
            category__service_point=point, onec_source=source,
        ).first()
        if row is None:
            category, _ = ServiceCategory.objects.get_or_create(
                service_point=point, name="Услуги 1С", defaults={"allow_on_site": False},
            )
            row = Service.objects.create(
                category=category, onec_source=source, name=source.name, price=0, is_active=False,
            )
        elif row.name != source.name:
            row.name = source.name
            row.save(update_fields=["name", "updated_at"])


@transaction.atomic
def configure_initial_services():
    report = {"created": 0, "existing": 0, "mapped": [], "unmapped": []}
    for order, (name, code, expected_name) in enumerate(INITIAL_SERVICES, start=1):
        choice = BookingServiceChoice.objects.filter(name=name).first()
        if choice is None:
            source = CatalogRecord.objects.filter(
                kind="service", code=code, name=expected_name,
                is_group=False, deleted=False, suppressed=False, available=True,
            ).first() if code else None
            if source:
                choice = BookingServiceChoice.objects.filter(source=source).first()
            if choice is None:
                choice = BookingServiceChoice.objects.create(
                    name=name, sort_order=order * 10, source=source,
                )
                report["created"] += 1
            else:
                report["existing"] += 1
        else:
            report["existing"] += 1
        # Re-running setup preserves administrator choices and visibility.
        publish_choice(choice)
        report["mapped" if choice.source_id else "unmapped"].append(choice.name)
    return report


def service_points():
    rows = ServicePoint.objects.filter(is_active=True)
    point_ids = settings.ONEC.get("POINT_IDS")
    return rows.filter(pk__in=point_ids) if point_ids is not None else rows
