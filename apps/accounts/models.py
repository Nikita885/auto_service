from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.accounts.constants import OtpChannel, UserRole
from apps.accounts.managers import UserManager
from apps.common.models import TimeStampedModel, UUIDModel


class User(UUIDModel, AbstractBaseUser, PermissionsMixin):
    """Пользователь системы: и клиент, и мастер, и админ.

    Логин — телефон в формате E.164. У клиента пароля нет (unusable),
    вход только по одноразовому SMS-коду. У мастера/админа пароль есть,
    чтобы можно было зайти в Django-админку.
    """

    phone = models.CharField("телефон", max_length=20, unique=True, db_index=True)
    full_name = models.CharField("имя", max_length=150, blank=True)
    role = models.CharField(
        "роль", max_length=16, choices=UserRole.choices, default=UserRole.CLIENT
    )

    # Автомобили клиента — в `garage.Car`: их бывает несколько, и записи
    # нужно знать, какой из них обслуживали.

    # Пустой список без отдельного разрешения не открывает всю сеть.
    # Клиентов это поле не касается.
    service_points = models.ManyToManyField(
        "catalog.ServicePoint",
        blank=True,
        related_name="masters",
        verbose_name="точки мастера",
        help_text="Назначьте точки или явно разрешите доступ ко всей сети ниже.",
    )
    allow_all_points = models.BooleanField(
        "все точки при пустом списке назначений", default=False,
        help_text="Только для сотрудников, которым нужен доступ ко всей сети.",
    )

    is_active = models.BooleanField("активен", default=True)
    is_staff = models.BooleanField("доступ в админку", default=False)
    date_joined = models.DateTimeField("дата регистрации", default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"
        indexes = [models.Index(fields=["role", "is_active"])]

    def __str__(self) -> str:
        return f"{self.full_name or 'Без имени'} ({self.phone})"

    @property
    def is_client(self) -> bool:
        return self.role == UserRole.CLIENT

    @property
    def is_master(self) -> bool:
        return self.role in (UserRole.MASTER, UserRole.ADMIN)

    @property
    def display_name(self) -> str:
        return self.full_name or "Клиент"

    def accessible_point_ids(self) -> list | None:
        """id точек, доступных сотруднику. None — доступны все."""
        if self.role == UserRole.ADMIN:
            return None
        ids = list(self.service_points.values_list("id", flat=True))
        return ids or (None if self.allow_all_points else [])


class AccountDeletionRequest(UUIDModel):
    """Заявка на удаление; обработка видна сотрудникам в админке."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="deletion_request")
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True, verbose_name="Результат обработки")

    class Meta:
        verbose_name = "заявка на удаление аккаунта"
        verbose_name_plural = "заявки на удаление аккаунтов"


class OtpCodeQuerySet(models.QuerySet):
    def active(self):
        return self.filter(used_at__isnull=True, expires_at__gt=timezone.now())

    def for_phone(self, phone: str):
        return self.filter(phone=phone)


class OtpCode(UUIDModel, TimeStampedModel):
    """Одноразовый код для входа по телефону.

    Сам код в базе не хранится — только хеш. Утечка дампа не должна
    давать возможность войти в чужой аккаунт.
    """

    phone = models.CharField("телефон", max_length=20, db_index=True)
    code_hash = models.CharField("хеш кода", max_length=128)
    expires_at = models.DateTimeField("действителен до")
    used_at = models.DateTimeField("использован", null=True, blank=True)
    attempts = models.PositiveSmallIntegerField("попыток ввода", default=0)
    request_ip = models.GenericIPAddressField("IP запроса", null=True, blank=True)
    channel = models.CharField(
        "канал", max_length=16, choices=OtpChannel.choices, default=OtpChannel.SMS
    )
    # Сессия у внешнего шлюза (VerificaHub): код знает только он, мы храним
    # ссылку на проверку. Пусто — код наш, его хеш в code_hash.
    provider_request_id = models.CharField("id у шлюза", max_length=64, blank=True)
    # Обратный звонок кода не имеет — секретом служит сессия, выданная
    # приложению при запросе. Без неё статус звонка мог бы опросить кто
    # угодно, знающий номер, и войти в момент, когда звонит хозяин номера.
    # Храним хеш, как и код.
    session_hash = models.CharField("хеш сессии", max_length=64, blank=True)

    objects = OtpCodeQuerySet.as_manager()

    class Meta:
        verbose_name = "код входа"
        verbose_name_plural = "коды входа"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone", "-created_at"])]

    def __str__(self) -> str:
        return f"OTP {self.phone} до {self.expires_at:%H:%M:%S}"

    @property
    def is_expired(self) -> bool:
        return self.expires_at <= timezone.now()

    @property
    def is_used(self) -> bool:
        return self.used_at is not None


class PhoneConsent(UUIDModel):
    """A requester's declaration; not proof of phone ownership."""

    phone = models.CharField(max_length=20, db_index=True)
    version = models.CharField(max_length=32)
    text = models.TextField()
    accepted_at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-accepted_at"]
