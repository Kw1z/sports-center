import {clubDayKey,clubInput,clubFromInput,clubFormat,clubTimeZone} from "../../../shared/lib/clubTime";
import {LessonAttendanceDialog} from "../../../shared/ui/LessonAttendanceDialog";
import {businessRequest} from "../../../shared/api/business";
import { ActionMenu } from "../../../shared/ui/ActionMenu";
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
  MenuItem,
  Alert,
} from "@mui/material";
import { useLocation, useNavigate } from "react-router-dom";

import { AppTextField } from "../../../shared/ui/AppTextField";
import { KpiCard } from "../../../shared/ui/KpiCard/KpiCard";
import {
  adminApi,
  type AdminSession,
  type AdminRoom,
  type AdminStaff,
  type UpdateSessionData,
} from "../../../shared/api/admin";

const tableColumns = ["Услуга", "Дата и время", "Зал / специалист", "Места", "Действия"];

// «ДД.ММ · ЧЧ:ММ» для колонки «Дата и время»
const formatDateTime=(iso:string)=>clubFormat(iso,{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
const toLocalInput=clubInput;

// Экран «Сеансы и записи»
export const AdminSessionsPage = () => {
  const now = useNow();
  const navigate = useNavigate();
  const location = useLocation();

  // Сообщение после успешного создания сеанса
  const message = (location.state as { message?: string } | null)?.message;

  const [sessions, setSessions] = useState<AdminSession[]>([]);
  const [historySessions,setHistorySessions]=useState<Set<number>>(new Set());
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
  const [changing,setChanging]=useState(false);
  const [editRoom,setEditRoom]=useState(0),[editStaff,setEditStaff]=useState<number|''>('');
  const [rooms,setRooms]=useState<AdminRoom[]>([]),[staff,setStaff]=useState<AdminStaff[]>([]);
  const [attendance,setAttendance]=useState<number|null>(()=>{const id=Number(new URLSearchParams(location.search).get('lesson'));return Number.isSafeInteger(id)&&id>0?id:null;}),[deleteTarget,setDeleteTarget]=useState<AdminSession|null>(null);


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
        setHistorySessions(new Set(bookingsData.map(booking=>booking.session_id)));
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
  const todayIso = clubDayKey(now);
  const todaySessions = sessions.filter(
    (session) => clubDayKey(session.starts_at) === todayIso && ["open","completed"].includes(session.status)
  );
  const freeSeats=sessions.filter(session=>clubDayKey(session.starts_at)===todayIso&&session.booking_available)
    .reduce((sum,session)=>sum+(session.available_spots??0),0);
  async function changeStatus(session:AdminSession,status:'draft'|'open') {
    if(changing)return;
    setChanging(true);
    try {const updated=await adminApi.updateAdminSessionStatus(session.id,status);setSessions(rows=>rows.map(r=>r.id===updated.id?updated:r));setError('');}
    catch(e){setError((e as Error).message);}
    finally{setChanging(false);}
  }
  async function removeDraft() {
    if(!deleteTarget||changing)return;
    setChanging(true);
    try {await businessRequest(`/admin/sessions/${deleteTarget.id}`,'DELETE');setSessions(rows=>rows.filter(r=>r.id!==deleteTarget.id));setDeleteTarget(null);setError('');}
    catch(e){setError((e as Error).message);}
    finally{setChanging(false);}
  }

  // Открытие диалога редактирования
  const openEditDialog = (session: AdminSession) => {
    setEditSession(session);
    setEditRoom(session.room_id);setEditStaff(session.staff_id??'');
    void Promise.all([adminApi.getRooms(),adminApi.getStaff({serviceId:session.service_id})])
      .then(([rs,ts])=>{setRooms(rs.filter(r=>r.is_active));setStaff(ts);})
      .catch(e=>setEditError(e.message));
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
    if(editRoom!==editSession.room_id)payload.room_id=editRoom;
    if((editStaff||null)!==editSession.staff_id)payload.staff_id=editStaff||null;

    // Перенос времени недоступен для сеансов с бронированиями
    const canMoveTime = activeBookings === 0;

    if (canMoveTime && editStart !== toLocalInput(editSession.starts_at)) {
      let start:Date;
      try{start=clubFromInput(editStart);}catch(e){setEditError((e as Error).message);return;}

      if (Number.isNaN(start.getTime())) {
        setEditError("Проверьте дату и время начала");
        return;
      }

      if (editSession.status!=="draft" && start.getTime() <= now) {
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
      setBookedBySession(prev=>new Map(prev).set(updated.id,updated.booked_count??0));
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
    <><Dialog open={!!deleteTarget} onClose={changing?undefined:()=>setDeleteTarget(null)}><DialogTitle>Удалить черновик?</DialogTitle><DialogContent>
      <Typography>Удаление возможно только без истории бронирований.</Typography>
      {error&&<Alert severity="error">{error}</Alert>}
      <Button disabled={changing} onClick={()=>setDeleteTarget(null)}>Отмена</Button><Button disabled={changing} color="error" onClick={()=>void removeDraft()}>Удалить</Button>
    </DialogContent></Dialog>
    {attendance!==null&&<LessonAttendanceDialog admin id={attendance} close={()=>{setAttendance(null);void adminApi.getSessions().then(setSessions).catch(e=>setError(e.message));}}/>}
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
          label="Мест для записи сегодня"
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
      {error&&<Alert severity="error" sx={{mt:2}}>{error}</Alert>}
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
                  data-session-id={session.id}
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
                <Typography component="div" sx={{ color: "#6B819E", fontSize: 15 }}>
                  {session.room_name}
                  {session.staff_name ? ` / ${session.staff_name}` : ""}
                  {session.requires_staff_replacement&&<Alert severity="error">Требуется замена тренера. Новые записи приостановлены.</Alert>}
                  {session.status==='open'&&isStarted(session)&&session.trainer_available===false&&<Alert severity="info">Тренер недоступен. Посещаемость и завершение доступны администратору.</Alert>}
                  {!!session.pending_attendance&&<Alert severity="warning">Ожидает учёта: {session.pending_attendance}</Alert>}
                  <Typography component="span"> · {session.status==='draft'?'Черновик':session.status==='completed'?'Завершено':session.status==='cancelled'?'Отменено':'Опубликовано'}</Typography>
                </Typography>
                <Typography sx={{ color: "#6B819E", fontSize: 15 }}>
                  {bookedBySession.get(session.id) ?? 0} / {session.capacity}
                </Typography>
                <Box sx={{display:'flex',alignItems:'center'}}>
                  <ActionMenu disabled={changing} label={`${session.service_name}, ${formatDateTime(session.starts_at)}`} items={[
                    {label:'Участники и посещаемость',icon:'check',onSelect:()=>setAttendance(session.id)},
                    ...(session.status==='draft'?[{label:'Опубликовать',icon:'status' as const,onSelect:()=>void changeStatus(session,'open')},
                      {label:'Удалить черновик',icon:'delete' as const,danger:true,onSelect:()=>{setError('');setDeleteTarget(session);}}]:[]),
                    ...(session.status==='open'&&!isStarted(session)?[{label:historySessions.has(session.id)?'Снять с публикации (есть история бронирований)':'Снять с публикации',disabled:historySessions.has(session.id),icon:'status' as const,onSelect:()=>void changeStatus(session,'draft')}]:[]),
                    {label:'Изменить',icon:'edit',onSelect:()=>openEditDialog(session),disabled:(session.status!=="draft"&&isStarted(session))||isLocked(session)},
                    ...(!isLocked(session)&&!isStarted(session)?[{label:'Отменить',icon:'cancel' as const,onSelect:()=>{setCancelError('');setCancelTarget(session);},danger:true}]:[]),
                  ]} />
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
                  Время менять нельзя. Можно заменить зал/тренера и изменить число мест без потери записей.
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

              <Typography>Время клуба: {clubTimeZone()}</Typography>
              <AppTextField select label="Зал" value={editRoom} onChange={e=>setEditRoom(Number(e.target.value))} fullWidth sx={{my:2}}>
                {!rooms.some(r=>r.id===editRoom)&&<MenuItem value={editRoom}>{editSession.room_name}</MenuItem>}
                {rooms.map(r=><MenuItem key={r.id} value={r.id}>{r.name} · до {r.max_capacity}</MenuItem>)}
              </AppTextField>
              <AppTextField select label="Тренер" value={editStaff} onChange={e=>setEditStaff(e.target.value?Number(e.target.value):'')} fullWidth>
                <MenuItem value="">Без тренера (если услуга допускает)</MenuItem>
                {editSession.staff_id&&!staff.some(t=>t.id===editSession.staff_id)&&<MenuItem value={editSession.staff_id}>{editSession.staff_name} — недоступен</MenuItem>}
                {staff.map(t=><MenuItem key={t.id} value={t.id}>{t.display_name}</MenuItem>)}
              </AppTextField>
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
    </Container></>
  );
};
