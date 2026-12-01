from uuid import uuid4
from pathlib import Path
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from models import User, Staff
from schemas import StaffResponse
from dependencies import get_db, get_current_admin


router = APIRouter()


# Папка для загруженных фотографий сотрудников
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


STAFF_PHOTOS_DIR = STATIC_DIR / "staff"
STAFF_PHOTOS_DIR.mkdir(parents=True, exist_ok=True)


# Максимальный размер фотографии — 5 МБ
MAX_STAFF_PHOTO_SIZE = 5 * 1024 * 1024


# Проверяем загружаемую фотографию
async def validate_staff_photo(
    photo: UploadFile,
) -> tuple[bytes, str]:

    allowed_types = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }

    if photo.content_type not in allowed_types:
        raise HTTPException(
            status_code=415,
            detail="Разрешены только JPG, PNG и WebP",
        )

    # Читаем не больше 5 МБ + 1 байт
    content = await photo.read(MAX_STAFF_PHOTO_SIZE + 1)

    if len(content) > MAX_STAFF_PHOTO_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Фотография должна быть не больше 5 МБ",
        )

    if not content:
        raise HTTPException(
            status_code=422,
            detail="Файл пустой",
        )

    # Проверяем сигнатуру файла, а не только его название
    is_jpeg = content.startswith(b"\xff\xd8\xff")
    is_png = content.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = (
        len(content) >= 12
        and content[:4] == b"RIFF"
        and content[8:12] == b"WEBP"
    )

    valid_image = (
        (photo.content_type == "image/jpeg" and is_jpeg)
        or (photo.content_type == "image/png" and is_png)
        or (photo.content_type == "image/webp" and is_webp)
    )

    if not valid_image:
        raise HTTPException(
            status_code=422,
            detail="Содержимое файла не соответствует формату",
        )

    extension = allowed_types[photo.content_type]

    return content, extension


# Загрузка фотографии сотрудника администратором
@router.post(
    "/api/admin/staff/{staff_id}/photo",
    response_model=StaffResponse,
)
async def upload_admin_staff_photo(
    staff_id: int,
    photo: UploadFile = File(...),
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    # Проверяем существование сотрудника
    employee = db.get(Staff, staff_id)

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден",
        )

    # Проверяем фотографию
    content, extension = await validate_staff_photo(photo)

    # Создаём уникальное имя файла
    filename = f"{uuid4().hex}{extension}"
    new_file = STAFF_PHOTOS_DIR / filename
    new_url = f"/static/staff/{filename}"

    # Запоминаем старую фотографию
    old_url = employee.photo_url

    # Сохраняем новый файл
    try:
        new_file.write_bytes(content)
    except OSError:
        raise HTTPException(
            status_code=500,
            detail="Не удалось сохранить фотографию",
        )

    # Сохраняем адрес фотографии в PostgreSQL
    employee.photo_url = new_url

    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        new_file.unlink(missing_ok=True)

        raise HTTPException(
            status_code=500,
            detail="Не удалось обновить фотографию сотрудника",
        )

    # Удаляем старую фотографию после успешного обновления
    if old_url and old_url.startswith("/static/staff/"):
        old_filename = old_url.removeprefix("/static/staff/")

        if Path(old_filename).name == old_filename:
            old_file = STAFF_PHOTOS_DIR / old_filename

            try:
                old_file.unlink(missing_ok=True)
            except OSError:
                pass

    return employee
