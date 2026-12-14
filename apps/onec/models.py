from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import MinValueValidator
from django.db import models

from apps.common.models import BaseModel


class OrderSnapshot(models.Model):
    """Observed revisions of a 1C order and its accounting movements."""

    booking = models.ForeignKey(
        "booking.Booking", on_delete=models.CASCADE, related_name="onec_orders",
    )
    order_ref = models.UUIDField()
    version = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)
    current = models.BooleanField(default=True)
    fingerprint = models.CharField(max_length=64)
    payload = models.JSONField(encoder=DjangoJSONEncoder)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("order_ref",), condition=models.Q(current=True), name="onec_current_order",
        )]
        indexes = [models.Index(fields=("booking", "current"))]

    def __str__(self):
        return f"{self.order_ref} · {self.version}"


class CatalogRecord(BaseModel):
    """1C identity and hierarchy, independent of website presentation."""

    class Kind(models.TextChoices):
        CLIENT = "client", "Контрагенты"
        MODEL = "model", "Модели автомобилей"
        VEHICLE = "vehicle", "Автомобили клиентов"
        SERVICE = "service", "Номенклатура услуг"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    ref = models.UUIDField()
    code = models.CharField(max_length=32, blank=True)
    name = models.CharField(max_length=200)
    full_name = models.CharField(max_length=250, blank=True)
    parent_ref = models.UUIDField(null=True, blank=True)
    is_group = models.BooleanField(default=False)
    deleted = models.BooleanField(default=False)
    available = models.BooleanField("доступен в обмене 1С", default=True, editable=False)
    suppressed = models.BooleanField(default=False, editable=False)
    is_shared = models.BooleanField(
        "общая карточка без конкретного владельца", default=False,
        help_text="Не создавать аккаунт и не выдавать связанные автомобили одному пользователю.",
    )
    version = models.CharField(max_length=64)
    data = models.JSONField(default=dict)
    baseline = models.JSONField(default=dict, editable=False)
    issue = models.CharField(max_length=80, blank=True, editable=False)
    user = models.OneToOneField(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="onec_record",
    )
    car = models.OneToOneField(
        "garage.Car", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="onec_record",
    )
    make = models.OneToOneField(
        "catalog.CarMake", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="onec_record",
    )
    model = models.OneToOneField(
        "catalog.CarModel", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="onec_record",
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "ref"], name="onec_catalog_ref")]
        indexes = [models.Index(fields=["kind", "parent_ref"])]
        verbose_name = "объект справочника 1С"
        verbose_name_plural = "справочники 1С"
        ordering = ["kind", "code"]

    def __str__(self):
        return f"{self.code} — {self.name}"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.is_shared and (self.kind != "client" or self.is_group):
            raise ValidationError({"is_shared": "Общей может быть только карточка контрагента."})
        if self.is_shared and self.user_id:
            raise ValidationError({
                "is_shared": "Карточка уже связана с аккаунтом. Сначала требуется сверка доступа.",
            })


class BookingServiceChoice(models.Model):
    """Public service cards, optionally mapped to a real 1C service reference."""

    position = models.PositiveIntegerField(
        primary_key=True, validators=[MinValueValidator(1)], editable=False,
        verbose_name="внутренний номер",
    )
    name = models.CharField("название для клиента", max_length=160, blank=True)
    sort_order = models.PositiveIntegerField("порядок", default=100)
    is_featured = models.BooleanField("основная услуга", default=True)
    is_active = models.BooleanField("показывать в приложении", default=True)
    source = models.OneToOneField(
        CatalogRecord, on_delete=models.PROTECT, null=True, blank=True,
        limit_choices_to={
            "kind": "service", "is_group": False, "deleted": False, "available": True,
        },
        verbose_name="услуга из 1С", help_text="Можно оставить пустым до сопоставления с 1С.",
    )

    class Meta:
        ordering = ["sort_order", "position"]
        constraints = [models.UniqueConstraint(
            fields=["name"], condition=~models.Q(name=""), name="unique_public_service_name",
        )]
        verbose_name = "услуга приложения"
        verbose_name_plural = "услуги приложения"

    def __str__(self):
        return self.name or str(self.source or "Новая услуга")

    def save(self, *args, **kwargs):
        from django.db import transaction
        from django.db.models import Max

        if not self.name and self.source_id:
            self.name = self.source.name
        if self.position is None:
            with transaction.atomic():
                DirectExchange.objects.get_or_create(pk=1)
                DirectExchange.objects.select_for_update().get(pk=1)
                previous = type(self).objects.aggregate(value=Max("position"))["value"] or 0
                self.position = previous + 1
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def clean(self):
        from django.core.exceptions import ValidationError

        if not self.name and self.source_id:
            self.name = self.source.name
        if not self.name:
            raise ValidationError({"name": "Укажите название услуги."})
        if self.source_id and (
            self.source.kind != "service" or self.source.is_group or self.source.deleted
            or self.source.suppressed or not self.source.available
        ):
            raise ValidationError({"source": "Выберите действующую услугу из 1С."})
        from apps.onec.services.public_catalog import validate_choice_merge

        validate_choice_merge(self)



