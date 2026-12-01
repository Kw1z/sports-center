from uuid import uuid4
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from datetime import datetime, timezone
from fastapi.middleware.cors import CORSMiddleware
from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text, select, func
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session
from database import engine
from routers import (
    auth,
    bookings,
    catalog,
    schedule,
    admin_services,
    admin_rooms,
    admin_sessions,
    admin_session_updates,
)
from models import (
    Role,
    User,
    Service,
    Staff,
    Booking,
    Session as TrainingSession,
    StaffService,
)
from schemas import (
    ServiceResponse,
    BookingResponse,
    StaffResponse,
    StaffCreate,
    StaffAccountCreate,
    StaffUpdate,
    StaffServiceAssign,
    StaffStatusUpdate,
    AdminUserResponse,
    AdminUserStatusUpdate,
    AdminDashboardResponse,
)
from security import hash_password
from dependencies import get_db, get_current_admin


app = FastAPI(
    title="BluePulse API",
    description="Backend спортивного центра BluePulse",
    version="0.2.0",
)


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request, exc: RequestValidationError):
    # Сохраняем адрес поля и сообщение, не возвращая значения полей из запроса.
    errors = [
        {key: error[key] for key in ("loc", "msg", "type")}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


# Папка для загруженных фотографий сотрудников
STATIC_DIR = Path(__file__).resolve().parent / "static"
STAFF_PHOTOS_DIR = STATIC_DIR / "staff"

# Создаём папки автоматически, если их ещё нет
STAFF_PHOTOS_DIR.mkdir(parents=True, exist_ok=True)

# Разрешаем браузеру открывать загруженные файлы
app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static",
)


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


# Проверка доступа к административному API
@app.get("/api/admin/check")
def check_admin_access(
    admin: User = Depends(get_current_admin)
):
    return {
        "message": "Доступ администратора подтверждён",
        "admin_id": admin.id
    }


# Просмотр всех сотрудников администратором
@app.get(
    "/api/admin/staff",
    response_model=list[StaffResponse]
)
def get_admin_staff(
    service_id: int | None = Query(default=None, gt=0),
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    query = select(Staff)
    if service_id is not None:
        query = query.join(StaffService, StaffService.staff_id == Staff.id).where(
            StaffService.service_id == service_id,
            Staff.is_active.is_(True),
        )

    return db.scalars(query.order_by(Staff.id)).all()


# Загрузка фотографии сотрудника администратором
@app.post(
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


def ensure_trainer_code(employee: Staff):
    profile_text = (employee.direction, employee.specialization, employee.description)
    if (
        employee.code is None
        and employee.experience_years is not None
        and all(value and value.strip() for value in profile_text)
    ):
        employee.code = f"trainer_{uuid4().hex}"


# Создание нового сотрудника администратором
@app.post(
    "/api/admin/staff",
    response_model=StaffResponse,
    status_code=201
)
def create_admin_staff(
    data: StaffCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Убираем лишние пробелы
    name = data.display_name.strip()
    position = data.position.strip()

    # 2. Проверяем имя и должность
    if not name or not position:
        raise HTTPException(
            status_code=422,
            detail="Имя и должность не могут быть пустыми"
        )

    # 3. Проверяем уникальность кода тренера
    if data.code is not None:
        existing_code = db.scalar(
            select(Staff.id).where(
                Staff.code == data.code
            )
        )

        if existing_code is not None:
            raise HTTPException(
                status_code=409,
                detail="Тренер с таким кодом уже существует"
            )

    # 4. Создаём сотрудника
    employee = Staff(
        user_id=None,
        display_name=name,
        position=position,
        is_active=True,
        code=data.code,
        direction=data.direction,
        specialization=data.specialization,
        experience_years=data.experience_years,
        description=data.description
    )

    ensure_trainer_code(employee)

    # 5. Сохраняем в PostgreSQL
    db.add(employee)

    try:
        db.commit()
        db.refresh(employee)

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать сотрудника: конфликт данных"
        ) from exc

    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось создать сотрудника"
        ) from exc

    return employee


# Создание учётной записи для существующего тренера
@app.post(
    "/api/admin/staff/{staff_id}/account",
    response_model=StaffResponse,
    status_code=201
)
def create_admin_staff_account(
    staff_id: int,
    data: StaffAccountCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # Находим тренера и блокируем запись на время операции
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Тренер не найден"
        )

    # Нельзя создавать второй аккаунт для того же тренера
    if employee.user_id is not None:
        raise HTTPException(
            status_code=409,
            detail="У тренера уже есть учётная запись"
        )

    # Находим роль сотрудника
    staff_role = db.scalar(
        select(Role).where(Role.code == "staff")
    )

    if staff_role is None:
        raise HTTPException(
            status_code=503,
            detail="Роль staff не настроена"
        )

    # Проверяем уникальность email
    email = str(data.email).strip().lower()

    existing_user = db.scalar(
        select(User).where(
            func.lower(User.email) == email
        )
    )

    if existing_user is not None:
        raise HTTPException(
            status_code=409,
            detail="Этот email уже занят"
        )

    # Создаём пользователя с ролью staff
    new_user = User(
        role_id=staff_role.id,
        full_name=employee.display_name,
        email=email,
        password_hash=hash_password(data.password),
        phone=None,
        is_active=True,
        created_at=datetime.now(timezone.utc).replace(
            tzinfo=None
        )
    )

    db.add(new_user)

    try:
        # Получаем ID нового пользователя
        db.flush()

        # Привязываем аккаунт к карточке тренера
        employee.user_id = new_user.id

        # Сохраняем обе записи одной транзакцией
        db.commit()
        db.refresh(employee)

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать аккаунт: конфликт данных"
        ) from exc

    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось создать аккаунт тренера"
        ) from exc

    return employee


