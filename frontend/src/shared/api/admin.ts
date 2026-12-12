
import { apiRequest } from "./auth";

// Ключ токена в sessionStorage
const TOKEN_KEY = "bluepulse_token";

const API_URL = import.meta.env.VITE_API_URL || "/api";

// Услуга
export type AdminService = {
  image_url?: string | null;
  id: number;
  code: string;
  name: string;
  description: string | null;
  booking_type: string;
  duration_minutes: number;
  requires_staff: boolean;
  price: string | number;
  currency_code: string;
  is_active: boolean;
};

// Помещение
export type AdminRoom = {
  id: number;
  code: string;
  name: string;
  max_capacity: number;
  is_active: boolean;
};

// Сотрудник с данными публичного профиля
export type AdminStaff = {
  id: number;
  user_id: number | null;
  display_name: string;
  position: string;
  is_active: boolean;
  photo_url: string | null;

  // Есть ли привязанная учётная запись для входа
  has_account: boolean;
  service_ids: number[];

  code: string | null;
  direction: string | null;
  specialization: string | null;
  experience_years: number | null;
  description: string | null;
};

// Занятие
export type AdminSession = {
  booking_available?: boolean;
  requires_staff_replacement?: boolean;
  trainer_available?: boolean;
  pending_attendance?: number;
  service_image_url?: string | null;
  staff_photo_url?: string | null;
  id: number;
  service_id: number;
  service_name: string;
  room_id: number;
  room_name: string;
  staff_id: number | null;
  staff_name: string | null;
  starts_at: string;
  ends_at: string;
  capacity: number;
  status: string;

  booked_count: number | null;
  available_spots: number | null;
};

// Бронирование
export type AdminBooking = {
  id: number;
  client_id: number;
  session_id: number;
  service_id: number;
  price_at_booking: number;
  currency_at_booking: string;
  status: string;
  booked_at: string;
  cancelled_at: string | null;
};

// Создание занятия
export type CreateSessionData = {
  service_id: number;
  room_id: number;
  staff_id: number | null;
  starts_at: string;
  ends_at: string;
  capacity: number;
  status: "draft" | "open";
};

// Авторизация администратора
const getAuthHeaders = () => {
  const token = sessionStorage.getItem(TOKEN_KEY);

  if (!token) {
    throw new Error(
      "Требуется вход в аккаунт администратора"
    );
  }

  return {
    Authorization: `Bearer ${token}`,
  };
};

// Создание услуги
export type CreateServiceData = {
  code: string;
  name: string;
  description: string | null;
  booking_type: "group" | "individual";
  duration_minutes: number;
  requires_staff: boolean;
  price: number;
  currency_code: string;
};

// Пользователь
export type AdminUser = {
  id: number;
  role_id: number;
  full_name: string;
  email: string;
  phone: string | null;
  is_active: boolean;
  created_at: string;
};

// Создание и обновление сотрудника
export type CreateStaffData = {
  display_name: string;
  position: string;
  is_active?: boolean;
  service_ids?: number[];

  code?: string | null;
  direction?: string | null;
  specialization?: string | null;
  experience_years?: number | null;
  description?: string | null;
};

// Создание аккаунта тренера
export type CreateStaffAccountData = {
  email: string;
  password: string;
};

// Создание помещения: код генерирует backend, если не передан
export type CreateRoomData = {
  name: string;
  max_capacity: number;
};

// Редактирование занятия (все поля необязательны)
export type UpdateSessionData = {
  room_id?: number;
  staff_id?: number | null;
  starts_at?: string;
  ends_at?: string;
  capacity?: number;
};

// Ошибки валидации по полям формы (detail из ответа 422)
export type ServiceFieldErrors = Record<string, string>;

// Ошибка отправки формы услуги с разбором по полям
export class ServiceFormError extends Error {
  fieldErrors: ServiceFieldErrors;

  constructor(message: string, fieldErrors: ServiceFieldErrors) {
    super(message);
    this.fieldErrors = fieldErrors;
  }
}

