from django.http import HttpResponse
from django.utils.cache import add_never_cache_headers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import ServicePoint
from apps.common.exceptions import NotFoundError
from apps.common.permissions import IsAdmin
from apps.master.finance import UNASSIGNED, collect
from apps.master.finance_export import export
from apps.master.metrics import resolve_period


class Parameters(serializers.Serializer):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    service_point = serializers.UUIDField(required=False)
    employee = serializers.CharField(required=False, max_length=36)
    days = serializers.ChoiceField(choices=(7, 30, 90), default=30)

    def validate_employee(self, value):
        return value if value == UNASSIGNED else str(serializers.UUIDField().run_validation(value))


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class FinanceView(APIView):
    permission_classes = [IsAdmin]

    @extend_schema(
        parameters=[Parameters], summary="Движения продаж 1С по точке и исполнителю",
        responses={200: OpenApiTypes.OBJECT},
        description="Только администратор. Местные даты включительно. employee — UUID "
                    "или unassigned. Неизвестные суммы в totals и breakdown имеют значение null.",
    )
    def get(self, request):
        response = self.render_report(self.report(request))
        add_never_cache_headers(response)
        return response

    def report(self, request):
        parameters = Parameters(data=request.query_params)
        parameters.is_valid(raise_exception=True)
        data = parameters.validated_data
        point = None
        if "service_point" in data:
            point = ServicePoint.objects.filter(pk=data["service_point"]).first()
            if point is None:
                raise NotFoundError("Точка обслуживания не найдена")
        period = resolve_period(
            str(data["date_from"]) if "date_from" in data else None,
            str(data["date_to"]) if "date_to" in data else None,
            point, default_days=int(data["days"]),
        )
        return collect(period, point, data.get("employee"))

    def render_report(self, report):
        return Response(report)


class FinanceExportView(FinanceView):
    @extend_schema(parameters=[Parameters], summary="Финансовый отчёт 1С в Excel",
                   responses={(200, XLSX): OpenApiTypes.BINARY})
    def get(self, request):
        return super().get(request)

    def render_report(self, report):
        response = HttpResponse(export(report), content_type=XLSX)
        response["Content-Disposition"] = 'attachment; filename="onec-finance.xlsx"'
        return response
