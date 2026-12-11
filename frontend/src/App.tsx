import { lazy, Suspense } from "react";
import { CircularProgress, Box } from "@mui/material";
import { BrowserRouter, Route, Routes, Navigate } from "react-router-dom";

const HomePage = lazy(() => import("./pages/home/ui/HomePage").then(module => ({ default: module.HomePage })));
const AboutPage = lazy(() => import("./pages/about/ui/AboutPage").then(module => ({ default: module.AboutPage })));
const SchedulePage = lazy(() => import("./pages/schedule/ui/SchedulePage").then(module => ({ default: module.SchedulePage })));
const LoginPage = lazy(() => import("./pages/authorization/ui/LoginPage").then(module => ({ default: module.LoginPage })));
const RegisterPage = lazy(() => import("./pages/authorization/ui/RegisterPage").then(module => ({ default: module.RegisterPage })));
import { ProtectedRoute } from "./features/authorization/ui/ProtectedRoute";
const BookingsPage = lazy(() => import("./pages/bookings/ui/BookingsPage").then(module => ({ default: module.BookingsPage })));
const CatalogPage = lazy(() => import("./pages/catalog/ui/CatalogPage").then(module => ({ default: module.CatalogPage })));
const TrainersPage = lazy(() => import("./pages/trainers/ui/TrainersPage").then(module => ({ default: module.TrainersPage })));
const AdminLayout = lazy(() => import("./pages/admin/ui/AdminLayout").then(module => ({ default: module.AdminLayout })));
const AdminOverviewPage = lazy(() => import("./pages/admin/ui/AdminOverviewPage").then(module => ({ default: module.AdminOverviewPage })));
const AdminSessionsPage = lazy(() => import("./pages/admin/ui/AdminSessionsPage").then(module => ({ default: module.AdminSessionsPage })));
const AdminCreateSessionPage = lazy(() => import("./pages/admin/ui/AdminCreateSessionPage").then(module => ({ default: module.AdminCreateSessionPage })));
const AdminServicesPage = lazy(() => import("./pages/admin/ui/AdminServicesPage").then(module => ({ default: module.AdminServicesPage })));
const AdminStaffPage = lazy(() => import("./pages/admin/ui/AdminStaffPage").then(module => ({ default: module.AdminStaffPage })));
const AdminRoomsPage = lazy(() => import("./pages/admin/ui/AdminRoomsPage").then(module => ({ default: module.AdminRoomsPage })));
const AdminBookingsPage = lazy(() => import("./pages/admin/ui/AdminBookingsPage").then(module => ({ default: module.AdminBookingsPage })));
const AdminUsersPage = lazy(() => import("./pages/admin/ui/AdminUsersPage").then(module => ({ default: module.AdminUsersPage })));
const StaffLayout = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffLayout })));
const StaffOverview = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffOverview })));
const StaffLessons = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffLessons })));
const StaffClients = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffClients })));
const StaffStatistics = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffStatistics })));
const StaffProfilePage = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffProfilePage })));
const StaffSettings = lazy(() => import('./pages/staff/ui/StaffPortal').then(m => ({ default: m.StaffSettings })));

const TermsPage = lazy(() => import("./pages/terms/ui/TermsPage").then(module => ({ default: module.TermsPage })));

function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<Box sx={{p:4}}><CircularProgress aria-label="Загрузка страницы" /></Box>}>
      <Routes>
        <Route path="/terms" element={<TermsPage />} />
        {/* Главная страница */}
        <Route path="/" element={<HomePage />} />

        {/* Каталог услуг */}
        <Route path="/catalog" element={<CatalogPage />} />

        {/* О клубе */}
        <Route path="/about" element={<AboutPage />} />

        {/* Расписание занятий */}
        <Route path="/schedule" element={<SchedulePage />} />

        {/* Страница тренеров */}
        <Route path="/trainers" element={<TrainersPage />} />

        {/* Мои записи */}
        <Route path="/bookings" element={<BookingsPage />} />

        {/* Моё расписание сотрудника */}
        <Route
          path="/my-schedule"
          element={
            <ProtectedRoute role="staff">
              <Navigate to="/staff/schedule" replace />
            </ProtectedRoute>
          }
        />

        <Route path="/staff" element={<ProtectedRoute role="staff"><StaffLayout /></ProtectedRoute>}>
          <Route index element={<StaffOverview />} />
          <Route path="schedule" element={<StaffLessons />} />
          <Route path="lessons" element={<StaffLessons />} />
          <Route path="clients" element={<StaffClients />} />
          <Route path="statistics" element={<StaffStatistics />} />
          <Route path="profile" element={<StaffProfilePage />} />
          <Route path="settings" element={<StaffSettings />} />
        </Route>
        {/* Авторизация и регистрация */}
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />

        {/* Личный кабинет */}
        <Route
          path="/profile"
          element={
            <ProtectedRoute>
              <BookingsPage />
            </ProtectedRoute>
          }
        />

        {/* Панель администратора */}
        <Route
          path="/admin"
          element={
            <ProtectedRoute role="admin">
              <AdminLayout />
            </ProtectedRoute>
          }
        >
          {/* Обзор */}
          <Route index element={<AdminOverviewPage />} />

          {/* Сеансы и записи */}
          <Route path="sessions" element={<AdminSessionsPage />} />
          <Route path="sessions/new" element={<AdminCreateSessionPage />} />

          {/* Разделы без извлечённого макета — заглушки */}
          <Route path="services" element={<AdminServicesPage />} />
          <Route path="staff" element={<AdminStaffPage />} />
          <Route path="rooms" element={<AdminRoomsPage />} />
          <Route path="bookings" element={<AdminBookingsPage />} />
          <Route path="users" element={<AdminUsersPage />} />
        </Route>

        {/* Неизвестные маршруты */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </Suspense>
    </BrowserRouter>
  );
}

export default App;
