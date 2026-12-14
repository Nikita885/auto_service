import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test.utils import override_settings
from django.utils import timezone

from apps.onec.models import DirectExchange
from apps.onec.services.catalogs import pull_catalogs
from apps.onec.services.direct import Client, DirectError


class Command(BaseCommand):
    help = "Проверка импорта справочников 1С; без --apply все изменения сайта откатываются"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--url", help="URL тестовой публикации, только для этого запуска")

    def handle(self, *args, **options):
        conf = dict(settings.ONEC)
        if options["url"]:
            conf["DIRECT_URL"] = options["url"]
        try:
            with override_settings(ONEC=conf), transaction.atomic():
                DirectExchange.objects.get_or_create(pk=1)
                state = DirectExchange.objects.select_for_update(nowait=True).get(pk=1)
                if state.lease_until and state.lease_until > timezone.now():
                    raise CommandError("Обмен записями выполняется; повторите позже")
                result = pull_catalogs(Client(), progress=self._progress)
                if not options["apply"]:
                    transaction.set_rollback(True)
        except DirectError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps({"applied": options["apply"], **result}, ensure_ascii=False))

    def _progress(self, event):
        if event["stage"] == "read":
            message = f"[read] {event['kind']}: {event['received']}"
        else:
            message = f"[check] {event['kind']}: {event['processed']}/{event['total']}"
        self.stdout.write(message)
        self.stdout.flush()
