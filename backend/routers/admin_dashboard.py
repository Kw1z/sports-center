from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.orm import Session
import os
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from models import User, Staff, Service, Booking, Session as TrainingSession
from session_queries import sessions_query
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

    now = datetime.now(timezone.utc)
    club_day = now.astimezone(ZoneInfo(os.getenv("CLUB_TIMEZONE", "Europe/Moscow"))).date()
    zone = ZoneInfo(os.getenv("CLUB_TIMEZONE", "Europe/Moscow"))
    start = datetime.combine(club_day, time(), zone)
    end = datetime.combine(club_day + timedelta(days=1), time(), zone)
    today_filter = (TrainingSession.starts_at >= start, TrainingSession.starts_at < end,
                    TrainingSession.status != "cancelled")
    today_rows = db.execute(sessions_query().where(*today_filter)).mappings().all()
    upcoming = db.execute(sessions_query().where(TrainingSession.starts_at > now,
        TrainingSession.status == "open", Service.is_active.is_(True))
        .order_by(TrainingSession.starts_at, TrainingSession.id).limit(4)).mappings().all()
    # 5. Возвращаем показатели
    return {
        "sessions_today": len(today_rows),
        "bookings_today": db.scalar(select(func.count(Booking.id)).where(Booking.booked_at >= start, Booking.booked_at < end)),
        "available_today": sum(max(0, r["available_spots"]) for r in today_rows if r["status"] == "open" and r["starts_at"] > now),
        "active_services": db.scalar(select(func.count(Service.id)).where(Service.is_active.is_(True))),
        "upcoming_sessions": [dict(r) for r in upcoming],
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
