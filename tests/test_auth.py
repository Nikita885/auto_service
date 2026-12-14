"""Вход по номеру телефона без пароля."""

from __future__ import annotations

import pytest
from django.urls import reverse

from apps.accounts.consent import PHONE_CONSENT_VERSION
from apps.accounts.models import OtpCode, User

pytestmark = pytest.mark.django_db


def request_otp(api, phone: str):
    return api.post(reverse("v1:accounts:otp-request"), {
        "phone": phone, "phone_consent": True, "consent_version": PHONE_CONSENT_VERSION,
    }, format="json")


def verify_otp(api, phone: str, code: str):
    return api.post(
        reverse("v1:accounts:otp-verify"), {"phone": phone, "code": code}, format="json"
    )


def get_code(api, phone: str) -> str:
    """В тестовых настройках код возвращается в ответе — SMS-шлюз не нужен."""
    response = request_otp(api, phone)
    assert response.status_code == 200, response.data
    return response.data["debug_code"]


def test_new_phone_creates_account(api):
    code = get_code(api, "+7 900 111-22-33")
    response = verify_otp(api, "+79001112233", code)

    assert response.status_code == 200
    assert response.data["is_new_user"] is True
    assert response.data["access"]
    assert User.objects.filter(phone="+79001112233").exists()


def test_code_is_not_stored_in_plain_text(api):
    code = get_code(api, "+79001112233")
    otp = OtpCode.objects.get()

    assert code not in otp.code_hash
    assert len(otp.code_hash) > 20


def test_phone_is_normalized(api):
    """8-ка, +7 и пробелы — это один человек, а не три аккаунта."""
    verify_otp(api, "+79001112233", get_code(api, "8 (900) 111-22-33"))

    OtpCode.objects.all().delete()
    verify_otp(api, "89001112233", get_code(api, "+7 900 111 22 33"))

    assert User.objects.count() == 1


def test_wrong_code_is_rejected_and_counted(api):
    get_code(api, "+79001112233")

    response = verify_otp(api, "+79001112233", "9999")

    assert response.status_code == 400
    assert response.data["error"]["code"] == "otp_invalid"
    assert OtpCode.objects.get().attempts == 1


def test_attempts_are_limited(api, settings):
    settings.OTP = {**settings.OTP, "MAX_VERIFY_ATTEMPTS": 2}
    real_code = get_code(api, "+79001112233")

    verify_otp(api, "+79001112233", "0001")
    verify_otp(api, "+79001112233", "0002")
    blocked = verify_otp(api, "+79001112233", real_code)

    assert blocked.status_code == 429
    assert blocked.data["error"]["code"] == "otp_attempts_exceeded"


