-- Append-only migration. Existing historical booking times deliberately remain NULL.
ALTER TABLE public.staff_services ADD COLUMN is_active boolean NOT NULL DEFAULT true;
ALTER TABLE public.bookings ADD COLUMN starts_at_booking timestamptz;
ALTER TABLE public.bookings ADD COLUMN ends_at_booking timestamptz;
ALTER TABLE public.bookings ADD CONSTRAINT booking_snapshot_pair CHECK (
 (starts_at_booking IS NULL AND ends_at_booking IS NULL) OR
 (starts_at_booking IS NOT NULL AND ends_at_booking > starts_at_booking));

CREATE TABLE public.business_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 -- An immutable entity ID survives deletion of a never-booked draft.
 session_id bigint NOT NULL,
 booking_id bigint REFERENCES public.bookings(id) ON DELETE RESTRICT,
 actor_id bigint REFERENCES public.users(id) ON DELETE RESTRICT,
 kind text NOT NULL CHECK(kind IN ('resources','attendance')),
 previous_value jsonb NOT NULL,
 new_value jsonb NOT NULL,
 reason text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX business_events_session ON public.business_events(session_id,id);

CREATE FUNCTION public.business_gate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 PERFORM pg_advisory_xact_lock(768349211);
 RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['users','staff','services','rooms','staff_services','sessions','bookings'] LOOP
  EXECUTE format('CREATE TRIGGER business_gate BEFORE INSERT OR UPDATE OR DELETE ON public.%I FOR EACH STATEMENT EXECUTE FUNCTION public.business_gate()',t);
 END LOOP;
END $$;

-- Only the table owner can opt into historical imports. No constraints are disabled.
CREATE FUNCTION public.business_importing() RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT current_setting('bluepulse.history_import',true)='on' AND
 session_user=pg_get_userbyid((SELECT relowner FROM pg_class WHERE oid='public.sessions'::regclass))
$$;
CREATE FUNCTION public.business_actor() RETURNS bigint LANGUAGE sql STABLE AS $$
 SELECT nullif(current_setting('bluepulse.actor_id',true),'')::bigint
$$;
CREATE FUNCTION public.business_role() RETURNS text LANGUAGE sql STABLE AS $$
 SELECT r.code FROM public.users u JOIN public.roles r ON r.id=u.role_id
 WHERE u.id=public.business_actor() AND u.is_active
$$;

CREATE FUNCTION public.staff_available(p_id integer) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT coalesce((SELECT t.is_active AND coalesce(u.is_active,true)
 FROM public.staff t LEFT JOIN public.users u ON u.id=t.user_id WHERE t.id=p_id),false)
$$;
CREATE FUNCTION public.session_bookable(p_id bigint) RETURNS boolean LANGUAGE sql VOLATILE AS $$
 SELECT coalesce((SELECT s.status='open' AND s.starts_at>clock_timestamp()
 AND v.is_active AND r.is_active AND s.capacity<=r.max_capacity
 AND (s.staff_id IS NOT NULL OR NOT v.requires_staff)
 AND (s.staff_id IS NULL OR (t.is_active AND coalesce(u.is_active,true) AND a.is_active))
 FROM public.sessions s JOIN public.services v ON v.id=s.service_id
 JOIN public.rooms r ON r.id=s.room_id LEFT JOIN public.staff t ON t.id=s.staff_id
 LEFT JOIN public.users u ON u.id=t.user_id LEFT JOIN public.staff_services a
 ON a.staff_id=s.staff_id AND a.service_id=s.service_id WHERE s.id=p_id),false)
$$;

ALTER TABLE public.sessions DROP CONSTRAINT ex_session_room_overlap;
ALTER TABLE public.sessions DROP CONSTRAINT ex_session_staff_overlap;
ALTER TABLE public.sessions ADD CONSTRAINT ex_session_room_overlap EXCLUDE USING gist
 (room_id WITH =, tstzrange(starts_at,ends_at,'[)') WITH &&) WHERE (status IN ('open','completed'));
