from io import BytesIO
import warnings
from PIL import Image, UnidentifiedImageError
from validation import IntId, BigId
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

    expected = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as image:
                if image.format != expected[photo.content_type]:
                    raise ValueError("Неверный формат")
                if image.width > 6000 or image.height > 6000 or image.width * image.height > 16_000_000:
                    raise ValueError("Слишком большое разрешение")
                image.verify()
            with Image.open(BytesIO(content)) as image:
                image.load()
                output = BytesIO()
                image.convert("RGB").save(output, format="WEBP", quality=90)
        return output.getvalue(), ".webp"
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(422, "Некорректное изображение или слишком большое разрешение") from exc


# Загрузка фотографии сотрудника администратором
@router.post(
    "/api/admin/staff/{staff_id}/photo",
    response_model=StaffResponse,
)
async def upload_admin_staff_photo(
    staff_id: IntId,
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
