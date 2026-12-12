from fastapi import HTTPException, Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select, text, event
from sqlalchemy.orm import Session
from jwt.exceptions import InvalidTokenError
from database import engine
from models import Role, User, Staff
from security import decode_access_token


def get_db(request: Request):
    with Session(engine) as db:
        if request.method in ('POST', 'PATCH', 'PUT', 'DELETE'):
            db.execute(text('SELECT pg_advisory_xact_lock(768349211)'))
        event.listen(db, 'after_commit', lambda _db: setattr(request.state, 'committed', True))
        yield db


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
            or len(user_id) > 19
            or not user_id.isdecimal()
            or not 0 < int(user_id) <= 2**63 - 1
        ):
            raise auth_error

    except InvalidTokenError:
        raise auth_error

    user = db.get(User, int(user_id))

    if (user is None or not user.is_active
        or type(payload.get("ver")) is not int
        or payload["ver"] != user.token_version):
        raise auth_error

    db.execute(text("SELECT set_config('bluepulse.actor_id', :actor, true)"), {'actor': str(user.id)})
    return user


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

    if db.scalar(select(Staff.id).where(Staff.user_id == current_user.id,
                                       Staff.is_active.is_(False))) is not None:
        raise HTTPException(403, "Профиль тренера отключён")

    return current_user
