
from uuid import uuid4


from pathlib import Path
from fastapi.staticfiles import StaticFiles


from datetime import datetime, timezone


from fastapi.middleware.cors import CORSMiddleware



from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials,
)
from pydantic import AwareDatetime

from sqlalchemy import text, select, func, update
from sqlalchemy.exc import DBAPIError, SQLAlchemyError, IntegrityError
from sqlalchemy.orm import Session

from jwt.exceptions import InvalidTokenError

from database import engine

from models import (
    Role,
    User,
    Service,
    Room,
    Staff,
    Booking,
    Session as TrainingSession,
    StaffService,
)

from schemas import (
    UserRegister,
    UserResponse,
    UserMeResponse,
    UserPasswordChange,
    UserLogin,
    TokenResponse,
    UserProfileUpdate,
    ServiceResponse,
    SessionResponse,
    BookingCreate,
    BookingResponse,
    BookedSessionSummary,
    MyBookingResponse,
    ServiceCreate,
    ServicePriceUpdate,
    ServiceStatusUpdate,
    RoomResponse,
    RoomCreate,
    RoomCapacityUpdate,
    RoomNameUpdate,
    RoomStatusUpdate,
    ServiceDetailsUpdate,
    StaffResponse,
    StaffCreate,
    StaffAccountCreate,
    StaffUpdate,
    StaffServiceAssign,
    StaffStatusUpdate,
    AdminSessionCreate,
    AdminSessionUpdate,
    AdminSessionStatusUpdate,
    AdminUserResponse,
    AdminUserStatusUpdate,
    AdminDashboardResponse,
    TrainerResponse,
)

from security import (
    hash_password,
    verify_password,
    create_access_token,
    decode_access_token,
)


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


def get_db():
    with Session(engine) as db:
        yield db


@app.post(
    "/api/auth/register",
    response_model=UserResponse,
    status_code=201
)
def register_user(
    data: UserRegister,
    db: Session = Depends(get_db)
):
    # Находим роль обычного клиента
    client_role = db.scalar(
        select(Role).where(Role.code == "client")
    )

    if client_role is None:
        raise HTTPException(
            status_code=503,
            detail="Роль клиента не настроена"
        )

    # Приводим email к единому формату
    email = str(data.email).strip().lower()

    # Проверяем, есть ли уже такой пользователь
    existing_user = db.scalar(
        select(User).where(
            func.lower(User.email) == email
        )
    )

    if existing_user is not None:
        raise HTTPException(
            status_code=409,
            detail="Пользователь с таким email уже существует"
        )

    # Создаём нового пользователя
    new_user = User(
        role_id=client_role.id,
        full_name=data.full_name,
        email=email,
        password_hash=hash_password(data.password),
        phone=data.phone,
        is_active=True,
        created_at=datetime.now(timezone.utc).replace(
            tzinfo=None
        ),
    )

    db.add(new_user)

    try:
        db.commit()
        db.refresh(new_user)

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось зарегистрировать пользователя"
        ) from exc

    return new_user


@app.post(
    "/api/auth/login",
    response_model=TokenResponse
)
def login_user(
    data: UserLogin,
    db: Session = Depends(get_db)
):
    # Приводим email к единому виду
    email = str(data.email).strip().lower()

    # Находим пользователя по email
    user = db.scalar(
        select(User).where(
            func.lower(User.email) == email
        )
    )

    # Проверяем, что пользователь существует
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Неверный email или пароль"
        )

    # Проверяем правильность пароля
    if not verify_password(
        data.password,
        user.password_hash
    ):
        raise HTTPException(
            status_code=401,
            detail="Неверный email или пароль"
        )

    # Проверяем, что аккаунт активен
    if not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="Неверный email или пароль"
        )

    
    access_token = create_access_token(user.id)

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }



# Схема авторизации Bearer
bearer_scheme = HTTPBearer(auto_error=False)


