from django.core.management.base import BaseCommand, CommandError

from apps.onec.services.direct import DirectError, exchange


class Command(BaseCommand):
    help = "Один цикл прямого фонового обмена с HTTP-сервисом 1С"

    def handle(self, *args, **options):
        try:
            result = exchange()
        except DirectError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(str(result))
