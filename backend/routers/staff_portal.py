"""Staff-only projections and transactional attendance; never accept an owner ID."""
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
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
        Booking.id.label("booking_id"), Booking.client_id, User.full_name,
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


@router.get("/clients")
def clients(staff=Depends(employee), db: Session = Depends(get_db)):
    rows = db.execute(select(Booking.client_id, User.full_name, Booking.status,
        Lesson.id.label("lesson_id"), Lesson.starts_at, Service.name.label("service_name"))
        .join(Lesson, Lesson.id == Booking.session_id).join(User, User.id == Booking.client_id)
        .join(Service, Service.id == Lesson.service_id).where(Lesson.staff_id == staff.id)
        .order_by(User.full_name, Lesson.starts_at.desc())).mappings()
    result = {}
    now = datetime.now(timezone.utc)
    for row in rows:
        client = result.setdefault(row["client_id"], {"id": row["client_id"], "full_name": row["full_name"],
            "attended": 0, "no_show": 0, "upcoming": 0, "history": []})
        if row["status"] in ("attended", "no_show"):
            client[row["status"]] += 1
        if row["status"] == "reserved" and row["starts_at"] > now:
            client["upcoming"] += 1
        client["history"].append({k: row[k] for k in ("lesson_id", "starts_at", "service_name", "status")})
    return list(result.values())


def metrics(db, staff_id, filters):
    lessons = db.execute(sessions_query().where(Lesson.staff_id == staff_id, *filters)
                         .order_by(Lesson.starts_at)).mappings().all()
    ids = [row["id"] for row in lessons]
    bookings = db.execute(select(Booking.session_id, Booking.status).where(Booking.session_id.in_(ids))).all() if ids else []
    attended = sum(status == "attended" for _, status in bookings)
    absent = sum(status == "no_show" for _, status in bookings)
    active = [r for r in lessons if r["status"] != "cancelled"]
    occupancy = round(sum(r["booked_count"] / r["capacity"] for r in active) / len(active) * 100, 1) if active else 0
    services = {}; daily = {}
    zone = ZoneInfo(os.getenv("CLUB_TIMEZONE", "Europe/Moscow"))
    for row in lessons:
        if row["status"] != "completed":
            continue
        services[row["service_name"]] = services.get(row["service_name"], 0) + 1
        day = row["starts_at"].astimezone(zone).date().isoformat()
        daily[day] = daily.get(day, 0) + 1
    return {"completed": sum(r["status"] == "completed" for r in lessons), "visits": attended,
        "no_show": absent, "occupancy": occupancy,
        "attendance_rate": round(attended / (attended + absent) * 100, 1) if attended + absent else 0,
        "services": [{"name": name, "count": count} for name, count in services.items()],
        "daily": [{"date": day, "count": count} for day, count in sorted(daily.items())], "lessons": lessons}


@router.get("/statistics")
def statistics(staff=Depends(employee), filters=Depends(session_date_filters), db: Session = Depends(get_db)):
    result = metrics(db, staff.id, filters)
    del result["lessons"]
    return result


@router.get("/dashboard")
def dashboard(staff=Depends(employee), db: Session = Depends(get_db)):
    result = metrics(db, staff.id, [])
    lessons = result.pop("lessons")
    now = datetime.now(timezone.utc)
    zone = ZoneInfo(os.getenv("CLUB_TIMEZONE", "Europe/Moscow"))
    local = now.astimezone(zone)
    upcoming = [r for r in lessons if r["status"] == "open" and r["starts_at"] > now]
    upcoming_ids = [r["id"] for r in upcoming]
    registered = len(set(db.scalars(select(Booking.client_id).where(
        Booking.session_id.in_(upcoming_ids), Booking.status == "reserved")))) if upcoming_ids else 0
    result.update(display_name=staff.display_name,
        today=sum(r["status"] != "cancelled" and r["starts_at"].astimezone(zone).date() == local.date() for r in lessons),
        upcoming_count=len(upcoming), registered=registered,
        completed_month=sum(r["status"] == "completed" and r["starts_at"].astimezone(zone).strftime("%Y-%m") == local.strftime("%Y-%m") for r in lessons),
        next_lessons=[dict(r) for r in upcoming[:4]])
    return result
