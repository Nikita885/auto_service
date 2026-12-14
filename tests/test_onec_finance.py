from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.booking.constants import BookingStatus
from apps.booking.serializers import BookingSerializer
from apps.onec.models import OrderSnapshot, WorkplaceOrder
from apps.onec.serializers import ChangeItemSerializer
from apps.onec.services.sync import apply_changes


def _composition(booking):
    work = str(uuid4())
    material = str(uuid4())
    order = str(uuid4())
    first, second = sorted(str(uuid4()) for _ in range(2))
    line = {"unit": "шт", "quantity": "1", "price": "900.00", "discount": "0", "total": "900.00"}
    people = [
        {"ref": ref, "name": name, "participation": "50", "rate": "40", "amount": "180",
             "accrual_type": "Сдельная оплата (% от суммы)"}
        for ref, name in [(first, "Семёнов"), (second, "Волков")]
    ]
    narad = {
        "ref": order, "version": "o1", "number": "=НФ-125", "posted": True,
        "state": "Выполнен", "total": "0.00", "document_at": "2026-12-07T10:00:00",
        "completed_at": "2026-12-08T00:00:00",
        "composition": [
            {**line, "kind": "work", "ref": work, "line_id": "work:1", "name": "Работа",
             "performers": people},
            {**line, "kind": "material", "ref": material, "line_id": "material:2",
             "work_id": "1", "name": "Материал"},
            {**line, "kind": "stock", "ref": material, "line_id": "stock:3", "name": "Товар"},
        ],
        "movements": [
            {"at": "2026-12-08T00:00:00", "registrar": order, "ref": work,
                 "revenue": "900.01", "cost": "400.01", "vat": "0"},
            {"at": "2026-12-08T23:59:59", "registrar": order, "ref": material,
                 "revenue": "300.00", "cost": "0.00", "vat": "0"},
        ],
    }
    return {"id": str(booking.pk), "request": {"version": "r1"}, "order": narad, "orders": [narad]}


def _apply(master, item):
    serializer = ChangeItemSerializer(data=item)
    assert serializer.is_valid(), serializer.errors
    return apply_changes(master, [serializer.validated_data])[0]


@pytest.mark.parametrize("posted", [False, True])
def test_external_completion_has_zero_price_and_keeps_finance_independent(
    booking, master_user, monkeypatch, posted,
):
    item = _composition(booking)
    if not posted:
        item["order"].update(posted=False, movements=[])
    monkeypatch.setattr(
        "apps.booking.services.stock.write_off",
        lambda *_: (_ for _ in ()).throw(AssertionError("warehouse write")),
    )
    monkeypatch.setattr(
        "apps.referral.services.points.credit_legs_for_booking",
        lambda *_: (_ for _ in ()).throw(AssertionError("loyalty write")),
    )
    assert _apply(master_user, item)["applied"] == ["completed"]
    assert _apply(master_user, item)["applied"] == []
    assert OrderSnapshot.objects.count() == 1
    booking.refresh_from_db()
    assert booking.status == BookingStatus.COMPLETED
    assert booking.final_price == Decimal("0.00")
    public = BookingSerializer(booking).data
    assert public["final_price"] == "0.00"
    assert public["paid_amount"] is None
    assert len(public["service_report"]["lines"]) == 3
    assert all("performers" not in line for line in public["service_report"]["lines"])
    assert not WorkplaceOrder.objects.filter(booking=booking).exists()


@pytest.mark.parametrize("state", [
    WorkplaceOrder.State.ACQUIRING, WorkplaceOrder.State.ACQUIRED,
    WorkplaceOrder.State.FISCALIZING, WorkplaceOrder.State.REVIEW,
])
def test_snapshot_survives_blocked_completion(booking, master_user, state):
    payment = WorkplaceOrder.objects.create(booking=booking, state=state)
    item = _composition(booking)
    rejected = _apply(master_user, item)
    assert rejected["error"]["code"] == "onec_checkout_pending"
    assert OrderSnapshot.objects.filter(current=True).count() == 1
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.state == state
    assert booking.status == BookingStatus.PENDING


