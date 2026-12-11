import { useNow } from "../../../shared/lib/useNow";
import { useEffect, useState } from "react";
import {
  Box,
  Button,
  CircularProgress,
  Container,
  Dialog,
  DialogContent,
  DialogTitle,
  Typography,
} from "@mui/material";
import { useLocation, useNavigate } from "react-router-dom";

import { AppTextField } from "../../../shared/ui/AppTextField";
import { KpiCard } from "../../../shared/ui/KpiCard/KpiCard";
import {
  adminApi,
  type AdminSession,
  type UpdateSessionData,
} from "../../../shared/api/admin";

const tableColumns = ["Услуга", "Дата и время", "Зал / специалист", "Места", "Действия"];

// «ДД.ММ · ЧЧ:ММ» для колонки «Дата и время»
const formatDateTime = (iso: string) => {
  const date = new Date(iso);

  if (Number.isNaN(date.getTime())) {
    return iso;
  }

  const day = String(date.getDate()).padStart(2, "0");
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");

  return `${day}.${month} · ${hours}:${minutes}`;
};

// ISO -> значение для input datetime-local.
const toLocalInput = (iso: string) => {
  const date = new Date(iso);

  if (Number.isNaN(date.getTime())) {
    return "";
  }

  const pad = (value: number) => String(value).padStart(2, "0");

  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(
    date.getDate()
  )}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

