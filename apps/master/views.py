"""API для приложения мастера (вторая версия клиента).

Отдельное приложение, а не флаг в клиентском API: у мастера другой набор
полей (видит телефон и машину чужого человека) и другие права. Смешивать
их в одном сериализаторе — верный способ однажды отдать клиенту чужие
персональные данные.
"""

from __future__ import annotations

import zoneinfo
from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.booking.constants import BookingStatus
from apps.booking.models import Booking, BookingDraft
from apps.booking.services import booking as booking_service
from apps.booking.services import calls as calls_service
from apps.booking.services import slots as slots_service
from apps.booking.services import stock as stock_service
from apps.booking.services import walk_in as walk_in_service
from apps.catalog.models import ServicePoint
from apps.catalog.serializers import SlotSerializer
from apps.catalog.services import oils as oils_service
from apps.catalog.services import services as services_service
from apps.common.exceptions import NotFoundError, ValidationError
from apps.common.permissions import IsAdmin, IsMaster
from apps.garage.services.cars import normalize_plate
from apps.master import metrics
from apps.master.serializers import (
    CallCreateSerializer,
    CallQueueItemSerializer,
    CallSerializer,
    ClientCallCreateSerializer,
    ClientCardSerializer,
    ClientLookupSerializer,
    ClientSearchItemSerializer,
    DaySummarySerializer,
    LiveDraftSerializer,
    MasterAvailableOilSerializer,
    MasterAvailableServiceSerializer,
    MasterBookingCreateSerializer,
    MasterBookingDetailSerializer,
    MasterBookingEditSerializer,
    MasterBookingSerializer,
    MasterCancelSerializer,
    MasterCatalogSerializer,
    MasterCategoryUpdateSerializer,
    MasterCompleteSerializer,
    MasterOilCreateSerializer,
    MasterOilSerializer,
    MasterServiceCatalogSerializer,
    MasterServiceCategorySerializer,
    MasterServiceCreateSerializer,
    MasterServiceSerializer,
    MasterSetOilSerializer,
    MasterSetServiceSerializer,
    MetricsSerializer,
    NoShowSerializer,
    OilStockRowSerializer,
    PointsQuoteSerializer,
)
from apps.master.services import clients as clients_service
from apps.referral.services import points as referral_points

#: id в пути — UUID. У ViewSet без queryset генератор схемы его не выводит
#: и пишет «string», а клиенту полезно знать формат заранее.
_UUID_ID = OpenApiParameter("id", OpenApiTypes.UUID, OpenApiParameter.PATH)


def _parse_date(raw: str):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValidationError(
            "Дата должна быть в формате YYYY-MM-DD", code="bad_date"
        ) from exc


def _resolve_tz(request) -> zoneinfo.ZoneInfo:
    """Часовой пояс, в котором считаем «сутки».

    Если запрос про конкретную точку — берём её пояс. Иначе общий
    рабочий пояс сети: для двух адресов в одном городе это одно и то же,
    но при выходе в другой регион правило останется корректным.
    """
    point_id = request.query_params.get("service_point")
    if point_id:
        point = ServicePoint.objects.filter(pk=point_id).only("timezone").first()
        if point is not None:
            return point.tz
    return zoneinfo.ZoneInfo(settings.BUSINESS_TIMEZONE)


def _day_bounds(day, tz):
    """Границы локальных суток в UTC."""
    start = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    return start, start + timedelta(days=1)


