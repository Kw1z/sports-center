from business import database_conflict
from validation import IntId, BigId
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func, update
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from models import (
    User,
    Service,
    Room,
    Staff,
    Booking,
    Session as TrainingSession,
    StaffService,
)
from admin_schemas import AdminSessionUpdate, AdminSessionStatusUpdate
from schemas import SessionResponse
from dependencies import get_db, get_current_admin
from session_queries import sessions_query
from routers.admin_sessions import validate_session_capacity


router = APIRouter()


# Редактирование занятия администратором
@router.patch(
    "/api/admin/sessions/{session_id}",
    response_model=SessionResponse
)
def update_admin_session(
    session_id: BigId,
    data: AdminSessionUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем занятие
    lesson = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == session_id)
        .with_for_update()
    )

    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    # 2. Проверяем статус занятия
    if lesson.status not in ("draft", "open"):
        raise HTTPException(
            status_code=409,
            detail="Нельзя редактировать отменённое или завершённое занятие"
        )

    now = datetime.now(timezone.utc)

    if lesson.status != "draft" and lesson.starts_at <= now:
        raise HTTPException(
            status_code=409,
            detail="Нельзя редактировать начавшееся занятие"
        )

    # 3. Получаем только переданные поля
    changes = data.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=422,
            detail="Не указаны поля для изменения"
        )

    # Обязательные поля нельзя заменить на null
    for field_name in (
        "room_id",
        "starts_at",
        "ends_at",
        "capacity"
    ):
        if field_name in changes and changes[field_name] is None:
            raise HTTPException(
                status_code=422,
                detail=f"Поле {field_name} не может быть null"
            )

    new_room_id = changes.get("room_id", lesson.room_id)
    new_staff_id = changes.get("staff_id", lesson.staff_id)
    new_starts_at = changes.get("starts_at", lesson.starts_at)
    new_ends_at = changes.get("ends_at", lesson.ends_at)
    new_capacity = changes.get("capacity", lesson.capacity)

    # 4. Сохраняем расписание при наличии бронирований,
    # но разрешаем менять число мест без потери записей.
    booking_count, booked_spots = db.execute(
        select(
            func.count(),
            func.count().filter(Booking.status != "cancelled"),
        ).where(Booking.session_id == session_id)
    ).one()

    schedule_changed = (
        new_starts_at, new_ends_at
    ) != (
        lesson.starts_at, lesson.ends_at
    )
    if booked_spots and schedule_changed:
        raise HTTPException(
            status_code=409,
            detail="Нельзя перенести занятие с историей бронирований",
        )
    if new_capacity < booked_spots:
        raise HTTPException(
            status_code=409,
            detail="Вместимость не может быть меньше числа действующих бронирований",
        )

    # 5. Проверяем время
    if lesson.status != "draft" and new_starts_at <= now:
        raise HTTPException(
            status_code=422,
            detail="Начало занятия должно быть в будущем"
        )

    if new_ends_at <= new_starts_at:
        raise HTTPException(
            status_code=422,
            detail="Окончание занятия должно быть позже начала"
        )

    # 6. Проверяем услугу
    service = db.get(Service, lesson.service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    if lesson.status != "draft" and not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Услуга неактивна"
        )

    duration_minutes = (
        new_ends_at - new_starts_at
    ).total_seconds() / 60

    if duration_minutes != service.duration_minutes:
        raise HTTPException(
            status_code=422,
            detail="Продолжительность занятия не соответствует услуге"
        )

    # 7. Проверяем зал
    room = db.get(Room, new_room_id)

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    if lesson.status != "draft" and not room.is_active:
        raise HTTPException(
            status_code=409,
            detail="Зал неактивен"
        )

    if lesson.status != "draft":
        validate_session_capacity(service, room, new_capacity)

    # 8. Проверяем сотрудника
    if new_staff_id is None:
        if lesson.status != "draft" and service.requires_staff:
            raise HTTPException(
                status_code=422,
                detail="Для этой услуги необходимо назначить сотрудника"
            )
    else:
        employee = db.get(Staff, new_staff_id)

        if employee is None:
            raise HTTPException(
                status_code=404,
                detail="Сотрудник не найден"
            )

        if lesson.status != "draft" and not employee.is_active:
            raise HTTPException(
                status_code=409,
                detail="Сотрудник неактивен"
            )

        assignment = db.get(
            StaffService,
            (new_staff_id, lesson.service_id)
        )

        if assignment is None or (lesson.status != 'draft' and not assignment.is_active):
            raise HTTPException(
                status_code=422,
                detail="Сотруднику не назначена эта услуга"
            )

    # 9. Обновляем занятие
    lesson.room_id = new_room_id
    lesson.staff_id = new_staff_id
    lesson.starts_at = new_starts_at
    lesson.ends_at = new_ends_at
    lesson.capacity = new_capacity

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Конфликт расписания или ограничений базы данных"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить занятие"
        )

    # 10. Возвращаем обновлённое занятие
    row = db.execute(
        sessions_query()
        .where(TrainingSession.id == session_id)
    ).mappings().first()

    return dict(row)


