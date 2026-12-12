from business import database_conflict
from validation import IntId, BigId
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from models import User, Service, Staff, Session as TrainingSession, StaffService
from schemas import ServiceResponse, StaffServiceAssign
from dependencies import get_db, get_current_admin


router = APIRouter()


# Назначение услуги сотруднику администратором
@router.post(
    "/api/admin/staff/{staff_id}/services",
    status_code=201
)
def assign_admin_staff_service(
    staff_id: IntId,
    data: StaffServiceAssign,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Проверяем сотрудника
    employee = db.get(Staff, staff_id)

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    if not employee.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя назначить услугу неактивному сотруднику"
        )

    # 2. Проверяем услугу
    service = db.get(Service, data.service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    if not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя назначить неактивную услугу"
        )

    # 3. Проверяем, нет ли такого назначения
    existing_link = db.get(
        StaffService,
        (staff_id, data.service_id)
    )

    if existing_link is not None and existing_link.is_active:
        raise HTTPException(
            status_code=409,
            detail="Эта услуга уже назначена сотруднику"
        )

    # 4. Создаём связь сотрудника с услугой
    link = existing_link or StaffService(
        staff_id=staff_id,
        service_id=data.service_id
    )
    link.is_active = True

    db.add(link)

    # 5. Сохраняем изменения
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать назначение: конфликт данных"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось назначить услугу сотруднику"
        )

    return {
        "staff_id": staff_id,
        "service_id": data.service_id
    }


# Просмотр услуг конкретного сотрудника администратором
@router.get(
    "/api/admin/staff/{staff_id}/services",
    response_model=list[ServiceResponse]
)
def get_admin_staff_services(
    staff_id: IntId,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Проверяем существование сотрудника
    employee = db.get(Staff, staff_id)

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. Получаем назначенные сотруднику услуги
    services = db.scalars(
        select(Service)
        .join(
            StaffService,
            StaffService.service_id == Service.id
        )
        .where(StaffService.staff_id == staff_id, StaffService.is_active.is_(True))
        .order_by(Service.id)
    ).all()

    return services


# Удаление назначения услуги сотруднику
@router.delete(
    "/api/admin/staff/{staff_id}/services/{service_id}",
    status_code=204
)
def delete_admin_staff_service(
    staff_id: IntId,
    service_id: IntId,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем назначение
    link = db.scalar(
        select(StaffService)
        .where(
            StaffService.staff_id == staff_id,
            StaffService.service_id == service_id
        )
        .with_for_update()
    )

    if link is None:
        raise HTTPException(
            status_code=404,
            detail="Назначение услуги сотруднику не найдено"
        )

    # 2. Проверяем, есть ли связанные занятия
    linked_session = db.scalar(
        select(TrainingSession.id)
        .where(
            TrainingSession.staff_id == staff_id,
            TrainingSession.service_id == service_id,
            TrainingSession.status == 'open',
            TrainingSession.ends_at > func.clock_timestamp()
        )
        .limit(1)
    )

    if linked_session is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя удалить назначение: "
                "сотрудник уже связан с занятиями "
                "по этой услуге"
            )
        )

    # 3. Удаляем назначение
    link.is_active = False

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить назначение: имеются связанные занятия"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить назначение услуги"
        )

    return None
