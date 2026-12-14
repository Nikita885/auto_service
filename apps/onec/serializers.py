from rest_framework import serializers


class AckItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    version = serializers.CharField(max_length=64)
    request_number = serializers.CharField(max_length=32, required=False, allow_blank=True)
    request_version = serializers.CharField(max_length=64, required=False, allow_blank=True)
    error = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class AckSerializer(serializers.Serializer):
    items = AckItemSerializer(many=True, max_length=500)


class RequestStateSerializer(serializers.Serializer):
    """Заявка на ремонт, как она лежит в 1С."""

    number = serializers.CharField(max_length=32, required=False, allow_blank=True)
    version = serializers.CharField(max_length=64)
    # Местное время точки без пояса: в датах 1С пояса нет.
    start = serializers.CharField(max_length=32, required=False, allow_blank=True)
    deleted = serializers.BooleanField(default=False)


class OrderLineSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, allow_blank=True)
    total = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)


def money(**kwargs):
    return serializers.DecimalField(max_digits=15, decimal_places=2, **kwargs)


class PerformerSerializer(serializers.Serializer):
    ref = serializers.UUIDField(allow_null=True)
    name = serializers.CharField(max_length=255, allow_blank=True)
    participation = money(min_value=0, max_value=100)
    rate = money()
    accrual_type = serializers.CharField(max_length=255, allow_blank=True)
    amount = money()


class CompositionLineSerializer(serializers.Serializer):
    line_id = serializers.CharField(max_length=80)
    kind = serializers.ChoiceField(choices=("work", "stock", "material", "customer_material"))
    work_id = serializers.CharField(max_length=80, allow_blank=True, required=False)
    ref = serializers.UUIDField(allow_null=True)
    name = serializers.CharField(max_length=255, allow_blank=True)
    unit = serializers.CharField(max_length=100, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=6)
    price = money(allow_null=True)
    discount = money(allow_null=True)
    total = money(allow_null=True)
    base_before_discount = money(required=False)
    base_after_discount = money(required=False)
    material_total = money(required=False)
    performers = PerformerSerializer(many=True, max_length=100, required=False)


class LocalDateTimeField(serializers.DateTimeField):
    def enforce_timezone(self, value):
        if value.tzinfo is not None:
            raise serializers.ValidationError("Ожидается местное время без смещения")
        return value


class MovementSerializer(serializers.Serializer):
    at = LocalDateTimeField()
    registrar = serializers.UUIDField()
    ref = serializers.UUIDField(allow_null=True)
    revenue = money()
    cost = money()
    vat = money()


class OrderStateSerializer(serializers.Serializer):
    """Заказ-наряд, созданный в 1С на основании заявки."""

    ref = serializers.UUIDField()
    number = serializers.CharField(max_length=32, required=False, allow_blank=True)
    version = serializers.CharField(max_length=64)
    state = serializers.CharField(max_length=64, required=False, allow_blank=True)
    posted = serializers.BooleanField(default=False)
    deleted = serializers.BooleanField(default=False)
    total = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True,
    )
    paid_total = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    receipt_number = serializers.CharField(max_length=32, required=False, allow_blank=True)
    paid_at = serializers.CharField(max_length=32, required=False, allow_blank=True)
    lines = OrderLineSerializer(many=True, required=False, max_length=200)
    document_at = serializers.CharField(max_length=32, required=False, allow_blank=True)
    completed_at = serializers.CharField(max_length=32, required=False, allow_blank=True)
    composition = CompositionLineSerializer(many=True, required=False, max_length=1000)
    movements = MovementSerializer(many=True, required=False, max_length=1000)


class ChangeItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    request = RequestStateSerializer(required=False)
    order = OrderStateSerializer(required=False, allow_null=True)
    orders = OrderStateSerializer(required=False, many=True, max_length=50)

    def validate(self, attrs):
        if "orders" in attrs:
            refs = {order["ref"] for order in attrs["orders"]}
            primary = attrs.get("order")
            if len(refs) != len(attrs["orders"]) or (primary and primary["ref"] not in refs):
                raise serializers.ValidationError("Несогласованный список заказ-нарядов")
        return attrs


class ChangesSerializer(serializers.Serializer):
    items = ChangeItemSerializer(many=True, max_length=500)
