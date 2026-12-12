from business import database_conflict
from media import remove_unused
from validation import IntId, BigId
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import text, select
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from models import User, Service
from schemas import (
    ServiceResponse,
    ServiceCreate,
    ServicePriceUpdate,
    ServiceStatusUpdate,
    ServiceDetailsUpdate,
)
from dependencies import get_db, get_current_admin


router = APIRouter()


# Создание новой услуги администратором
@router.post(
    "/api/admin/services",
    response_model=ServiceResponse,
    status_code=201
)
def create_service(
    data: ServiceCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    name = data.name.strip()
    if not name:
        raise HTTPException(
            status_code=422,
            detail="Название услуги не может быть пустым",
        )

    # Проверяем, существует ли услуга с таким кодом
    existing_service = db.scalar(
        select(Service).where(
            Service.code == data.code
        )
    )

    if existing_service is not None:
        raise HTTPException(
            status_code=409,
            detail="Услуга с таким кодом уже существует"
        )

    # Создаём новую услугу
    service = Service(
        code=data.code,
        name=name,
        description=data.description,
        booking_type=data.booking_type,
        duration_minutes=data.duration_minutes,
        requires_staff=data.requires_staff,
        price=data.price,
        currency_code=data.currency_code,
        is_active=True
    )

    db.add(service)

    try:
        db.commit()
        db.refresh(service)
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать услугу"
        )

    return service


# Изменение цены услуги администратором
@router.patch(
    "/api/admin/services/{service_id}/price",
    response_model=ServiceResponse
)
def update_service_price(
    service_id: IntId,
    data: ServicePriceUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим услугу
    service = db.get(Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Устанавливаем новую цену
    service.price = data.price

    # 3. Сохраняем изменение в PostgreSQL
    try:
        db.commit()
        db.refresh(service)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось обновить цену услуги"
        )

    return service


# Включение и отключение услуги администратором
@router.patch(
    "/api/admin/services/{service_id}/status",
    response_model=ServiceResponse
)
def update_service_status(
    service_id: IntId,
    data: ServiceStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим услугу в PostgreSQL
    service = db.get(Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Меняем активность услуги
    service.is_active = data.is_active

    # 3. Сохраняем изменение
    try:
        db.commit()
        db.refresh(service)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус услуги"
        )

    return service


# Изменение названия и описания услуги администратором
@router.patch(
    "/api/admin/services/{service_id}",
    response_model=ServiceResponse
)
def update_admin_service_details(
    service_id: IntId,
    data: ServiceDetailsUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим услугу
    service = db.get(Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Проверяем название
    new_name = data.name.strip()

    if not new_name:
        raise HTTPException(
            status_code=422,
            detail="Название услуги не может быть пустым"
        )

    # 3. Обновляем название и описание
    service.name = new_name
    service.description = (
        data.description.strip()
        if data.description is not None
        else None
    )

    # 4. Сохраняем изменения
    try:
        db.commit()
        db.refresh(service)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось обновить услугу"
        )

    return service


# Просмотр всех услуг администратором
@router.get(
    "/api/admin/services",
    response_model=list[ServiceResponse]
)
def get_admin_services(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    services = db.scalars(
        select(Service).order_by(Service.id)
    ).all()

    return services


# Безопасное удаление услуги администратором
@router.delete(
    "/api/admin/services/{service_id}",
    status_code=204
)
def delete_admin_service(
    service_id: IntId,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем услугу
    service = db.scalar(
        select(Service)
        .where(Service.id == service_id)
        .with_for_update()
    )

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Проверяем связи с другими таблицами
    has_links = db.scalar(
        text("""
            SELECT
                EXISTS (
                    SELECT 1 FROM sessions
                    WHERE service_id = :service_id
                )
                OR EXISTS (
                    SELECT 1 FROM bookings
                    WHERE service_id = :service_id
                )
                OR EXISTS (
                    SELECT 1 FROM staff_services
                    WHERE service_id = :service_id
                )
        """),
        {"service_id": service_id}
    )

    if has_links:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя удалить услугу: "
                "она связана с занятиями, "
                "бронированиями или сотрудниками"
            )
        )

    # 3. Удаляем неиспользованную услугу
    old_image_url = service.image_url
    db.delete(service)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить услугу: имеются связанные записи"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить услугу"
        )

    remove_unused(db, old_image_url)
    return None
