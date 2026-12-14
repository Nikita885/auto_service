import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.onec.models import CatalogRecord, DirectExchange
from apps.onec.services.catalogs import reconcile_catalogs
from apps.onec.services.public_catalog import configure_initial_services


class Command(BaseCommand):
    help = "Подготовить согласованный список услуг; без --apply изменения откатываются"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--shared-client-code")

    def handle(self, *args, **options):
        try:
            with transaction.atomic():
                DirectExchange.objects.get_or_create(pk=1)
                DirectExchange.objects.select_for_update(nowait=True).get(pk=1)
                code = options["shared_client_code"]
                if code:
                    try:
                        shared = CatalogRecord.objects.select_for_update().get(
                            kind="client", code=code, is_group=False, deleted=False,
                        )
                    except (CatalogRecord.DoesNotExist, CatalogRecord.MultipleObjectsReturned):
                        raise CommandError(
                            "Код не определяет единственную карточку клиента",
                        ) from None
                    shared.is_shared = True
                    shared.clean()
                    shared.save(update_fields=["is_shared", "updated_at"])
                report = configure_initial_services()
                report["checked"] = reconcile_catalogs(
                    progress=self._progress, kinds={"client", "vehicle", "service"},
                )
                report["applied"] = options["apply"]
                if not options["apply"]:
                    transaction.set_rollback(True)
        except ValidationError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(report, ensure_ascii=False))

    def _progress(self, event):
        self.stdout.write(
            f"[check] {event['kind']}: {event['processed']}/{event['total']}",
        )
        self.stdout.flush()
