"""Financial totals from posted 1C sales movements, with explicit attribution gaps."""

from collections import defaultdict
from decimal import Decimal

from apps.onec.models import OrderSnapshot

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
UNASSIGNED = "unassigned"
LABELS = {"work": "Услуги", "material": "Материалы и товары", "unknown": "Не классифицировано"}
METRICS = ("revenue", "cost", "gross", "reward", "after_reward")


def _allocate(amount, weights):
    """Distribute signed cents with the largest-remainder method."""
    cents = int(abs(amount) * 100)
    parts = {key: cents * weight / 100 for key, weight in weights.items()}
    shares = {key: int(value) for key, value in parts.items()}
    remainder = cents - sum(shares.values())
    priority = sorted(parts, key=lambda key: (shares[key] - parts[key], key))
    for key in priority[:remainder]:
        shares[key] += 1
    sign = -CENT if amount < 0 else CENT
    return {key: value * sign for key, value in shares.items()}


def _weights(line, names):
    weights = defaultdict(Decimal)
    rewards = defaultdict(Decimal)
    for employee in (line or {}).get("performers", []):
        key = employee["ref"] or UNASSIGNED
        if employee["ref"]:
            names[key] = employee["name"] or key
        weights[key] += Decimal(employee["participation"])
        rewards[key] += Decimal(employee["amount"])
    allocated = sum(weights.values())
    if allocated > 100:
        return {UNASSIGNED: Decimal(100)}, rewards
    if allocated < 100:
        weights[UNASSIGNED] += 100 - allocated
    return weights, rewards


def _movement_rows(order, lines, movement, names, original_movement_count):
    kinds = {line["kind"] for line in lines}
    kind = ("material" if kinds and kinds <= {"stock", "material"}
            else "work" if kinds == {"work"} else None)
    line = lines[0] if len(lines) == 1 else None
    weights, rewards = _weights(line, names)
    revenue = _allocate(Decimal(movement["revenue"]), weights)
    cost = _allocate(Decimal(movement["cost"]), weights)
    # The register uses zero for both an actual zero and some uncalculated costs.
    # A stock or bundled work movement with zero cost requires reconciliation.
    bundled = line and any(
        material["kind"] == "material" and material.get("work_id")
        and "work:" + material["work_id"] == line["line_id"]
        for material in order.get("composition", [])
    )
    cost_known = Decimal(movement["cost"]) != 0 or (
        kind == "work" and line is not None and not bundled and bool(rewards)
        and all(value == 0 for value in rewards.values())
    )
    original = movement["registrar"] == order["ref"]
    keys = set(weights)
    reward_known = bool(
        original and original_movement_count == 1 and line and line.get("performers")
    )
    if reward_known and kind == "work":
        keys.update(rewards)
    for key in sorted(keys):
        sales = revenue.get(key, ZERO)
        expense = cost.get(key, ZERO) if cost_known else None
        gross = sales - expense if expense is not None else None
        yield {
            "employee": key, "kind": kind or "unknown",
            "name": line["name"] if line else "Строки по номенклатуре регистра",
            "line_id": line["line_id"] if line else None,
            "movement": movement["registrar"], "date": movement["at"][:10],
            "participation": weights.get(key, ZERO) if key != UNASSIGNED else None,
            "price": line["price"] if line else None,
            "revenue": sales, "cost": expense, "gross": gross,
            "reward": rewards.get(key, ZERO) if reward_known else None,
            # Do not deduct labor twice. Verify inclusion against the native register.
            "after_reward": gross if reward_known and kind in {"work", "material"} else None,
        }


def _totals(rows):
    return {
        metric: sum((row[metric] for row in rows), ZERO)
        if all(row[metric] is not None for row in rows) else None
        for metric in METRICS
    }


def collect(period, point=None, employee=None):
    snapshots = OrderSnapshot.objects.filter(current=True).select_related("booking__service_point")
    if point:
        snapshots = snapshots.filter(booking__service_point=point)
    date_from, date_to = period.date_from.isoformat(), period.date_to.isoformat()
    names = {UNASSIGNED: "Без распределения"}
    documents, rows, incomplete = [], [], []
    for snapshot in snapshots.order_by("booking_id", "order_ref").iterator(chunk_size=200):
        order = snapshot.payload
        if order.get("deleted") or order.get("missing"):
            continue
        source_lines = defaultdict(list)
        for line in order.get("composition", []):
            # Classify only actual movements. Never add amounts from composition.
            if line["kind"] in {"work", "stock", "material"} and line["ref"]:
                source_lines[line["ref"]].append(line)
        # A reversal may have its own registrar. Only disregard the unposted
        # document's own sales, not separate posted corrections or returns.
        movements = [m for m in order.get("movements", [])
                     if order.get("posted") or m["registrar"] != order["ref"]]
        movement_counts = defaultdict(int)
        for movement in movements:
            if movement["registrar"] == order["ref"]:
                movement_counts[movement["ref"]] += 1
        detail = []
        for movement in movements:
            if date_from <= movement["at"][:10] <= date_to:
                detail.extend(_movement_rows(
                    order, source_lines[movement["ref"]], movement, names,
                    movement_counts[movement["ref"]],
                ))
        if not movements:
            reference = order.get("completed_at") or order.get("document_at")
            reference = reference or snapshot.booking.local_start().date().isoformat()
            if date_from <= reference[:10] <= date_to:
                incomplete.append({"order": order.get("number"), "booking": snapshot.booking.code})
        detail = [row for row in detail if employee is None or row["employee"] == employee]
        if detail:
            rows.extend(detail)
            documents.append({
                "number": order.get("number"), "ref": str(snapshot.order_ref),
                "booking": snapshot.booking.code, "point": snapshot.booking.service_point.name,
                "document_at": order.get("document_at"), "completed_at": order.get("completed_at"),
                "state": order.get("state"), "posted": order.get("posted"),
                "version": snapshot.version, "received_at": snapshot.received_at,
                "composition": order.get("composition", []), "rows": detail,
                "totals": _totals(detail),
            })
    breakdown = []
    for kind in LABELS:
        category = [row for row in rows if row["kind"] == kind]
        breakdown.append({
            "label": LABELS[kind], "totals": _totals(category) if rows else dict.fromkeys(METRICS),
            "by_employee": {
                key: _totals([row for row in category if row["employee"] == key])
                if rows else dict.fromkeys(METRICS)
                for key in names if employee is None or key == employee
            },
        })
    return {
        "period": {"date_from": date_from, "date_to": date_to},
        "employees": names, "employee": employee, "point": point.name if point else None,
        "documents": documents, "incomplete": incomplete, "breakdown": breakdown,
        "totals": _totals(rows) if rows else dict.fromkeys(METRICS),
    }
