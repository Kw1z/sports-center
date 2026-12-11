
export type TrainingSession = {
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

  // Данные о заполненности из backend
  booked_count: number | null;
  available_spots: number | null;
};

// Период выборки расписания:
// starts_from — включительно, starts_before — исключительно
export type SessionPeriod = {
  startsFrom: Date;
  startsBefore: Date;
};

// Строка запроса с границами периода в ISO 8601 с таймзоной
const buildPeriodQuery = (period?: SessionPeriod): string => {
  if (!period) {
    return "";
  }

  const query = new URLSearchParams({
    starts_from: period.startsFrom.toISOString(),
    starts_before: period.startsBefore.toISOString(),
  });

  return `?${query.toString()}`;
};

export const sessionsApi = {
  // Расписание за период (расписание недели)
  getAll: async (period?: SessionPeriod): Promise<TrainingSession[]> => {
    const response = await fetch(
      `/api/sessions${buildPeriodQuery(period)}`,
      {
        cache: "no-store",
      }
    );

    if (!response.ok) {
      throw new Error("Не удалось загрузить расписание");
    }

    return response.json();
  },

  getById: async (id: number): Promise<TrainingSession> => {
    const response = await fetch(`/api/sessions/${id}`, {
      cache: "no-store",
    });

    if (!response.ok) {
      throw new Error("Не удалось загрузить занятие");
    }

    return response.json();
  },

  // Собственное расписание сотрудника (роль staff)
  getMyStaff: async (
    token: string,
    period?: SessionPeriod
  ): Promise<TrainingSession[]> => {
    const response = await fetch(
      `/api/staff/me/sessions${buildPeriodQuery(period)}`,
      {
        cache: "no-store",
        headers: {
          Authorization: `Bearer ${token}`,
        },
      }
    );

    if (!response.ok) {
      throw new Error("Не удалось загрузить моё расписание");
    }

    return response.json();
  },
};