class BookingSync(BaseModel):
    """Где запись сайта стоит в 1С и что 1С о ней уже знает.

    Состояние, а не журнал событий: 1С каждый раз получает запись целиком,
    поэтому повтор, потерянный ответ или два обмена подряд ничего не
    ломают — запись просто перезапишется тем же самым. Журнал с курсором
    терял бы события, закоммиченные не по порядку номеров.

    Версии — защита от эха. `exported_version` — `updated_at` записи,
    которую 1С подтвердила: запись правили позже — уйдёт снова.
    `request_version`/`order_version` — `ВерсияДанных` заявки и
    заказ-наряда в 1С, которые сайт уже принял: та же версия при следующем
    обмене значит «в 1С ничего не трогали», и сайт ничего не применяет.
    Без этого заявка, только что переписанная сайтом, вернулась бы как
    правка оператора и откатила бы перенос, сделанный на сайте минутой
    раньше.
    """

    booking = models.OneToOneField(
        "booking.Booking",
        on_delete=models.CASCADE,
        related_name="onec_sync",
        verbose_name="запись",
    )
    exported_version = models.DateTimeField("подтверждённая версия записи", null=True, blank=True)
    exported_at = models.DateTimeField("выгружена в 1С", null=True, blank=True)

    request_number = models.CharField("номер заявки в 1С", max_length=32, blank=True)
    request_version = models.CharField("версия заявки в 1С", max_length=64, blank=True)

    order_ref = models.UUIDField("заказ-наряд в 1С", null=True, blank=True)
    order_number = models.CharField("номер заказ-наряда", max_length=32, blank=True)
    order_state = models.CharField("состояние заказ-наряда", max_length=64, blank=True)
    order_version = models.CharField("версия заказ-наряда", max_length=64, blank=True)
    order_total = models.DecimalField(
        "сумма заказ-наряда", max_digits=10, decimal_places=2, null=True, blank=True
    )
    paid_total = models.DecimalField(
        "оплачено в 1С", max_digits=10, decimal_places=2, null=True, blank=True
    )
    receipt_number = models.CharField("номер чека ККТ", max_length=32, blank=True)
    paid_at = models.DateTimeField("оплачено", null=True, blank=True)

    last_error = models.CharField("последняя ошибка обмена", max_length=500, blank=True)
    error_at = models.DateTimeField("когда ошибка", null=True, blank=True)
    direct_attempts = models.PositiveIntegerField(default=0)
    direct_confirmed_version = models.DateTimeField(null=True, blank=True)
    direct_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        verbose_name = "запись в 1С"
        verbose_name_plural = "записи в 1С"

    def __str__(self) -> str:
        return f"{self.booking_id} → заявка {self.request_number or '—'}"


class ServiceCatalogSync(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)

    def __str__(self):
        return "Синхронизация услуг 1С"


class DirectExchange(models.Model):
    """Один фоновый обмен на базу: аренда и курсор обхода записей."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    cursor = models.UUIDField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)

    def __str__(self):
        return "Прямой обмен с 1С"


class WorkplaceOrder(BaseModel):
    """Снимок обслуживания и устойчивое состояние расчёта рабочего места 1С.

    Проведение бухгалтером не определяет выполнение работ или факт оплаты.
    Неизвестный результат оборудования сохраняется до явной сверки.
    """

    class State(models.TextChoices):
        DRAFT = "draft", "В работе"
        PREPARED = "prepared", "Расчёт подготовлен"
        ACQUIRING = "acquiring", "Ожидается ответ терминала"
        ACQUIRED = "acquired", "Оплата картой подтверждена"
        FISCALIZING = "fiscalizing", "Ожидается ответ ККТ"
        COMPLETED = "completed", "Оплачено, чек получен"
        REVIEW = "review", "Требуется сверка результата"

    booking = models.OneToOneField(
        "booking.Booking", on_delete=models.PROTECT, related_name="workplace_order"
    )
    revision = models.PositiveIntegerField(default=1)
    order_ref = models.UUIDField(null=True, blank=True)
    order_number = models.CharField(max_length=32, blank=True)
    lines = models.JSONField(default=list)
    recommendations = models.TextField(blank=True)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    points = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cash = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    card = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    state = models.CharField(max_length=16, choices=State.choices, default=State.DRAFT)
    checkout_id = models.UUIDField(null=True, blank=True, unique=True)
    bank_reference = models.CharField(max_length=128, blank=True)
    receipt = models.JSONField(default=dict)
    events = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(total__gte=0), name="onec_total_nonnegative"),
            models.CheckConstraint(
                condition=models.Q(points__gte=0), name="onec_points_nonnegative"
            ),
            models.CheckConstraint(condition=models.Q(cash__gte=0), name="onec_cash_nonnegative"),
            models.CheckConstraint(condition=models.Q(card__gte=0), name="onec_card_nonnegative"),
        ]
