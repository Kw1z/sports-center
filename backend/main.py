from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import engine
from media import UPLOAD_DIR
from routers import staff_portal
from routers import (
    admin_bookings,
    admin_dashboard,
    admin_rooms,
    admin_services,
    admin_session_updates,
    admin_sessions,
    admin_staff,
    admin_staff_accounts,
    admin_staff_photos,
    admin_staff_services,
    admin_users,
    auth,
    bookings,
    catalog,
    schedule,
)


@asynccontextmanager
async def lifespan(_app):
    with engine.connect() as conn:
        privileged = conn.execute(text("SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user")).one()
        if any(privileged):
            raise RuntimeError("Backend требует ограниченную роль БД. Выполните provision_db.py и укажите DB_USER=bluepulse_app")
        try:
            conn.execute(text("SELECT token_version FROM public.users LIMIT 0"))
            conn.execute(text("SELECT key_hash FROM public.login_attempts LIMIT 0"))
            conn.execute(text("SELECT image_url FROM public.services LIMIT 0"))
        except SQLAlchemyError as exc:
            raise RuntimeError("Схема БД не обновлена. Выполните provision_db.py перед запуском backend") from exc
    yield


app = FastAPI(
    lifespan=lifespan,
    title="BluePulse API",
    description="Backend спортивного центра BluePulse",
    version="0.2.0",
)


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request: Request, exc: RequestValidationError):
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


app.include_router(auth.router)
app.mount('/uploads/staff', StaticFiles(directory=str(UPLOAD_DIR / 'staff')), name='staff-uploads')
app.mount('/uploads/services', StaticFiles(directory=str(UPLOAD_DIR / 'services')), name='service-uploads')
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
app.include_router(admin_bookings.router)
app.include_router(admin_users.router)
app.include_router(admin_dashboard.router)
app.include_router(staff_portal.router)
