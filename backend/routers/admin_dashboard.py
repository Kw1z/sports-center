from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from models import User, Staff, Booking, Session as TrainingSession
from admin_schemas import AdminDashboardResponse
from dependencies import get_db, get_current_admin


router = APIRouter()


# Проверка доступа к административному API
@router.get("/api/admin/check")
def check_admin_access(
    admin: User = Depends(get_current_admin)
):
    return {
        "message": "Доступ администратора подтверждён",
        "admin_id": admin.id
    }


# Статистика для административной панели
@router.get(
    "/api/admin/dashboard",
    response_model=AdminDashboardResponse
)
def get_admin_dashboard(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Пользователи
    total_users = db.scalar(
        select(func.count()).select_from(User)
    )

    active_users = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.is_active.is_(True))
    )

    # 2. Сотрудники
    total_staff = db.scalar(
        select(func.count()).select_from(Staff)
    )

    active_staff = db.scalar(
        select(func.count())
        .select_from(Staff)
        .where(Staff.is_active.is_(True))
    )

    # 3. Занятия
    total_sessions = db.scalar(
        select(func.count()).select_from(TrainingSession)
    )

    open_sessions = db.scalar(
        select(func.count())
        .select_from(TrainingSession)
        .where(TrainingSession.status == "open")
    )

    # 4. Бронирования
    total_bookings = db.scalar(
        select(func.count()).select_from(Booking)
    )

    reserved_bookings = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.status == "reserved")
    )

    cancelled_bookings = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.status == "cancelled")
    )

    # 5. Возвращаем показатели
    return {
        "total_users": total_users,
        "active_users": active_users,
        "total_staff": total_staff,
        "active_staff": active_staff,
        "total_sessions": total_sessions,
        "open_sessions": open_sessions,
        "total_bookings": total_bookings,
        "reserved_bookings": reserved_bookings,
        "cancelled_bookings": cancelled_bookings
    }
