import { useContext, useEffect, useMemo, useState } from "react";

import {
  Box,
  Button,
  Chip,
  CircularProgress,
  Container,
  Typography,
} from "@mui/material";

import { AuthContext } from "../../../features/authorization/model/AuthProvider";
import { Header } from "../../../widgets/header/ui/Header";
import {
  sessionsApi,
  type SessionPeriod,
  type TrainingSession,
} from "../../../shared/api/sessions";

const MAX_WEEK_OFFSET = 8;

// Начало недели (понедельник) с учётом смещения
const getWeekStart = (weekOffset: number): Date => {
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  // 0 = воскресенье, 1 = понедельник
  const dayOfWeek = today.getDay();
  const daysUntilMonday = (8 - dayOfWeek) % 7;

  const date = new Date(today);

  date.setDate(
    date.getDate() + daysUntilMonday + weekOffset * 7
  );

  return date;
};

// «Ближайшая неделя» / «Через неделю» / «Через 2 недели» / «Через 5 недель»
const getWeekLabel = (weekOffset: number): string => {
  if (weekOffset === 0) {
    return "Ближайшая неделя";
  }

  if (weekOffset === 1) {
    return "Через неделю";
  }

  // 2–4 — «недели», 5+ и 11–14 — «недель»
  const lastTwo = weekOffset % 100;
  const last = weekOffset % 10;

  if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) {
    return `Через ${weekOffset} недели`;
  }

  return `Через ${weekOffset} недель`;
};

// «23 ноября, понедельник»
const formatDay = (iso: string): string => {
  const date = new Date(iso);

  return date.toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "long",
    weekday: "long",
  });
};

// «09:00–10:00»
const formatTimeRange = (startsAt: string, endsAt: string): string => {
  const formatTime = (dateString: string) =>
    new Date(dateString).toLocaleTimeString("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
    });

  return `${formatTime(startsAt)}–${formatTime(endsAt)}`;
};

// Статусы занятий с точки зрения сотрудника
const statusLabel = (status: string): string => {
  switch (status) {
    case "open":
      return "Открыта";
    case "draft":
      return "Черновик";
    case "cancelled":
      return "Отменена";
    case "completed":
      return "Проведена";
    default:
      return status;
  }
};

const statusColor = (status: string): "success" | "default" | "error" => {
  if (status === "open") {
    return "success";
  }

  if (status === "cancelled") {
    return "error";
  }

  return "default";
};

