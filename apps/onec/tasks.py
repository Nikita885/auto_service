import logging

from celery import shared_task
from django.conf import settings

from apps.onec.services.direct import DirectError, exchange

logger = logging.getLogger(__name__)


@shared_task(name="apps.onec.tasks.direct_exchange", ignore_result=True)
def direct_exchange():
    if not settings.ONEC.get("DIRECT_URL"):
        return
    try:
        exchange()
    except DirectError:
        # Не выводить URL, ключ, персональные данные или текст сетевого исключения.
        # Следующий тик beat повторит обмен; неподтверждённые записи остаются в БД.
        logger.warning("Нет связи с HTTP-сервисом 1С; обмен будет повторён")
