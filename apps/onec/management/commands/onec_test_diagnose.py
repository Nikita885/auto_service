"""Reproduce the read side of test exchange without sending bookings."""

import json

from django.core.management.base import BaseCommand, CommandError

from apps.booking.models import Booking
from apps.onec.management.commands.onec_test_watch import prepare
from apps.onec.services.direct import Client, DirectError
from apps.onec.services.sync import _visible, actor


class Command(BaseCommand):
    help = "Диагностика тестового /states: пакет и каждый UUID отдельно, без отправки записей"

    def add_arguments(self, parser):
        parser.add_argument("--anchor-code", default="UXUEHP")
        parser.add_argument("--booking", nargs="+", required=True, metavar="КОД")
        parser.add_argument("--details", action="store_true")

    def handle(self, *args, **options):
        try:
            prepare(options["anchor_code"])
            client = Client()
            ping = client.get("/ping")
        except DirectError as exc:
            raise CommandError(str(exc)) from None
        codes = sorted({code.upper() for code in options["booking"]})
        if len(codes) > 20:
            raise CommandError("Выберите до 20 записей")
        rows = list(_visible(actor()).filter(code__in=codes).only("code", "id").order_by("code"))
        if len(rows) != len(codes):
            raise CommandError("Часть записей не входит в область тестового обмена")
        self.emit({key: ping.get(key) for key in (
            "protocol", "test_database", "post_scheduling", "order_details",
        )})
        if options["details"] and ping.get("order_details") != 1:
            raise CommandError("Установленное расширение не сообщает о поддержке состава")
        self.probe(client, rows, options["details"])
        if len(rows) > 1:
            for row in rows:
                self.probe(client, [row], options["details"])

    def probe(self, client, rows: list[Booking], details):
        codes = {str(row.pk): row.code for row in rows}
        query = {"ids": list(codes)}
        if details:
            query["order_details"] = True
        try:
            result = client.post("/states", query)
        except DirectError as exc:
            self.emit({"codes": list(codes.values()), "error": str(exc)})
            return
        self.emit({
            "codes": list(codes.values()),
            "result": [
                {"code": codes.get(row["id"]), "request": bool(row.get("request")),
                 "orders": len(row.get("orders", [])) if details else int(bool(row.get("order")))}
                for row in result["items"] if row.get("id") in codes
            ],
        })

    def emit(self, record):
        self.stdout.write(json.dumps(record, ensure_ascii=False))