@pytest.mark.django_db(transaction=True)
def test_parallel_guesses_do_not_exceed_attempt_limit(settings, monkeypatch):
    """Перебор кода параллельными запросами упирается в тот же лимит.

    Сверку кода замедляем: так все потоки гарантированно оказываются внутри
    `verify_otp` одновременно. Раньше каждый читал `attempts=0`, и неверных
    попыток проходило столько, сколько запросов успели отправить разом.
    """
    import threading
    import time as time_module

    from django.db import connection

    from apps.accounts import services
    from apps.common.exceptions import RateLimitError, ValidationError

    settings.OTP = {**settings.OTP, "MAX_VERIFY_ATTEMPTS": 3}
    services.request_otp("+79001112233")
    lock = threading.Lock()

    real_check = services.check_password
    compared: list[str] = []

    def slow_check(raw, encoded):
        with lock:
            compared.append(raw)
        time_module.sleep(0.2)
        return real_check(raw, encoded)

    monkeypatch.setattr(services, "check_password", slow_check)

    outcomes: list[str] = []

    def guess(n: int) -> None:
        try:
            services.verify_otp("+79001112233", f"{n:04d}")
            result = "ok"
        except ValidationError as exc:
            # otp_not_found — поток пришёл, когда лимит уже погасил код: это
            # отказ, а не сверка кода.
            result = "invalid" if exc.code == "otp_invalid" else "limited"
        except RateLimitError:
            result = "limited"
        except Exception as exc:  # noqa: BLE001 — в потоке исключение иначе теряется
            result = f"error: {exc!r}"
        finally:
            connection.close()
        with lock:
            outcomes.append(result)

    # Настоящий код случаен и изредка совпадёт с одной из догадок, поэтому
    # "ok" считаем вместе с "invalid": важно, сколько раз код сверяли.
    threads = [threading.Thread(target=guess, args=(9000 + n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(outcomes) == 8, outcomes
    # Главное — сколько раз код реально сверили: не больше лимита. Считать
    # по ответам нельзя: поток, пришедший после погашения кода, получает
    # «код не найден» — тот же класс ошибки, что «неверный код».
    assert len(compared) == 3, compared
    assert outcomes.count("invalid") + outcomes.count("ok") == 3, outcomes
    assert outcomes.count("limited") == 5, outcomes
    assert OtpCode.objects.get().attempts == 3


def test_resend_is_throttled_by_cooldown(api):
    get_code(api, "+79001112233")
    second = request_otp(api, "+79001112233")

    assert second.status_code == 429
    assert second.data["error"]["code"] == "otp_cooldown"
    assert "retry_after" in second.data["error"]["details"]


def test_code_is_single_use(api):
    code = get_code(api, "+79001112233")

    assert verify_otp(api, "+79001112233", code).status_code == 200
    assert verify_otp(api, "+79001112233", code).status_code == 400


def test_new_request_invalidates_previous_code(api, settings):
    settings.OTP = {**settings.OTP, "RESEND_COOLDOWN_SECONDS": 0}

    old_code = get_code(api, "+79001112233")
    new_code = get_code(api, "+79001112233")

    assert verify_otp(api, "+79001112233", old_code).status_code == 400
    assert verify_otp(api, "+79001112233", new_code).status_code == 200


def test_invalid_phone_rejected(api):
    response = request_otp(api, "12345")

    assert response.status_code == 400
    assert response.data["error"]["code"] == "phone_invalid"


def test_me_requires_token(api):
    assert api.get(reverse("v1:accounts:me")).status_code == 401


def test_profile_update(auth, client_user):
    api = auth(client_user)

    response = api.patch(
        reverse("v1:accounts:me"),
        {"full_name": "Новое Имя", "car_plate": "О001ОО77", "phone": "+70000000000"},
        format="json",
    )

    assert response.status_code == 200
    assert response.data["full_name"] == "Новое Имя"

    client_user.refresh_from_db()
    # Старое поле профиля правит основной автомобиль гаража.
    assert client_user.cars.get(is_primary=True).plate == "О001ОО77"
    assert response.json()["car_plate"] == "О001ОО77"
    assert client_user.phone == "+79001112233"  # телефон через профиль не меняется


# ------------------------------------------- приглашение вместе со входом
def _inviter():
    from apps.referral.services import tree as tree_service

    inviter = User.objects.create_user(phone="+79008887766", full_name="Друг")
    return tree_service.ensure_node(inviter)


def verify_with_invite(api, phone, code, invite):
    return api.post(
        reverse("v1:accounts:otp-verify"),
        {"phone": phone, "code": code, "invite": invite},
        format="json",
    )


def test_invite_from_link_attaches_new_client_at_login(api):
    """Ссылка или QR — и человек уже в команде пригласившего, ничего не вводя."""
    inviter = _inviter()
    code = get_code(api, "+79001112233")

    response = verify_with_invite(api, "+79001112233", code, inviter.code.lower())

    assert response.status_code == 200
    assert response.data["invite"] == {"status": "attached", "inviter_name": "Друг"}
    user = User.objects.get(phone="+79001112233")
    assert user.referral_node.sponsor_id == inviter.pk


def test_bad_invite_does_not_break_login(api):
    code = get_code(api, "+79001112233")

    response = verify_with_invite(api, "+79001112233", code, "NOPE00")

    assert response.status_code == 200
    assert response.data["access"]
    assert response.data["invite"]["status"] == "rejected"
    assert response.data["invite"]["code"] == "referral_code_not_found"


def test_invite_is_not_reapplied_to_attached_client(api, settings):
    settings.OTP = {**settings.OTP, "RESEND_COOLDOWN_SECONDS": 0}
    first = _inviter()
    verify_with_invite(api, "+79001112233", get_code(api, "+79001112233"), first.code)

    from apps.referral.services import tree as tree_service

    second = tree_service.ensure_node(User.objects.create_user(phone="+79005554433"))
    response = verify_with_invite(api, "+79001112233", get_code(api, "+79001112233"), second.code)

    assert response.data["invite"]["code"] == "referral_already_attached"
    assert User.objects.get(phone="+79001112233").referral_node.sponsor_id == first.pk


def test_login_without_invite_has_no_invite_block(api):
    code = get_code(api, "+79001112233")
    assert verify_otp(api, "+79001112233", code).data["invite"] is None
