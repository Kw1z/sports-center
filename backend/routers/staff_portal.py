"""Staff-only projections and transactional attendance; never accept an owner ID."""
import os
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, func
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from dependencies import get_db, get_current_staff
from models import User, Staff, Service, StaffService, Booking, Session as Lesson
from schemas import StaffResponse, ServiceResponse
from session_queries import sessions_query, session_date_filters
from validation import BigId

router = APIRouter(prefix="/api/staff/me", tags=["Кабинет тренера"])


def commit_transition(db):
    try:
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        # A concurrent admin edit/cancellation or a database invariant must not
        # result in a partial write or expose raw SQL to the caller.
        if getattr(exc.orig, "sqlstate", "") in ("P0001", "23514", "23503", "40P01", "40001"):
            raise HTTPException(409, "Данные занятия изменились. Обновите страницу и повторите действие") from exc
        raise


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
    services = db.scalars(select(Service).join(StaffService).where(StaffService.staff_id == staff.id)).all()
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


class AttendanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["attended", "no_show"]


@router.patch("/lessons/{lesson_id}/bookings/{booking_id}/attendance")
def attendance(lesson_id: BigId, booking_id: BigId, data: AttendanceUpdate,
               staff=Depends(employee), db: Session = Depends(get_db)):
    lesson = owned_lesson(db, staff.id, lesson_id, True)
    if lesson.status != "open" or lesson.starts_at > datetime.now(timezone.utc):
        raise HTTPException(409, "Отмечать посещение можно только у начавшегося открытого занятия")
    booking = db.scalar(select(Booking).where(Booking.id == booking_id,
        Booking.session_id == lesson_id).with_for_update().execution_options(populate_existing=True))
    if booking is None:
        raise HTTPException(404, "Запись не найдена")
    if booking.status == data.status:
        return {"booking_id": booking.id, "status": booking.status}
    if booking.status != "reserved":
        raise HTTPException(409, "Итоговая отметка уже сохранена; отменённые записи не отмечаются")
    booking.status = data.status
    commit_transition(db)
    return {"booking_id": booking.id, "status": booking.status}


@router.post("/lessons/{lesson_id}/complete")
def complete(lesson_id: BigId, staff=Depends(employee), db: Session = Depends(get_db)):
    lesson = owned_lesson(db, staff.id, lesson_id, True)
    if lesson.status == "completed":
        return {"id": lesson.id, "status": lesson.status}
    if lesson.status != "open" or lesson.ends_at > datetime.now(timezone.utc):
        raise HTTPException(409, "Завершить можно только закончившееся открытое занятие")
    if db.scalar(select(Booking.id).where(Booking.session_id == lesson_id,
                                         Booking.status == "reserved").limit(1)) is not None:
        raise HTTPException(409, "Сначала отметьте посещение всех записавшихся клиентов")
    lesson.status = "completed"
    commit_transition(db)
    return {"id": lesson.id, "status": lesson.status}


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
        func.count().filter(Lesson.status != "cancelled", Lesson.starts_at >= today,
                            Lesson.starts_at < today + timedelta(days=1)).label("today"),
        func.count().filter(Lesson.status != "cancelled", Lesson.starts_at >= week,
                            Lesson.starts_at < week + timedelta(days=7)).label("week"),
        func.count().filter(Lesson.status == "completed", Lesson.starts_at >= month,
                            Lesson.starts_at < next_month).label("completed_month"),
    ).where(Lesson.staff_id == staff.id,
            Lesson.starts_at >= min(today, week, month),
            Lesson.starts_at < max(today + timedelta(days=1), week + timedelta(days=7), next_month))).mappings().one()
    return dict(row)
