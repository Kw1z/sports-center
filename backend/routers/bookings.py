from validation import IntId, BigId
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from models import Role, User, Service, Room, Staff, Booking, Session as TrainingSession
from schemas import BookingCreate, BookingResponse, BookedSessionSummary, MyBookingResponse
from dependencies import get_db, get_current_user


router = APIRouter()


@router.post(
    "/api/bookings",
    response_model=BookingResponse,
    status_code=201
)
def create_booking(
    data: BookingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # 1. Бронировать могут только клиенты
    role_code = db.scalar(
        select(Role.code).where(
            Role.id == current_user.role_id
        )
    )

    if role_code != "client":
        raise HTTPException(
            status_code=403,
            detail="Бронирование доступно только клиентам"
        )

    # 2. Блокируем занятие на время бронирования
    # Это защищает от одновременной записи сверх лимита
    training = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == data.session_id)
        .with_for_update()
    )

    if training is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    from sqlalchemy import text
    if not db.scalar(text('SELECT session_bookable(:id)'), {'id': training.id}):
        raise HTTPException(409, 'Запись приостановлена: занятие или назначенный ресурс недоступны')

    # 3. Проверяем доступность занятия
    if (
        training.status != "open"
        or training.starts_at <= datetime.now(timezone.utc)
    ):
        raise HTTPException(
            status_code=409,
            detail="Запись на занятие недоступна"
        )

    # 4. Проверяем повторную запись клиента
    duplicate = db.scalar(
        select(Booking.id).where(
            Booking.client_id == current_user.id,
            Booking.session_id == training.id,
            Booking.status != "cancelled",
        )
    )

    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail="Вы уже записаны на это занятие"
        )

    # 5. Считаем занятые места
    occupied = db.scalar(
        select(func.count(Booking.id)).where(
            Booking.session_id == training.id,
            Booking.status != "cancelled",
        )
    )

    if occupied >= training.capacity:
        raise HTTPException(
            status_code=409,
            detail="Свободных мест больше нет"
        )

    # 6. Получаем актуальную цену услуги
    service = db.get(Service, training.service_id)

    if service is None or not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Услуга недоступна"
        )

    # Сериализуем записи одного клиента на разные занятия, как и в PostgreSQL.
    client_active = db.scalar(
        select(User.is_active).where(User.id == current_user.id).with_for_update()
    )
    if not client_active:
        raise HTTPException(status_code=403, detail="Аккаунт недоступен")

    overlapping = db.scalar(
        select(Booking.id)
        .join(TrainingSession, TrainingSession.id == Booking.session_id)
        .where(
            Booking.client_id == current_user.id,
            Booking.status != "cancelled",
            TrainingSession.status != "cancelled",
            TrainingSession.starts_at < training.ends_at,
            TrainingSession.ends_at > training.starts_at,
        )
        .limit(1)
    )
    if overlapping is not None:
        raise HTTPException(
            status_code=409,
            detail="У вас уже есть запись на занятие в это время",
        )

    # 7. Создаём бронирование
    booking = Booking(
        client_id=current_user.id,
        session_id=training.id,
        service_id=service.id,
        price_at_booking=service.price,
        currency_at_booking=service.currency_code,
        status="reserved",
        booked_at=datetime.now(timezone.utc),
        cancelled_at=None,
    )

    db.add(booking)

    try:
        db.commit()
        db.refresh(booking)
    except DBAPIError as exc:
        db.rollback()
        if not isinstance(exc, IntegrityError) and getattr(exc.orig, "sqlstate", None) != "P0001":
            raise
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать бронирование"
        ) from exc

    return booking


# Получить бронирования текущего пользователя
@router.get(
    "/api/bookings/my",
    response_model=list[MyBookingResponse]
)
def get_my_bookings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    rows = db.execute(
        select(
            Booking,
            Service.name.label("service_name"),
            Service.image_url.label("service_image_url"),
            Room.name.label("room_name"),
            Staff.display_name.label("staff_name"),
            Staff.photo_url.label("staff_photo_url"),
            func.coalesce(Booking.starts_at_booking, TrainingSession.starts_at).label('starts_at'),
            func.coalesce(Booking.ends_at_booking, TrainingSession.ends_at).label('ends_at'),
            TrainingSession.status,
        )
        .join(TrainingSession, TrainingSession.id == Booking.session_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Room, Room.id == TrainingSession.room_id)
        .outerjoin(Staff, Staff.id == TrainingSession.staff_id)
        .where(Booking.client_id == current_user.id)
        .order_by(Booking.booked_at.desc())
    ).mappings().all()

    events = db.execute(text("SELECT session_id,booking_id,kind,created_at FROM business_events "
        "WHERE session_id IN (SELECT session_id FROM bookings WHERE client_id=:client) ORDER BY id"),
        {'client': current_user.id}).mappings().all()
    return [
        MyBookingResponse(
            **BookingResponse.model_validate(row[Booking]).model_dump(),
            session=BookedSessionSummary.model_validate(row),
            changes=[{'kind': e['kind'], 'created_at': e['created_at']} for e in events
                if e['session_id'] == row[Booking].session_id and
                (e['kind'] == 'resources' or e['booking_id'] == row[Booking].id)],
        )
        for row in rows
    ]


# Отмена бронирования текущим пользователем
@router.patch(
    "/api/bookings/{booking_id}/cancel",
    response_model=BookingResponse
)
def cancel_booking(
    booking_id: BigId,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # 1. Ищем бронирование только текущего клиента
    booking_ref = db.scalar(
        select(Booking).where(
            Booking.id == booking_id,
            Booking.client_id == current_user.id
        )
    )

    if booking_ref is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 2. Блокируем занятие, чтобы изменение числа
    # свободных мест согласовывалось с созданием записей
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
        .where(
            Booking.id == booking_id,
            Booking.client_id == current_user.id
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if booking is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 4. Проверяем, что запись ещё активна
    if booking.status != "reserved":
        raise HTTPException(
            status_code=409,
            detail="Бронирование уже нельзя отменить"
        )

    # 5. Отменять можно только до начала занятия
    if training.starts_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=409,
            detail="Занятие уже началось или завершилось"
        )

    # 6. Меняем статус и сохраняем время отмены
    booking.status = "cancelled"
    booking.cancelled_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(booking)

    return booking