# Получаем текущего пользователя по токену
def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
    db: Session = Depends(get_db),
):
    auth_error = HTTPException(
        status_code=401,
        detail="Недействительный или отсутствующий токен",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise auth_error

    try:
        payload = decode_access_token(
            credentials.credentials
        )

        user_id = payload.get("sub")

        if (
            not isinstance(user_id, str)
            or not user_id.isdecimal()
            or int(user_id) <= 0
        ):
            raise auth_error

    except InvalidTokenError:
        raise auth_error

    user = db.get(User, int(user_id))

    if user is None or not user.is_active:
        raise auth_error

    return user



@app.get(
    "/api/auth/me",
    response_model=UserMeResponse
)
def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    role_code = db.scalar(
        select(Role.code).where(
            Role.id == current_user.role_id
        )
    )

    return UserMeResponse(
        id=current_user.id,
        full_name=current_user.full_name,
        email=current_user.email,
        phone=current_user.phone,
        is_active=current_user.is_active,
        role=role_code,
    )


# Смена пароля текущего пользователя
@app.patch("/api/auth/password")
def change_my_password(
    data: UserPasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Проверяем текущий пароль
    if not verify_password(
        data.current_password,
        current_user.password_hash
    ):
        raise HTTPException(
            status_code=400,
            detail="Неверный текущий пароль"
        )

    # Новый пароль должен отличаться от старого
    if data.current_password == data.new_password:
        raise HTTPException(
            status_code=400,
            detail="Новый пароль должен отличаться от текущего"
        )

    # Сохраняем только хеш нового пароля
    current_user.password_hash = hash_password(
        data.new_password
    )

    db.commit()

    return {
        "message": "Пароль успешно изменён"
    }


# Редактирование собственного профиля
@app.patch(
    "/api/auth/me",
    response_model=UserMeResponse
)
def update_my_profile(
    data: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Берём только поля, которые пользователь отправил
    changes = data.model_dump(exclude_unset=True)

    # Изменяем имя
    if "full_name" in changes:
        name = changes["full_name"]

        if name is None:
            raise HTTPException(
                status_code=422,
                detail="Имя не может быть пустым"
            )

        current_user.full_name = name

    # Изменяем email
    if "email" in changes:
        if changes["email"] is None:
            raise HTTPException(
                status_code=422,
                detail="Email не может быть пустым"
            )

        email = str(changes["email"]).strip().lower()

        existing_user = db.scalar(
            select(User).where(
                func.lower(User.email) == email,
                User.id != current_user.id
            )
        )

        if existing_user is not None:
            raise HTTPException(
                status_code=409,
                detail="Этот email уже занят"
            )

        current_user.email = email

    # Изменяем телефон
    if "phone" in changes:
        phone = changes["phone"]
        current_user.phone = (
            phone.strip() if phone is not None else None
        )

    # Сохраняем изменения
    try:
        db.commit()
        db.refresh(current_user)

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось сохранить email: возможно, он уже занят"
        ) from exc

    # Получаем роль пользователя
    role_code = db.scalar(
        select(Role.code).where(
            Role.id == current_user.role_id
        )
    )

    return UserMeResponse(
        id=current_user.id,
        full_name=current_user.full_name,
        email=current_user.email,
        phone=current_user.phone,
        is_active=current_user.is_active,
        role=role_code,
    )



@app.get(
    "/api/services",
    response_model=list[ServiceResponse]
)
def get_services(db: Session = Depends(get_db)):
    services = db.scalars(
        select(Service)
        .where(Service.is_active.is_(True))
        .order_by(Service.id)
    ).all()

    return services


@app.get(
    "/api/services/{service_id}",
    response_model=ServiceResponse
)
def get_service(
    service_id: int,
    db: Session = Depends(get_db)
):
    service = db.get(Service, service_id)

    if service is None or not service.is_active:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    return service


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

    return (
        select(
            TrainingSession.id,
            TrainingSession.service_id,
            Service.name.label("service_name"),
            TrainingSession.room_id,
            Room.name.label("room_name"),
            TrainingSession.staff_id,
            Staff.display_name.label("staff_name"),
            TrainingSession.starts_at,
            TrainingSession.ends_at,
            TrainingSession.capacity,
            TrainingSession.status,

            # Новые поля
            booked_count.label("booked_count"),
            (
                TrainingSession.capacity - booked_count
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


# Получить список предстоящих занятий
@app.get(
    "/api/sessions",
    response_model=list[SessionResponse]
)
def get_sessions(
    date_filters=Depends(session_date_filters),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        sessions_query()
        .where(
            TrainingSession.status == "open",
            Service.is_active.is_(True),
            TrainingSession.starts_at >= datetime.now(timezone.utc),
            *date_filters,
        )
        .order_by(TrainingSession.starts_at)
    ).mappings().all()

    return [dict(row) for row in rows]


# Получить одно занятие по ID
@app.get(
    "/api/sessions/{session_id}",
    response_model=SessionResponse
)
def get_session(
    session_id: int,
    db: Session = Depends(get_db)
):
    row = db.execute(
        sessions_query()
        .where(
            TrainingSession.id == session_id,
            TrainingSession.status == "open",
            Service.is_active.is_(True),
            TrainingSession.starts_at >= datetime.now(timezone.utc)
        )
    ).mappings().one_or_none()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    return dict(row)


@app.post(
    "/api/bookings",
    response_model=BookingResponse,
    status_code=201
)
def create_booking(
    data: BookingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # 1. Бронировать могут только клиенты
    role_code = db.scalar(
        select(Role.code).where(
            Role.id == current_user.role_id
        )
    )

    if role_code != "client":
        raise HTTPException(
            status_code=403,
            detail="Бронирование доступно только клиентам"
        )

    # 2. Блокируем занятие на время бронирования
    # Это защищает от одновременной записи сверх лимита
    training = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == data.session_id)
        .with_for_update()
    )

    if training is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    # 3. Проверяем доступность занятия
    if (
        training.status != "open"
        or training.starts_at <= datetime.now(timezone.utc)
    ):
        raise HTTPException(
            status_code=409,
            detail="Запись на занятие недоступна"
        )

    # 4. Проверяем повторную запись клиента
    duplicate = db.scalar(
        select(Booking.id).where(
            Booking.client_id == current_user.id,
            Booking.session_id == training.id,
            Booking.status != "cancelled",
        )
    )

    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail="Вы уже записаны на это занятие"
        )

    # 5. Считаем занятые места
    occupied = db.scalar(
        select(func.count(Booking.id)).where(
            Booking.session_id == training.id,
            Booking.status != "cancelled",
        )
    )

    if occupied >= training.capacity:
        raise HTTPException(
            status_code=409,
            detail="Свободных мест больше нет"
        )

    # 6. Получаем актуальную цену услуги
    service = db.get(Service, training.service_id)

    if service is None or not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Услуга недоступна"
        )

    # Сериализуем записи одного клиента на разные занятия, как и в PostgreSQL.
    client_active = db.scalar(
        select(User.is_active).where(User.id == current_user.id).with_for_update()
    )
    if not client_active:
        raise HTTPException(status_code=403, detail="Аккаунт недоступен")

    overlapping = db.scalar(
        select(Booking.id)
        .join(TrainingSession, TrainingSession.id == Booking.session_id)
        .where(
            Booking.client_id == current_user.id,
            Booking.status != "cancelled",
            TrainingSession.status != "cancelled",
            TrainingSession.starts_at < training.ends_at,
            TrainingSession.ends_at > training.starts_at,
        )
        .limit(1)
    )
    if overlapping is not None:
        raise HTTPException(
            status_code=409,
            detail="У вас уже есть запись на занятие в это время",
        )

    # 7. Создаём бронирование
    booking = Booking(
        client_id=current_user.id,
        session_id=training.id,
        service_id=service.id,
        price_at_booking=service.price,
        currency_at_booking=service.currency_code,
        status="reserved",
        booked_at=datetime.now(timezone.utc),
        cancelled_at=None,
    )

    db.add(booking)

    try:
        db.commit()
        db.refresh(booking)
    except DBAPIError as exc:
        db.rollback()
        if not isinstance(exc, IntegrityError) and getattr(exc.orig, "sqlstate", None) != "P0001":
            raise
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать бронирование"
        ) from exc

    return booking


# Получить бронирования текущего пользователя
@app.get(
    "/api/bookings/my",
    response_model=list[MyBookingResponse]
)
def get_my_bookings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    rows = db.execute(
        select(
            Booking,
            Service.name.label("service_name"),
            Room.name.label("room_name"),
            Staff.display_name.label("staff_name"),
            TrainingSession.starts_at,
            TrainingSession.ends_at,
            TrainingSession.status,
        )
        .join(TrainingSession, TrainingSession.id == Booking.session_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Room, Room.id == TrainingSession.room_id)
        .outerjoin(Staff, Staff.id == TrainingSession.staff_id)
        .where(Booking.client_id == current_user.id)
        .order_by(Booking.booked_at.desc())
    ).mappings().all()

    return [
        MyBookingResponse(
            **BookingResponse.model_validate(row[Booking]).model_dump(),
            session=BookedSessionSummary.model_validate(row),
        )
        for row in rows
    ]


# Отмена бронирования текущим пользователем
@app.patch(
    "/api/bookings/{booking_id}/cancel",
    response_model=BookingResponse
)
def cancel_booking(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # 1. Ищем бронирование только текущего клиента
    booking_ref = db.scalar(
        select(Booking).where(
            Booking.id == booking_id,
            Booking.client_id == current_user.id
        )
    )

    if booking_ref is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 2. Блокируем занятие, чтобы изменение числа
    # свободных мест согласовывалось с созданием записей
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
        .where(
            Booking.id == booking_id,
            Booking.client_id == current_user.id
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if booking is None:
        raise HTTPException(
            status_code=404,
            detail="Бронирование не найдено"
        )

    # 4. Проверяем, что запись ещё активна
    if booking.status != "reserved":
        raise HTTPException(
            status_code=409,
            detail="Бронирование уже нельзя отменить"
        )

    # 5. Отменять можно только до начала занятия
    if training.starts_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=409,
            detail="Занятие уже началось или завершилось"
        )

    # 6. Меняем статус и сохраняем время отмены
    booking.status = "cancelled"
    booking.cancelled_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(booking)

    return booking


# Проверяем, является ли пользователь администратором
def get_current_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    role_code = db.scalar(
        select(Role.code).where(
            Role.id == current_user.role_id
        )
    )

    if role_code != "admin":
        raise HTTPException(
            status_code=403,
            detail="Доступ только для администратора"
        )

    return current_user


# Проверка доступа для сотрудников
def get_current_staff(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    role_code = db.scalar(
        select(Role.code).where(
            Role.id == current_user.role_id
        )
    )

    if role_code != "staff":
        raise HTTPException(
            status_code=403,
            detail="Доступ только для сотрудника"
        )

    return current_user



# Проверка доступа к административному API
@app.get("/api/admin/check")
def check_admin_access(
    admin: User = Depends(get_current_admin)
):
    return {
        "message": "Доступ администратора подтверждён",
        "admin_id": admin.id
    }


# Создание новой услуги администратором
@app.post(
    "/api/admin/services",
    response_model=ServiceResponse,
    status_code=201
)
def create_service(
    data: ServiceCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    name = data.name.strip()
    if not name:
        raise HTTPException(
            status_code=422,
            detail="Название услуги не может быть пустым",
        )

    # Проверяем, существует ли услуга с таким кодом
    existing_service = db.scalar(
        select(Service).where(
            Service.code == data.code
        )
    )

    if existing_service is not None:
        raise HTTPException(
            status_code=409,
            detail="Услуга с таким кодом уже существует"
        )

    # Создаём новую услугу
    service = Service(
        code=data.code,
        name=name,
        description=data.description,
        booking_type=data.booking_type,
        duration_minutes=data.duration_minutes,
        requires_staff=data.requires_staff,
        price=data.price,
        currency_code=data.currency_code,
        is_active=True
    )

    db.add(service)

    try:
        db.commit()
        db.refresh(service)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать услугу"
        )

    return service


# Изменение цены услуги администратором
@app.patch(
    "/api/admin/services/{service_id}/price",
    response_model=ServiceResponse
)
def update_service_price(
    service_id: int,
    data: ServicePriceUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим услугу
    service = db.get(Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Устанавливаем новую цену
    service.price = data.price

    # 3. Сохраняем изменение в PostgreSQL
    try:
        db.commit()
        db.refresh(service)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось обновить цену услуги"
        )

    return service


# Включение и отключение услуги администратором
@app.patch(
    "/api/admin/services/{service_id}/status",
    response_model=ServiceResponse
)
def update_service_status(
    service_id: int,
    data: ServiceStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим услугу в PostgreSQL
    service = db.get(Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Меняем активность услуги
    service.is_active = data.is_active

    # 3. Сохраняем изменение
    try:
        db.commit()
        db.refresh(service)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус услуги"
        )

    return service


# Получение списка всех залов администратором
@app.get(
    "/api/admin/rooms",
    response_model=list[RoomResponse]
)
def get_admin_rooms(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    rooms = db.scalars(
        select(Room).order_by(Room.id)
    ).all()

    return rooms


# Создание нового зала администратором
@app.post(
    "/api/admin/rooms",
    response_model=RoomResponse,
    status_code=201
)
def create_admin_room(
    data: RoomCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    name = data.name.strip()
    if not name:
        raise HTTPException(
            status_code=422,
            detail="Название зала не может быть пустым",
        )

    # 1. Проверяем, нет ли зала с таким кодом
    if data.code is not None:
        existing_room = db.scalar(
            select(Room.id).where(Room.code == data.code)
        )

        if existing_room is not None:
            raise HTTPException(
                status_code=409,
                detail="Зал с таким кодом уже существует"
            )

    # 2. Создаём новый зал
    room = Room(
        code=data.code or f"room_{uuid4().hex[:15]}",
        name=name,
        max_capacity=data.max_capacity,
        is_active=True
    )

    db.add(room)

    # 3. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(room)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось создать зал"
        )

    return room


# Изменение вместимости зала администратором
@app.patch(
    "/api/admin/rooms/{room_id}/capacity",
    response_model=RoomResponse
)
def update_room_capacity(
    room_id: int,
    data: RoomCapacityUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем зал
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
    )

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Проверяем предстоящие занятия
    conflicting_session = db.scalar(
        select(TrainingSession.id)
        .where(
            TrainingSession.room_id == room.id,
            TrainingSession.status.in_(
                ["draft", "open"]
            ),
            TrainingSession.ends_at > datetime.now(
                timezone.utc
            ),
            TrainingSession.capacity > data.max_capacity
        )
        .limit(1)
    )

    if conflicting_session is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя уменьшить вместимость: "
                "есть занятия с большим количеством мест"
            )
        )

    # 3. Устанавливаем новую вместимость
    room.max_capacity = data.max_capacity

    # 4. Сохраняем изменения
    try:
        db.commit()
        db.refresh(room)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить вместимость зала"
        )

    return room


# Изменение названия зала администратором
@app.patch(
    "/api/admin/rooms/{room_id}",
    response_model=RoomResponse
)
def update_room_name(
    room_id: int,
    data: RoomNameUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Ищем зал
    room = db.get(Room, room_id)

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Проверяем новое название
    new_name = data.name.strip()

    if not new_name:
        raise HTTPException(
            status_code=422,
            detail="Название зала не может быть пустым"
        )

    # 3. Изменяем название
    room.name = new_name

    # 4. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(room)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить название зала"
        )

    return room


# Включение и отключение зала администратором
@app.patch(
    "/api/admin/rooms/{room_id}/status",
    response_model=RoomResponse
)
def update_room_status(
    room_id: int,
    data: RoomStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем зал
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
    )

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Перед отключением проверяем будущие занятия
    if not data.is_active:
        future_session = db.scalar(
            select(TrainingSession.id)
            .where(
                TrainingSession.room_id == room.id,
                TrainingSession.status.in_(
                    ["draft", "open"]
                ),
                TrainingSession.ends_at
                > datetime.now(timezone.utc)
            )
            .limit(1)
        )

        if future_session is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Нельзя отключить зал: "
                    "в нём запланированы занятия"
                )
            )

    # 3. Изменяем статус зала
    room.is_active = data.is_active

    # 4. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(room)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус зала"
        )

    return room