# Редактирование сотрудника администратором
@app.patch(
    "/api/admin/staff/{staff_id}",
    response_model=StaffResponse
)
def update_admin_staff(
    staff_id: int,
    data: StaffUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим сотрудника
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. Проверяем имя и должность
    new_name = data.display_name.strip()
    new_position = data.position.strip()

    if not new_name or not new_position:
        raise HTTPException(
            status_code=422,
            detail="Имя и должность не могут быть пустыми"
        )

    # 3. Проверяем уникальность нового кода тренера
    if data.code is not None and data.code != employee.code:
        existing_code = db.scalar(
            select(Staff.id).where(
                Staff.code == data.code,
                Staff.id != staff_id
            )
        )

        if existing_code is not None:
            raise HTTPException(
                status_code=409,
                detail="Тренер с таким кодом уже существует"
            )

        employee.code = data.code

    # 4. Обновляем имя и должность
    employee.display_name = new_name
    employee.position = new_position

    # 5. Обновляем дополнительные данные тренера
    # Только если администратор передал соответствующее поле

    if "direction" in data.model_fields_set:
        employee.direction = data.direction

    if "specialization" in data.model_fields_set:
        employee.specialization = data.specialization

    if "experience_years" in data.model_fields_set:
        employee.experience_years = data.experience_years

    if "description" in data.model_fields_set:
        employee.description = data.description

    ensure_trainer_code(employee)

    # 6. Сохраняем изменения в PostgreSQL
    try:
        db.commit()
        db.refresh(employee)

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось сохранить сотрудника: конфликт данных"
        ) from exc

    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить данные сотрудника"
        ) from exc

    return employee


# Назначение услуги сотруднику администратором
@app.post(
    "/api/admin/staff/{staff_id}/services",
    status_code=201
)
def assign_admin_staff_service(
    staff_id: int,
    data: StaffServiceAssign,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Проверяем сотрудника
    employee = db.get(Staff, staff_id)

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    if not employee.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя назначить услугу неактивному сотруднику"
        )

    # 2. Проверяем услугу
    service = db.get(Service, data.service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    if not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя назначить неактивную услугу"
        )

    # 3. Проверяем, нет ли такого назначения
    existing_link = db.get(
        StaffService,
        (staff_id, data.service_id)
    )

    if existing_link is not None:
        raise HTTPException(
            status_code=409,
            detail="Эта услуга уже назначена сотруднику"
        )

    # 4. Создаём связь сотрудника с услугой
    link = StaffService(
        staff_id=staff_id,
        service_id=data.service_id
    )

    db.add(link)

    # 5. Сохраняем изменения
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать назначение: конфликт данных"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось назначить услугу сотруднику"
        )

    return {
        "staff_id": staff_id,
        "service_id": data.service_id
    }


