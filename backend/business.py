"""Shared domain operations; the transaction gate is acquired before authorization."""
from datetime import datetime, timezone
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from models import Booking
import logging


def database_conflict(exc):
    code = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
    if code in ('40P01', '40001'):
        return HTTPException(409, 'Данные изменились одновременно. Повторите операцию',
                             headers={'X-BluePulse-Retry': code})
    if code == 'P0001':
        return HTTPException(409, exc.orig.diag.message_primary)
    if code in ('23502','23503','23505','23514','23P01','55P03'):
        return HTTPException(409, 'Конфликт расписания или связанных данных')
    logging.getLogger(__name__).error('Unexpected database failure, SQLSTATE=%s', code)
    if code and (code.startswith('08') or code in ('53300','57P01')):
        return HTTPException(503, 'База данных временно недоступна')
    return HTTPException(500, 'Внутренняя ошибка обработки данных')


def commit(db):
    try:
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        raise database_conflict(exc) from exc


class AttendanceUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Literal['attended', 'no_show']
    reason: str | None = Field(default=None, max_length=1000)


def mark_attendance(db, lesson, booking_id, data, admin=False):
    now = datetime.now(timezone.utc)
    if lesson.starts_at > now or lesson.status not in (('open', 'completed') if admin else ('open',)):
        raise HTTPException(409, 'Учёт доступен после начала; завершённое занятие исправляет администратор')
    booking = db.scalar(select(Booking).where(Booking.id == booking_id,
        Booking.session_id == lesson.id).with_for_update().execution_options(populate_existing=True))
    if booking is None:
        raise HTTPException(404, 'Запись не найдена')
    if booking.status == 'cancelled':
        raise HTTPException(409, 'Отменённую запись отмечать нельзя')
    if booking.status != data.status:
        if booking.status in ('attended', 'no_show') and not (data.reason or '').strip():
            raise HTTPException(422, 'Укажите причину исправления отметки')
        db.execute(text("SELECT set_config('bluepulse.reason', :reason, true)"), {'reason': (data.reason or '').strip()})
        booking.status = data.status
        commit(db)
    return {'booking_id': booking.id, 'status': booking.status}


def complete_lesson(db, lesson):
    if lesson.status == 'completed':
        return {'id': lesson.id, 'status': lesson.status}
    if lesson.status != 'open' or lesson.ends_at > datetime.now(timezone.utc):
        raise HTTPException(409, 'Завершить можно только закончившееся открытое занятие')
    if db.scalar(select(Booking.id).where(Booking.session_id == lesson.id,
        Booking.status == 'reserved').limit(1)) is not None:
        raise HTTPException(409, 'Сначала отметьте посещение всех участников')
    lesson.status = 'completed'
    commit(db)
    return {'id': lesson.id, 'status': lesson.status}