// Страница «Моё расписание» для роли сотрудника
export const StaffSchedulePage = () => {
  const auth = useContext(AuthContext);
  const token = auth?.token;

  const [weekOffset, setWeekOffset] = useState(0);
  const [sessions, setSessions] = useState<TrainingSession[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  const weekPeriod = useMemo<SessionPeriod>(
    () => ({
      startsFrom: getWeekStart(weekOffset),
      startsBefore: getWeekStart(weekOffset + 1),
    }),
    [weekOffset]
  );

  // Загружаем расписание на выбранную неделю
  useEffect(() => {
    if (auth?.isLoading) {
      return;
    }

    let cancelled = false;

    const load = async () => {
      setIsLoading(true);
      setError("");

      try {
        if (!token) {
          throw new Error("Требуется вход в аккаунт сотрудника");
        }

        const data = await sessionsApi.getMyStaff(token, weekPeriod);

        if (!cancelled) {
          setSessions(data);
        }
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : "Не удалось загрузить расписание"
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
  }, [token, auth?.isLoading, weekPeriod]);

  const weekLabel = getWeekLabel(weekOffset);

  return (
    <Box sx={{ minHeight: "100vh", bgcolor: "#F4F8FE" }}>
      <Header />

      <Container
        component="main"
        maxWidth={false}
        sx={{
          maxWidth: "1440px",
          px: { xs: 2, sm: 3, lg: "48px" },
          pt: { xs: 4, lg: 5 },
          pb: 8,
        }}
      >
        {/* Заголовок */}
        <Typography
          sx={{
            color: "#176BFF",
            fontSize: 14,
            fontWeight: 700,
            letterSpacing: "0.08em",
            mb: 2,
          }}
        >
          BLUEPULSE · КАБИНЕТ СОТРУДНИКА
        </Typography>

        <Typography
          component="h1"
          sx={{
            color: "#0A2456",
            fontSize: { xs: 32, md: 44 },
            fontWeight: 800,
            mb: 2,
          }}
        >
          Моё расписание
        </Typography>

        <Typography
          sx={{
            color: "#6B819E",
            fontSize: { xs: 15, md: 18 },
            mb: 4,
          }}
        >
          Занятия, назначенные тебе, на выбранную неделю.
        </Typography>

        {/* Переключение недель */}
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 2,
            flexWrap: "wrap",
            mb: 4,
          }}
        >
          <Button
            variant="outlined"
            disabled={weekOffset === 0}
            onClick={() => setWeekOffset((prev) => prev - 1)}
            sx={{
              borderRadius: "11px",
              textTransform: "none",
              fontWeight: 600,
            }}
          >
            ← Предыдущая
          </Button>

          <Typography sx={{ color: "#0A2456", fontWeight: 700 }}>
            {weekLabel}
          </Typography>

          <Button
            variant="outlined"
            disabled={weekOffset >= MAX_WEEK_OFFSET}
            onClick={() => setWeekOffset((prev) => prev + 1)}
            sx={{
              borderRadius: "11px",
              textTransform: "none",
              fontWeight: 600,
            }}
          >
            Следующая →
          </Button>
        </Box>

        {/* Содержимое */}
        {isLoading || auth?.isLoading ? (
          <Box
            sx={{
              bgcolor: "#FFFFFF",
              borderRadius: "20px",
              py: 8,
              display: "flex",
              justifyContent: "center",
            }}
          >
            <CircularProgress />
          </Box>
        ) : error ? (
          <Box
            sx={{
              bgcolor: "#FFFFFF",
              borderRadius: "20px",
              py: 8,
              px: 3,
              textAlign: "center",
            }}
          >
            <Typography sx={{ color: "error.main", fontSize: 15 }}>
              {error}
            </Typography>
          </Box>
        ) : sessions.length === 0 ? (
          <Box
            sx={{
              bgcolor: "#FFFFFF",
              borderRadius: "20px",
              py: 8,
              px: 3,
              textAlign: "center",
            }}
          >
            <Typography sx={{ color: "#6B819E", fontSize: 15 }}>
              На эту неделю занятий нет.
            </Typography>
          </Box>
        ) : (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
            {sessions.map((session) => (
              <Box
                key={session.id}
                sx={{
                  bgcolor: "#FFFFFF",
                  border: "1px solid #DCE7F3",
                  borderRadius: "16px",
                  px: { xs: 2.5, md: 3.5 },
                  py: { xs: 2.5, md: 3 },
                  display: "flex",
                  alignItems: {
                    xs: "flex-start",
                    md: "center",
                  },
                  justifyContent: "space-between",
                  gap: 2,
                  flexWrap: "wrap",
                }}
              >
                <Box>
                  <Typography
                    sx={{
                      color: "#0A2456",
                      fontSize: 18,
                      fontWeight: 700,
                    }}
                  >
                    {session.service_name}
                  </Typography>

                  <Typography
                    sx={{ color: "#6B819E", fontSize: 14, mt: 0.5 }}
                  >
                    {formatDay(session.starts_at)} ·{" "}
                    {formatTimeRange(session.starts_at, session.ends_at)}
                  </Typography>

                  <Typography
                    sx={{ color: "#6B819E", fontSize: 14, mt: 0.5 }}
                  >
                    {session.room_name}
                  </Typography>
                </Box>

                <Chip
                  label={statusLabel(session.status)}
                  color={statusColor(session.status)}
                  variant="outlined"
                />
              </Box>
            ))}
          </Box>
        )}
      </Container>
    </Box>
  );
};
