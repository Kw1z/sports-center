import { ActionMenu } from "../../../shared/ui/ActionMenu";
import { currentWeekStart } from "../../../shared/lib/week";
import { MediaImage } from "../../../shared/ui/MediaImage";
import { useContext, useEffect, useState, type FormEvent } from "react";
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
} from "react-router-dom";
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Container,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Drawer,
  IconButton,
  LinearProgress,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { AuthContext } from "../../../features/authorization/model/AuthContext";
import { authApi } from "../../../shared/api/auth";
import {
  staffRequest,
  type ScheduleSummary,
  type Lesson,
  type LessonDetail,
  type StaffProfile,
} from "../../../shared/api/staff";
import MenuIcon from "@mui/icons-material/Menu";
import { useNow } from "../../../shared/lib/useNow";

const sections = [
  ["schedule", "Моё расписание"],
  ["profile", "Мой профиль"],
  ["settings", "Настройки"],
];
const names: Record<string, string> = {
  open: "Открыто",
  draft: "Черновик",
  cancelled: "Отменено",
  completed: "Завершено",
  reserved: "Записан",
  attended: "Посетил",
  no_show: "Не явился",
};
const when = (date: string) => new Date(date).toLocaleString("ru-RU");
const message = (error: unknown) =>
  error instanceof Error ? error.message : "Не удалось выполнить операцию";

export function StaffLayout() {
  const auth = useContext(AuthContext)!;
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    <Box
      sx={{ minHeight: "100vh", bgcolor: "#F4F8FE", overflowWrap: "anywhere" }}
    >
      <Box
        component="header"
        sx={{ bgcolor: "white", p: 2, borderBottom: "1px solid #DCE7F3" }}
      >
        <Stack
          direction="row"
          sx={{ gap: 2, flexWrap: "wrap", justifyContent: "space-between" }}
        >
          <IconButton
            aria-label="Открыть меню тренера"
            onClick={() => setMenuOpen(true)}
          >
            <MenuIcon />
          </IconButton>
          <Typography variant="h5" color="primary" sx={{ fontWeight: 800 }}>
            BluePulse · Кабинет тренера
          </Typography>
          <Stack
            direction="row"
            sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}
          >
            <Typography>{auth.user?.full_name}</Typography>
            <Button component={Link} to="/">
              Перейти на сайт
            </Button>
            <Button
              onClick={() => {
                auth.signOut();
                navigate("/login");
              }}
            >
              Выйти
            </Button>
          </Stack>
        </Stack>
      </Box>
      <Drawer open={menuOpen} onClose={() => setMenuOpen(false)}>
        <Box sx={{ width: 260, p: 2 }}>
          <Typography variant="h6">Кабинет тренера</Typography>
          <Typography>{auth.user?.full_name}</Typography>
          <Stack
            component="nav"
            aria-label="Разделы кабинета тренера"
            spacing={1}
            sx={{ mt: 2 }}
          >
            {sections.map(([path, label]) => (
              <Button
                key={path}
                component={NavLink}
                end
                to={`/staff${path ? "/" + path : ""}`}
                onClick={() => setMenuOpen(false)}
                sx={{
                  justifyContent: "flex-start",
                  "&.active": { bgcolor: "primary.main", color: "white" },
                }}
              >
                {label}
              </Button>
            ))}
          </Stack>
        </Box>
      </Drawer>
      <Container maxWidth="lg" sx={{ py: 3 }}>
        <Box component="main">
          <Outlet />
        </Box>
      </Container>
    </Box>
  );
}

