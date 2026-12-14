"""A private UI must neither use the live database nor call production providers."""
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("database", ["autoservice", "autoservice_onec_test_20261127"])
def test_preview_refuses_live_database_and_isolates_external_services(database):
    check = '''
from config.settings import catalog_preview as s
assert s.ONEC["DIRECT_URL"] == s.ONEC["API_KEY"] == ""
assert s.SMS["PROVIDER"] == "console" and not s.SMS["API_KEY"]
assert not s.SMS["ENABLED_KINDS"]
assert not s.VERIFICAHUB["API_KEY"]
assert s.ASSISTANT["PROVIDER"] == "off"
assert s.CELERY_BROKER_URL == "memory://"
assert "locmem" in s.CACHES["default"]["BACKEND"]
assert s.CHANNEL_LAYERS["default"]["BACKEND"].endswith("InMemoryChannelLayer")
assert s.BOOKING["FLAT_SERVICES"]
assert s.GARAGE["ONEC_MODELS_ONLY"]
assert not s.DEBUG
'''
    result = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True,
        env={**os.environ, "POSTGRES_DB": database}, timeout=20,
    )
    if database == "autoservice":
        assert result.returncode != 0
        assert "isolated rehearsal database" in result.stderr
    else:
        assert result.returncode == 0, result.stderr


def test_automatic_test_exchange_uses_memory_queues_and_only_test_endpoint():
    check = '''
from config.settings import catalog_exchange_test as s
assert s.ONEC["DIRECT_TEST_ONLY"] is True
assert s.ONEC["DIRECT_URL"] == "http://onec-tunnel:18080/AutoService/hs/moi-service"
assert s.SMS["PROVIDER"] == "console" and s.SMS["ENABLED_KINDS"] == []
assert s.ASSISTANT["PROVIDER"] == "off"
assert s.CELERY_BROKER_URL == "memory://"
assert "locmem" in s.CACHES["default"]["BACKEND"]
assert s.CHANNEL_LAYERS["default"]["BACKEND"].endswith("InMemoryChannelLayer")
'''
    result = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True,
        env={**os.environ, "POSTGRES_DB": "autoservice_onec_test_20261127"}, timeout=20,
    )
    assert result.returncode == 0, result.stderr