# Просмотр услуг конкретного сотрудника администратором
@app.get(
    "/api/admin/staff/{staff_id}/services",
    response_model=list[ServiceResponse]
)
def get_admin_staff_services(
    staff_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Проверяем существование сотрудника
    employee = db.get(Staff, staff_id)

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. Получаем назначенные сотруднику услуги
    services = db.scalars(
        select(Service)
        .join(
            StaffService,
            StaffService.service_id == Service.id
        )
        .where(StaffService.staff_id == staff_id)
        .order_by(Service.id)
    ).all()

    return services


# Удаление назначения услуги сотруднику
@app.delete(
    "/api/admin/staff/{staff_id}/services/{service_id}",
    status_code=204
)
def delete_admin_staff_service(
    staff_id: int,
    service_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем назначение
    link = db.scalar(
        select(StaffService)
        .where(
            StaffService.staff_id == staff_id,
            StaffService.service_id == service_id
        )
        .with_for_update()
    )

    if link is None:
        raise HTTPException(
            status_code=404,
            detail="Назначение услуги сотруднику не найдено"
        )

    # 2. Проверяем, есть ли связанные занятия
    linked_session = db.scalar(
        select(TrainingSession.id)
        .where(
            TrainingSession.staff_id == staff_id,
            TrainingSession.service_id == service_id
        )
        .limit(1)
    )

    if linked_session is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя удалить назначение: "
                "сотрудник уже связан с занятиями "
                "по этой услуге"
            )
        )

    # 3. Удаляем назначение
    db.delete(link)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить назначение: имеются связанные занятия"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить назначение услуги"
        )

    return None


# Включение и отключение сотрудника администратором
@app.patch(
    "/api/admin/staff/{staff_id}/status",
    response_model=StaffResponse
)
def update_admin_staff_status(
    staff_id: int,
    data: StaffStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим сотрудника
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. При отключении проверяем занятия
    if employee.is_active and not data.is_active:
        now = datetime.now(timezone.utc)

        existing_session = db.scalar(
            select(TrainingSession.id)
            .where(
                TrainingSession.staff_id == staff_id,
                TrainingSession.ends_at > now,
                TrainingSession.status.in_(["draft", "open"])
            )
            .limit(1)
        )

        if existing_session is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Нельзя отключить сотрудника: "
                    "у него есть предстоящие или "
                    "незавершённые занятия"
                )
            )

    # 3. Меняем статус сотрудника
    employee.is_active = data.is_active

    # 4. Сохраняем изменения
    try:
        db.commit()
        db.refresh(employee)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус сотрудника"
        )

    return employee


# Безопасное удаление сотрудника администратором
@app.delete(
    "/api/admin/staff/{staff_id}",
    status_code=204
)
def delete_admin_staff(
    staff_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем сотрудника
    employee = db.scalar(
        select(Staff)
        .where(Staff.id == staff_id)
        .with_for_update()
    )

    if employee is None:
        raise HTTPException(
            status_code=404,
            detail="Сотрудник не найден"
        )

    # 2. Проверяем связь с учётной записью
    if employee.user_id is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника, связанного с пользователем"
        )

    # 3. Проверяем все занятия сотрудника
    existing_session = db.scalar(
        select(TrainingSession.id)
        .where(TrainingSession.staff_id == staff_id)
        .limit(1)
    )

    if existing_session is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника: у него есть занятия"
        )

    # 4. Проверяем назначенные услуги
    existing_link = db.scalar(
        select(StaffService.staff_id)
        .where(StaffService.staff_id == staff_id)
        .limit(1)
    )

    if existing_link is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника: ему назначены услуги"
        )

    # 5. Удаляем сотрудника
    db.delete(employee)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить сотрудника: имеются связанные данные"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить сотрудника"
        )

    return None