# Удаление неиспользованного зала администратором
@app.delete(
    "/api/admin/rooms/{room_id}",
    status_code=204
)
def delete_admin_room(
    room_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем зал
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
    )

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    # 2. Проверяем, использовался ли зал в занятиях
    linked_session = db.scalar(
        select(TrainingSession.id)
        .where(TrainingSession.room_id == room_id)
        .limit(1)
    )

    if linked_session is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить зал: к нему привязаны занятия"
        )

    # 3. Удаляем зал
    db.delete(room)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить зал: к нему привязаны занятия"
        )

    return None



# Изменение названия и описания услуги администратором
@app.patch(
    "/api/admin/services/{service_id}",
    response_model=ServiceResponse
)
def update_admin_service_details(
    service_id: int,
    data: ServiceDetailsUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим услугу
    service = db.get(Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Проверяем название
    new_name = data.name.strip()

    if not new_name:
        raise HTTPException(
            status_code=422,
            detail="Название услуги не может быть пустым"
        )

    # 3. Обновляем название и описание
    service.name = new_name
    service.description = (
        data.description.strip()
        if data.description is not None
        else None
    )

    # 4. Сохраняем изменения
    try:
        db.commit()
        db.refresh(service)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось обновить услугу"
        )

    return service


# Просмотр всех услуг администратором
@app.get(
    "/api/admin/services",
    response_model=list[ServiceResponse]
)
def get_admin_services(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    services = db.scalars(
        select(Service).order_by(Service.id)
    ).all()

    return services


# Безопасное удаление услуги администратором
@app.delete(
    "/api/admin/services/{service_id}",
    status_code=204
)
def delete_admin_service(
    service_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем услугу
    service = db.scalar(
        select(Service)
        .where(Service.id == service_id)
        .with_for_update()
    )

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    # 2. Проверяем связи с другими таблицами
    has_links = db.scalar(
        text("""
            SELECT
                EXISTS (
                    SELECT 1 FROM sessions
                    WHERE service_id = :service_id
                )
                OR EXISTS (
                    SELECT 1 FROM bookings
                    WHERE service_id = :service_id
                )
                OR EXISTS (
                    SELECT 1 FROM staff_services
                    WHERE service_id = :service_id
                )
        """),
        {"service_id": service_id}
    )

    if has_links:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя удалить услугу: "
                "она связана с занятиями, "
                "бронированиями или сотрудниками"
            )
        )

    # 3. Удаляем неиспользованную услугу
    db.delete(service)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить услугу: имеются связанные записи"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить услугу"
        )

    return None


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