def test_finance_dates_rights_rounding_and_reposting(booking, master_user, client_user, auth):
    item = _composition(booking)
    assert _apply(master_user, item)["ok"]
    url = reverse("v1:master:finance")
    excel_url = reverse("v1:master:finance-xlsx")
    query = {"date_from": "2026-12-08", "date_to": "2026-12-08"}
    for user in [master_user, client_user]:
        for endpoint in [url, excel_url]:
            assert auth(user).get(endpoint, query).status_code == 403
    admin = User.objects.create_superuser(phone="+79000000263")
    response = auth(admin).get(url, query)
    assert response.status_code == 200
    report = response.data
    assert report["totals"]["revenue"] == Decimal("1200.01")
    assert report["totals"]["gross"] is None
    work = report["breakdown"][0]
    assert work["totals"]["gross"] == work["totals"]["after_reward"] == Decimal("500.00")
    assert work["totals"]["reward"] == Decimal("360.00")
    assert sum(row["revenue"] for row in work["by_employee"].values()) == Decimal("900.01")
    assert sorted(row["revenue"] for row in work["by_employee"].values()) == [
        Decimal("0"), Decimal("450"), Decimal("450.01"),
    ]
    composition_url = reverse("v1:master:master-booking-order-composition", args=[booking.pk])
    staff_lines = auth(master_user).get(composition_url).data["orders"][0]["lines"]
    assert staff_lines[0]["performers"] == ["Семёнов", "Волков"]
    assert all("reward" not in line and "cost" not in line for line in staff_lines)
    assert auth(client_user).get(composition_url).status_code == 403
    employee = item["order"]["composition"][0]["performers"][0]["ref"]
    filtered = {**query, "employee": employee, "service_point": str(booking.service_point_id)}
    assert auth(admin).get(url, filtered).data["totals"]["revenue"] == Decimal("450.01")
    xlsx = auth(admin).get(excel_url, filtered)
    assert xlsx.status_code == 200
    with ZipFile(BytesIO(xlsx.content)) as archive:
        detail = ElementTree.fromstring(archive.read("xl/worksheets/sheet2.xml"))
        assert any(node.text == "450.01" for node in detail.findall(".//{*}v"))
        assert any(node.text == "=НФ-125" for node in detail.findall(".//{*}t"))
        assert detail.findall(".//{*}f") == []

    cancelled = deepcopy(item)
    cancelled["order"].update(version="o2", posted=False, movements=[])
    assert _apply(master_user, cancelled)["ok"]
    assert auth(admin).get(url, query).data["totals"]["revenue"] is None
    restored = deepcopy(item)
    restored["order"]["version"] = "o3"
    another_order = deepcopy(restored["order"])
    another_order.update(ref=str(uuid4()), number="НФ-126", posted=False, movements=[])
    restored["orders"].append(another_order)
    restored["order"]["movements"].append({
        **restored["order"]["movements"][0], "at": "2026-12-10T00:00:00",
        "registrar": str(uuid4()), "revenue": "-900.01", "cost": "-400.01",
    })
    assert _apply(master_user, restored)["ok"]
    assert auth(admin).get(url, query).data["totals"]["revenue"] == Decimal("1200.01")
    assert OrderSnapshot.objects.count() == 4
    assert OrderSnapshot.objects.filter(current=True).count() == 2
    assert auth(admin).get(url, {"date_from": "2026-12-09", "date_to": "2026-12-09"}).data[
        "totals"
    ]["revenue"] is None
    returned = auth(admin).get(url, {"date_from": "2026-12-10", "date_to": "2026-12-10"})
    assert returned.data["totals"]["revenue"] == Decimal("-900.01")
    assert returned.data["totals"]["gross"] == Decimal("-500.00")
    assert returned.data["totals"]["reward"] is None


def test_unposted_sale_is_excluded_but_separate_movement_is_retained(
    booking, master_user, auth,
):
    item = _composition(booking)
    order = item["order"]
    order["composition"].pop()  # material supplied as part of the work only
    order["movements"][1].update(cost="150.10", revenue="300.02")
    assert _apply(master_user, item)["ok"]
    client = auth(User.objects.create_superuser(phone="+79000000263"))
    url = reverse("v1:master:finance")
    period = {"date_from": "2026-12-08", "date_to": "2026-12-08"}
    report = client.get(url, period).data
    assert report["totals"]["revenue"] == Decimal("1200.03")
    assert report["breakdown"][1]["totals"]["cost"] == Decimal("150.10")
    assert report["breakdown"][1]["totals"]["reward"] is None
    order.update(posted=False, version="o2")
    assert _apply(master_user, item)["ok"]
    report = client.get(url, period).data
    assert report["totals"]["revenue"] is None
    assert report["breakdown"][0]["by_employee"]["unassigned"]["revenue"] is None
    assert len(report["incomplete"]) == 1
    order["movements"].append({
        **order["movements"][1], "registrar": str(uuid4()), "cost": "-150.10", "revenue": "-300.02",
    })
    for _ in range(2):
        assert _apply(master_user, item)["ok"]
    report = client.get(url, period).data
    assert report["totals"]["gross"] == Decimal("-149.92")
    assert OrderSnapshot.objects.filter(current=True).count() == 1
    with ZipFile(BytesIO(client.get(reverse("v1:master:finance-xlsx"), period).content)) as book:
        for sheet in ("sheet1", "sheet2"):
            xml = ElementTree.fromstring(book.read(f"xl/worksheets/{sheet}.xml"))
            assert any(n.text == "-149.92" for n in xml.findall(".//{*}v"))