ALTER TABLE public.sessions ADD CONSTRAINT ex_session_staff_overlap EXCLUDE USING gist
 (staff_id WITH =, tstzrange(starts_at,ends_at,'[)') WITH &&)
 WHERE (status IN ('open','completed') AND staff_id IS NOT NULL);

CREATE OR REPLACE FUNCTION public.check_session_consistency() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v public.services; r public.rooms; t public.staff; n bigint; actor_role text;
 moving boolean; replacing boolean; importing boolean:=coalesce(public.business_importing(),false);
BEGIN
 SELECT * INTO v FROM public.services WHERE id=NEW.service_id;
 SELECT * INTO r FROM public.rooms WHERE id=NEW.room_id;
 actor_role:=public.business_role();
 IF NOT importing AND actor_role IS DISTINCT FROM 'admin' THEN
  IF TG_OP='INSERT' OR actor_role IS DISTINCT FROM 'staff' OR
     NOT (NEW.status='completed' AND OLD.status IN ('open','completed') AND
     EXISTS(SELECT 1 FROM public.staff WHERE id=OLD.staff_id AND user_id=public.business_actor() AND is_active)) THEN
   RAISE EXCEPTION 'Операция занятия доступна только администратору или назначенному тренеру';
  END IF;
 END IF;
 IF (v.booking_type='individual' AND NEW.capacity<>1) OR
    (v.booking_type='group' AND NEW.capacity<2) OR
    extract(epoch FROM NEW.ends_at-NEW.starts_at)<>v.duration_minutes*60 THEN
  RAISE EXCEPTION 'Тип, вместимость или продолжительность занятия не соответствуют услуге';
 END IF;
 IF TG_OP='INSERT' AND NOT importing AND NEW.status NOT IN ('draft','open') THEN
  RAISE EXCEPTION 'Новое занятие должно быть черновиком или опубликованным';
 END IF;
 IF TG_OP='UPDATE' THEN
  moving:=(NEW.starts_at,NEW.ends_at) IS DISTINCT FROM (OLD.starts_at,OLD.ends_at);
  replacing:=(NEW.room_id,NEW.staff_id) IS DISTINCT FROM (OLD.room_id,OLD.staff_id);
  SELECT count(*) INTO n FROM public.bookings WHERE session_id=OLD.id AND status<>'cancelled';
  IF NEW.service_id<>OLD.service_id THEN RAISE EXCEPTION 'Услугу существующего занятия менять нельзя'; END IF;
  IF moving AND n>0 THEN RAISE EXCEPTION 'Перенос времени запрещён: есть действующие бронирования'; END IF;
  IF NEW.capacity<n THEN RAISE EXCEPTION 'Вместимость меньше числа действующих бронирований'; END IF;
  IF NOT importing THEN
   IF OLD.status IN ('completed','cancelled') AND NEW IS DISTINCT FROM OLD THEN
    RAISE EXCEPTION 'Завершённое или отменённое занятие нельзя менять';
   END IF;
   IF OLD.status='open' AND OLD.starts_at<=clock_timestamp() AND
      (moving OR replacing OR NEW.capacity<>OLD.capacity) THEN
    RAISE EXCEPTION 'Ресурсы начавшегося занятия менять нельзя';
   END IF;
   IF NEW.status IS DISTINCT FROM OLD.status THEN
    IF NEW.status='completed' THEN
     IF OLD.status<>'open' OR NEW.ends_at>clock_timestamp() OR
       EXISTS(SELECT 1 FROM public.bookings WHERE session_id=NEW.id AND status='reserved') THEN
      RAISE EXCEPTION 'Завершение возможно после окончания и отметки всех участников';
     END IF;
    ELSIF NEW.status='draft' THEN
     IF OLD.status<>'open' OR OLD.starts_at<=clock_timestamp() OR
       EXISTS(SELECT 1 FROM public.bookings WHERE session_id=NEW.id) THEN
      RAISE EXCEPTION 'Снять с публикации можно только будущее занятие без истории бронирований';
     END IF;
    ELSIF NEW.status='cancelled' THEN
     IF OLD.status NOT IN ('draft','open') OR OLD.starts_at<=clock_timestamp() OR n>0 THEN
      RAISE EXCEPTION 'Отмена возможна только до начала после отмены записей';
     END IF;
    ELSIF NOT (OLD.status='draft' AND NEW.status='open') THEN
     RAISE EXCEPTION 'Недопустимый переход статуса занятия';
    END IF;
   END IF;
  END IF;
  IF replacing THEN
   INSERT INTO public.business_events(session_id,actor_id,kind,previous_value,new_value)
    VALUES(NEW.id,public.business_actor(),'resources',
     jsonb_build_object('room_id',OLD.room_id,'staff_id',OLD.staff_id),
     jsonb_build_object('room_id',NEW.room_id,'staff_id',NEW.staff_id));
  END IF;
 END IF;
 -- Readiness is enforced at publication and edits; an unchanged blocked trainer
 -- may remain on an existing open lesson until explicit replacement/cancellation.
 IF NEW.status='open' AND (TG_OP='INSERT' OR OLD.status<>'open' OR
     (NEW.room_id,NEW.staff_id,NEW.starts_at,NEW.ends_at,NEW.capacity) IS DISTINCT FROM
     (OLD.room_id,OLD.staff_id,OLD.starts_at,OLD.ends_at,OLD.capacity)) THEN
  IF NOT importing AND NEW.starts_at<=clock_timestamp() THEN RAISE EXCEPTION 'Публикация возможна только до начала'; END IF;
  IF NOT v.is_active OR NOT r.is_active OR NEW.capacity>r.max_capacity THEN
   RAISE EXCEPTION 'Услуга или зал недоступны либо превышена вместимость зала';
  END IF;
  IF v.requires_staff AND NEW.staff_id IS NULL THEN RAISE EXCEPTION 'Требуется назначить тренера'; END IF;
  IF NEW.staff_id IS NOT NULL THEN
   SELECT * INTO t FROM public.staff WHERE id=NEW.staff_id;
   IF NOT t.is_active OR EXISTS(SELECT 1 FROM public.users WHERE id=t.user_id AND NOT is_active)
    OR NOT EXISTS(SELECT 1 FROM public.staff_services WHERE staff_id=t.id AND service_id=v.id AND is_active) THEN
    RAISE EXCEPTION 'Тренер или его назначение недоступны: требуется замена тренера';
   END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION public.check_booking_consistency() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s public.sessions; v public.services; n bigint; actor_role text:=public.business_role();
 importing boolean:=coalesce(public.business_importing(),false); reason text;
