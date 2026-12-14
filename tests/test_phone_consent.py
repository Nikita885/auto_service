from unittest.mock import Mock, patch

import pytest
from rest_framework.test import APIRequestFactory

from apps.accounts.consent import PHONE_CONSENT_VERSION, phone_consent_text
from apps.accounts.services import OtpChallenge
from apps.accounts.views import OtpRequestView


@pytest.mark.parametrize("extra", [
    {},
    {"phone_consent": False, "consent_version": PHONE_CONSENT_VERSION},
    {"phone_consent": True, "consent_version": "old"},
    {"phone_consent": True},
])
def test_missing_or_outdated_consent_never_sends_otp(extra):
    request = APIRequestFactory().post(
        "/api/v1/auth/otp/request/", {"phone": "+79001112233", **extra}, format="json",
    )
    with patch("apps.accounts.services.request_otp") as send, patch(
        "apps.accounts.models.PhoneConsent.objects.create",
    ) as record:
        response = OtpRequestView.as_view()(request)
    assert response.status_code == 400
    send.assert_not_called()
    record.assert_not_called()


def test_consent_snapshot_saved_before_provider_call():
    from django.utils import timezone

    request = APIRequestFactory().post("/api/v1/auth/otp/request/", {
        "phone": "+79001112233", "phone_consent": True,
        "consent_version": PHONE_CONSENT_VERSION,
    }, format="json", REMOTE_ADDR="127.0.0.1")
    order = Mock()
    with patch("apps.accounts.models.PhoneConsent.objects.create") as record, patch(
        "apps.accounts.services.request_otp",
        return_value=OtpChallenge("+79001112233", timezone.now(), 60),
    ) as send:
        order.attach_mock(record, "record")
        order.attach_mock(send, "send")
        response = OtpRequestView.as_view()(request)
    assert response.status_code == 200
    assert [c[0] for c in order.mock_calls] == ["record", "send"]
    assert record.call_args.kwargs == {
        "phone": "+79001112233", "version": PHONE_CONSENT_VERSION,
        "text": phone_consent_text(), "ip": "127.0.0.1",
    }


@pytest.mark.django_db
def test_consent_is_persisted_with_server_timestamp(api):
    from django.utils import timezone

    from apps.accounts.models import PhoneConsent

    before = timezone.now()
    with patch("apps.accounts.services.request_otp", return_value=OtpChallenge(
        "+79001112233", timezone.now(), 60,
    )):
        response = api.post("/api/v1/auth/otp/request/", {
            "phone": "+79001112233", "phone_consent": True,
            "consent_version": PHONE_CONSENT_VERSION,
        }, format="json")
    assert response.status_code == 200
    receipt = PhoneConsent.objects.get()
    assert receipt.accepted_at >= before
    assert receipt.text == phone_consent_text()
    assert receipt.version == PHONE_CONSENT_VERSION


@pytest.mark.django_db
def test_old_consent_declarations_are_purged():
    from datetime import timedelta

    from django.utils import timezone

    from apps.accounts.models import PhoneConsent
    from apps.accounts.tasks import purge_expired_otp

    old = PhoneConsent.objects.create(
        phone="+79001112233", version=PHONE_CONSENT_VERSION, text=phone_consent_text(),
    )
    PhoneConsent.objects.filter(pk=old.pk).update(
        accepted_at=timezone.now() - timedelta(days=31),
    )
    recent = PhoneConsent.objects.create(
        phone="+79001112233", version=PHONE_CONSENT_VERSION, text=phone_consent_text(),
    )
    purge_expired_otp()
    assert not PhoneConsent.objects.filter(pk=old.pk).exists()
    assert PhoneConsent.objects.filter(pk=recent.pk).exists()