export type AdminDashboard = {
  sessions_today: number; bookings_today: number; available_today: number; active_services: number;
  upcoming_sessions: AdminSession[];
};

export const adminApi = {
  getDashboard: () => apiRequest<AdminDashboard>("/admin/dashboard", { headers: getAuthHeaders() }),
  updateRoom: (roomId: number, data: {name: string; max_capacity: number; is_active: boolean}) =>
    apiRequest<AdminRoom>(`/admin/rooms/${roomId}`, {method: "PATCH", headers: getAuthHeaders(), body: JSON.stringify(data)}),
  // ==========================
  // Получение данных
  // ==========================

  getServices: () =>
    apiRequest<AdminService[]>("/admin/services", {
      headers: getAuthHeaders(),
    }),

  getRooms: () =>
    apiRequest<AdminRoom[]>("/admin/rooms", {
      headers: getAuthHeaders(),
    }),

  // Сотрудники; service_id — только те, кому назначена услуга
  getStaff: (params?: { serviceId?: number }) =>
    apiRequest<AdminStaff[]>(
      `/admin/staff${
        params?.serviceId !== undefined
          ? `?service_id=${params.serviceId}`
          : ""
      }`,
      {
        headers: getAuthHeaders(),
      }
    ),

  getSessions: () =>
    apiRequest<AdminSession[]>("/admin/sessions", {
      headers: getAuthHeaders(),
    }),

  getBookings: () =>
    apiRequest<AdminBooking[]>("/admin/bookings", {
      headers: getAuthHeaders(),
    }),

  // ==========================
  // Занятия
  // ==========================

  createSession: (data: CreateSessionData) =>
    apiRequest<{ id: number }>("/admin/sessions", {
      method: "POST",
      headers: getAuthHeaders(),
      body: JSON.stringify(data),
    }),

  // Редактирование занятия (перенос, вместимость)
  updateAdminSession: (sessionId: number, data: UpdateSessionData) =>
    apiRequest<AdminSession>(`/admin/sessions/${sessionId}`, {
      method: "PATCH",
      headers: getAuthHeaders(),
      body: JSON.stringify(data),
    }),

  // Смена статуса занятия, например отмена {"status": "cancelled"}
  updateAdminSessionStatus: (
    sessionId: number,
    status: "draft" | "open" | "cancelled"
  ) =>
    apiRequest<AdminSession>(`/admin/sessions/${sessionId}/status`, {
      method: "PATCH",
      headers: getAuthHeaders(),
      body: JSON.stringify({ status }),
    }),

  // ==========================
  // Услуги
  // ==========================

  // Создание услуги: ошибки 422 разбираются по полям формы
  createService: async (data: CreateServiceData) => {
    let response: Response;

    try {
      response = await fetch(`${API_URL}/admin/services`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...getAuthHeaders(),
        },
        body: JSON.stringify(data),
      });
    } catch {
      throw new Error("Не удалось подключиться к серверу");
    }

    if (!response.ok) {
      const errorData: { detail?: unknown } = await response
        .json()
        .catch(() => ({}));

      const detail = errorData.detail;
      const fieldErrors: ServiceFieldErrors = {};
      const messages: string[] = [];

      if (typeof detail === "string") {
        throw new Error(detail);
      }

      if (Array.isArray(detail)) {
        detail.forEach((item) => {
          const typed = item as {
            loc?: (string | number)[];
            msg?: string;
          };

          if (!typed.msg) {
            return;
          }

          messages.push(typed.msg);

          const field = typed.loc?.[typed.loc.length - 1];

          if (
            typeof field === "string" &&
            !fieldErrors[field]
          ) {
            fieldErrors[field] = typed.msg;
          }
        });
      }

      if (Object.keys(fieldErrors).length > 0) {
        throw new ServiceFormError(
          "Проверьте выделенные поля формы",
          fieldErrors
        );
      }

      throw new Error(messages.join(", ") || "Не удалось создать услугу");
    }

    return response.json() as Promise<AdminService>;
  },

  updateServicePrice: (
    serviceId: number,
    price: number
  ) =>
    apiRequest<AdminService>(
      `/admin/services/${serviceId}/price`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({ price }),
      }
    ),

  updateServiceStatus: (
    serviceId: number,
    isActive: boolean
  ) =>
    apiRequest<AdminService>(
      `/admin/services/${serviceId}/status`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({ is_active: isActive }),
      }
    ),

  // ==========================
  // Сотрудники и тренеры
  // ==========================

  // Создание сотрудника с профилем тренера
  createStaff: (data: CreateStaffData) =>
    apiRequest<AdminStaff>("/admin/staff", {
      method: "POST",
      headers: getAuthHeaders(),
      body: JSON.stringify(data),
    }),

  // Обновление информации о сотруднике
  updateStaff: (
    staffId: number,
    data: CreateStaffData
  ) =>
    apiRequest<AdminStaff>(
      `/admin/staff/${staffId}`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify(data),
      }
    ),

  // Создание аккаунта для входа тренера
  createStaffAccount: (
    staffId: number,
    data: CreateStaffAccountData
  ) =>
    apiRequest<AdminStaff>(
      `/admin/staff/${staffId}/account`,
      {
        method: "POST",
        headers: getAuthHeaders(),
        body: JSON.stringify(data),
      }
    ),

  // Активность сотрудника
  updateStaffStatus: (
    staffId: number,
    isActive: boolean
  ) =>
    apiRequest<AdminStaff>(
      `/admin/staff/${staffId}/status`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({
          is_active: isActive,
        }),
      }
    ),

  // Услуги сотрудника
  getStaffServices: (staffId: number) =>
    apiRequest<AdminService[]>(
      `/admin/staff/${staffId}/services`,
      {
        headers: getAuthHeaders(),
      }
    ),

  assignStaffService: (
    staffId: number,
    serviceId: number
  ) =>
    apiRequest<unknown>(
      `/admin/staff/${staffId}/services`,
      {
        method: "POST",
        headers: getAuthHeaders(),
        body: JSON.stringify({
          service_id: serviceId,
        }),
      }
    ),

  removeStaffService: (
    staffId: number,
    serviceId: number
  ) =>
    apiRequest<unknown>(
      `/admin/staff/${staffId}/services/${serviceId}`,
      {
        method: "DELETE",
        headers: getAuthHeaders(),
      }
    ),

  // ==========================
  // Помещения
  // ==========================

  createRoom: (data: CreateRoomData) =>
    apiRequest<AdminRoom>("/admin/rooms", {
      method: "POST",
      headers: getAuthHeaders(),
      body: JSON.stringify(data),
    }),

  updateRoomName: (
    roomId: number,
    name: string
  ) =>
    apiRequest<AdminRoom>(
      `/admin/rooms/${roomId}`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({ name }),
      }
    ),

  updateRoomCapacity: (
    roomId: number,
    capacity: number
  ) =>
    apiRequest<AdminRoom>(
      `/admin/rooms/${roomId}/capacity`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({
          max_capacity: capacity,
        }),
      }
    ),

  updateRoomStatus: (
    roomId: number,
    isActive: boolean
  ) =>
    apiRequest<AdminRoom>(
      `/admin/rooms/${roomId}/status`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({
          is_active: isActive,
        }),
      }
    ),

  // ==========================
  // Бронирования
  // ==========================

  cancelBooking: (bookingId: number) =>
    apiRequest<AdminBooking>(
      `/admin/bookings/${bookingId}/cancel`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
      }
    ),

  // ==========================
  // Пользователи
  // ==========================

  getUsers: () =>
    apiRequest<AdminUser[]>("/admin/users", {
      headers: getAuthHeaders(),
    }),

  updateUserStatus: (
    userId: number,
    isActive: boolean
  ) =>
    apiRequest<AdminUser>(
      `/admin/users/${userId}/status`,
      {
        method: "PATCH",
        headers: getAuthHeaders(),
        body: JSON.stringify({
          is_active: isActive,
        }),
      }
    ),
};