@extend_schema(tags=["Мастер"])
class MasterBookingViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    @action(detail=True, methods=["get"], url_path="order-composition")
    def order_composition(self, request, pk=None):
        from apps.onec.services.order_snapshots import visible_composition

        booking = self.get_object()
        orders = []
        for snapshot in booking.onec_orders.filter(current=True).order_by("order_ref"):
            order = snapshot.payload
            if not order.get("missing"):
                orders.append({
                    "number": order.get("number"), "state": order.get("state"),
                    "total": order.get("total"), "posted": order.get("posted"),
                    "deleted": order.get("deleted"),
                    "lines": visible_composition(order, staff=True),
                })
        return Response({"orders": orders})

    permission_classes = [IsMaster]

    def get_serializer_class(self):
        if self.action == "retrieve":
            return MasterBookingDetailSerializer
        return MasterBookingSerializer

    queryset = Booking.objects.none()  # для генерации схемы

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset
        # Узел рефералки — тем же JOIN: баллы клиента видны в строке смены,
        # и запрос на каждую строку списка здесь недопустим.
        qs = Booking.objects.select_related(
            "service_point", "service_category", "user__referral_node", "onec_sync", "car",
            "workplace_order",
        ).prefetch_related("items")

        # Мастер видит только свои точки; у админа ограничения нет.
        allowed = self.request.user.accessible_point_ids()
        if allowed is not None:
            qs = qs.filter(service_point_id__in=allowed)

        params = self.request.query_params

        if point_id := params.get("service_point"):
            qs = qs.filter(service_point_id=point_id)

        if status_filter := params.get("status"):
            qs = qs.filter(status__in=status_filter.split(","))

        if raw_date := params.get("date"):
            since, until = _day_bounds(_parse_date(raw_date), _resolve_tz(self.request))
            qs = qs.filter(start_at__gte=since, start_at__lt=until)

        if params.get("scope") == "today":
            now = timezone.now()
            qs = qs.filter(
                start_at__gte=now - timedelta(hours=12),
                start_at__lte=now + timedelta(hours=36),
            )

        if search := params.get("search"):
            qs = qs.filter(
                Q(code__icontains=search)
                | Q(client_name__icontains=search)
                | Q(client_phone__icontains=search)
                | Q(service_title__icontains=search)
                | Q(car_plate__icontains=search)
                # «a123» латиницей найдёт «А123ВС»: номера в записи
                # приведены к кириллице (garage.normalize_plate).
                | Q(car_plate__icontains=normalize_plate(search))
            )

        if self.action in ("retrieve", "edit"):
            qs = qs.prefetch_related("status_logs__actor")

        return qs.order_by("start_at")

    @extend_schema(
        parameters=[
            OpenApiParameter("date", str, description="YYYY-MM-DD — записи за день"),
            OpenApiParameter("status", str, description="Через запятую: pending,in_progress"),
            OpenApiParameter("service_point", str, description="UUID точки"),
            OpenApiParameter("search", str, description="Код, имя, телефон или госномер"),
            OpenApiParameter("scope", str, description="today — ближайшие сутки"),
        ],
        summary="Список записей",
    )
    def list(self, request: Request, *args, **kwargs) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(
        request=MasterBookingCreateSerializer,
        responses={201: MasterBookingDetailSerializer},
        summary="Записать клиента",
        description=(
            "Мастер записывает клиента, который позвонил или приехал без записи. "
            "Проверки те же, что у записи из приложения, кроме минимального "
            "запаса до начала: можно записать и в слот, который уже идёт. "
            "Нет аккаунта с таким номером — он заводится, клиент потом входит "
            "в приложение по этому номеру и видит запись. Клиенту уходит то же "
            "SMS, что и при записи из приложения."
        ),
    )
    def create(self, request: Request) -> Response:
        payload = MasterBookingCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        booking = walk_in_service.book(
            request.user,
            phone=data["phone"],
            full_name=data["full_name"],
            car_model=data["car_model"],
            car_plate=data["car_plate"],
            car_id=data["car_id"],
            car_model_id=data["car_model_id"],
            service_point_id=data["service_point"],
            service_id=data["service"],
            oil_id=data["oil"],
            start_at=data["start_at"],
            comment=data["comment"],
            post_number=data["post_number"],
            duration_minutes=data["duration_minutes"],
            visit_kind=data["visit_kind"],
            reservation_id=data["reservation_id"],
        )
        booking = self.get_queryset().get(pk=booking.pk)
        return Response(
            MasterBookingDetailSerializer(booking).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(
        request=MasterCancelSerializer,
        responses={200: MasterBookingSerializer},
        summary="Отменить запись",
        description=(
            "Причина обязательна — она уходит клиенту в SMS. "
            "Уведомление отправляется автоматически."
        ),
    )
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk=None) -> Response:
        payload = MasterCancelSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        booking = booking_service.cancel_by_master(
            request.user, pk, reason=payload.validated_data["reason"]
        )
        return Response(MasterBookingSerializer(booking).data)

    @extend_schema(responses={200: MasterBookingSerializer}, summary="Взять в работу")
    @action(detail=True, methods=["post"])
    def start(self, request: Request, pk=None) -> Response:
        booking = booking_service.start_work(request.user, pk)
        return Response(MasterBookingSerializer(booking).data)

    @extend_schema(
        request=MasterCompleteSerializer,
        responses={200: MasterBookingSerializer},
        summary="Работы выполнены",
        description=(
            "Расчёт одной транзакцией: итог, если мастер его поправил "
            "(final_price, reason), списание баллов по желанию клиента "
            "(не больше потолка от итога), списание канистры со склада и "
            "баллы в плечи вышестоящих клиента."
        ),
    )
    @action(detail=True, methods=["post"])
    def complete(self, request: Request, pk=None) -> Response:
        payload = MasterCompleteSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        data = payload.validated_data
        booking = booking_service.complete(
            request.user, pk, points=data["points"],
            final_price=data["final_price"], reason=data["reason"],
            service_id=data["service"], oil_id=data["oil"],
        )
        return Response(MasterBookingSerializer(booking).data)

    @extend_schema(
        request=MasterBookingEditSerializer,
        responses={200: MasterBookingDetailSerializer},
        summary="Поправить запись",
        description=(
            "После звонка: услуга (в той же категории или другой), время (только "
            "у записи в ожидании, слот проверяется как при переносе), машина, "
            "комментарий. Чего нет в запросе — не меняется. Цены и позиции "
            "пересчитываются по новой услуге, в историю ложится одна строка с "
            "тем, кто поправил. Клиенту SMS не уходит."
        ),
    )
    @action(detail=True, methods=["post"])
    def edit(self, request: Request, pk=None) -> Response:
        payload = MasterBookingEditSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        booking = booking_service.edit_by_master(
            request.user, pk,
            service_id=data.get("service"), start_at=data.get("start_at"),
            car_id=data.get("car_id"), car_model=data.get("car_model"),
            car_plate=data.get("car_plate"), comment=data.get("comment"),
            car_vin=data.get("car_vin"), car_mileage=data.get("car_mileage"),
            expected_version=data.get("expected_version"),
            start_local=data.get("start_local"),
        )
        return Response(MasterBookingDetailSerializer(self.get_queryset().get(pk=booking.pk)).data)

    @extend_schema(
        request=MasterSetServiceSerializer,
        responses={200: MasterBookingSerializer},
        summary="Выбрать услугу",
        description=(
            "Клиент просил подобрать услугу на месте: мастер перезвонил и выбрал "
            "её вместе с клиентом. Проверяется доступность на точке, цены записи "
            "ставятся по услуге, запись уходит из очереди звонков."
        ),
    )
    @action(detail=True, methods=["post"], url_path="set-service")
    def set_service(self, request: Request, pk=None) -> Response:
        payload = MasterSetServiceSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        booking = booking_service.set_service(
            request.user, pk, payload.validated_data["service"]
        )
        return Response(MasterBookingSerializer(booking).data)

    @extend_schema(
        request=MasterSetOilSerializer,
        responses={200: MasterBookingSerializer},
        summary="Выбрать масло (устарело)",
        description=(
            "**Устарело.** Берите `set-service`. Ручка остаётся рабочей, пока "
            "обновляются панели: масло ищется среди услуг точки."
        ),
        deprecated=True,
    )
    @action(detail=True, methods=["post"], url_path="set-oil")
    def set_oil(self, request: Request, pk=None) -> Response:
        payload = MasterSetOilSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        booking = booking_service.set_oil(request.user, pk, payload.validated_data["oil"])
        return Response(MasterBookingSerializer(booking).data)

    @extend_schema(
        responses={200: PointsQuoteSerializer},
        summary="Баллы клиента для расчёта",
        description="Баланс клиента и сколько из него можно списать в этот чек.",
    )
    @action(detail=True, methods=["get"])
    def points(self, request: Request, pk=None) -> Response:
        booking = booking_service.get_for_master(request.user, pk)
        return Response(PointsQuoteSerializer(referral_points.spend_quote(booking)).data)

    @extend_schema(
        methods=["GET"],
        responses={200: CallSerializer(many=True)},
        summary="Журнал звонков по записи",
    )
    @extend_schema(
        methods=["POST"],
        request=CallCreateSerializer,
        responses={201: CallSerializer},
        summary="Отметить звонок по записи",
        description=(
            "Дозвонился, не дозвонился или «перезвонить в …» (`callback_at`). "
            "Мастерам точки уходит сигнал `call.logged`, очередь «Кому "
            "позвонить» у всех меняется сразу. Повторное такое же нажатие в "
            "течение 10 секунд возвращает тот же звонок."
        ),
    )
    @action(detail=True, methods=["get", "post"])
    def calls(self, request: Request, pk=None) -> Response:
        if request.method == "GET":
            journal = calls_service.booking_journal(request.user, pk)
            return Response(CallSerializer(journal, many=True).data)
        payload = CallCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        call = calls_service.log_call(request.user, booking_id=pk, **payload.validated_data)
        return Response(CallSerializer(call).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=NoShowSerializer,
        responses={200: MasterBookingSerializer},
        summary="Клиент не приехал",
    )
    @action(detail=True, methods=["post"], url_path="no-show")
    def no_show(self, request: Request, pk=None) -> Response:
        payload = NoShowSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        booking = booking_service.mark_no_show(
            request.user, pk, reason=payload.validated_data.get("reason", "")
        )
        return Response(MasterBookingSerializer(booking).data)

    @extend_schema(
        parameters=[OpenApiParameter("date", str, description="YYYY-MM-DD")],
        responses={200: DaySummarySerializer},
        summary="Сводка за день",
    )
    @action(detail=False, methods=["get"])
    def summary(self, request: Request) -> Response:
        raw_date = request.query_params.get("date")
        tz = _resolve_tz(request)
        day = _parse_date(raw_date) if raw_date else timezone.now().astimezone(tz).date()

        since, until = _day_bounds(day, tz)
        qs = Booking.objects.filter(start_at__gte=since, start_at__lt=until)

        allowed = request.user.accessible_point_ids()
        if allowed is not None:
            qs = qs.filter(service_point_id__in=allowed)
        if point_id := request.query_params.get("service_point"):
            qs = qs.filter(service_point_id=point_id)

        stats = qs.aggregate(
            total=Count("id"),
            pending=Count("id", filter=Q(status=BookingStatus.PENDING)),
            in_progress=Count("id", filter=Q(status=BookingStatus.IN_PROGRESS)),
            completed=Count("id", filter=Q(status=BookingStatus.COMPLETED)),
            cancelled=Count(
                "id",
                filter=Q(
                    status__in=[
                        BookingStatus.CANCELLED_BY_CLIENT,
                        BookingStatus.CANCELLED_BY_MASTER,
                    ]
                ),
            ),
            no_show=Count("id", filter=Q(status=BookingStatus.NO_SHOW)),
            # Выручка — деньгами: часть чека, закрытая баллами, в кассу не пришла.
            revenue=Sum(metrics.PAID, filter=Q(status=BookingStatus.COMPLETED)),
            points_spent=Sum("points_spent", filter=Q(status=BookingStatus.COMPLETED)),
        )
        stats["date"] = day
        stats["revenue"] = stats["revenue"] or 0
        stats["points_spent"] = stats["points_spent"] or 0
        return Response(DaySummarySerializer(stats).data)