function useRemote<T>(path: string) {
  const [result, setResult] = useState<{
    path: string;
    data?: T;
    error?: string;
  }>();
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let alive = true;
    staffRequest<T>(path)
      .then((value) => {
        if (alive) {
          setResult({ path, data: value });
        }
      })
      .catch((e) => {
        if (alive) setResult({ path, error: message(e) });
      });
    return () => {
      alive = false;
    };
  }, [path, version]);
  // Never show the previous period's data while a different period is loading.
  return {
    data: result?.path === path ? result.data : undefined,
    error: result?.path === path ? result.error : undefined,
    reload: () => setVersion((v) => v + 1),
  };
}
function Metrics({ items }: { items: [string, number | string][] }) {
  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "repeat(3,minmax(0,1fr))",
        gap: { xs: 1, sm: 2 },
        my: 2,
      }}
    >
      {items.map(([label, value]) => (
        <Card key={label}>
          <CardContent sx={{ p: 1.5, "&:last-child": { pb: 1.5 } }}>
            <Typography
              color="text.secondary"
              sx={{ fontSize: { xs: 12, sm: 14 }, minHeight: 36 }}
            >
              {label}
            </Typography>
            <Typography variant="h5" sx={{ fontWeight: 700 }}>
              {value}
            </Typography>
          </CardContent>
        </Card>
      ))}
    </Box>
  );
}
function LessonCards({
  lessons,
  onSelect,
}: {
  lessons: Lesson[];
  onSelect: (id: number) => void;
}) {
  return (
    <Stack sx={{ gap: 2 }}>
      {!lessons.length && (
        <Alert severity="info">Занятий за выбранный период нет</Alert>
      )}
      {lessons.map((lesson) => (
        <Card key={lesson.id}>
          <CardContent>
            <Stack
              direction="row"
              sx={{ gap: 2, flexWrap: "wrap", justifyContent: "space-between" }}
            >
              <Box>
                <MediaImage
                  src={lesson.service_image_url}
                  alt={`Услуга: ${lesson.service_name}`}
                  sx={{
                    width: 100,
                    height: 64,
                    objectFit: "cover",
                    borderRadius: 2,
                  }}
                />
                <MediaImage
                  src={lesson.staff_photo_url}
                  alt={`Тренер: ${lesson.staff_name}`}
                  sx={{
                    width: 40,
                    height: 40,
                    objectFit: "cover",
                    borderRadius: "50%",
                    ml: 1,
                  }}
                />
                <Typography variant="h6">{lesson.service_name}</Typography>
                <Typography>
                  {when(lesson.starts_at)} — {when(lesson.ends_at)}
                </Typography>
                <Typography>
                  {lesson.room_name} · {lesson.booked_count ?? 0}/
                  {lesson.capacity} · {names[lesson.status]}
                </Typography>
              </Box>
              <Button onClick={() => onSelect(lesson.id)}>Подробнее</Button>
            </Stack>
          </CardContent>
        </Card>
      ))}
    </Stack>
  );
}
const dateKey = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
function Period({
  start,
  end,
  setStart,
  setEnd,
}: {
  start: string;
  end: string;
  setStart: (s: string) => void;
  setEnd: (s: string) => void;
}) {
  return (
    <Stack direction={{ xs: "column", sm: "row" }} sx={{ gap: 2, my: 2 }}>
      <TextField
        label="С даты"
        type="date"
        value={start}
        onChange={(e) => setStart(e.target.value)}
        slotProps={{ inputLabel: { shrink: true } }}
      />
      <TextField
        label="До даты (не включительно)"
        type="date"
        value={end}
        onChange={(e) => setEnd(e.target.value)}
        slotProps={{ inputLabel: { shrink: true } }}
      />
    </Stack>
  );
}
const periodQuery = (start: string, end: string) => {
  const p = new URLSearchParams();
  if (start) p.set("starts_from", new Date(start + "T00:00:00").toISOString());
  if (end) p.set("starts_before", new Date(end + "T00:00:00").toISOString());
  return p.size ? "?" + p : "";
};

