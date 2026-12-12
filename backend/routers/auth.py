from business import database_conflict
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends, Request
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from models import Role, User
from schemas import (
    UserRegister,
    UserResponse,
    UserMeResponse,
    UserPasswordChange,
    UserLogin,
    TokenResponse,
    UserProfileUpdate,
)
from security import hash_password, verify_password, create_access_token
from dependencies import get_db, get_current_user
from login_limits import check_login_limit, clear_account_limit


router = APIRouter()


@router.post(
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
        created_at=datetime.now(timezone.utc),
    )

    db.add(new_user)

    try:
        db.commit()
        db.refresh(new_user)

    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
        raise HTTPException(
            status_code=409,
            detail="Не удалось зарегистрировать пользователя"
        ) from exc

    return new_user


@router.post(
    "/api/auth/login",
    response_model=TokenResponse
)
def login_user(
    data: UserLogin,
    request: Request,
    db: Session = Depends(get_db)
):
    # Приводим email к единому виду
    email = str(data.email).strip().lower()

    address = request.client.host if request.client else "unknown"
    check_login_limit(email, address)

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


    clear_account_limit(email, address)
    access_token = create_access_token(user.id, user.token_version)

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


@router.get(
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
@router.patch("/api/auth/password")
def change_my_password(
    data: UserPasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Lock and refresh: concurrent password changes cannot reuse a stale hash/version.
    current_user = db.scalar(select(User).where(User.id == current_user.id)
                             .with_for_update().execution_options(populate_existing=True))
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

    current_user.token_version += 1
    db.commit()

    return {
        "access_token": create_access_token(current_user.id, current_user.token_version),
        "token_type": "bearer",
        "message": "Пароль успешно изменён"
    }


# Редактирование собственного профиля
@router.patch(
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
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in ("P0001", "40P01", "40001"):
            raise database_conflict(exc) from exc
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
