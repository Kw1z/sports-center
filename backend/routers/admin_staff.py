from business import database_conflict
from media import remove_unused
from validation import IntId, BigId
from uuid import uuid4
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from models import User, Staff, Service, Session as TrainingSession, StaffService
from schemas import StaffResponse, StaffCreate, StaffUpdate, StaffStatusUpdate
from dependencies import get_db, get_current_admin


router = APIRouter()


@router.get('/api/admin/staff/{staff_id}/impact')
def staff_impact(staff_id: IntId, admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    upcoming = db.scalars(select(TrainingSession.id).where(TrainingSession.staff_id == staff_id,
        TrainingSession.status == 'open', TrainingSession.ends_at > now).order_by(TrainingSession.starts_at)).all()
    pending = db.scalars(select(TrainingSession.id).where(TrainingSession.staff_id == staff_id,
        TrainingSession.status == 'open', TrainingSession.ends_at <= now).order_by(TrainingSession.starts_at)).all()
    return {'upcoming': upcoming, 'pending': pending}


# Просмотр всех сотрудников администратором
@router.get(
    "/api/admin/staff",
    response_model=list[StaffResponse]
)
def get_admin_staff(
    service_id: int | None = Query(default=None, gt=0, le=2**31-1),
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    query = select(Staff)
    if service_id is not None:
        query = query.join(StaffService, StaffService.staff_id == Staff.id).where(
            StaffService.service_id == service_id,
            Staff.is_active.is_(True),
            StaffService.is_active.is_(True),
            func.staff_available(Staff.id),
        )

    employees = db.scalars(query.order_by(Staff.id)).all()
    links = db.execute(select(StaffService.staff_id, StaffService.service_id).where(StaffService.is_active.is_(True))).all()
    by_staff = {}
    for employee_id, assigned_id in links:
        by_staff.setdefault(employee_id, []).append(assigned_id)
    return [StaffResponse.model_validate(employee).model_copy(update={"service_ids": by_staff.get(employee.id, [])})
            for employee in employees]


def ensure_trainer_code(employee: Staff):
    profile_text = (employee.direction, employee.specialization, employee.description)
    if (
        employee.code is None
        and employee.experience_years is not None
        and all(value and value.strip() for value in profile_text)
    ):
        employee.code = f"trainer_{uuid4().hex}"


# Создание нового сотрудника администратором
@router.post(
    "/api/admin/staff",
    response_model=StaffResponse,
    status_code=201
)
def create_admin_staff(
    data: StaffCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Убираем лишние пробелы
    name = data.display_name.strip()
    position = data.position.strip()

    # 2. Проверяем имя и должность
    if not name or not position:
        raise HTTPException(
            status_code=422,
            detail="Имя и должность не могут быть пустыми"
        )

    # 3. Проверяем уникальность кода тренера
    if data.code is not None:
        existing_code = db.scalar(
            select(Staff.id).where(
                Staff.code == data.code
            )
        )

        if existing_code is not None:
            raise HTTPException(
                status_code=409,
                detail="Тренер с таким кодом уже существует"
            )

    # 4. Создаём сотрудника
    employee = Staff(
        user_id=None,
        display_name=name,
        position=position,
        is_active=True,
        code=data.code,
        direction=data.direction,
        specialization=data.specialization,
        experience_years=data.experience_years,
        description=data.description
    )

    ensure_trainer_code(employee)

    # 5. Сохраняем в PostgreSQL
    db.add(employee)

    try:
        db.commit()
        db.refresh(employee)

    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать сотрудника: конфликт данных"
        ) from exc

    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось создать сотрудника"
        ) from exc

    return employee


# Редактирование сотрудника администратором
@router.patch(
    "/api/admin/staff/{staff_id}",
    response_model=StaffResponse
)
def update_admin_staff(
    staff_id: IntId,
    data: StaffUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим сотрудника
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    db.autoflush = False
    # 2. Проверяем имя и должность
    new_name = data.display_name.strip()
    new_position = data.position.strip()

    if not new_name or not new_position:
        raise HTTPException(
            status_code=422,
            detail="Имя и должность не могут быть пустыми"
        )

    # 3. Проверяем уникальность нового кода тренера
    if data.code is not None and data.code != employee.code:
        existing_code = db.scalar(
            select(Staff.id).where(
                Staff.code == data.code,
                Staff.id != staff_id
            )
        )

        if existing_code is not None:
            raise HTTPException(
                status_code=409,
                detail="Тренер с таким кодом уже существует"
            )

        employee.code = data.code

    # 4. Обновляем имя и должность
    employee.display_name = new_name
    employee.position = new_position

    # 5. Обновляем дополнительные данные тренера
    # Только если администратор передал соответствующее поле

    if "direction" in data.model_fields_set:
        employee.direction = data.direction

    if "specialization" in data.model_fields_set:
        employee.specialization = data.specialization

    if "experience_years" in data.model_fields_set:
        employee.experience_years = data.experience_years

    if "description" in data.model_fields_set:
        employee.description = data.description

    ensure_trainer_code(employee)

    if data.is_active is None and "is_active" in data.model_fields_set:
        raise HTTPException(422, "Активность не может быть null")
    if data.is_active is False and db.scalar(select(TrainingSession.id).where(
        TrainingSession.staff_id == staff_id, TrainingSession.ends_at > datetime.now(timezone.utc),
        TrainingSession.status.in_(["open"])).limit(1)) is not None:
        raise HTTPException(409, "У сотрудника есть предстоящие занятия")
    if data.service_ids is not None:
        desired = set(data.service_ids)
        if len(desired) != len(data.service_ids) or any(type(i) is not int or not 0 < i <= 2**31-1 for i in desired):
            raise HTTPException(422, "Некорректные назначения услуг")
        current = set(db.scalars(select(StaffService.service_id).where(StaffService.staff_id == staff_id, StaffService.is_active.is_(True))))
        for service_id in desired - current:
            service = db.get(Service, service_id)
            if service is None or not service.is_active or not (data.is_active if data.is_active is not None else employee.is_active):
                raise HTTPException(409, "Нельзя назначить недоступную услугу или неактивного сотрудника")
            link = db.get(StaffService, (staff_id, service_id))
            if link is None:
                db.add(StaffService(staff_id=staff_id, service_id=service_id))
            else:
                link.is_active = True
        for service_id in current - desired:
            if db.scalar(select(TrainingSession.id).where(TrainingSession.staff_id == staff_id,
                         TrainingSession.service_id == service_id, TrainingSession.status == 'open',
                         TrainingSession.ends_at > datetime.now(timezone.utc)).limit(1)) is not None:
                raise HTTPException(409, "Назначение используется в занятиях")
            db.get(StaffService, (staff_id, service_id)).is_active = False
    if data.is_active is not None:
        employee.is_active = data.is_active

    # 6. Сохраняем изменения в PostgreSQL
    try:
        db.commit()
        db.refresh(employee)

    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось сохранить сотрудника: конфликт данных"
        ) from exc

    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить данные сотрудника"
        ) from exc

    assigned = list(db.scalars(select(StaffService.service_id).where(StaffService.staff_id == staff_id, StaffService.is_active.is_(True))))
    return StaffResponse.model_validate(employee).model_copy(update={"service_ids": assigned})