def validate_session_capacity(service: Service, room: Room, capacity: int):
    if capacity > room.max_capacity:
        raise HTTPException(
            status_code=422,
            detail="Вместимость занятия превышает вместимость зала",
        )
    if service.booking_type == "individual" and capacity != 1:
        raise HTTPException(
            status_code=422,
            detail="Для индивидуального занятия должно быть одно место",
        )
    if service.booking_type == "group" and capacity < 2:
        raise HTTPException(
            status_code=422,
            detail="Для группового занятия нужно не менее двух мест",
        )


# Создание занятия администратором
@app.post(
    "/api/admin/sessions",
    status_code=201
)
def create_admin_session(
    data: AdminSessionCreate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Проверяем время занятия
    now = datetime.now(timezone.utc)

    if data.starts_at <= now:
        raise HTTPException(
            status_code=422,
            detail="Начало занятия должно быть в будущем"
        )

    if data.ends_at <= data.starts_at:
        raise HTTPException(
            status_code=422,
            detail="Окончание занятия должно быть позже начала"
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
            detail="Нельзя создать занятие для неактивной услуги"
        )

    # 3. Проверяем продолжительность
    duration_minutes = (
        data.ends_at - data.starts_at
    ).total_seconds() / 60

    if duration_minutes != service.duration_minutes:
        raise HTTPException(
            status_code=422,
            detail="Продолжительность занятия не соответствует услуге"
        )

    # 4. Проверяем зал
    room = db.get(Room, data.room_id)

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    if not room.is_active:
        raise HTTPException(
            status_code=409,
            detail="Нельзя использовать неактивный зал"
        )

    validate_session_capacity(service, room, data.capacity)

    # 5. Проверяем сотрудника
    if data.staff_id is None:
        if service.requires_staff:
            raise HTTPException(
                status_code=422,
                detail="Для этой услуги необходимо назначить сотрудника"
            )
    else:
        employee = db.get(Staff, data.staff_id)

        if employee is None:
            raise HTTPException(
                status_code=404,
                detail="Сотрудник не найден"
            )

        if not employee.is_active:
            raise HTTPException(
                status_code=409,
                detail="Нельзя назначить неактивного сотрудника"
            )

        assignment = db.get(
            StaffService,
            (data.staff_id, data.service_id)
        )

        if assignment is None:
            raise HTTPException(
                status_code=422,
                detail="Сотруднику не назначена выбранная услуга"
            )

    # 6. Создаём занятие
    new_session = TrainingSession(
        service_id=data.service_id,
        room_id=data.room_id,
        staff_id=data.staff_id,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        capacity=data.capacity,
        status=data.status,
        created_at=now
    )

    db.add(new_session)

    # 7. Сохраняем в PostgreSQL
    try:
        db.commit()
        db.refresh(new_session)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Не удалось создать занятие: "
                "конфликт расписания или ограничений базы данных"
            )
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось создать занятие"
        )

    return {
        "id": new_session.id,
        "service_id": new_session.service_id,
        "room_id": new_session.room_id,
        "staff_id": new_session.staff_id,
        "starts_at": new_session.starts_at,
        "ends_at": new_session.ends_at,
        "capacity": new_session.capacity,
        "status": new_session.status
    }


