from fastapi.staticfiles import StaticFiles
from datetime import datetime, timezone
from fastapi.middleware.cors import CORSMiddleware
from fastapi import FastAPI, HTTPException, Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text, select, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from database import engine
from routers import (
    auth,
    bookings,
    catalog,
    schedule,
    admin_services,
    admin_rooms,
    admin_sessions,
    admin_session_updates,
    admin_staff,
    admin_staff_accounts,
    admin_staff_services,
    admin_staff_photos,
)
from models import User, Staff, Booking, Session as TrainingSession
from schemas import (
    BookingResponse,
    AdminUserResponse,
    AdminUserStatusUpdate,
    AdminDashboardResponse,
)
from dependencies import get_db, get_current_admin


app = FastAPI(
    title="BluePulse API",
    description="Backend спортивного центра BluePulse",
    version="0.2.0",
)


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request, exc: RequestValidationError):
    # Сохраняем адрес поля и сообщение, не возвращая значения полей из запроса.
    errors = [
        {key: error[key] for key in ("loc", "msg", "type")}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


# Разрешаем браузеру открывать загруженные файлы
app.mount(
    "/static",
    StaticFiles(directory=str(admin_staff_photos.STATIC_DIR)),
    name="static",
)


# Разрешаем Frontend BluePulse обращаться к Backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "message": "Добро пожаловать в BluePulse!"
    }


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/db")
def database_health():
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text("SELECT COUNT(*) FROM services")
            )

            services_count = result.scalar_one()

        return {
            "database": "connected",
            "services_count": services_count,
        }

    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Не удалось подключиться к PostgreSQL"
        ) from exc


# Проверка доступа к административному API
@app.get("/api/admin/check")
def check_admin_access(
    admin: User = Depends(get_current_admin)
):
    return {
        "message": "Доступ администратора подтверждён",
        "admin_id": admin.id
    }


# Просмотр всех бронирований администратором
@app.get(
    "/api/admin/bookings",
    response_model=list[BookingResponse]
)
def get_admin_bookings(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    bookings = db.scalars(
        select(Booking)
        .order_by(
            Booking.booked_at.desc(),
            Booking.id.desc()
        )
    ).all()

    return bookings


# Отмена бронирования администратором
@app.patch(
    "/api/admin/bookings/{booking_id}/cancel",
    response_model=BookingResponse
)
def cancel_admin_booking(
    booking_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим бронирование любого клиента
    booking_ref = db.scalar(
        select(Booking)
        .where(Booking.id == booking_id)
    )

    if booking_ref is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 2. Блокируем занятие
    training = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == booking_ref.session_id)
        .with_for_update()
    )

    if training is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    # 3. Повторно читаем бронирование под блокировкой
    booking = db.scalar(
        select(Booking)
        .where(Booking.id == booking_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if booking is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 4. Проверяем статус бронирования
    if booking.status != "reserved":
        raise HTTPException(
            status_code=409,
            detail="Бронирование уже нельзя отменить"
        )

    # 5. Проверяем время занятия
    if training.starts_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=409,
            detail="Занятие уже началось или завершилось"
        )

    # 6. Отменяем бронирование
    booking.status = "cancelled"
    booking.cancelled_at = datetime.now(timezone.utc)

    # 7. Сохраняем изменения
    try:
        db.commit()
        db.refresh(booking)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось отменить бронирование"
        )

    return booking


# Просмотр конкретного бронирования администратором
@app.get(
    "/api/admin/bookings/{booking_id}",
    response_model=BookingResponse
)
def get_admin_booking(
    booking_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим бронирование
    booking = db.get(Booking, booking_id)

    # 2. Проверяем, существует ли оно
    if booking is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 3. Возвращаем данные бронирования
    return booking


# Просмотр всех пользователей администратором
@app.get(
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
@app.patch(
    "/api/admin/users/{user_id}/status",
    response_model=AdminUserResponse
)
def update_admin_user_status(
    user_id: int,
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
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус пользователя"
        )

    return user


# Статистика для административной панели
@app.get(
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

app.include_router(auth.router)

app.include_router(catalog.router)

app.include_router(schedule.router)

app.include_router(bookings.router)

app.include_router(admin_services.router)

app.include_router(admin_rooms.router)

app.include_router(admin_sessions.router)

app.include_router(admin_session_updates.router)

app.include_router(admin_staff.router)

app.include_router(admin_staff_accounts.router)

app.include_router(admin_staff_services.router)

app.include_router(admin_staff_photos.router)
