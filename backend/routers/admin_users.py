from business import database_conflict
from validation import IntId, BigId
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func
from datetime import datetime, timezone
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from models import User, Booking, Staff, Session as Lesson
from admin_schemas import AdminUserResponse, AdminUserStatusUpdate
from dependencies import get_db, get_current_admin


router = APIRouter()


@router.get('/api/admin/users/{user_id}/impact')
def user_impact(user_id: BigId, admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    future = db.scalar(select(func.count(Booking.id)).join(Lesson, Lesson.id == Booking.session_id)
        .where(Booking.client_id == user_id, Booking.status == 'reserved', Lesson.starts_at > now))
    lessons = db.scalars(select(Lesson.id).join(Staff, Staff.id == Lesson.staff_id)
        .where(Staff.user_id == user_id, Lesson.status == 'open', Lesson.starts_at > now).order_by(Lesson.starts_at)).all()
    pending = db.scalars(select(Lesson.id).join(Staff, Staff.id == Lesson.staff_id)
        .where(Staff.user_id == user_id, Lesson.status == 'open', Lesson.starts_at <= now).order_by(Lesson.starts_at)).all()
    return {'future_bookings_to_cancel': future, 'affected_lessons': lessons, 'pending_lessons': pending}


# Просмотр всех пользователей администратором
@router.get(
    "/api/admin/users",
    response_model=list[AdminUserResponse]
)
def get_admin_users(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    users = db.scalars(
        select(User)
        .order_by(User.id)
    ).all()

    return users


# Блокировка и разблокировка пользователя администратором
@router.patch(
    "/api/admin/users/{user_id}/status",
    response_model=AdminUserResponse
)
def update_admin_user_status(
    user_id: BigId,
    data: AdminUserStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем запись пользователя
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь не найден"
        )

    # 2. Запрещаем администратору блокировать самого себя
    if user.id == admin.id and not data.is_active:
        raise HTTPException(
            status_code=409,
            detail="Администратор не может заблокировать самого себя"
        )

    # 3. Меняем статус пользователя
    user.is_active = data.is_active

    # 4. Сохраняем изменения в PostgreSQL
    try:
        db.commit()
        db.refresh(user)
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус пользователя"
        )

    return user
