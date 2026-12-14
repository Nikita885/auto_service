"""Запись клиента мастером: позвонил или приехал без записи.

Проверки те же, что у клиента в приложении, и из тех же модулей
(`slots`, `stock`): свободный пост, услуга в наличии, горизонт записи,
нет ли у клиента другой записи на это время. Отличие одно — нет
минимального запаса до начала: мастер записывает и в слот, который уже
идёт, если пост свободен (живая очередь).

Черновика нет: пятиминутный таймер держит слот, пока клиент думает в
приложении, а мастер вводит всё одним окном и подтверждает сразу.
Гонку с клиентами из приложения закрывает та же блокировка строки точки,
что и при подтверждении черновика.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from apps.accounts import services as accounts_services
from apps.accounts.constants import UserRole
from apps.booking.models import Booking
from apps.booking.services import booking as booking_service
from apps.booking.services import slots as slots_service
from apps.booking.services import stock as stock_service
from apps.catalog.models import ServicePoint
from apps.catalog.services.oils import service_for_oil
from apps.common.exceptions import ConflictError, NotFoundError, PermissionError_
from apps.common.phone import mask_phone, normalize_phone
from apps.garage.services import cars as cars_service

logger = logging.getLogger(__name__)

LOG_COMMENT = "Запись создана мастером"


def point_for_master(master, point_id, *, lock: bool = False) -> ServicePoint:
    """Действующая точка, на которую этому сотруднику можно записывать."""
    qs = ServicePoint.objects.filter(is_active=True)
    if lock:
        qs = qs.select_for_update()
    try:
        point = qs.get(pk=point_id)
    except (ServicePoint.DoesNotExist, ValueError, DjangoValidationError) as exc:
        raise NotFoundError("Точка не найдена", code="point_not_found") from exc

    allowed = master.accessible_point_ids()
    if allowed is not None and point.pk not in allowed:
        raise PermissionError_("Это не ваша точка", code="point_not_allowed")
    return point


def lookup(raw_phone: str) -> dict:
    """Кто стоит за номером: имя и машины для окна «Записать клиента»."""
    phone = normalize_phone(raw_phone)
    user = accounts_services.find_client(phone)
    is_client = user is None or user.role == UserRole.CLIENT
    cars = list(cars_service.list_cars(user)) if user is not None and is_client else []
    primary = next((car for car in cars if car.is_primary), None)
    return {
        "phone": phone,
        "found": user is not None,
        "is_client": is_client,
        "full_name": user.full_name if user is not None and is_client else "",
        "car_model": primary.title if primary else "",
        "car_plate": primary.plate if primary else "",
        "cars": cars,
    }


@transaction.atomic
def book(
    master,
    *,
    phone: str,
    full_name: str,
    car_model: str = "",
    car_plate: str = "",
    car_id=None,
    car_model_id=None,
    service_point_id,
    service_id=None,
    oil_id=None,
    start_at: datetime,
    comment: str = "",
    post_number=None,
    duration_minutes=None,
    visit_kind="scheduled",
    reservation_id=None,
) -> Booking:
    """Записать клиента. Нет аккаунта с таким номером — он заводится.

    Машина: `car_id` — одна из машин этого клиента (выбрана в окне из
    подсказки); иначе названная мастером ищется среди машин клиента по
    номеру и названию и добавляется, если её нет; не названа — основная.
    """
    # Блокировка точки ставит в очередь и подтверждения черновиков, и
    # записи мастеров на неё: последний пост не достанется двоим.
    point = point_for_master(master, service_point_id, lock=True)
    if not point.split_posts:
        slots_service.validate_slot(point, start_at, walk_in=True)
    legacy = not service_id
    if legacy:
        # Старое окно записи присылает масло: ищем услугу, в которую его
        # перенесли. Уйдёт вместе со старым API.
        service_id = service_for_oil(point, oil_id).pk
    try:
        service = stock_service.get_available_service(point, service_id)
    except ConflictError as exc:
        # Коды ответа старого окна не меняем: их разбирает панель прежней
        # версии, которую мы как раз и не хотим сломать.
        if legacy and exc.code == "service_out_of_stock":
            raise ConflictError(
                "Это масло только что разобрали, выберите другое",
                code="oil_out_of_stock",
            ) from exc
        raise

    if point.split_posts and visit_kind == "diagnostic" and post_number != 2:
        from apps.common.exceptions import ValidationError
        raise ValidationError("Диагностика с неизвестным сроком — на посту 2",
                              code="diagnostic_post")
    if reservation_id:
        from apps.booking.services.post_schedule import consume_reservation
        from apps.common.exceptions import ValidationError
        if not duration_minutes or not post_number:
            raise ValidationError("Для резерва нужны пост и длительность", code="interval_required")
        consume_reservation(master, point, reservation_id, post_number, start_at,
                            start_at + timedelta(minutes=duration_minutes))
    start_at, end_at = slots_service.validate_slot(
        point, start_at, walk_in=True, service=service, minutes=duration_minutes,
        post_number=post_number,
    )
    if point.split_posts:
        from apps.booking.services.post_schedule import free_posts
        post_number = free_posts(point, start_at, end_at, walk_in=True,
                                 post_number=post_number)[0]
    user, created = accounts_services.get_or_create_client(phone, full_name=full_name)
    if car_id:
        car = cars_service.car_for_booking(user, car_id)
    elif car_model_id:
        matched = cars_service.match_or_add(user, title=car_model, plate=car_plate)
        if matched and matched.model_id and str(matched.model_id) != str(car_model_id):
            from apps.common.exceptions import ValidationError
            raise ValidationError("У этого номера уже другая модель", code="car_model_conflict")
        car = cars_service.update_car(user, matched.pk, model_id=car_model_id) if matched else (
            cars_service.create_car(user, model_id=car_model_id, plate=car_plate)
        )
    else:
        if cars_service.onec_models_only():
            from apps.common.exceptions import ValidationError
            raise ValidationError("Выберите автомобиль клиента или модель из 1С",
                                  code="car_model_required")
        car = cars_service.match_or_add(user, title=car_model, plate=car_plate)
    if car is not None:
        car_model, car_plate = cars_service.snapshot(car)
    if Booking.objects.active().filter(user=user, start_at=start_at).exists():
        raise ConflictError(
            "У клиента уже есть запись на это время", code="duplicate_booking"
        )

    booking = booking_service.create_booking(
        user=user,
        point=point,
        category=service.category,
        services=[service],
        start_at=start_at,
        end_at=end_at,
        post_number=post_number,
        visit_kind=visit_kind,
        client_name=full_name,
        car=car,
        car_model=car_model,
        car_plate=car_plate,
        comment=comment,
        actor=master,
        log_comment=LOG_COMMENT,
    )
    logger.info(
        "Мастер записал %s (%s): %s",
        mask_phone(user.phone), "новый" if created else "есть в базе", booking.code,
    )
    return booking
