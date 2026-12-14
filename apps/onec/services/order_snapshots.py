import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from apps.booking.models import Booking
from apps.common.exceptions import ConflictError
from apps.onec.models import OrderSnapshot


def customer_orders(booking):
    rows = getattr(booking, "current_onec_orders", None)
    if rows is None:
        rows = booking.onec_orders.filter(current=True)
    return [
        row.payload for row in rows
        if row.current and row.payload.get("state") in {"Выполнен", "Закрыт"}
        and not row.payload.get("missing") and not row.payload.get("deleted")
    ]


def visible_composition(order, *, staff=False):
    lines = []
    for line in order.get("composition", order.get("lines", [])):
        visible = {
            "name": line["name"], "kind": line.get("kind"), "unit": line.get("unit"),
            "quantity": line.get("quantity"), "price": line.get("price"),
            "amount": line.get("total"), "order_number": order.get("number"),
            "material_total": line.get("material_total"),
            "line_id": line.get("line_id"), "work_id": line.get("work_id"),
        }
        if staff:
            visible["performers"] = list(dict.fromkeys(
                item["name"] for item in line.get("performers", []) if item["name"]
            ))
        lines.append(visible)
    return lines


@transaction.atomic
def observe(booking_id, item):
    authoritative = "orders" in item
    primary = item.get("order")
    orders = item["orders"] if authoritative else [primary] if primary else []
    if not orders and not authoritative:
        return
    Booking.objects.select_for_update().get(pk=booking_id)
    current = OrderSnapshot.objects.filter(booking_id=booking_id, current=True)
    previous = {row.order_ref: row for row in current}
    for order in orders:
        order_ref = order["ref"]
        old = previous.pop(order_ref, None)
        if not authoritative and old and old.version == order["version"]:
            continue
        _replace(booking_id, order_ref, order, old)
    if authoritative:
        for ref, old in previous.items():
            _replace(booking_id, ref, {**old.payload, "missing": True}, old)


def _replace(booking_id, ref, order, old):
    order = {**order, "source": "onec"}
    if order.get("missing") or order.get("deleted"):
        order["data_status"] = "withdrawn"
    elif "composition" not in order:
        order["data_status"] = "header"
    elif not order.get("posted") or not order.get("movements"):
        order["data_status"] = "preliminary"
    else:
        order["data_status"] = "movements_received"
    payload = json.dumps(order, cls=DjangoJSONEncoder, ensure_ascii=False, sort_keys=True)
    fingerprint = hashlib.sha256(payload.encode()).hexdigest()
    if old and old.fingerprint == fingerprint:
        return
    if not old and OrderSnapshot.objects.filter(order_ref=ref).exclude(
        booking_id=booking_id,
    ).exists():
        raise ConflictError("Заказ-наряд связан с другой записью", code="onec_order_owner")
    if old:
        OrderSnapshot.objects.filter(pk=old.pk).update(current=False)
    OrderSnapshot.objects.create(
        booking_id=booking_id, order_ref=ref, version=order["version"],
        payload=json.loads(payload), fingerprint=fingerprint,
    )
