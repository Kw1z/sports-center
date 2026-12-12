from validation import IntId, BigId
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from models import User, Service, Staff, Session as TrainingSession
from schemas import SessionResponse
from dependencies import get_db, get_current_staff
from session_queries import sessions_query, session_date_filters


router = APIRouter()


# Получить список предстоящих занятий
@router.get(
    "/api/sessions",
    response_model=list[SessionResponse]
)
def get_sessions(
    date_filters=Depends(session_date_filters),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        sessions_query()
        .where(
            TrainingSession.status == "open",
            func.session_bookable(TrainingSession.id),
            Service.is_active.is_(True),
            TrainingSession.starts_at >= datetime.now(timezone.utc),
            *date_filters,
        )
        .order_by(TrainingSession.starts_at)
    ).mappings().all()

    return [dict(row) for row in rows]


# Получить одно занятие по ID
@router.get(
    "/api/sessions/{session_id}",
    response_model=SessionResponse
)
def get_session(
    session_id: BigId,
    db: Session = Depends(get_db)
):
    row = db.execute(
        sessions_query()
        .where(
            TrainingSession.id == session_id,
            TrainingSession.status == "open",
            func.session_bookable(TrainingSession.id),
            Service.is_active.is_(True),
            TrainingSession.starts_at >= datetime.now(timezone.utc)
        )
    ).mappings().one_or_none()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    return dict(row)


# Просмотр собственного расписания сотрудника
@router.get(
    "/api/staff/me/sessions",
    response_model=list[SessionResponse]
)
def get_my_staff_sessions(
    current_user: User = Depends(get_current_staff),
    date_filters=Depends(session_date_filters),
    db: Session = Depends(get_db)
):
    # 1. Находим записи сотрудника,
    # связанные с текущим пользователем
    staff_ids = db.scalars(
        select(Staff.id)
        .where(Staff.user_id == current_user.id)
    ).all()

    if not staff_ids:
        raise HTTPException(
            status_code=404,
            detail="Профиль сотрудника не связан с учётной записью"
        )

    # 2. Получаем только занятия этого сотрудника
    rows = db.execute(
        sessions_query()
        .where(TrainingSession.staff_id.in_(staff_ids), *date_filters)
        .order_by(TrainingSession.starts_at)
    ).mappings().all()

    return [dict(row) for row in rows]