# Изменение статуса занятия администратором
@router.patch(
    "/api/admin/sessions/{session_id}/status",
    response_model=SessionResponse
)
def update_admin_session_status(
    session_id: BigId,
    data: AdminSessionStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем занятие
    lesson = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == session_id)
        .with_for_update()
    )

    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    # Если статус уже такой, ничего не меняем
    if lesson.status == data.status:
        row = db.execute(
            sessions_query()
            .where(TrainingSession.id == session_id)
        ).mappings().first()

        return dict(row)

    # 2. Запрещаем изменения отменённых и завершённых занятий
    if lesson.status in ("cancelled", "completed"):
        raise HTTPException(
            status_code=409,
            detail="Нельзя изменить статус отменённого или завершённого занятия"
        )

    # 3. Проверяем дату занятия
    now = datetime.now(timezone.utc)

    if lesson.starts_at <= now:
        raise HTTPException(
            status_code=409,
            detail="Нельзя изменить статус начавшегося занятия"
        )

    # 4. Проверяем историю бронирований
    bookings = select(Booking.id).where(Booking.session_id == session_id).limit(1)
    if data.status == "cancelled":
        bookings = bookings.where(Booking.status.not_in(("reserved", "cancelled")))

    if db.scalar(bookings) is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя изменить статус занятия, "
                "у которого есть история бронирований"
            )
        )

    # 5. При публикации проверяем готовность занятия
    if data.status == "open":
        service = db.get(Service, lesson.service_id)
        room = db.get(Room, lesson.room_id)

        if service is None or not service.is_active:
            raise HTTPException(
                status_code=409,
                detail="Услуга недоступна"
            )

        if room is None or not room.is_active:
            raise HTTPException(
                status_code=409,
                detail="Зал недоступен"
            )

        if lesson.capacity > room.max_capacity:
            raise HTTPException(
                status_code=422,
                detail="Вместимость занятия превышает вместимость зала"
            )

        if lesson.staff_id is None:
            if lesson.status != "draft" and service.requires_staff:
                raise HTTPException(
                    status_code=422,
                    detail="Для этой услуги требуется сотрудник"
                )
        else:
            employee = db.get(Staff, lesson.staff_id)

            if employee is None or not employee.is_active:
                raise HTTPException(
                    status_code=409,
                    detail="Сотрудник недоступен"
                )

            assignment = db.get(
                StaffService,
                (lesson.staff_id, lesson.service_id)
            )

            if assignment is None or not assignment.is_active:
                raise HTTPException(
                    status_code=422,
                    detail="Сотруднику не назначена эта услуга"
                )

    try:
        if data.status == "cancelled":
            # Триггер занятия требует сначала отменить связанные записи.
            db.execute(
                update(Booking)
                .where(Booking.session_id == session_id, Booking.status == "reserved")
                .values(status="cancelled", cancelled_at=now)
            )
        lesson.status = data.status
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Конфликт расписания или ограничений базы данных"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус занятия"
        )

    # 7. Возвращаем обновлённое занятие
    row = db.execute(
        sessions_query()
        .where(TrainingSession.id == session_id)
    ).mappings().first()

    return dict(row)