BEGIN
 SELECT * INTO s FROM public.sessions WHERE id=NEW.session_id;
 SELECT * INTO v FROM public.services WHERE id=NEW.service_id;
 IF TG_OP='INSERT' THEN
  IF NEW.status<>'reserved' AND NOT importing THEN RAISE EXCEPTION 'Новая запись должна иметь статус reserved'; END IF;
  IF NOT importing AND (actor_role IS DISTINCT FROM 'client' OR NEW.client_id IS DISTINCT FROM public.business_actor()) THEN
   RAISE EXCEPTION 'Создать запись может только сам клиент';
  END IF;
  IF NOT importing AND NOT public.session_bookable(s.id) THEN RAISE EXCEPTION 'Запись на занятие недоступна'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.users u JOIN public.roles r ON r.id=u.role_id
    WHERE u.id=NEW.client_id AND r.code='client' AND (u.is_active OR importing)) THEN
   RAISE EXCEPTION 'Аккаунт клиента недоступен';
  END IF;
  NEW.price_at_booking:=v.price; NEW.currency_at_booking:=v.currency_code;
  NEW.starts_at_booking:=s.starts_at; NEW.ends_at_booking:=s.ends_at;
 ELSE
  IF (NEW.client_id,NEW.session_id,NEW.service_id,NEW.price_at_booking,NEW.currency_at_booking,NEW.booked_at)
     IS DISTINCT FROM (OLD.client_id,OLD.session_id,OLD.service_id,OLD.price_at_booking,OLD.currency_at_booking,OLD.booked_at) THEN
   RAISE EXCEPTION 'Исторические реквизиты бронирования менять нельзя';
  END IF;
  IF (NEW.starts_at_booking,NEW.ends_at_booking) IS DISTINCT FROM (OLD.starts_at_booking,OLD.ends_at_booking) THEN
   RAISE EXCEPTION 'Историческое время бронирования менять нельзя';
  END IF;
  IF OLD.status='cancelled' AND NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Отменённую запись менять нельзя'; END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT importing THEN
   IF NEW.status='cancelled' THEN
    IF OLD.status<>'reserved' OR s.starts_at<=clock_timestamp() OR
      NOT (actor_role='admin' OR (actor_role='client' AND NEW.client_id=public.business_actor())) THEN
     RAISE EXCEPTION 'Отмена записи возможна только до начала';
    END IF;
    NEW.cancelled_at:=clock_timestamp();
    -- For pre-migration reserved records this is a truthful snapshot at cancellation.
    IF OLD.starts_at_booking IS NULL THEN NEW.starts_at_booking:=s.starts_at; NEW.ends_at_booking:=s.ends_at; END IF;
   ELSIF NEW.status IN ('attended','no_show') AND OLD.status IN ('reserved','attended','no_show') THEN
    IF s.starts_at>clock_timestamp() OR s.status NOT IN ('open','completed') OR
      NOT (actor_role='admin' OR (actor_role='staff' AND s.status='open' AND
       EXISTS(SELECT 1 FROM public.staff WHERE id=s.staff_id AND user_id=public.business_actor() AND is_active))) THEN
     RAISE EXCEPTION 'Учёт посещения недоступен для этой роли или времени занятия';
    END IF;
    reason:=nullif(btrim(current_setting('bluepulse.reason',true)),'');
    IF OLD.status IN ('attended','no_show') AND reason IS NULL THEN RAISE EXCEPTION 'Укажите причину исправления отметки'; END IF;
    INSERT INTO public.business_events(session_id,booking_id,actor_id,kind,previous_value,new_value,reason)
     VALUES(s.id,NEW.id,public.business_actor(),'attendance',jsonb_build_object('status',OLD.status),jsonb_build_object('status',NEW.status),reason);
   ELSE RAISE EXCEPTION 'Недопустимый переход статуса бронирования'; END IF;
  END IF;
 END IF;
 IF NEW.status<>'cancelled' THEN
  SELECT count(*) INTO n FROM public.bookings WHERE session_id=NEW.session_id AND status<>'cancelled' AND id IS DISTINCT FROM NEW.id;
  IF n>=s.capacity THEN RAISE EXCEPTION 'Свободных мест больше нет'; END IF;
  IF EXISTS(SELECT 1 FROM public.bookings b JOIN public.sessions x ON x.id=b.session_id
    WHERE b.client_id=NEW.client_id AND b.status<>'cancelled' AND b.id IS DISTINCT FROM NEW.id
    AND x.status<>'cancelled' AND tstzrange(x.starts_at,x.ends_at,'[)') && tstzrange(s.starts_at,s.ends_at,'[)')) THEN
   RAISE EXCEPTION 'У клиента уже есть запись в это время';
  END IF;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER trg_booking_consistency ON public.bookings;