// Экран «Сеансы и записи»
export const AdminSessionsPage = () => {
  const now = useNow();
  const navigate = useNavigate();
  const location = useLocation();

  // Сообщение после успешного создания сеанса
  const message = (location.state as { message?: string } | null)?.message;

  const [sessions, setSessions] = useState<AdminSession[]>([]);
  const [bookedBySession, setBookedBySession] = useState<Map<number, number>>(
    new Map()
  );
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  // Диалог редактирования
  const [editSession, setEditSession] = useState<AdminSession | null>(null);
  const [editStart, setEditStart] = useState("");
  const [editCapacity, setEditCapacity] = useState("");
  const [editError, setEditError] = useState("");
  const [isSavingEdit, setIsSavingEdit] = useState(false);

  // Диалог отмены
  const [cancelTarget, setCancelTarget] = useState<AdminSession | null>(null);
  const [cancelError, setCancelError] = useState("");
  const [isCancelling, setIsCancelling] = useState(false);

  // Загружаем занятия и бронирования (для колонки «Места»)
  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      setIsLoading(true);
      setError("");

      try {
        const [sessionsData, bookingsData] = await Promise.all([
          adminApi.getSessions(),
          adminApi.getBookings(),
        ]);

        if (cancelled) {
          return;
        }

        // Считаем активные бронирования каждого занятия
        const counts = new Map<number, number>();

        bookingsData.forEach((booking) => {
          if (booking.status !== "cancelled") {
            counts.set(
              booking.session_id,
              (counts.get(booking.session_id) ?? 0) + 1
            );
          }
        });

        setSessions(sessionsData);
        setBookedBySession(counts);
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : "Не удалось загрузить сеансы"
          );
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    };

    void load();

    return () => {
      cancelled = true;
    };
  }, []);

  // KPI по текущим данным
  const todayIso = new Date().toISOString().slice(0, 10);
  const todaySessions = sessions.filter(
    (session) => session.starts_at.slice(0, 10) === todayIso
  );
  const freeSeats = sessions
    .filter((session) => session.status !== "cancelled")
    .reduce(
      (sum, session) =>
        sum +
        Math.max(
          0,
          session.capacity - (bookedBySession.get(session.id) ?? 0)
        ),
      0
    );

  // Открытие диалога редактирования
  const openEditDialog = (session: AdminSession) => {
    setEditSession(session);
    setEditStart(toLocalInput(session.starts_at));
    setEditCapacity(String(session.capacity));
    setEditError("");
  };

  // Сохранение изменений: перенос времени и/или вместимость
  const handleSaveEdit = async () => {
    if (!editSession) {
      return;
    }

    const capacity = Number(editCapacity);

    if (!Number.isInteger(capacity) || capacity < 1) {
      setEditError("Укажите количество мест (целое число от 1)");
      return;
    }

    const activeBookings = editSession.booked_count ?? 0;

    if (capacity < activeBookings) {
      setEditError(
        `Вместимость не может быть меньше числа активных записей (${activeBookings})`
      );
      return;
    }

    const payload: UpdateSessionData = {};

    // Перенос времени недоступен для сеансов с бронированиями
    const canMoveTime = activeBookings === 0;

    if (canMoveTime && editStart !== toLocalInput(editSession.starts_at)) {
      const start = new Date(editStart);

      if (Number.isNaN(start.getTime())) {
        setEditError("Проверьте дату и время начала");
        return;
      }

      if (start.getTime() <= now) {
        setEditError("Начало занятия должно быть в будущем");
        return;
      }

      // Окончание считаем из прежней длительности —
      // она должна совпадать с длительностью услуги
      const originalStart = new Date(editSession.starts_at).getTime();
      const originalEnd = new Date(editSession.ends_at).getTime();
      const end = new Date(start.getTime() + (originalEnd - originalStart));

      payload.starts_at = start.toISOString();
      payload.ends_at = end.toISOString();
    }

    if (capacity !== editSession.capacity) {
      payload.capacity = capacity;
    }

    if (Object.keys(payload).length === 0) {
      setEditSession(null);
      return;
    }

    setIsSavingEdit(true);
    setEditError("");

    try {
      const updated = await adminApi.updateAdminSession(
        editSession.id,
        payload
      );

      setSessions((prev) =>
        prev.map((session) => (session.id === updated.id ? updated : session))
      );
      setEditSession(null);
    } catch (err) {
      setEditError(
        err instanceof Error
          ? err.message
          : "Не удалось изменить сеанс"
      );
    } finally {
      setIsSavingEdit(false);
    }
  };

  // Отмена сеанса
  const handleCancelSession = async () => {
    if (!cancelTarget) {
      return;
    }

    setIsCancelling(true);
    setCancelError("");

    try {
      const updated = await adminApi.updateAdminSessionStatus(
        cancelTarget.id,
        "cancelled"
      );

      setSessions((prev) =>
        prev.map((session) => (session.id === updated.id ? updated : session))
      );
      setCancelTarget(null);
    } catch (err) {
      setCancelError(
        err instanceof Error ? err.message : "Не удалось отменить сеанс"
      );
    } finally {
      setIsCancelling(false);
    }
  };

  // Кнопка «Изменить»: активна только для будущих сеансов
  const isStarted = (session: AdminSession) =>
    new Date(session.starts_at).getTime() <= now;

  const isLocked = (session: AdminSession) =>
    session.status === "cancelled" || session.status === "completed";

  return (
    <Container
      maxWidth={false}
      sx={{
        maxWidth: "1440px",
        px: { xs: 2, sm: 3, lg: "36px" },
        pt: { xs: 3, lg: "62px" },
        pb: 6,
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: { xs: "flex-start", md: "center" },
          justifyContent: "space-between",
          gap: 3,
          flexWrap: "wrap",
        }}
      >
        <Box>
          <Typography
            component="h1"
            sx={{
              color: "#102B52",
              fontSize: { xs: 30, lg: 35 },
              fontWeight: 800,
              lineHeight: 1.2,
            }}
          >
            Сеансы
          </Typography>

          <Typography
            sx={{
              color: "#6B819E",
              fontSize: 16,
              mt: "16px",
              maxWidth: 1060,
            }}
          >
            Создание, перенос и отмена групповых занятий и индивидуальных
            сеансов.
          </Typography>
        </Box>

        {/* Кнопка создания сеанса */}
        <Button
          variant="contained"
          onClick={() => navigate("/admin/sessions/new")}
          sx={{
            bgcolor: "#176BFF",
            color: "#FFFFFF",
            borderRadius: "11px",
            minHeight: 44,
            px: "15px",
            fontWeight: 600,
            fontSize: 15,
            textTransform: "none",
            boxShadow: "none",
            "&:hover": {
              bgcolor: "#0F57D9",
              boxShadow: "none",
            },
          }}
        >
          + Создать сеанс
        </Button>
      </Box>

      {message && (
        <Typography
          role="status"
          sx={{
            mt: "24px",
            fontSize: 14,
            fontWeight: 600,
            color: "success.main",
          }}
        >
          {message}
        </Typography>
      )}

      {/* KPI-карточки */}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: {
            xs: "1fr",
            sm: "repeat(2, 1fr)",
            lg: "repeat(4, 1fr)",
          },
          gap: { xs: 2, lg: "29px" },
          mt: { xs: 4, lg: "26px" },
        }}
      >
        <KpiCard
          label="Сеансов сегодня"
          value={String(todaySessions.length)}
          accent
          sx={{ minHeight: 112 }}
        />
        <KpiCard
          label="Мест доступно"
          value={String(freeSeats)}
          accent
          sx={{ minHeight: 112 }}
        />
        <KpiCard
          label="Всего сеансов"
          value={String(sessions.length)}
          accent
          sx={{ minHeight: 112 }}
        />
        <KpiCard
          label="Отменённых"
          value={String(
            sessions.filter((session) => session.status === "cancelled").length
          )}
          accent
          sx={{ minHeight: 112 }}
        />
      </Box>

      {/* Содержимое таблицы */}
      {isLoading ? (
        <Box
          sx={{
            bgcolor: "#FFFFFF",
            borderRadius: "16px",
            minHeight: 300,
            mt: { xs: 4, lg: "63px" },
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <CircularProgress />
        </Box>
      ) : error ? (
        <Box
          sx={{
            bgcolor: "#FFFFFF",
            borderRadius: "16px",
            minHeight: 300,
            mt: { xs: 4, lg: "63px" },
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <Typography sx={{ color: "error.main", fontSize: 16 }}>
            {error}
          </Typography>
        </Box>
      ) : (
        <Box
          sx={{
            bgcolor: "#FFFFFF",
            borderRadius: "16px",
            p: "12px",
            mt: { xs: 4, lg: "63px" },
          }}
        >
          {/* Подложка заголовка таблицы */}
          <Box
            sx={{
              bgcolor: "#EAF3FF",
              borderRadius: "9px",
              minHeight: 46,
              px: "14px",
              display: "grid",
              alignItems: "center",
              gridTemplateColumns: {
                xs: "minmax(0, 2fr) minmax(0, 1fr)",
                lg: "minmax(0, 235fr) minmax(0, 238fr) minmax(0, 224fr) minmax(0, 190fr) minmax(0, 205fr)",
              },
              gap: 1,
            }}
          >
            {tableColumns.map((column) => (
              <Typography
                key={column}
                sx={{ color: "#6B819E", fontSize: 14, fontWeight: 600 }}
              >
                {column}
              </Typography>
            ))}
          </Box>

          {/* Строки */}
          {sessions.length === 0 ? (
            <Box sx={{ px: "14px", py: "48px", textAlign: "center" }}>
              <Typography sx={{ color: "#6B819E", fontSize: 15 }}>
                Сеансов пока нет — создайте первый.
              </Typography>
            </Box>
          ) : (
            sessions.map((session, index) => (
              <Box
                key={session.id}
                sx={{
                  px: "14px",
                  display: "grid",
                  alignItems: "center",
                  gridTemplateColumns: {
                    xs: "minmax(0, 2fr) minmax(0, 1fr)",
                    lg: "minmax(0, 235fr) minmax(0, 238fr) minmax(0, 224fr) minmax(0, 190fr) minmax(0, 205fr)",
                  },
                  gap: 1,
                  minHeight: 57,
                  py: "12px",
                  borderBottom:
                    index < sessions.length - 1
                      ? "1px solid #DCE7F3"
                      : "none",
                }}
              >
                <Typography
                  sx={{
                    color:
                      session.status === "cancelled"
                        ? "#6B819E"
                        : "#102B52",
                    fontSize: 15,
                    fontWeight: 600,
                  }}
                >
                  {session.service_name}
                </Typography>
                <Typography sx={{ color: "#6B819E", fontSize: 15 }}>
                  {formatDateTime(session.starts_at)}
                </Typography>
                <Typography sx={{ color: "#6B819E", fontSize: 15 }}>
                  {session.room_name}
                  {session.staff_name ? ` / ${session.staff_name}` : ""}
                </Typography>
                <Typography sx={{ color: "#6B819E", fontSize: 15 }}>
                  {bookedBySession.get(session.id) ?? 0} / {session.capacity}
                </Typography>
                <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap" }}>
                  <Button
                    onClick={() => openEditDialog(session)}
                    disabled={isStarted(session) || isLocked(session)}
                    title={
                      isStarted(session)
                        ? "Начавшиеся сеансы изменить нельзя"
                        : undefined
                    }
                    sx={{
                      color: "#176BFF",
                      fontSize: 15,
                      fontWeight: 600,
                      textTransform: "none",
                      px: 0,
                      minWidth: 0,
                    }}
                  >
                    Изменить
                  </Button>

                  {!isLocked(session) && (
                    <Button
                      onClick={() => {
                        setCancelError("");
                        setCancelTarget(session);
                      }}
                      sx={{
                        color: "#B04A4A",
                        fontSize: 15,
                        fontWeight: 600,
                        textTransform: "none",
                        px: 0,
                        minWidth: 0,
                      }}
                    >
                      Отменить
                    </Button>
                  )}
                </Box>
              </Box>
            ))
          )}
        </Box>
      )}

      {/* Подсказка внизу */}
      <Box
        sx={{
          bgcolor: "#EAF3FF",
          borderRadius: "16px",
          px: "24px",
          py: "22px",
          mt: { xs: 3, lg: "55px" },
        }}
      >
        <Typography
          component="h2"
          sx={{ color: "#102B52", fontSize: 18, fontWeight: 700 }}
        >
          При создании сеанса
        </Typography>

        <Typography
          sx={{
            color: "#6B819E",
            fontSize: 15,
            mt: "21px",
            maxWidth: 1020,
          }}
        >
          Выбирайте услугу, дату и время, зал, сотрудника и вместимость.
          Конфликты проверяет сервер.
        </Typography>
      </Box>

      {/* Диалог редактирования сеанса */}
      <Dialog
        open={editSession !== null}
        onClose={() => setEditSession(null)}
        slotProps={{ paper: { sx: { borderRadius: "16px", px: 1 } } }}
      >
        <DialogTitle sx={{ color: "#102B52", fontWeight: 700, fontSize: 20 }}>
          Изменение сеанса
        </DialogTitle>

        <DialogContent>
          {editSession && (
            <Box
              component="form"
              onSubmit={(event) => {
                event.preventDefault();
                void handleSaveEdit();
              }}
              noValidate
            >
              <Typography sx={{ color: "#6B819E", fontSize: 14, mb: "24px" }}>
                «{editSession.service_name}» ·{" "}
                {formatDateTime(editSession.starts_at)}
              </Typography>

              {(editSession.booked_count ?? 0) > 0 && (
                <Typography
                  sx={{
                    bgcolor: "#EAF3FF",
                    borderRadius: "11px",
                    px: "14px",
                    py: "10px",
                    fontSize: 13,
                    color: "#6B819E",
                    mb: "20px",
                  }}
                >
                  У сеанса есть активные записи ({editSession.booked_count}).
                  Доступно изменение только количества мест.
                </Typography>
              )}

              <Box
                sx={{
                  display: "grid",
                  gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" },
                  columnGap: "20px",
                  mb: "21px",
                }}
              >
                <Box>
                  <Typography
                    component="label"
                    sx={{
                      display: "block",
                      color: "#102B52",
                      fontSize: 14,
                      fontWeight: 600,
                      mb: "10px",
                    }}
                  >
                    Начало
                  </Typography>

                  <AppTextField
                    label="Начало"
                    type="datetime-local"
                    value={editStart}
                    onChange={(event) => setEditStart(event.target.value)}
                    disabled={(editSession.booked_count ?? 0) > 0}
                    fullWidth
                    sx={{
                      "& .MuiOutlinedInput-root": {
                        borderRadius: "11px",
                        bgcolor: "#FFFFFF",
                      },
                      "& .MuiOutlinedInput-input": {
                        color: "#102B52",
                        fontSize: 14,
                      },
                    }}
                  />
                </Box>

                <Box>
                  <Typography
                    component="label"
                    sx={{
                      display: "block",
                      color: "#102B52",
                      fontSize: 14,
                      fontWeight: 600,
                      mb: "10px",
                    }}
                  >
                    Вместимость
                  </Typography>

                  <AppTextField
                    label="Вместимость"
                    type="number"
                    value={editCapacity}
                    onChange={(event) => setEditCapacity(event.target.value)}
                    fullWidth
                    slotProps={{
                      htmlInput: {
                        min: Math.max(1, editSession.booked_count ?? 0),
                        max: 1000,
                      },
                    }}
                    sx={{
                      "& .MuiOutlinedInput-root": {
                        borderRadius: "11px",
                        bgcolor: "#FFFFFF",
                      },
                      "& .MuiOutlinedInput-input": {
                        color: "#102B52",
                        fontSize: 14,
                      },
                    }}
                  />
                </Box>
              </Box>

              {(editSession.booked_count ?? 0) === 0 && (
                <Typography sx={{ color: "#6B819E", fontSize: 13 }}>
                  Окончание пересчитывается автоматически с сохранением
                  длительности услуги.
                </Typography>
              )}

              {editError && (
                <Typography
                  role="alert"
                  sx={{ mt: "16px", fontSize: 13, color: "error.main" }}
                >
                  {editError}
                </Typography>
              )}

              <Box sx={{ display: "flex", gap: 2, mt: "28px", mb: 2 }}>
                <Button
                  onClick={() => setEditSession(null)}
                  sx={{
                    bgcolor: "#EAF3FF",
                    color: "#176BFF",
                    borderRadius: "11px",
                    minHeight: 44,
                    fontWeight: 600,
                    textTransform: "none",
                    flex: 1,
                    "&:hover": { bgcolor: "#DCE7F3" },
                  }}
                >
                  Отмена
                </Button>

                <Button
                  type="submit"
                  disabled={isSavingEdit}
                  sx={{
                    bgcolor: "#176BFF",
                    color: "#FFFFFF",
                    borderRadius: "11px",
                    minHeight: 44,
                    fontWeight: 600,
                    textTransform: "none",
                    flex: 1,
                    boxShadow: "none",
                    "&:hover": { bgcolor: "#0F57D9", boxShadow: "none" },
                  }}
                >
                  {isSavingEdit ? "Сохраняем..." : "Сохранить"}
                </Button>
              </Box>
            </Box>
          )}
        </DialogContent>
      </Dialog>

      {/* Диалог подтверждения отмены сеанса */}
      <Dialog
        open={cancelTarget !== null}
        onClose={() => setCancelTarget(null)}
        slotProps={{ paper: { sx: { borderRadius: "16px", px: 1 } } }}
      >
        <DialogTitle sx={{ color: "#102B52", fontWeight: 700, fontSize: 20 }}>
          Отмена сеанса
        </DialogTitle>

        <DialogContent>
          <Typography sx={{ color: "#6B819E", fontSize: 14 }}>
            Сеанс «{cancelTarget?.service_name}» (
            {cancelTarget ? formatDateTime(cancelTarget.starts_at) : ""}) будет
            отменён.
            {(cancelTarget?.booked_count ?? 0) > 0 && (
              <>
                {" "}
                Связанные бронирования (
                {cancelTarget?.booked_count}) также будут отменены.
              </>
            )}
          </Typography>

          {cancelError && (
            <Typography
              role="alert"
              sx={{ mt: "16px", fontSize: 13, color: "error.main" }}
            >
              {cancelError}
            </Typography>
          )}

          <Box sx={{ display: "flex", gap: 2, mt: "28px", mb: 2 }}>
            <Button
              onClick={() => setCancelTarget(null)}
              sx={{
                bgcolor: "#EAF3FF",
                color: "#176BFF",
                borderRadius: "11px",
                minHeight: 44,
                fontWeight: 600,
                textTransform: "none",
                flex: 1,
                "&:hover": { bgcolor: "#DCE7F3" },
              }}
            >
              Оставить
            </Button>

            <Button
              onClick={() => void handleCancelSession()}
              disabled={isCancelling}
              sx={{
                bgcolor: "#B04A4A",
                color: "#FFFFFF",
                borderRadius: "11px",
                minHeight: 44,
                fontWeight: 600,
                textTransform: "none",
                flex: 1,
                boxShadow: "none",
                "&:hover": { bgcolor: "#9A3E3E", boxShadow: "none" },
              }}
            >
              {isCancelling ? "Отменяем..." : "Отменить сеанс"}
            </Button>
          </Box>
        </DialogContent>
      </Dialog>
    </Container>
  );
};