export function StaffSchedule() {
  const location = useLocation();
  const {
    data: summary,
    error: summaryError,
    reload: reloadSummary,
  } = useRemote<ScheduleSummary>("/schedule-summary");
  const [start, setStart] = useState(() =>
    dateKey(currentWeekStart(new Date())),
  );
  const [end, setEnd] = useState(() =>
    dateKey(currentWeekStart(new Date(), 1)),
  );
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const { data, error, reload } = useRemote<Lesson[]>(
    "/lessons" + periodQuery(start, end),
  );
  const [selected, setSelected] = useState<number | null>(() => {
    const value = Number(new URLSearchParams(location.search).get("lesson"));
    return value > 0 ? value : null;
  });
  const now = useNow();
  const calendarStart = currentWeekStart(
    start ? new Date(start + "T00:00:00") : new Date(now),
  );
  const days = Array.from({ length: 7 }, (_, i) => {
    const date = new Date(calendarStart);
    date.setDate(date.getDate() + i);
    return date;
  });
  function selectDay(date: Date) {
    const next = new Date(date);
    next.setDate(next.getDate() + 1);
    setStart(dateKey(date));
    setEnd(dateKey(next));
  }
  function isSelectedDay(date: Date) {
    const next = new Date(date);
    next.setDate(next.getDate() + 1);
    return start === dateKey(date) && end === dateKey(next);
  }
  function selectWeek(offset = 0) {
    const first = currentWeekStart(
      start ? new Date(start + "T00:00:00") : new Date(now),
      offset,
    );
    const next = new Date(first);
    next.setDate(next.getDate() + 7);
    setStart(dateKey(first));
    setEnd(dateKey(next));
  }
  const filtered = (data ?? []).filter(
    (l) =>
      l.service_name.toLowerCase().includes(search.toLowerCase()) &&
      (status === "all" ||
        status === l.status ||
        (status === "past" && new Date(l.ends_at).getTime() <= now) ||
        (status === "upcoming" &&
          l.status === "open" &&
          new Date(l.starts_at).getTime() > now)),
  );
  return (
    <>
      <Typography component="h1" variant="h4">
        Моё расписание
      </Typography>
      {summary && (
        <Metrics
          items={[
            ["Занятий сегодня", summary.today],
            ["На текущей неделе", summary.week],
            ["Проведено за месяц", summary.completed_month],
          ]}
        />
      )}
      {summaryError && <Alert severity="error">{summaryError}</Alert>}
      <Stack direction="row" sx={{ gap: 1, mt: 2, flexWrap: "wrap" }}>
        <Button onClick={() => selectWeek(-1)}>Предыдущая неделя</Button>
        <Button onClick={() => selectDay(new Date(now))}>Сегодня</Button>
        <Button
          onClick={() => {
            setStart(dateKey(currentWeekStart(new Date(now))));
            setEnd(dateKey(currentWeekStart(new Date(now), 1)));
          }}
        >
          Текущая неделя
        </Button>
        <Button onClick={() => selectWeek(1)}>Следующая неделя</Button>
        <Button
          onClick={() => {
            setStart("");
            setEnd("");
          }}
        >
          Все даты
        </Button>
      </Stack>
      <Box component="section" aria-label="Календарь расписания" sx={{ my: 2 }}>
        <Typography sx={{ mb: 1, fontWeight: 600 }}>
          {calendarStart.toLocaleDateString("ru-RU", {
            day: "numeric",
            month: "long",
            year: "numeric",
          })}{" "}
          —{" "}
          {days[6].toLocaleDateString("ru-RU", {
            day: "numeric",
            month: "long",
            year: "numeric",
          })}
        </Typography>
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: "repeat(7,minmax(0,1fr))",
            gap: { xs: 0.5, sm: 1 },
          }}
        >
          {days.map((date) => (
            <Button
              key={dateKey(date)}
              aria-label={date.toLocaleDateString("ru-RU", {
                weekday: "long",
                day: "numeric",
                month: "long",
                year: "numeric",
              })}
              aria-pressed={isSelectedDay(date)}
              onClick={() => selectDay(date)}
              variant={isSelectedDay(date) ? "contained" : "outlined"}
              sx={{
                minWidth: 0,
                px: 0.5,
                py: 1,
                flexDirection: "column",
                textTransform: "none",
              }}
            >
              <span>
                {date.toLocaleDateString("ru-RU", { weekday: "short" })}
              </span>
              <strong>{date.getDate()}</strong>
            </Button>
          ))}
        </Box>
      </Box>
      <Box component="details" sx={{ my: 2 }}>
        <Typography
          component="summary"
          sx={{ cursor: "pointer", color: "primary.main" }}
        >
          Произвольный период
        </Typography>
        <Period {...{ start, end, setStart, setEnd }} />
      </Box>
      <Stack direction="row" sx={{ gap: 2, mb: 2, flexWrap: "wrap" }}>
        <TextField
          label="Поиск по услуге"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <TextField
          select
          label="Статус"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          sx={{ minWidth: 180 }}
        >
          {[
            ["all", "Все"],
            ["upcoming", "Предстоящие"],
            ["past", "Прошедшие"],
            ["cancelled", "Отменённые"],
            ["completed", "Завершённые"],
          ].map(([value, label]) => (
            <MenuItem key={value} value={value}>
              {label}
            </MenuItem>
          ))}
        </TextField>
      </Stack>
      {!data && !error && <LinearProgress aria-label="Загрузка данных" />}
      {error && <Alert severity="error">{error}</Alert>}
      {data && <LessonCards lessons={filtered} onSelect={setSelected} />}
      {selected !== null && (
        <LessonDialog
          id={selected}
          close={() => {
            setSelected(null);
            reload();
            reloadSummary();
          }}
        />
      )}
    </>
  );
}
function LessonDialog({ id, close }: { id: number; close: () => void }) {
  const { data, error, reload } = useRemote<LessonDetail>(`/lessons/${id}`);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const now = useNow();
  async function mutate(path: string, method: string, value?: unknown) {
    setBusy(true);
    setFailure("");
    try {
      await staffRequest(path, method, value);
      reload();
    } catch (e) {
      setFailure(message(e));
    } finally {
      setBusy(false);
    }
  }
  const canMark =
    data?.lesson.status === "open" &&
    new Date(data.lesson.starts_at).getTime() <= now;
  const canComplete =
    data?.lesson.status === "open" &&
    new Date(data.lesson.ends_at).getTime() <= now &&
    data.participants.every((p) => p.status !== "reserved");
  return (
    <Dialog open onClose={busy ? undefined : close} fullWidth maxWidth="md">
      <DialogTitle>Занятие {data?.lesson.service_name}</DialogTitle>
      <DialogContent>
        {(error || failure) && (
          <Alert severity="error">{error || failure}</Alert>
        )}
        {data && (
          <>
            <Typography>
              {when(data.lesson.starts_at)} · {data.lesson.room_name} ·{" "}
              {names[data.lesson.status]}
            </Typography>
            <Typography variant="h6" sx={{ my: 2 }}>
              Участники
            </Typography>
            {!data.participants.length && <Typography>Записей нет</Typography>}
            <Stack sx={{ gap: 2 }}>
              {data.participants.map((p) => (
                <Stack
                  key={p.booking_id}
                  direction="row"
                  sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}
                >
                  <Typography
                    sx={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}
                  >
                    {p.full_name} · {names[p.status]}
                  </Typography>
                  {p.status === "reserved" && canMark && (
                    <>
                      <ActionMenu
                        label={p.full_name}
                        disabled={busy}
                        items={[
                          {
                            label: "Посетил",
                            icon: "check",
                            onSelect: () =>
                              void mutate(
                                `/lessons/${id}/bookings/${p.booking_id}/attendance`,
                                "PATCH",
                                { status: "attended" },
                              ),
                          },
                          {
                            label: "Не явился",
                            icon: "cancel",
                            onSelect: () =>
                              void mutate(
                                `/lessons/${id}/bookings/${p.booking_id}/attendance`,
                                "PATCH",
                                { status: "no_show" },
                              ),
                            danger: true,
                          },
                        ]}
                      />
                    </>
                  )}
                </Stack>
              ))}
            </Stack>
            <Alert severity="info" sx={{ mt: 2 }}>
              Итоговые отметки необратимы. Завершение доступно после окончания
              занятия и отметки всех участников.
            </Alert>
          </>
        )}
      </DialogContent>
      <DialogActions>
        <Button
          disabled={busy || !canComplete}
          onClick={() => mutate(`/lessons/${id}/complete`, "POST")}
        >
          Завершить занятие
        </Button>
        <Button disabled={busy} onClick={close}>
          Закрыть
        </Button>
      </DialogActions>
    </Dialog>
  );
}
export function StaffProfilePage() {
  const auth = useContext(AuthContext)!;
  const { data, error } = useRemote<StaffProfile>("/profile");
  const [name, setName] = useState(auth.user?.full_name ?? "");
  const [email, setEmail] = useState(auth.user?.email ?? "");
  const [phone, setPhone] = useState(auth.user?.phone ?? "");
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setFailure("");
    setNotice("");
    try {
      await auth.updateProfile({
        full_name: name,
        email,
        phone: phone || null,
      });
      setNotice("Профиль сохранён");
    } catch (e) {
      setFailure(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Typography component="h1" variant="h4">
        Профиль
      </Typography>
      {!data && !error && <LinearProgress aria-label="Загрузка данных" />}
      {(error || failure) && <Alert severity="error">{error || failure}</Alert>}
      {notice && <Alert severity="success">{notice}</Alert>}
      <Stack
        component="form"
        onSubmit={save}
        sx={{ gap: 2, my: 3, maxWidth: 600 }}
      >
        <TextField
          required
          label="Имя аккаунта"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <TextField
          required
          type="email"
          label="Email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <TextField
          label="Телефон"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
        />
        <Button type="submit" variant="contained" disabled={busy}>
          Сохранить профиль
        </Button>
      </Stack>
      {data && (
        <Card>
          <CardContent>
            <MediaImage
              src={data.staff.photo_url ?? undefined}
              alt={data.staff.display_name}
              sx={{
                width: 96,
                height: 96,
                objectFit: "cover",
                borderRadius: "50%",
              }}
            />
            <Typography variant="h6">{data.staff.display_name}</Typography>
            <Typography>
              {data.staff.position} · {data.staff.specialization}
            </Typography>
            <Typography>
              Стаж: {data.staff.experience_years ?? "не указан"}
            </Typography>
            <Typography>{data.staff.description}</Typography>
            <Typography>
              Услуги:{" "}
              {data.services.map((s) => s.name).join(", ") || "не назначены"}
            </Typography>
            <Typography color="text.secondary">
              Публичное имя, фото, специализацию и услуги изменяет
              администратор.
            </Typography>
          </CardContent>
        </Card>
      )}
    </>
  );
}
export function StaffSettings() {
  const auth = useContext(AuthContext)!;
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (password !== confirm) {
      setError("Пароли не совпадают");
      return;
    }
    setBusy(true);
    try {
      const result = await authApi.changePassword(auth.token!, {
        current_password: current,
        new_password: password,
      });
      await auth.signIn(result.access_token);
      setCurrent("");
      setPassword("");
      setConfirm("");
      setNotice("Пароль изменён. Другие сеансы завершены.");
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Typography component="h1" variant="h4">
        Настройки безопасности
      </Typography>
      {error && <Alert severity="error">{error}</Alert>}
      {notice && <Alert severity="success">{notice}</Alert>}
      <Stack
        component="form"
        onSubmit={save}
        sx={{ gap: 2, my: 3, maxWidth: 600 }}
      >
        <TextField
          required
          type="password"
          autoComplete="current-password"
          label="Текущий пароль"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
        <TextField
          required
          type="password"
          autoComplete="new-password"
          label="Новый пароль"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <TextField
          required
          type="password"
          autoComplete="new-password"
          label="Повторите пароль"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
        />
        <Button type="submit" disabled={busy} variant="contained">
          Изменить пароль
        </Button>
      </Stack>
    </>
  );
}
