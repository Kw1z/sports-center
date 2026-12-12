from business import database_conflict
from validation import IntId, BigId
from uuid import uuid4
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from models import User, Room, Session as TrainingSession
from schemas import (
    RoomResponse,
    RoomCreate,
    RoomCapacityUpdate,
    RoomNameUpdate, RoomUpdate,
    RoomStatusUpdate,
)
from dependencies import get_db, get_current_admin


router = APIRouter()


# Получение списка всех залов администратором
@router.get(
    "/api/admin/rooms",
    response_model=list[RoomResponse]
)
def get_admin_rooms(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    rooms = db.scalars(
        select(Room).order_by(Room.id)
    ).all()

    return rooms


# Создание нового зала администратором
@router.post(
    "/api/admin/rooms",
    response_model=RoomResponse,
    status_code=201
)
def create_admin_room(
    data: RoomCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    name = data.name.strip()
    if not name:
        raise HTTPException(
            status_code=422,
            detail="Название зала не может быть пустым",
        )

    # 1. Проверяем, нет ли зала с таким кодом
    if data.code is not None:
        existing_room = db.scalar(
            select(Room.id).where(Room.code == data.code)
        )

        if existing_room is not None:
            raise HTTPException(
                status_code=409,
                detail="Зал с таким кодом уже существует"
            )

    # 2. Создаём новый зал
    room = Room(
        code=data.code or f"room_{uuid4().hex[:15]}",
        name=name,
        max_capacity=data.max_capacity,
        is_active=True
    )

    db.add(room)

    # 3. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(room)
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать зал"
        )

    return room


# Изменение вместимости зала администратором
@router.patch(
    "/api/admin/rooms/{room_id}/capacity",
    response_model=RoomResponse
)
def update_room_capacity(
    room_id: IntId,
    data: RoomCapacityUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем зал
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
    )

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Ограничение PostgreSQL учитывает все неотменённые сеансы.
    conflicting_session = db.scalar(
        select(TrainingSession.id)
        .where(
            TrainingSession.room_id == room.id,
            TrainingSession.status == "open",
            TrainingSession.ends_at > datetime.now(timezone.utc),
            TrainingSession.capacity > data.max_capacity
        )
        .limit(1)
    )

    if conflicting_session is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя уменьшить вместимость: "
                "есть занятия с большим количеством мест"
            )
        )

    # 3. Устанавливаем новую вместимость
    room.max_capacity = data.max_capacity

    # 4. Сохраняем изменения
    try:
        db.commit()
        db.refresh(room)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить вместимость зала"
        )

    return room


# Изменение названия зала администратором
@router.patch(
    "/api/admin/rooms/{room_id}",
    response_model=RoomResponse
)
def update_room_name(
    room_id: IntId,
    data: RoomUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Ищем зал
    room = db.scalar(select(Room).where(Room.id == room_id).with_for_update())

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    changes = data.model_dump(exclude_unset=True)
    if not changes or any(value is None for value in changes.values()):
        raise HTTPException(422, "Укажите непустые поля для изменения")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(422, "Название не может быть пустым")
    if "max_capacity" in changes and db.scalar(select(TrainingSession.id).where(
        TrainingSession.room_id == room_id, TrainingSession.status == "open",
            TrainingSession.ends_at > datetime.now(timezone.utc),
        TrainingSession.capacity > changes["max_capacity"]).limit(1)) is not None:
        raise HTTPException(409, "Вместимость меньше вместимости существующего занятия")
    if changes.get("is_active") is False and db.scalar(select(TrainingSession.id).where(
        TrainingSession.room_id == room_id, TrainingSession.status.in_(["open"]),
        TrainingSession.ends_at > datetime.now(timezone.utc)).limit(1)) is not None:
        raise HTTPException(409, "В зале запланированы занятия")
    for key, value in changes.items():
        setattr(room, key, value)

    # 4. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(room)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить название зала"
        )

    return room


# Включение и отключение зала администратором
@router.patch(
    "/api/admin/rooms/{room_id}/status",
    response_model=RoomResponse
)
def update_room_status(
    room_id: IntId,
    data: RoomStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем зал
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
    )

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Перед отключением проверяем будущие занятия
    if not data.is_active:
        future_session = db.scalar(
            select(TrainingSession.id)
            .where(
                TrainingSession.room_id == room.id,
                TrainingSession.status.in_(
                    ["open"]
                ),
                TrainingSession.ends_at
                > datetime.now(timezone.utc)
            )
            .limit(1)
        )

        if future_session is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Нельзя отключить зал: "
                    "в нём запланированы занятия"
                )
            )

    # 3. Изменяем статус зала
    room.is_active = data.is_active

    # 4. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(room)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус зала"
        )

    return room


# Удаление неиспользованного зала администратором
@router.delete(
    "/api/admin/rooms/{room_id}",
    status_code=204
)
def delete_admin_room(
    room_id: IntId,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем зал
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
    )

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Проверяем, использовался ли зал в занятиях
    linked_session = db.scalar(
        select(TrainingSession.id)
        .where(TrainingSession.room_id == room_id)
        .limit(1)
    )

    if linked_session is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить зал: к нему привязаны занятия"
        )

    # 3. Удаляем зал
    db.delete(room)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить зал: к нему привязаны занятия"
        )

    return None
