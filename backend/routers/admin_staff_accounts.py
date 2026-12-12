from business import database_conflict
from validation import IntId, BigId
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from models import Role, User, Staff
from schemas import StaffResponse, StaffAccountCreate
from security import hash_password
from dependencies import get_db, get_current_admin


router = APIRouter()


# Создание учётной записи для существующего тренера
@router.post(
    "/api/admin/staff/{staff_id}/account",
    response_model=StaffResponse,
    status_code=201
)
def create_admin_staff_account(
    staff_id: IntId,
    data: StaffAccountCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # Находим тренера и блокируем запись на время операции
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Тренер не найден"
        )

    # Нельзя создавать второй аккаунт для того же тренера
    if employee.user_id is not None:
        raise HTTPException(
            status_code=409,
            detail="У тренера уже есть учётная запись"
        )

    # Находим роль сотрудника
    staff_role = db.scalar(
        select(Role).where(Role.code == "staff")
    )

    if staff_role is None:
        raise HTTPException(
            status_code=503,
            detail="Роль staff не настроена"
        )

    # Проверяем уникальность email
    email = str(data.email).strip().lower()

    existing_user = db.scalar(
        select(User).where(
            func.lower(User.email) == email
        )
    )

    if existing_user is not None:
        raise HTTPException(
            status_code=409,
            detail="Этот email уже занят"
        )

    # Создаём пользователя с ролью staff
    new_user = User(
        role_id=staff_role.id,
        full_name=employee.display_name,
        email=email,
        password_hash=hash_password(data.password),
        phone=None,
        is_active=True,
        created_at=datetime.now(timezone.utc)
    )

    db.add(new_user)

    try:
        # Получаем ID нового пользователя
        db.flush()

        # Привязываем аккаунт к карточке тренера
        employee.user_id = new_user.id

        # Сохраняем обе записи одной транзакцией
        db.commit()
        db.refresh(employee)

    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать аккаунт: конфликт данных"
        ) from exc

    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось создать аккаунт тренера"
        ) from exc

    return employee