# Просмотр всех занятий администратором
@app.get(
    "/api/admin/sessions",
    response_model=list[SessionResponse]
)
def get_admin_sessions(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    rows = db.execute(
        sessions_query()
        .order_by(TrainingSession.starts_at)
    ).mappings().all()

    return [dict(row) for row in rows]



# Редактирование занятия администратором
@app.patch(
    "/api/admin/sessions/{session_id}",
    response_model=SessionResponse
)
def update_admin_session(
    session_id: int,
    data: AdminSessionUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем занятие
    lesson = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == session_id)
        .with_for_update()
    )

    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    # 2. Проверяем статус занятия
    if lesson.status not in ("draft", "open"):
        raise HTTPException(
            status_code=409,
            detail="Нельзя редактировать отменённое или завершённое занятие"
        )

    now = datetime.now(timezone.utc)

    if lesson.starts_at <= now:
        raise HTTPException(
            status_code=409,
            detail="Нельзя редактировать начавшееся занятие"
        )

    # 3. Получаем только переданные поля
    changes = data.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=422,
            detail="Не указаны поля для изменения"
        )

    # Обязательные поля нельзя заменить на null
    for field_name in (
        "room_id",
        "starts_at",
        "ends_at",
        "capacity"
    ):
        if field_name in changes and changes[field_name] is None:
            raise HTTPException(
                status_code=422,
                detail=f"Поле {field_name} не может быть null"
            )

    new_room_id = changes.get("room_id", lesson.room_id)
    new_staff_id = changes.get("staff_id", lesson.staff_id)
    new_starts_at = changes.get("starts_at", lesson.starts_at)
    new_ends_at = changes.get("ends_at", lesson.ends_at)
    new_capacity = changes.get("capacity", lesson.capacity)

    # 4. Сохраняем расписание при наличии бронирований,
    # но разрешаем менять число мест без потери записей.
    booking_count, booked_spots = db.execute(
        select(
            func.count(),
            func.count().filter(Booking.status != "cancelled"),
        ).where(Booking.session_id == session_id)
    ).one()

    schedule_changed = (
        new_room_id, new_staff_id, new_starts_at, new_ends_at
    ) != (
        lesson.room_id, lesson.staff_id, lesson.starts_at, lesson.ends_at
    )
    if booking_count and schedule_changed:
        raise HTTPException(
            status_code=409,
            detail="Нельзя перенести занятие с историей бронирований",
        )
    if new_capacity < booked_spots:
        raise HTTPException(
            status_code=409,
            detail="Вместимость не может быть меньше числа действующих бронирований",
        )

    # 5. Проверяем время
    if new_starts_at <= now:
        raise HTTPException(
            status_code=422,
            detail="Начало занятия должно быть в будущем"
        )

    if new_ends_at <= new_starts_at:
        raise HTTPException(
            status_code=422,
            detail="Окончание занятия должно быть позже начала"
        )

    # 6. Проверяем услугу
    service = db.get(Service, lesson.service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    if not service.is_active:
        raise HTTPException(
            status_code=409,
            detail="Услуга неактивна"
        )

    duration_minutes = (
        new_ends_at - new_starts_at
    ).total_seconds() / 60

    if duration_minutes != service.duration_minutes:
        raise HTTPException(
            status_code=422,
            detail="Продолжительность занятия не соответствует услуге"
        )

    # 7. Проверяем зал
    room = db.get(Room, new_room_id)

    if room is None:
        raise HTTPException(
            status_code=404,
            detail="Зал не найден"
        )

    if not room.is_active:
        raise HTTPException(
            status_code=409,
            detail="Зал неактивен"
        )

    validate_session_capacity(service, room, new_capacity)

    # 8. Проверяем сотрудника
    if new_staff_id is None:
        if service.requires_staff:
            raise HTTPException(
                status_code=422,
                detail="Для этой услуги необходимо назначить сотрудника"
            )
    else:
        employee = db.get(Staff, new_staff_id)

        if employee is None:
            raise HTTPException(
                status_code=404,
                detail="Сотрудник не найден"
            )

        if not employee.is_active:
            raise HTTPException(
                status_code=409,
                detail="Сотрудник неактивен"
            )

        assignment = db.get(
            StaffService,
            (new_staff_id, lesson.service_id)
        )

        if assignment is None:
            raise HTTPException(
                status_code=422,
                detail="Сотруднику не назначена эта услуга"
            )

    # 9. Обновляем занятие
    lesson.room_id = new_room_id
    lesson.staff_id = new_staff_id
    lesson.starts_at = new_starts_at
    lesson.ends_at = new_ends_at
    lesson.capacity = new_capacity

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Конфликт расписания или ограничений базы данных"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить занятие"
        )

    # 10. Возвращаем обновлённое занятие
    row = db.execute(
        sessions_query()
        .where(TrainingSession.id == session_id)
    ).mappings().first()

    return dict(row)