# Просмотр всех бронирований администратором
@app.get(
    "/api/admin/bookings",
    response_model=list[BookingResponse]
)
def get_admin_bookings(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    bookings = db.scalars(
        select(Booking)
        .order_by(
            Booking.booked_at.desc(),
            Booking.id.desc()
        )
    ).all()

    return bookings


# Отмена бронирования администратором
@app.patch(
    "/api/admin/bookings/{booking_id}/cancel",
    response_model=BookingResponse
)
def cancel_admin_booking(
    booking_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим бронирование любого клиента
    booking_ref = db.scalar(
        select(Booking)
        .where(Booking.id == booking_id)
    )

    if booking_ref is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 2. Блокируем занятие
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
        .where(Booking.id == booking_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if booking is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 4. Проверяем статус бронирования
    if booking.status != "reserved":
        raise HTTPException(
            status_code=409,
            detail="Бронирование уже нельзя отменить"
        )

    # 5. Проверяем время занятия
    if training.starts_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=409,
            detail="Занятие уже началось или завершилось"
        )

    # 6. Отменяем бронирование
    booking.status = "cancelled"
    booking.cancelled_at = datetime.now(timezone.utc)

    # 7. Сохраняем изменения
    try:
        db.commit()
        db.refresh(booking)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось отменить бронирование"
        )

    return booking


# Просмотр конкретного бронирования администратором
@app.get(
    "/api/admin/bookings/{booking_id}",
    response_model=BookingResponse
)
def get_admin_booking(
    booking_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим бронирование
    booking = db.get(Booking, booking_id)

    # 2. Проверяем, существует ли оно
    if booking is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 3. Возвращаем данные бронирования
    return booking


# Просмотр всех пользователей администратором
@app.get(
    "/api/admin/users",
    response_model=list[AdminUserResponse]
)
def get_admin_users(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    users = db.scalars(
        select(User)
        .order_by(User.id)
    ).all()

    return users


# Блокировка и разблокировка пользователя администратором
@app.patch(
    "/api/admin/users/{user_id}/status",
    response_model=AdminUserResponse
)
def update_admin_user_status(
    user_id: int,
    data: AdminUserStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем запись пользователя
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь не найден"
        )

    # 2. Запрещаем администратору блокировать самого себя
    if user.id == admin.id and not data.is_active:
        raise HTTPException(
            status_code=409,
            detail="Администратор не может заблокировать самого себя"
        )

    # 3. Меняем статус пользователя
    user.is_active = data.is_active

    # 4. Сохраняем изменения в PostgreSQL
    try:
        db.commit()
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус пользователя"
        )

    return user


# Статистика для административной панели
@app.get(
    "/api/admin/dashboard",
    response_model=AdminDashboardResponse
)
def get_admin_dashboard(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Пользователи
    total_users = db.scalar(
        select(func.count()).select_from(User)
    )

    active_users = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.is_active.is_(True))
    )

    # 2. Сотрудники
    total_staff = db.scalar(
        select(func.count()).select_from(Staff)
    )

    active_staff = db.scalar(
        select(func.count())
        .select_from(Staff)
        .where(Staff.is_active.is_(True))
    )

    # 3. Занятия
    total_sessions = db.scalar(
        select(func.count()).select_from(TrainingSession)
    )

    open_sessions = db.scalar(
        select(func.count())
        .select_from(TrainingSession)
        .where(TrainingSession.status == "open")
    )

    # 4. Бронирования
    total_bookings = db.scalar(
        select(func.count()).select_from(Booking)
    )

    reserved_bookings = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.status == "reserved")
    )

    cancelled_bookings = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.status == "cancelled")
    )

    # 5. Возвращаем показатели
    return {
        "total_users": total_users,
        "active_users": active_users,
        "total_staff": total_staff,
        "active_staff": active_staff,
        "total_sessions": total_sessions,
        "open_sessions": open_sessions,
        "total_bookings": total_bookings,
        "reserved_bookings": reserved_bookings,
        "cancelled_bookings": cancelled_bookings
    }

app.include_router(auth.router)

app.include_router(catalog.router)

app.include_router(schedule.router)

app.include_router(bookings.router)

app.include_router(admin_services.router)

app.include_router(admin_rooms.router)

app.include_router(admin_sessions.router)

app.include_router(admin_session_updates.router)
