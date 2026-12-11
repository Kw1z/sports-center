import { apiRequest } from "./auth";
import type { AdminSession, AdminStaff, AdminService } from "./admin";
export type Lesson = AdminSession;
export type Participant = {
  booking_id: number;
  full_name: string;
  status: string;
};
export type LessonDetail = { lesson: Lesson; participants: Participant[] };
export type ScheduleSummary = {
  today: number;
  week: number;
  completed_month: number;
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