@extend_schema(tags=["Мастер"])
class WalkInViewSet(viewsets.ViewSet):
    """Подсказки для окна «Записать клиента»: кто по номеру, масла, время.

    Масла и время — те же расчёты, что у клиента в приложении, но время без
    минимального запаса до начала (см. slots._too_early).
    """

    permission_classes = [IsMaster]

    def _point(self, request: Request):
        point_id = request.query_params.get("service_point")
        if not point_id:
            raise ValidationError("Не выбрана точка", code="point_required")
        return walk_in_service.point_for_master(request.user, point_id)

    @extend_schema(
        parameters=[OpenApiParameter("phone", str, required=True)],
        responses={200: ClientLookupSerializer},
        summary="Клиент по номеру",
    )
    @action(detail=False, methods=["get"])
    def lookup(self, request: Request) -> Response:
        found = walk_in_service.lookup(request.query_params.get("phone", ""))
        return Response(ClientLookupSerializer(found).data)

    @extend_schema(
        parameters=[
            OpenApiParameter("service_point", str, required=True),
            OpenApiParameter("category", str, description="UUID категории — фильтр"),
        ],
        responses={200: MasterAvailableServiceSerializer(many=True)},
        summary="Услуги в наличии для записи",
    )
    @action(detail=False, methods=["get"])
    def services(self, request: Request) -> Response:
        point = self._point(request)
        category = None
        if category_id := request.query_params.get("category"):
            category = stock_service.get_category(point, category_id)
        rows = stock_service.available_services(point, category=category)
        return Response(MasterAvailableServiceSerializer(rows, many=True).data)

    @extend_schema(
        parameters=[OpenApiParameter("service_point", str, required=True)],
        responses={200: MasterAvailableOilSerializer(many=True)},
        summary="Масла в наличии для записи (устарело)",
        description="**Устарело.** Берите `/master/walk-in/services/`.",
        deprecated=True,
    )
    @action(detail=False, methods=["get"])
    def oils(self, request: Request) -> Response:
        oils = oils_service.available_oils_from_services(self._point(request))
        return Response(MasterAvailableOilSerializer(oils, many=True).data)

    @extend_schema(
        parameters=[
            OpenApiParameter("service_point", str, required=True),
            OpenApiParameter(
                "date", str, description="YYYY-MM-DD; без даты — дни со свободным временем"
            ),
        ],
        responses={200: SlotSerializer(many=True)},
        summary="Свободное время для записи",
    )
    @action(detail=False, methods=["get"])
    def slots(self, request: Request) -> Response:
        point = self._point(request)
        from rest_framework import serializers

        from apps.catalog.models import Service
        class Options(serializers.Serializer):
            post_number = serializers.IntegerField(min_value=1, max_value=20, required=False)
            minutes = serializers.IntegerField(min_value=5, max_value=1440, required=False)
            service = serializers.UUIDField(required=False)
        parsed = Options(data=request.query_params)
        parsed.is_valid(raise_exception=True)
        options = dict(parsed.validated_data)
        service_id = options.pop("service", None)
        if service_id:
            options["service"] = Service.objects.filter(
                pk=service_id, category__service_point=point,
            ).first()
            if options["service"] is None:
                raise NotFoundError("Услуга не найдена", code="service_missing")
        raw_date = request.query_params.get("date")
        if not raw_date:
            days = slots_service.available_days(point, walk_in=True, **options)
            return Response({"available_days": [d.isoformat() for d in days]})
        day = _parse_date(raw_date)
        slots = slots_service.build_slots(point, day, walk_in=True, **options)
        return Response({"date": day.isoformat(), "slots": SlotSerializer(slots, many=True).data})


