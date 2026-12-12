from fastapi import HTTPException
from pydantic import AwareDatetime
from sqlalchemy import select, func, case
from models import Service, Room, Staff, Booking, Session as TrainingSession


# Общий запрос для получения занятий
def sessions_query():
    # Считаем бронирования для каждого занятия.
    # Отменённые бронирования не занимают места.
    booked_counts = (
        select(
            Booking.session_id,
            func.count(Booking.id).label("booked_count"),
        )
        .where(Booking.status != "cancelled")
        .group_by(Booking.session_id)
        .subquery()
    )

    # Если бронирований нет, считаем, что занято 0 мест.
    booked_count = func.coalesce(
        booked_counts.c.booked_count, 0
    )

    bookable = func.session_bookable(TrainingSession.id)
    return (
        select(
            TrainingSession.id,
            TrainingSession.service_id,
            Service.name.label("service_name"),
            Service.image_url.label("service_image_url"),
            TrainingSession.room_id,
            Room.name.label("room_name"),
            TrainingSession.staff_id,
            Staff.display_name.label("staff_name"),
            Staff.photo_url.label("staff_photo_url"),
            TrainingSession.starts_at,
            TrainingSession.ends_at,
            TrainingSession.capacity,
            TrainingSession.status,
            bookable.label('booking_available'),
            ((TrainingSession.status == 'open') & (TrainingSession.starts_at > func.clock_timestamp()) &
                TrainingSession.staff_id.is_not(None) & ~func.staff_available(TrainingSession.staff_id)).label('requires_staff_replacement'),
            ((TrainingSession.staff_id.is_(None)) | func.staff_available(TrainingSession.staff_id)).label('trainer_available'),
            select(func.count(Booking.id)).where(Booking.session_id == TrainingSession.id,
                Booking.status == 'reserved', TrainingSession.ends_at <= func.clock_timestamp())
                .correlate(TrainingSession).scalar_subquery().label('pending_attendance'),

            # Новые поля
            booked_count.label("booked_count"),
            (
                case((bookable, TrainingSession.capacity - booked_count), else_=0)
            ).label("available_spots"),
        )
        .join(
            Service,
            TrainingSession.service_id == Service.id
        )
        .join(
            Room,
            TrainingSession.room_id == Room.id
        )
        .outerjoin(
            Staff,
            TrainingSession.staff_id == Staff.id
        )
        .outerjoin(
            booked_counts,
            booked_counts.c.session_id == TrainingSession.id
        )
    )


def session_date_filters(
    starts_from: AwareDatetime | None = None,
    starts_before: AwareDatetime | None = None,
):
    if (
        starts_from is not None
        and starts_before is not None
        and starts_from >= starts_before
    ):
        raise HTTPException(
            status_code=422,
            detail="Конец периода должен быть позже начала",
        )

    filters = []
    if starts_from is not None:
        filters.append(TrainingSession.starts_at >= starts_from)
    if starts_before is not None:
        filters.append(TrainingSession.starts_at < starts_before)
    return filters
