"""Periodic services-only pull, serialized with booking exchange."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.onec.models import DirectExchange, ServiceCatalogSync
from apps.onec.services.catalogs import pull_catalogs
from apps.onec.services.direct import Client, DirectError


def status():
    state = ServiceCatalogSync.objects.filter(pk=1).first()
    return {
        "last_success_at": state.last_success_at if state else None,
        "last_error": state.last_error if state else "",
    }


def refresh():
    ServiceCatalogSync.objects.get_or_create(pk=1)
    try:
        with transaction.atomic():
            DirectExchange.objects.get_or_create(pk=1)
            gate = DirectExchange.objects.select_for_update().get(pk=1)
            if gate.lease_until and gate.lease_until > timezone.now():
                return {"status": "busy"}
            client = Client()
            if settings.ONEC.get("DIRECT_TEST_ONLY"):
                ping = client.get("/ping")
                if ping.get("test_database") is not True or ping.get("protocol") != 2:
                    raise DirectError("Справочник услуг должен читаться из тестовой 1С")
            result = pull_catalogs(client, kinds=["service"])
            ServiceCatalogSync.objects.filter(pk=1).update(
                last_success_at=timezone.now(), last_error="",
            )
            return {"status": "ok", "received": result["received"].get("service", 0),
                    "issues": result["processed"].get("issues", 0)}
    except Exception as exc:
        message = str(exc) if isinstance(exc, DirectError) else "Не удалось обновить услуги из 1С"
        ServiceCatalogSync.objects.filter(pk=1).update(last_error=message[:500])
        raise