CREATE TRIGGER trg_booking_consistency BEFORE INSERT OR UPDATE ON public.bookings
 FOR EACH ROW EXECUTE FUNCTION public.check_booking_consistency();

CREATE OR REPLACE FUNCTION public.protect_room_capacity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM public.sessions WHERE room_id=OLD.id AND status='open'
    AND ends_at>clock_timestamp() AND capacity>NEW.max_capacity) THEN
  RAISE EXCEPTION 'Вместимость конфликтует с текущими или будущими опубликованными занятиями';
 END IF;
 RETURN NEW;
END $$;
CREATE FUNCTION public.protect_resource_activity() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ids text;
BEGIN
 IF OLD.is_active AND NOT NEW.is_active THEN
  SELECT string_agg(id::text,', ' ORDER BY id) INTO ids FROM public.sessions
   WHERE status='open' AND ends_at>clock_timestamp() AND
    ((TG_TABLE_NAME='rooms' AND room_id=OLD.id) OR
     (TG_TABLE_NAME='services' AND service_id=OLD.id) OR
     (TG_TABLE_NAME='staff' AND staff_id=OLD.id));
  IF ids IS NOT NULL THEN RAISE EXCEPTION 'Сначала урегулируйте опубликованные занятия: %',ids; END IF;
  IF TG_TABLE_NAME='staff' THEN
   IF OLD.user_id IS NOT NULL THEN UPDATE public.users SET token_version=token_version+1 WHERE id=OLD.user_id; END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER protect_activity BEFORE UPDATE OF is_active ON public.rooms FOR EACH ROW EXECUTE FUNCTION public.protect_resource_activity();
