from business import database_conflict
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from dependencies import get_db, get_current_admin
from media import validate_image, store_image, remove_unused
from models import Staff, Service
from schemas import StaffCreate, StaffResponse, ServiceCreate, ServiceResponse
from validation import IntId
from routers.admin_staff import ensure_trainer_code

router = APIRouter(tags=['Изображения'])


def commit(db, new_file=None):
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        if new_file:
            new_file.unlink(missing_ok=True)
        raise HTTPException(409 if isinstance(exc, IntegrityError) else 503,
                            'Не удалось сохранить данные: проверьте уникальность кода и повторите') from exc


async def create_with_image(kind, data, photo, db):
    schema, model, field = (StaffCreate, Staff, 'photo_url') if kind == 'staff' else (ServiceCreate, Service, 'image_url')
    try:
        parsed = schema.model_validate_json(data)
    except ValidationError as exc:
        raise HTTPException(422, '; '.join(e['msg'] for e in exc.errors())) from exc
    values = parsed.model_dump()
    if not values.get('display_name', values.get('name', '')).strip():
        raise HTTPException(422, 'Название не может быть пустым')
    content = await validate_image(photo) if photo else None
    item = model(**values, is_active=True)
    if kind == 'staff':
        ensure_trainer_code(item)
    file = None
    if content is not None:
        file, url = store_image(kind, content)
        setattr(item, field, url)
    db.add(item)
    commit(db, file)
    return item


@router.post('/api/admin/media/staff', response_model=StaffResponse, status_code=201)
async def create_staff(data: str = Form(...), photo: UploadFile | None = File(None), admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return await create_with_image('staff', data, photo, db)


@router.post('/api/admin/media/services', response_model=ServiceResponse, status_code=201)
async def create_service(data: str = Form(...), photo: UploadFile | None = File(None), admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return await create_with_image('services', data, photo, db)


async def change_image(kind, item_id, photo, db):
    content = await validate_image(photo) if photo else None
    model, field = (Staff, 'photo_url') if kind == 'staff' else (Service, 'image_url')
    item = db.scalar(select(model).where(model.id == item_id).with_for_update().execution_options(populate_existing=True))
    if item is None:
        raise HTTPException(404, 'Запись не найдена')
    old_url = getattr(item, field)
    file, url = store_image(kind, content) if content is not None else (None, None)
    setattr(item, field, url)
    commit(db, file)
    remove_unused(db, old_url)
    return item


@router.post('/api/admin/staff/{staff_id}/photo', response_model=StaffResponse)
async def staff_photo(staff_id: IntId, photo: UploadFile = File(...), admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return await change_image('staff', staff_id, photo, db)


@router.delete('/api/admin/staff/{staff_id}/photo', response_model=StaffResponse)
async def delete_staff_photo(staff_id: IntId, admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return await change_image('staff', staff_id, None, db)


@router.post('/api/admin/services/{service_id}/image', response_model=ServiceResponse)
async def service_image(service_id: IntId, photo: UploadFile = File(...), admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return await change_image('services', service_id, photo, db)


@router.delete('/api/admin/services/{service_id}/image', response_model=ServiceResponse)
async def delete_service_image(service_id: IntId, admin=Depends(get_current_admin), db: Session = Depends(get_db)):
    return await change_image('services', service_id, None, db)
