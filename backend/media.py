"""Bounded decoding and persistent storage shared by staff and services."""
import logging
import os
import re
import warnings
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from models import Staff, Service

UPLOAD_DIR = Path(os.getenv('BLUEPULSE_UPLOAD_DIR', '').strip() or str(Path(__file__).parent / 'uploads')).resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
for _kind in ('staff', 'services'):
    (UPLOAD_DIR / _kind).mkdir(parents=True, exist_ok=True)
MAX_SIZE = 5 * 1024 * 1024
FORMATS = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}


async def validate_image(photo: UploadFile) -> bytes:
    if photo.content_type not in FORMATS:
        raise HTTPException(415, 'Разрешены только JPG, PNG и WebP')
    content = await photo.read(MAX_SIZE + 1)
    if len(content) > MAX_SIZE:
        raise HTTPException(413, 'Изображение должно быть не больше 5 МБ')
    if not content:
        raise HTTPException(422, 'Файл пустой')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as image:
                if image.format != FORMATS[photo.content_type] or getattr(image, 'n_frames', 1) != 1:
                    raise ValueError('Unexpected or animated image')
                if max(image.size) > 6000 or image.width * image.height > 16_000_000:
                    raise ValueError('Resolution limit')
                image.verify()
            with Image.open(BytesIO(content)) as image:
                image.load()
                image = ImageOps.exif_transpose(image)
                image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                rgba = image.convert('RGBA')
                clean = Image.new('RGB', rgba.size, '#f4f8fe')
                clean.paste(rgba, mask=rgba.getchannel('A'))
                output = BytesIO()
                clean.save(output, format='WEBP', quality=85, method=4)
                return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(422, 'Повреждённое изображение или недопустимое разрешение') from exc


def store_image(kind: str, content: bytes) -> tuple[Path, str]:
    directory = UPLOAD_DIR / kind
    file = directory / (uuid4().hex + '.webp')
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with file.open('xb') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
    except OSError as exc:
        try:
            file.unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).warning('Incomplete image retained: %s', file.name)
        raise HTTPException(503, 'Не удалось сохранить изображение') from exc
    return file, f'/uploads/{kind}/{file.name}'


def remove_unused(db, url: str | None):
    # Never unlink legacy/bundled files or a user-controlled path.
    if not url or not re.fullmatch(r'/uploads/(staff|services)/[a-f0-9]{32}\.webp', url):
        return
    if db.scalar(select(Staff.id).where(Staff.photo_url == url).limit(1)) is not None:
        return
    if db.scalar(select(Service.id).where(Service.image_url == url).limit(1)) is not None:
        return
    try:
        (UPLOAD_DIR / url.removeprefix('/uploads/')).unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).warning('Unused media retained for cleanup: %s', url)