# Включение и отключение сотрудника администратором
@router.patch(
    "/api/admin/staff/{staff_id}/status",
    response_model=StaffResponse
)
def update_admin_staff_status(
    staff_id: IntId,
    data: StaffStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим сотрудника
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. При отключении проверяем занятия
    if employee.is_active and not data.is_active:
        now = datetime.now(timezone.utc)

        existing_session = db.scalar(
            select(TrainingSession.id)
            .where(
                TrainingSession.staff_id == staff_id,
                TrainingSession.ends_at > now,
                TrainingSession.status.in_(["open"])
            )
            .limit(1)
        )

        if existing_session is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Нельзя отключить сотрудника: "
                    "у него есть предстоящие или "
                    "незавершённые занятия"
                )
            )

    # 3. Меняем статус сотрудника
    employee.is_active = data.is_active

    # 4. Сохраняем изменения
    try:
        db.commit()
        db.refresh(employee)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус сотрудника"
        )

    return employee


# Безопасное удаление сотрудника администратором
@router.delete(
    "/api/admin/staff/{staff_id}",
    status_code=204
)
def delete_admin_staff(
    staff_id: IntId,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем сотрудника
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. Проверяем связь с учётной записью
    if employee.user_id is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника, связанного с пользователем"
        )

    # 3. Проверяем все занятия сотрудника
    existing_session = db.scalar(
        select(TrainingSession.id)
        .where(TrainingSession.staff_id == staff_id)
        .limit(1)
    )

    if existing_session is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника: у него есть занятия"
        )

    # 4. Проверяем назначенные услуги
    existing_link = db.scalar(
        select(StaffService.staff_id)
        .where(StaffService.staff_id == staff_id)
        .limit(1)
    )

    if existing_link is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника: ему назначены услуги"
        )

    # 5. Удаляем сотрудника
    old_image_url = employee.photo_url
    db.delete(employee)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника: имеются связанные данные"
        )
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить сотрудника"
        )

    remove_unused(db, old_image_url)
    return None
