"""Isolated automatic exchange, never the live website's workers or providers."""
from config.settings.base import ONEC as _source_onec
from config.settings.catalog_preview import *  # noqa: F403

ONEC = {
    **_source_onec,
    "DIRECT_URL": "http://onec-tunnel:18080/AutoService/hs/moi-service",
    "DIRECT_TIMEOUT": 30,
    "DIRECT_TEST_ONLY": True,
    "BATCH_SIZE": 10,
    "LINKED_LIMIT": 30,
}
