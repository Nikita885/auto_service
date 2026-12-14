from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.master.finance_views import FinanceExportView, FinanceView
from apps.master.schedule import ScheduleView, WorkshopSettingsView
from apps.master.views import (
    CallQueueView,
    ClientCallsView,
    ClientCardView,
    ClientSearchView,
    LiveDraftListView,
    MasterBookingViewSet,
    MasterOilViewSet,
    MasterServiceCategoryViewSet,
    MasterServiceViewSet,
    MetricsView,
    WalkInViewSet,
)

app_name = "master"

router = DefaultRouter()
router.register("bookings", MasterBookingViewSet, basename="master-booking")
router.register("live-drafts", LiveDraftListView, basename="master-live-draft")
router.register(
    "service-categories", MasterServiceCategoryViewSet, basename="master-service-category"
)
router.register("services", MasterServiceViewSet, basename="master-service")
# Устарело: масла стали услугами, раздел отвечает поверх них.
router.register("oils", MasterOilViewSet, basename="master-oil")
router.register("walk-in", WalkInViewSet, basename="master-walk-in")

urlpatterns = [
    path("finance/", FinanceView.as_view(), name="finance"),
    path("finance/xlsx/", FinanceExportView.as_view(), name="finance-xlsx"),
    path("schedule/", ScheduleView.as_view(), name="schedule"),
    path("workshop-settings/", WorkshopSettingsView.as_view(), name="workshop-settings"),
    path("metrics/", MetricsView.as_view(), name="metrics"),
    path("calls/", CallQueueView.as_view(), name="calls"),
    path("clients/", ClientSearchView.as_view(), name="client-search"),
    path("clients/<uuid:client_id>/", ClientCardView.as_view(), name="client-card"),
    path("clients/<uuid:client_id>/calls/", ClientCallsView.as_view(), name="client-calls"),
    path("", include(router.urls)),
]
