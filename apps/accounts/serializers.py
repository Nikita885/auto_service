from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.models import User


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(max_length=4096)


class AccountDeletionSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()


class AccountDeletionResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    requested_at = serializers.DateTimeField()


class OtpRequestSerializer(serializers.Serializer):
    phone_consent = serializers.BooleanField(required=True)
    consent_version = serializers.CharField(max_length=32)

    def validate_phone_consent(self, value):
        if not value:
            raise serializers.ValidationError("Необходимо согласие на обработку номера телефона.")
        return value

    def validate_consent_version(self, value):
        from apps.accounts.consent import PHONE_CONSENT_VERSION
        if value != PHONE_CONSENT_VERSION:
            raise serializers.ValidationError(
                "Обновите страницу и ознакомьтесь с актуальным согласием."
            )
        return value

    phone = serializers.CharField(max_length=20, help_text="+7 900 123-45-67")
    channel = serializers.ChoiceField(
        choices=["call", "sms"], required=False, allow_null=True, default=None,
        help_text="Не передан — звонок. sms — только когда sms_available в прошлом ответе.",
    )


class OtpRequestResponseSerializer(serializers.Serializer):
    phone = serializers.CharField()
    expires_at = serializers.DateTimeField()
    resend_after_seconds = serializers.IntegerField()
    channel = serializers.ChoiceField(
        choices=["call", "reverse_call", "sms"],
        help_text=(
            "call — позвоним, код — последние 4 цифры входящего номера; "
            "reverse_call — клиент сам звонит на number_to_call, код не нужен, "
            "статус — POST /auth/otp/call-status/ с session; sms — код в SMS"
        ),
    )
    sms_available = serializers.BooleanField(
        help_text="Следующий код можно попросить в SMS: звонки не помогли",
    )
    number_to_call = serializers.CharField(
        allow_null=True, help_text="reverse_call: номер, на который звонит клиент",
    )
    session = serializers.CharField(
        allow_null=True,
        help_text="reverse_call: секрет для опроса статуса звонка, храните до входа",
    )
    debug_code = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Только при OTP_DEBUG_EXPOSE_CODE=True. В проде не приходит.",
    )


class CallStatusSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    session = serializers.CharField(max_length=64)
    invite = serializers.CharField(max_length=16, required=False, allow_blank=True)


class CallPendingSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["pending"])


class StaffLoginSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class OtpVerifySerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    code = serializers.CharField(min_length=4, max_length=8, trim_whitespace=True)
    invite = serializers.CharField(
        max_length=16, required=False, allow_blank=True,
        help_text="Код приглашения из ссылки или QR — клиент привязывается сразу при входе.",
    )


class InviteResultSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["attached", "rejected"])
    inviter_name = serializers.CharField(required=False)
    code = serializers.CharField(required=False)
    message = serializers.CharField(required=False)


class UserSerializer(serializers.ModelSerializer):
    deletion_requested_at = serializers.SerializerMethodField()
    # Основной автомобиль строками — для сборок приложений, которые знают
    # одну машину в профиле. Новые читают список из /garage/cars/.
    car_model = serializers.SerializerMethodField()
    car_plate = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "phone",
            "full_name",
            "role",
            "car_model",
            "car_plate",
            "date_joined",
            "deletion_requested_at",
        )
        read_only_fields = ("id", "phone", "role", "date_joined")

    @extend_schema_field(serializers.DateTimeField(allow_null=True))
    def get_deletion_requested_at(self, user):
        from apps.accounts.models import AccountDeletionRequest

        return AccountDeletionRequest.objects.filter(
            user=user, processed_at__isnull=True,
        ).values_list(
            "created_at", flat=True,
        ).first()

    def _primary(self, user):
        from apps.garage.services.cars import primary_car

        # Профиль отдаётся одним объектом, и машину достаём один раз на ответ.
        cache = self.context.setdefault("_primary_car", {})
        if user.pk not in cache:
            cache[user.pk] = primary_car(user) if user.is_client else None
        return cache[user.pk]

    def get_car_model(self, user) -> str:
        car = self._primary(user)
        return car.title if car else ""

    def get_car_plate(self, user) -> str:
        car = self._primary(user)
        return car.plate if car else ""


class ProfileUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    car_model = serializers.CharField(
        max_length=120, required=False, allow_blank=True,
        help_text="Устарело: правит основной автомобиль. Новое — /garage/cars/",
    )
    car_plate = serializers.CharField(
        max_length=20, required=False, allow_blank=True,
        help_text="Устарело: правит основной автомобиль. Новое — /garage/cars/",
    )


class AuthResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    is_new_user = serializers.BooleanField()
    user = UserSerializer()
    invite = InviteResultSerializer(required=False, allow_null=True)
