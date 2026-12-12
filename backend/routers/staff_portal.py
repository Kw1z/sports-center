"""Staff-only projections and transactional attendance; never accept an owner ID."""
import os
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from dependencies import get_db, get_current_staff
from models import User, Staff, Service, StaffService, Booking, Session as Lesson
from schemas import StaffResponse, ServiceResponse
from session_queries import sessions_query, session_date_filters
from validation import BigId
from business import AttendanceUpdate, mark_attendance, complete_lesson

router = APIRouter(prefix="/api/staff/me", tags=["Кабинет тренера"])


def employee(user=Depends(get_current_staff), db: Session = Depends(get_db)):
    result = db.scalar(select(Staff).where(Staff.user_id == user.id))
    if result is None:
        raise HTTPException(404, "Профиль тренера не найден")
    if not result.is_active:
        raise HTTPException(403, "Профиль тренера отключён")
    return result


def owned_lesson(db, employee_id, lesson_id, lock=False):
    query = select(Lesson).where(Lesson.id == lesson_id, Lesson.staff_id == employee_id)
    if lock:
        query = query.with_for_update()
    result = db.scalar(query)
    if result is None:
        raise HTTPException(404, "Занятие не найдено")
    return result


@router.get("/profile")
def profile(staff=Depends(employee), db: Session = Depends(get_db)):
    services = db.scalars(select(Service).join(StaffService).where(StaffService.staff_id == staff.id, StaffService.is_active.is_(True))).all()
    return {"staff": StaffResponse.model_validate(staff).model_copy(update={"service_ids": [s.id for s in services]}),
            "services": [ServiceResponse.model_validate(s) for s in services]}


@router.get("/lessons")
def lessons(staff=Depends(employee), filters=Depends(session_date_filters), db: Session = Depends(get_db)):
    return [dict(row) for row in db.execute(sessions_query().where(
        Lesson.staff_id == staff.id, *filters).order_by(Lesson.starts_at)).mappings()]


def roster(db, lesson_id):
    # No email, password, phone, role or unrelated booking information in this projection.
    return [dict(row) for row in db.execute(select(
        Booking.id.label("booking_id"), User.full_name,
        Booking.status).join(User, User.id == Booking.client_id)
        .where(Booking.session_id == lesson_id).order_by(User.full_name, Booking.id)).mappings()]


@router.get("/lessons/{lesson_id}")
def lesson_detail(lesson_id: BigId, staff=Depends(employee), db: Session = Depends(get_db)):
    owned_lesson(db, staff.id, lesson_id)
    row = db.execute(sessions_query().where(Lesson.id == lesson_id)).mappings().one()
    return {"lesson": dict(row), "participants": roster(db, lesson_id)}


@router.patch("/lessons/{lesson_id}/bookings/{booking_id}/attendance")
def attendance(lesson_id: BigId, booking_id: BigId, data: AttendanceUpdate,
               staff=Depends(employee), db: Session = Depends(get_db)):
    return mark_attendance(db, owned_lesson(db, staff.id, lesson_id, True), booking_id, data)


@router.post("/lessons/{lesson_id}/complete")
def complete(lesson_id: BigId, staff=Depends(employee), db: Session = Depends(get_db)):
    return complete_lesson(db, owned_lesson(db, staff.id, lesson_id, True))


@router.get("/schedule-summary")
def schedule_summary(staff=Depends(employee), db: Session = Depends(get_db)):
    # Club calendar boundaries are independent of the selected UI period.
    zone = ZoneInfo(os.getenv("CLUB_TIMEZONE", "Europe/Moscow"))
    now = datetime.now(timezone.utc).astimezone(zone)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    row = db.execute(select(
        func.count().filter(Lesson.status.in_(("open", "completed")), Lesson.starts_at >= today,
                            Lesson.starts_at < today + timedelta(days=1)).label("today"),
        func.count().filter(Lesson.status.in_(("open", "completed")), Lesson.starts_at >= week,
                            Lesson.starts_at < week + timedelta(days=7)).label("week"),
        func.count().filter(Lesson.status == "completed", Lesson.starts_at >= month,
                            Lesson.starts_at < next_month).label("completed_month"),
    ).where(Lesson.staff_id == staff.id,
            Lesson.starts_at >= min(today, week, month),
            Lesson.starts_at < max(today + timedelta(days=1), week + timedelta(days=7), next_month))).mappings().one()
    return dict(row)
