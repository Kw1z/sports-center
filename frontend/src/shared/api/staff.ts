import { apiRequest } from "./auth";
import type { AdminSession, AdminStaff, AdminService } from "./admin";
export type Lesson = AdminSession;
export type Participant = {
  booking_id: number;
  client_id: number;
  full_name: string;
  status: string;
};
export type LessonDetail = { lesson: Lesson; participants: Participant[] };
export type Client = {
  id: number;
  full_name: string;
  attended: number;
  no_show: number;
  upcoming: number;
  history: {
    lesson_id: number;
    starts_at: string;
    service_name: string;
    status: string;
  }[];
};
export type Statistics = {
  completed: number;
  visits: number;
  no_show: number;
  occupancy: number;
  attendance_rate: number;
  services: { name: string; count: number }[];
  daily: { date: string; count: number }[];
};
export type Dashboard = Statistics & {
  display_name: string;
  today: number;
  upcoming_count: number;
  registered: number;
  completed_month: number;
  next_lessons: Lesson[];
};
export function staffRequest<T>(path: string, method = "GET", data?: unknown) {
  const token = sessionStorage.getItem("bluepulse_token");
  if (!token) throw new Error("Войдите в аккаунт тренера");
  return apiRequest<T>(`/staff/me${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}` },
    ...(data === undefined ? {} : { body: JSON.stringify(data) }),
  });
}
export type StaffProfile = { staff: AdminStaff; services: AdminService[] };
