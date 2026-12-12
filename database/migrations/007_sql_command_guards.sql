-- Harden NULL actor handling and preserve owner-supplied historical facts.
CREATE FUNCTION public.guard_session_command_fields() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT coalesce(public.business_importing(),false) THEN
  IF public.business_role()='staff' AND (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN
   RAISE EXCEPTION 'Тренер может изменять только статус завершения своего занятия';
  END IF;
  IF NEW.status='completed' AND OLD.status<>'completed' AND
    ((to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') OR OLD.ends_at>clock_timestamp()) THEN
   RAISE EXCEPTION 'Завершение не может изменять время или ресурсы и доступно только после окончания';
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_session_command_fields BEFORE UPDATE ON public.sessions FOR EACH ROW EXECUTE FUNCTION public.guard_session_command_fields();

CREATE OR REPLACE FUNCTION public.check_booking_consistency() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s public.sessions; v public.services; n bigint; actor_role text:=coalesce(public.business_role(),'');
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
  IF NOT importing THEN
   NEW.price_at_booking:=v.price; NEW.currency_at_booking:=v.currency_code;
   NEW.starts_at_booking:=s.starts_at; NEW.ends_at_booking:=s.ends_at;
  END IF;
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
