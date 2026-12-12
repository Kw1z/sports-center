from business import database_conflict
from validation import IntId, BigId
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select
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
from admin_schemas import AdminSessionCreate
from schemas import SessionResponse
from dependencies import get_db, get_current_admin
from session_queries import sessions_query


router = APIRouter()


def validate_session_capacity(service: Service, room: Room, capacity: int):
    if capacity > room.max_capacity:
        raise HTTPException(
            status_code=422,
            detail="Вместимость занятия превышает вместимость зала",
        )
    if service.booking_type == "individual" and capacity != 1:
        raise HTTPException(
            status_code=422,
            detail="Для индивидуального занятия должно быть одно место",
        )
    if service.booking_type == "group" and capacity < 2:
        raise HTTPException(
            status_code=422,
            detail="Для группового занятия нужно не менее двух мест",
        )


# Создание занятия администратором
@router.post(
    "/api/admin/sessions",
    status_code=201
)
def create_admin_session(
    data: AdminSessionCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Проверяем время занятия
    now = datetime.now(timezone.utc)

    if data.status != "draft" and data.starts_at <= now:
        raise HTTPException(
            status_code=422,
            detail="Начало занятия должно быть в будущем"
        )

    if data.ends_at <= data.starts_at:
        raise HTTPException(
            status_code=422,
            detail="Окончание занятия должно быть позже начала"
        )

    # 2. Проверяем услугу
    service = db.get(Service, data.service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    if data.status != "draft" and not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя создать занятие для неактивной услуги"
        )

    # 3. Проверяем продолжительность
    duration_minutes = (
        data.ends_at - data.starts_at
    ).total_seconds() / 60

    if duration_minutes != service.duration_minutes:
        raise HTTPException(
            status_code=422,
            detail="Продолжительность занятия не соответствует услуге"
        )

    # 4. Проверяем зал
    room = db.get(Room, data.room_id)

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    if data.status != "draft" and not room.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя использовать неактивный зал"
        )

    if data.status != "draft":
        validate_session_capacity(service, room, data.capacity)

    # 5. Проверяем сотрудника
    if data.staff_id is None:
        if data.status != "draft" and service.requires_staff:
            raise HTTPException(
                status_code=422,
                detail="Для этой услуги необходимо назначить сотрудника"
            )
    else:
        employee = db.get(Staff, data.staff_id)

        if employee is None:
            raise HTTPException(
                status_code=404,
                detail="Сотрудник не найден"
            )

        if data.status != "draft" and not employee.is_active:
            raise HTTPException(
                status_code=409,
                detail="Нельзя назначить неактивного сотрудника"
            )

        assignment = db.get(
            StaffService,
            (data.staff_id, data.service_id)
        )

        if assignment is None or (data.status != "draft" and not assignment.is_active):
            raise HTTPException(
                status_code=422,
                detail="Сотруднику не назначена выбранная услуга"
            )

    # 6. Создаём занятие
    new_session = TrainingSession(
        service_id=data.service_id,
        room_id=data.room_id,
        staff_id=data.staff_id,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        capacity=data.capacity,
        status=data.status,
        created_at=now
    )

    db.add(new_session)

    # 7. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(new_session)
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail=(
                "Не удалось создать занятие: "
                "конфликт расписания или ограничений базы данных"
            )
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось создать занятие"
        )

    return {
        "id": new_session.id,
        "service_id": new_session.service_id,
        "room_id": new_session.room_id,
        "staff_id": new_session.staff_id,
        "starts_at": new_session.starts_at,
        "ends_at": new_session.ends_at,
        "capacity": new_session.capacity,
        "status": new_session.status
    }


# Просмотр всех занятий администратором
@router.get(
    "/api/admin/sessions",
    response_model=list[SessionResponse]
)
def get_admin_sessions(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    rows = db.execute(
        sessions_query()
        .order_by(TrainingSession.starts_at)
    ).mappings().all()

    return [dict(row) for row in rows]


# Безопасное удаление занятия администратором
@router.delete(
    "/api/admin/sessions/{session_id}",
    status_code=204
)
def delete_admin_session(
    session_id: BigId,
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

     # 2. Сначала проверяем историю бронирований
    existing_booking = db.scalar(
        select(Booking.id)
        .where(Booking.session_id == session_id)
        .limit(1)
    )

    if existing_booking is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить занятие: есть история бронирований"
        )

    # 3. Затем проверяем статус занятия
    if lesson.status not in ("draft", "cancelled"):
        raise HTTPException(
            status_code=409,
            detail="Удалять можно только черновики и отменённые занятия"
        )


    # 4. Удаляем занятие
    db.delete(lesson)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить занятие: имеются связанные данные"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить занятие"
        )

    return None