CREATE TRIGGER protect_activity BEFORE UPDATE OF is_active ON public.services FOR EACH ROW EXECUTE FUNCTION public.protect_resource_activity();
CREATE TRIGGER protect_activity BEFORE UPDATE OF is_active ON public.staff FOR EACH ROW EXECUTE FUNCTION public.protect_resource_activity();

CREATE FUNCTION public.protect_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (TG_OP='DELETE' OR (OLD.is_active AND NOT NEW.is_active)) AND EXISTS(
  SELECT 1 FROM public.sessions WHERE staff_id=OLD.staff_id AND service_id=OLD.service_id
    AND status='open' AND ends_at>clock_timestamp()) THEN
  RAISE EXCEPTION 'Назначение используется опубликованными занятиями: сначала замените тренера';
 END IF;
 RETURN CASE WHEN TG_OP='DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER protect_assignment BEFORE UPDATE OR DELETE ON public.staff_services FOR EACH ROW EXECUTE FUNCTION public.protect_assignment();

CREATE FUNCTION public.block_user() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.is_active AND NOT NEW.is_active THEN
  NEW.token_version:=OLD.token_version+1;
  IF EXISTS(SELECT 1 FROM public.roles WHERE id=OLD.role_id AND code='client') THEN
   UPDATE public.bookings b SET status='cancelled',cancelled_at=clock_timestamp()
    FROM public.sessions s WHERE b.client_id=OLD.id AND b.status='reserved'
    AND s.id=b.session_id AND s.starts_at>clock_timestamp();
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER block_user BEFORE UPDATE OF is_active ON public.users FOR EACH ROW EXECUTE FUNCTION public.block_user();

CREATE FUNCTION public.protect_business_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='business_events' THEN RAISE EXCEPTION 'Журнал изменений неизменяем'; END IF;
 IF TG_TABLE_NAME='bookings' THEN RAISE EXCEPTION 'Историю бронирований удалять нельзя'; END IF;
 IF OLD.status NOT IN ('draft','cancelled') OR EXISTS(SELECT 1 FROM public.bookings WHERE session_id=OLD.id) THEN
  RAISE EXCEPTION 'Удалить можно только черновик/отменённое занятие без истории';
 END IF;
 RETURN OLD;
END $$;
CREATE TRIGGER protect_history BEFORE DELETE ON public.bookings FOR EACH ROW EXECUTE FUNCTION public.protect_business_history();
CREATE TRIGGER protect_history BEFORE DELETE ON public.sessions FOR EACH ROW EXECUTE FUNCTION public.protect_business_history();
CREATE TRIGGER protect_history BEFORE UPDATE OR DELETE ON public.business_events FOR EACH ROW EXECUTE FUNCTION public.protect_business_history();

CREATE FUNCTION public.protect_event_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF pg_trigger_depth()<2 THEN RAISE EXCEPTION 'Журнал заполняется только доменными операциями'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER protect_event_insert BEFORE INSERT ON public.business_events FOR EACH ROW EXECUTE FUNCTION public.protect_event_insert();

-- Audit data is append-only and inserted by the existing business triggers.
-- Existing app role privileges are provisioned explicitly by provision_db.py.