# Изменение статуса занятия администратором
@app.patch(
    "/api/admin/sessions/{session_id}/status",
    response_model=SessionResponse
)
def update_admin_session_status(
    session_id: int,
    data: AdminSessionStatusUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем занятие
    lesson = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == session_id)
        .with_for_update()
    )

    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

    # Если статус уже такой, ничего не меняем
    if lesson.status == data.status:
        row = db.execute(
            sessions_query()
            .where(TrainingSession.id == session_id)
        ).mappings().first()

        return dict(row)

    # 2. Запрещаем изменения отменённых и завершённых занятий
    if lesson.status in ("cancelled", "completed"):
        raise HTTPException(
            status_code=409,
            detail="Нельзя изменить статус отменённого или завершённого занятия"
        )

    # 3. Проверяем дату занятия
    now = datetime.now(timezone.utc)

    if lesson.starts_at <= now:
        raise HTTPException(
            status_code=409,
            detail="Нельзя изменить статус начавшегося занятия"
        )

    # 4. Проверяем историю бронирований
    bookings = select(Booking.id).where(Booking.session_id == session_id).limit(1)
    if data.status == "cancelled":
        bookings = bookings.where(Booking.status.not_in(("reserved", "cancelled")))

    if db.scalar(bookings) is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Нельзя изменить статус занятия, "
                "у которого есть история бронирований"
            )
        )

    # 5. При публикации проверяем готовность занятия
    if data.status == "open":
        service = db.get(Service, lesson.service_id)
        room = db.get(Room, lesson.room_id)

        if service is None or not service.is_active:
            raise HTTPException(
                status_code=409,
                detail="Услуга недоступна"
            )

        if room is None or not room.is_active:
            raise HTTPException(
                status_code=409,
                detail="Зал недоступен"
            )

        if lesson.capacity > room.max_capacity:
            raise HTTPException(
                status_code=422,
                detail="Вместимость занятия превышает вместимость зала"
            )

        if lesson.staff_id is None:
            if service.requires_staff:
                raise HTTPException(
                    status_code=422,
                    detail="Для этой услуги требуется сотрудник"
                )
        else:
            employee = db.get(Staff, lesson.staff_id)

            if employee is None or not employee.is_active:
                raise HTTPException(
                    status_code=409,
                    detail="Сотрудник недоступен"
                )

            assignment = db.get(
                StaffService,
                (lesson.staff_id, lesson.service_id)
            )

            if assignment is None:
                raise HTTPException(
                    status_code=422,
                    detail="Сотруднику не назначена эта услуга"
                )

    try:
        if data.status == "cancelled":
            # Триггер занятия требует сначала отменить связанные записи.
            db.execute(
                update(Booking)
                .where(Booking.session_id == session_id, Booking.status == "reserved")
                .values(status="cancelled", cancelled_at=now)
            )
        lesson.status = data.status
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Конфликт расписания или ограничений базы данных"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось изменить статус занятия"
        )

    # 7. Возвращаем обновлённое занятие
    row = db.execute(
        sessions_query()
        .where(TrainingSession.id == session_id)
    ).mappings().first()

    return dict(row)


