"""Compatibility exports; all media routes share one implementation."""
from pathlib import Path
from media import validate_image
from routers.admin_media import router
STATIC_DIR = Path(__file__).resolve().parents[1] / 'static'
STAFF_PHOTOS_DIR = STATIC_DIR / 'staff'
async def validate_staff_photo(photo):
    return await validate_image(photo), '.webp'
