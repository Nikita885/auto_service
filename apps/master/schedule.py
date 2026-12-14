"""API расписания: доступ только сотрудникам назначенной точки."""
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.booking.constants import ACTIVE_BOOKING_STATUSES
from apps.booking.models import Booking, PostReservation
from apps.booking.services import post_schedule, working_hours
from apps.booking.services.walk_in import point_for_master
from apps.common.exceptions import NotFoundError, ValidationError
from apps.common.permissions import IsMaster
from apps.master.serializers import MasterBookingSerializer

POINT = OpenApiParameter("service_point", OpenApiTypes.UUID, required=True)


class IntervalSerializer(serializers.Serializer):
    post_number = serializers.IntegerField(min_value=1, max_value=20)
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField()
    reason = serializers.CharField(max_length=240, required=False, default="Резерв поста")
    visit_kind = serializers.ChoiceField(choices=("scheduled", "diagnostic"), default="scheduled")
    booking = serializers.UUIDField(required=False)
    expected_version = serializers.DateTimeField(required=False)
    reservation_id = serializers.UUIDField(required=False, allow_null=True)


class ScheduleView(APIView):
    permission_classes = [IsMaster]

    @extend_schema(
        summary="Смена или неделя по постам",
        parameters=[POINT, OpenApiParameter("date", OpenApiTypes.DATE, required=True),
                    OpenApiParameter("days", OpenApiTypes.INT, enum=[1, 7])],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        point = point_for_master(request.user, request.query_params.get("service_point"))
        try:
            day = datetime.strptime(request.query_params.get("date", ""), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValidationError("Выберите день", code="bad_date") from exc
        span = serializers.ChoiceField(choices=(1, 7)).run_validation(
            request.query_params.get("days", 1),
        )
        since = point.local_datetime(day, datetime.min.time())
        until = since + timedelta(days=span)
        bookings = Booking.objects.filter(
            service_point=point, status__in=[*ACTIVE_BOOKING_STATUSES, "completed"],
            start_at__lt=until,
        ).filter(Q(end_at__gt=since) | Q(status="in_progress")).select_related(
            "service_point", "user__referral_node", "onec_sync", "car", "workplace_order",
        ).prefetch_related("items")
        rows = list(bookings.order_by("start_at"))
        closed = Booking.objects.filter(
            service_point=point, start_at__gte=since, start_at__lt=until,
        ).exclude(status__in=[*ACTIVE_BOOKING_STATUSES, "completed"]).select_related(
            "service_point", "user__referral_node", "onec_sync", "car", "workplace_order",
        ).prefetch_related("items")
        busy = post_schedule.intervals(point, since, until)
        conflicts = set()
        for index, (post, left, right, identifier) in enumerate(busy):
            for other, a, b, other_id in busy[index + 1:]:
                if (post is None or other is None or post == other) and left < b and right > a:
                    conflicts.update((str(identifier), str(other_id)))
        return Response({
            "enabled": point.split_posts, "posts_count": point.posts_count,
            "timezone": point.timezone, "slot_minutes": point.slot_minutes,
            "settings": working_hours.settings_data(point),
            "bookings": MasterBookingSerializer(rows, many=True).data,
            "exchange": MasterBookingSerializer([*rows, *closed], many=True).data,
            "paused": MasterBookingSerializer(Booking.objects.filter(
                service_point=point, status="in_progress", released_at__isnull=False,
            ).select_related("service_point", "user__referral_node", "onec_sync", "car",
                             "workplace_order")
                .prefetch_related("items").order_by("released_at"), many=True).data,
            "busy": [{"post_number": post, "start_at": left, "end_at": right,
                      "id": str(identifier)} for post, left, right, identifier in busy],
            "conflicts": sorted(conflicts),
            "overdue": [str(row.pk) for row in rows
                        if row.status == "in_progress" and not row.released_at
                        and row.end_at < timezone.now()],
            "reservations": [{"id": str(row.pk), "post_number": row.post_number,
                              "start_at": row.start_at, "end_at": row.end_at,
                              "reason": row.reason}
                             for row in PostReservation.objects.filter(
                                 service_point=point, is_active=True,
                                 start_at__lt=until, end_at__gt=since,
                             ).order_by("start_at")],
        })

    @extend_schema(
        summary="Резерв, перенос, подтверждение звонка или освобождение поста",
        description="Для звонка или освобождения передайте booking и confirm_call=true "
                    "или release=true. Для планирования — booking, post_number, start_at, "
                    "end_at и expected_version. Для резерва — service_point, post_number, "
                    "start_at, end_at и необязательную причину reason.",
        request=OpenApiTypes.OBJECT,
        responses={200: MasterBookingSerializer, 201: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        if request.data.get("confirm_call") is True:
            identifier = serializers.UUIDField().run_validation(request.data.get("booking"))
            row = post_schedule.confirm_call(request.user, identifier)
            return Response(MasterBookingSerializer(row).data)
        if request.data.get("release") is True:
            booking_id = serializers.UUIDField().run_validation(request.data.get("booking"))
            row = post_schedule.release(request.user, booking_id)
            return Response(MasterBookingSerializer(row).data)
        payload = IntervalSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        booking = data.pop("booking", None)
        if booking:
            data.pop("reason")
            row = post_schedule.plan(request.user, booking, **data)
            return Response(MasterBookingSerializer(row).data)
        data.pop("visit_kind")
        data.pop("expected_version", None)
        data.pop("reservation_id", None)
        row = post_schedule.reserve(request.user, request.data.get("service_point"), **data)
        return Response({"id": str(row.pk)}, status=201)

    @extend_schema(summary="Снять резерв поста", description="В теле — UUID service_point "
                   "и reservation.", request=OpenApiTypes.OBJECT, responses={204: None})
    @transaction.atomic
    def delete(self, request):
        identifier = serializers.UUIDField().run_validation(request.data.get("reservation"))
        point = point_for_master(request.user, request.data.get("service_point"), lock=True)
        row = PostReservation.objects.filter(pk=identifier,
                                             service_point=point, is_active=True).first()
        if not row:
            raise NotFoundError("Резерв не найден", code="reservation_missing")
        row.is_active = False
        row.save(update_fields=["is_active", "updated_at"])
        return Response(status=204)


class HoursSerializer(serializers.Serializer):
    service_point = serializers.UUIDField()
    expected_version = serializers.DateTimeField()
    opens_at = serializers.TimeField()
    closes_at = serializers.TimeField()
    workdays = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=6),
                                    min_length=1, max_length=7)
    calendar_step_minutes = serializers.ChoiceField(choices=(5, 10, 15, 30, 60))
    break_start = serializers.TimeField(allow_null=True, default=None)
    break_end = serializers.TimeField(allow_null=True, default=None)
    call_confirmation_required = serializers.BooleanField()
    calendar_colors = serializers.DictField(required=False)


class WorkshopSettingsView(APIView):
    permission_classes = [IsMaster]

    @extend_schema(parameters=[POINT], responses=OpenApiTypes.OBJECT,
                   summary="Часы, перерыв и цвета диспетчерской")
    def get(self, request):
        point = point_for_master(request.user, request.query_params.get("service_point"))
        return Response(working_hours.settings_data(point))

    @extend_schema(request=HoursSerializer, responses=OpenApiTypes.OBJECT,
                   summary="Изменить настройки точки с проверкой версии")
    def post(self, request):
        payload = HoursSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        fields = dict(payload.validated_data)
        point = working_hours.update(request.user, fields.pop("service_point"), **fields)
        return Response(working_hours.settings_data(point))