# Безопасное удаление занятия администратором
@app.delete(
    "/api/admin/sessions/{session_id}",
    status_code=204
)
def delete_admin_session(
    session_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # 1. Находим и блокируем занятие
    lesson = db.scalar(
        select(TrainingSession)
        .where(TrainingSession.id == session_id)
        .with_for_update()
    )

    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail="Занятие не найдено"
        )

     # 2. Сначала проверяем историю бронирований
    existing_booking = db.scalar(
        select(Booking.id)
        .where(Booking.session_id == session_id)
        .limit(1)
    )

    if existing_booking is not None:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить занятие: есть история бронирований"
        )

    # 3. Затем проверяем статус занятия
    if lesson.status not in ("draft", "cancelled"):
        raise HTTPException(
            status_code=409,
            detail="Удалять можно только черновики и отменённые занятия"
        )


    # 4. Удаляем занятие
    db.delete(lesson)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить занятие: имеются связанные данные"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Не удалось удалить занятие"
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



# Просмотр собственного расписания сотрудника
@app.get(
    "/api/staff/me/sessions",
    response_model=list[SessionResponse]
)
def get_my_staff_sessions(
    current_user: User = Depends(get_current_staff),
    date_filters=Depends(session_date_filters),
    db: Session = Depends(get_db)
):
    # 1. Находим записи сотрудника,
    # связанные с текущим пользователем
    staff_ids = db.scalars(
        select(Staff.id)
        .where(Staff.user_id == current_user.id)
    ).all()

    if not staff_ids:
        raise HTTPException(
            status_code=404,
            detail="Профиль сотрудника не связан с учётной записью"
        )

    # 2. Получаем только занятия этого сотрудника
    rows = db.execute(
        sessions_query()
        .where(TrainingSession.staff_id.in_(staff_ids), *date_filters)
        .order_by(TrainingSession.starts_at)
    ).mappings().all()

    return [dict(row) for row in rows]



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



# Публичный список тренеров для Frontend BluePulse
@app.get(
    "/api/trainers",
    response_model=list[TrainerResponse]
)
def get_trainers(
    db: Session = Depends(get_db)
):
    trainers = db.scalars(
        select(Staff)
        .where(
            Staff.is_active.is_(True),
            Staff.code.is_not(None),
            Staff.direction.is_not(None),
            Staff.specialization.is_not(None),
            Staff.experience_years.is_not(None),
            Staff.description.is_not(None)
        )
        .order_by(Staff.id)
    ).all()

    return trainers
