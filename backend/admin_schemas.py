from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


# Создание занятия администратором
class AdminSessionCreate(BaseModel):
    service_id: int = Field(gt=0, le=2**31-1)
    room_id: int = Field(gt=0, le=2**31-1)
    staff_id: int | None = Field(default=None, gt=0, le=2**31-1)

    starts_at: AwareDatetime
    ends_at: AwareDatetime

    capacity: int = Field(ge=1, le=1000)

    status: Literal["draft", "open"] = "draft"


# Редактирование занятия администратором
class AdminSessionUpdate(BaseModel):
    room_id: int | None = Field(default=None, gt=0, le=2**31-1)
    staff_id: int | None = Field(default=None, gt=0, le=2**31-1)

    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None

    capacity: int | None = Field(
        default=None,
        ge=1,
        le=1000
    )


# Изменение статуса занятия администратором
class AdminSessionStatusUpdate(BaseModel):
    status: Literal["draft", "open", "cancelled"]


# Данные пользователя для администратора
class AdminUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role_id: int
    full_name: str
    email: str
    phone: str | None
    is_active: bool
    created_at: datetime


# Изменение активности пользователя администратором
class AdminUserStatusUpdate(BaseModel):
    is_active: bool


# Основные показатели административной панели
class AdminDashboardResponse(BaseModel):
    sessions_today: int
    bookings_today: int
    available_today: int
    active_services: int
    upcoming_sessions: list[dict]
    total_users: int
    active_users: int

    total_staff: int
    active_staff: int

    total_sessions: int
    open_sessions: int

    total_bookings: int
    reserved_bookings: int
    cancelled_bookings: int
