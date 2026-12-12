"""Administrative fallback uses exactly the same domain rules as staff."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from dependencies import get_db, get_current_admin
from models import Session as Lesson
from business import AttendanceUpdate, mark_attendance, complete_lesson
from routers.staff_portal import roster
from session_queries import sessions_query
from validation import BigId

router = APIRouter(prefix='/api/admin/sessions')


def lesson(db, lesson_id):
    result = db.scalar(select(Lesson).where(Lesson.id == lesson_id).with_for_update())
    if result is None:
        raise HTTPException(404, 'Занятие не найдено')
    return result


@router.get('/{lesson_id}/participants')
def participants(lesson_id: BigId, admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    row = db.execute(sessions_query().where(Lesson.id == lesson_id)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, 'Занятие не найдено')
    events = db.execute(text('SELECT id,kind,actor_id,previous_value,new_value,reason,created_at '
                             'FROM business_events WHERE session_id=:id ORDER BY id'), {'id': lesson_id}).mappings().all()
    return {'lesson': dict(row), 'participants': roster(db, lesson_id), 'events': [dict(e) for e in events]}


@router.patch('/{lesson_id}/bookings/{booking_id}/attendance')
def attendance(lesson_id: BigId, booking_id: BigId, data: AttendanceUpdate,
               admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return mark_attendance(db, lesson(db, lesson_id), booking_id, data, admin=True)


@router.post('/{lesson_id}/complete')
def complete(lesson_id: BigId, admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return complete_lesson(db, lesson(db, lesson_id))