@extend_schema(tags=["Мастер"])
class LiveDraftListView(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Клиенты, которые записываются прямо сейчас.

    Не обязательный экран, но полезный: видно, что через минуту приедет
    ещё одна заявка, и на какую услугу.
    """

    permission_classes = [IsMaster]
    serializer_class = LiveDraftSerializer
    pagination_class = None

    queryset = BookingDraft.objects.none()  # для генерации схемы

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset
        qs = BookingDraft.objects.alive().select_related(
            "user", "service_point", "service_category", "service"
        )
        allowed = self.request.user.accessible_point_ids()
        if allowed is not None:
            qs = qs.filter(service_point_id__in=allowed)
        return qs.order_by("created_at")


@extend_schema(tags=["Мастер"])
class CallQueueView(APIView):
    """«Кому позвонить»: очередь звонков по точкам сотрудника.

    Вычисляется на лету — из записей и последних звонков; самое срочное
    сверху (порядок причин — решение заказчика).
    """

    permission_classes = [IsMaster]

    @extend_schema(
        parameters=[OpenApiParameter("service_point", str, description="UUID точки — фильтр")],
        responses={200: CallQueueItemSerializer(many=True)},
        summary="Кому позвонить",
    )
    def get(self, request: Request) -> Response:
        items = calls_service.queue_for(
            request.user, point_id=request.query_params.get("service_point")
        )
        return Response(CallQueueItemSerializer(items, many=True).data)


@extend_schema(tags=["Мастер"])
class ClientSearchView(APIView):
    """Клиент по номеру — во время звонка, в любой записи номера."""

    permission_classes = [IsMaster]

    @extend_schema(
        parameters=[OpenApiParameter(
            "phone", str, required=True,
            description="«8 900 123-45-67», «+7 900…» или последние 4–9 цифр",
        )],
        responses={200: ClientSearchItemSerializer(many=True)},
        summary="Найти клиента по номеру",
    )
    def get(self, request: Request) -> Response:
        found = clients_service.search(request.query_params.get("phone", ""))
        return Response(ClientSearchItemSerializer(found, many=True).data)


@extend_schema(tags=["Мастер"])
class ClientCardView(APIView):
    """Карточка клиента: имя, машины, записи, баллы, кто пригласил, звонки."""

    permission_classes = [IsMaster]

    @extend_schema(
        responses={200: ClientCardSerializer},
        summary="Карточка клиента",
        description=(
            "Записи и звонки — только по точкам сотрудника. Баллы: баланс и "
            "сколько можно списать в ближайшую запись (потолок — процент от чека)."
        ),
    )
    def get(self, request: Request, client_id) -> Response:
        return Response(ClientCardSerializer(clients_service.card(request.user, client_id)).data)


@extend_schema(tags=["Мастер"])
class ClientCallsView(APIView):
    """Журнал звонков клиенту и отметка звонка из его карточки."""

    permission_classes = [IsMaster]

    @extend_schema(responses={200: CallSerializer(many=True)}, summary="Журнал звонков клиенту")
    def get(self, request: Request, client_id) -> Response:
        calls = calls_service.client_journal(request.user, client_id)
        return Response(CallSerializer(calls, many=True).data)

    @extend_schema(
        request=ClientCallCreateSerializer,
        responses={201: CallSerializer},
        summary="Отметить звонок клиенту без записи",
    )
    def post(self, request: Request, client_id) -> Response:
        payload = ClientCallCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        call = calls_service.log_call(
            request.user, client_id=client_id, point_id=data.pop("service_point"), **data
        )
        return Response(CallSerializer(call).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["Мастер"])
class MetricsView(APIView):
    """Сводная аналитика сети. Только для роли `admin`.

    Вьюха тонкая: разбирает фильтры, зовёт `metrics.collect` и отдаёт
    результат. Все вычисления живут в `apps/master/metrics.py`.
    """

    permission_classes = [IsAdmin]

    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", str, description="YYYY-MM-DD, начало периода"),
            OpenApiParameter("date_to", str, description="YYYY-MM-DD, конец периода"),
            OpenApiParameter("service_point", str, description="UUID точки — фильтр"),
        ],
        responses={200: MetricsSerializer},
        summary="Метрики за период",
        description=(
            "Сводная аналитика по сети: выручка и средний чек, статусы записей, "
            "воронка записи, динамика по дням, загрузка по часам, сравнение точек, "
            "популярные позиции масла, остатки склада и клиентская база. "
            "По умолчанию — последние 30 дней в часовом поясе сети; при фильтре по "
            "точке сутки считаются в её поясе. Доступно только роли `admin`."
        ),
    )
    def get(self, request: Request) -> Response:
        point = None
        if point_id := request.query_params.get("service_point"):
            point = ServicePoint.objects.filter(pk=point_id).first()
            if point is None:
                raise NotFoundError("Точка не найдена", code="point_not_found")

        period = metrics.resolve_period(
            request.query_params.get("date_from"),
            request.query_params.get("date_to"),
            point,
        )
        return Response(MetricsSerializer(metrics.collect(period, point)).data)


@extend_schema(tags=["Мастер"])
class MasterServiceCategoryViewSet(viewsets.ViewSet):
    """Категории услуг: мастер ведёт каталог своих точек.

    Каталог у каждой точки свой, поэтому точка задаётся при создании и
    больше не меняется: перенос категории на другой адрес — это другая
    категория с другими ценами.
    """

    permission_classes = [IsMaster]

    @extend_schema(
        responses={200: MasterServiceCatalogSerializer},
        summary="Категории и услуги",
        description="Точки сотрудника и категории этих точек вместе с услугами внутри.",
    )
    def list(self, request: Request) -> Response:
        from apps.onec.services.service_catalog import status as catalog_sync_status

        catalog = {
            "points": services_service.points_for(request.user),
            "categories": services_service.catalog_for(request.user),
            "service_sync": catalog_sync_status(),
        }
        return Response(MasterServiceCatalogSerializer(catalog).data)

    @extend_schema(
        request=MasterServiceCategorySerializer,
        responses={201: MasterServiceCategorySerializer},
        summary="Новая категория",
    )
    def create(self, request: Request) -> Response:
        payload = MasterServiceCategorySerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        category = services_service.create_category(
            request.user, service_point=data.pop("service_point_id"), **data
        )
        return Response(
            MasterServiceCategorySerializer(category).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        request=MasterCategoryUpdateSerializer,
        responses={200: MasterServiceCategorySerializer},
        parameters=[_UUID_ID],
        summary="Изменить категорию",
        description="Название, порядок, «включена», «можно подобрать на месте», "
        "вид для дневника. Уже созданные записи не меняются — в них снимок.",
    )
    def partial_update(self, request: Request, pk=None) -> Response:
        payload = MasterCategoryUpdateSerializer(data=request.data, partial=True)
        payload.is_valid(raise_exception=True)
        category = services_service.update_category(
            request.user, pk, **payload.validated_data
        )
        return Response(MasterServiceCategorySerializer(category).data)


@extend_schema(tags=["Мастер"])
class MasterServiceViewSet(viewsets.ViewSet):
    """Услуги внутри категорий своих точек."""

    permission_classes = [IsMaster]

    @extend_schema(
        request=MasterServiceCreateSerializer,
        responses={201: MasterServiceSerializer},
        summary="Новая услуга",
    )
    def create(self, request: Request) -> Response:
        payload = MasterServiceCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        service = services_service.create_service(
            request.user, category=data.pop("category"), **data
        )
        return Response(
            MasterServiceSerializer(service).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(
        request=MasterServiceSerializer,
        responses={200: MasterServiceSerializer},
        parameters=[_UUID_ID],
        summary="Изменить услугу",
        description=(
            "Название, цена, материал, «ограничено», остаток, «включена в "
            "работу». Остаток — абсолютное число после пересчёта или прихода. "
            "Уже созданные записи не меняются: в них снимок цены."
        ),
    )
    def partial_update(self, request: Request, pk=None) -> Response:
        payload = MasterServiceSerializer(data=request.data, partial=True)
        payload.is_valid(raise_exception=True)
        service = services_service.update_service(
            request.user, pk, **payload.validated_data
        )
        return Response(MasterServiceSerializer(service).data)


@extend_schema(tags=["Мастер"], deprecated=True)
class MasterOilViewSet(viewsets.ViewSet):
    """Масла и остатки: мастер заводит новое масло и пересчитывает полку.

    **Устарело.** Масла стали услугами категории «Замена масла»: берите
    `/master/service-categories/` и `/master/services/`. Пока раздел жив,
    правки отсюда доезжают и до услуг — иначе клиент видел бы одну цену,
    а мастер другую.
    """

    permission_classes = [IsMaster]

    @extend_schema(responses={200: MasterCatalogSerializer}, summary="Масла и остатки")
    def list(self, request: Request) -> Response:
        points, oils = oils_service.catalog_for(request.user)
        return Response(MasterCatalogSerializer({"points": points, "oils": oils}).data)

    @extend_schema(
        request=MasterOilCreateSerializer,
        responses={201: MasterOilSerializer},
        summary="Новое масло",
        description="Сразу можно задать остатки на своих точках (`initial_stock`).",
    )
    def create(self, request: Request) -> Response:
        payload = MasterOilCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        stock = {row["service_point"]: row["quantity"] for row in data.pop("initial_stock", [])}
        oil = oils_service.create_oil(request.user, stock=stock, **data)
        _, oils = oils_service.catalog_for(request.user)
        oil = next(item for item in oils if item.pk == oil.pk)
        return Response(MasterOilSerializer(oil).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=MasterOilSerializer,
        parameters=[OpenApiParameter("id", OpenApiTypes.UUID, OpenApiParameter.PATH)],
        responses={200: MasterOilSerializer},
        summary="Изменить масло",
        description="Цена, стоимость работ, «в продаже» и т. п. Уже созданные записи "
        "не меняются — в них снимок цены.",
    )
    def partial_update(self, request: Request, pk=None) -> Response:
        payload = MasterOilSerializer(data=request.data, partial=True)
        payload.is_valid(raise_exception=True)
        oils_service.update_oil(request.user, pk, **payload.validated_data)
        _, oils = oils_service.catalog_for(request.user)
        oil = next(item for item in oils if str(item.pk) == str(pk))
        return Response(MasterOilSerializer(oil).data)

    @extend_schema(
        request=OilStockRowSerializer,
        parameters=[OpenApiParameter("id", OpenApiTypes.UUID, OpenApiParameter.PATH)],
        responses={200: OilStockRowSerializer},
        summary="Остаток на точке",
        description="Абсолютное число канистр после пересчёта или прихода.",
    )
    @action(detail=True, methods=["post"])
    def stock(self, request: Request, pk=None) -> Response:
        payload = OilStockRowSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        row = oils_service.set_stock(
            request.user, pk, payload.validated_data["service_point"],
            payload.validated_data["quantity"],
        )
        return Response({"service_point": str(row.service_point_id), "quantity": row.quantity})
