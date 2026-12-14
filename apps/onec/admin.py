from django.contrib import admin

from apps.onec.models import BookingServiceChoice, BookingSync, CatalogRecord, DirectExchange


@admin.register(BookingSync)
class BookingSyncAdmin(admin.ModelAdmin):
    list_display = (
        "booking",
        "request_number",
        "order_number",
        "order_state",
        "receipt_number",
        "exported_at",
        "last_error",
    )
    list_filter = ("order_state",)
    search_fields = ("booking__code", "request_number", "order_number", "receipt_number")
    raw_id_fields = ("booking",)
    readonly_fields = [field.name for field in BookingSync._meta.fields if field.name != "booking"]


@admin.register(DirectExchange)
class DirectExchangeAdmin(admin.ModelAdmin):
    list_display = ("id", "last_success_at", "last_error", "lease_until")
    readonly_fields = [field.name for field in DirectExchange._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CatalogRecord)
class CatalogRecordAdmin(admin.ModelAdmin):
    list_display = ("kind", "code", "name", "is_group", "deleted", "is_shared", "issue")
    list_filter = ("kind", "is_group", "deleted", "is_shared")
    search_fields = ("code", "name", "full_name")
    readonly_fields = [
        field.name for field in CatalogRecord._meta.fields if field.name != "is_shared"
    ]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BookingServiceChoice)
class BookingServiceChoiceAdmin(admin.ModelAdmin):
    list_display = ("name", "is_featured", "is_active", "sort_order", "source")
    list_editable = ("is_featured", "is_active", "sort_order")
    list_filter = ("is_featured", "is_active")
    search_fields = ("name", "source__code", "source__name")
    autocomplete_fields = ("source",)

    def save_model(self, request, obj, form, change):
        from apps.onec.services.public_catalog import publish_choice
        super().save_model(request, obj, form, change)
        publish_choice(obj)
        self.message_user(
            request,
            "Услуга выбрана. Новые позиции на точках созданы выключенными: "
            "проверьте учётную стоимость и включите их в разделе услуг.",
        )
