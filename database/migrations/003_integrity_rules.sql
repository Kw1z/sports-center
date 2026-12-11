-- Reconcile integrity rules for existing installations, preserving every row.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE OR REPLACE FUNCTION public.check_booking_consistency() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_capacity SMALLINT;
    v_session_status VARCHAR(12);
    v_start TIMESTAMPTZ;
    v_end TIMESTAMPTZ;
    v_taken BIGINT;
    v_user_role VARCHAR(16);
    v_price NUMERIC(10,2);
    v_currency VARCHAR(3);
    v_service_active BOOLEAN;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'reserved' THEN
            RAISE EXCEPTION 'New booking must start with status reserved';
        END IF;
        -- Never trust a submitted price: copy the current service price.
        SELECT price, currency_code, is_active
          INTO v_price, v_currency, v_service_active
          FROM services WHERE id = NEW.service_id;
        IF NOT COALESCE(v_service_active, FALSE) THEN
            RAISE EXCEPTION 'Cannot book an inactive or unknown service';
        END IF;
        NEW.price_at_booking := v_price;
        NEW.currency_at_booking := v_currency;
    ELSE
        -- The price and references are historical facts. Changing status is allowed;
        -- changing the client/session/price is not.
        IF NEW.client_id IS DISTINCT FROM OLD.client_id OR
           NEW.session_id IS DISTINCT FROM OLD.session_id OR
           NEW.service_id IS DISTINCT FROM OLD.service_id OR
           NEW.price_at_booking IS DISTINCT FROM OLD.price_at_booking OR
           NEW.currency_at_booking IS DISTINCT FROM OLD.currency_at_booking THEN
            RAISE EXCEPTION 'Booking identities and recorded price cannot be changed';
        END IF;
        IF OLD.status IN ('cancelled','attended','no_show')
           AND NEW.status IS DISTINCT FROM OLD.status THEN
            RAISE EXCEPTION 'Terminal booking status cannot be changed';
        END IF;
    END IF;

    -- Cancelled bookings do not reserve a place. The CHECK constraint requires
    -- cancelled_at to be filled; setting both fields is the API's responsibility.
    IF NEW.status = 'cancelled' THEN
        RETURN NEW;
    END IF;

    -- Serialize bookings by client and by session (safe for concurrent requests).
    PERFORM 1 FROM users WHERE id = NEW.client_id FOR UPDATE;
    SELECT r.code INTO v_user_role FROM users u
       JOIN roles r ON r.id = u.role_id WHERE u.id = NEW.client_id;
    IF v_user_role IS DISTINCT FROM 'client' THEN
        RAISE EXCEPTION 'Bookings must belong to a client';
    END IF;

    SELECT capacity, status, starts_at, ends_at
      INTO v_capacity, v_session_status, v_start, v_end
      FROM sessions WHERE id = NEW.session_id FOR UPDATE;

    IF TG_OP = 'INSERT' AND
       (v_session_status IS DISTINCT FROM 'open' OR v_start <= NOW()) THEN
        RAISE EXCEPTION 'Only future open sessions can be booked';
    END IF;

    SELECT COUNT(*) INTO v_taken
      FROM bookings b
     WHERE b.session_id = NEW.session_id
       AND b.status <> 'cancelled'
       AND b.id IS DISTINCT FROM NEW.id;
    IF v_taken >= v_capacity THEN
        RAISE EXCEPTION 'Session is full';
    END IF;

    IF EXISTS (
        SELECT 1 FROM bookings b
        JOIN sessions s ON s.id = b.session_id
        WHERE b.client_id = NEW.client_id AND b.status <> 'cancelled'
          AND b.id IS DISTINCT FROM NEW.id AND s.status <> 'cancelled'
          AND tstzrange(s.starts_at, s.ends_at, '[)') &&
              tstzrange(v_start, v_end, '[)')
    ) THEN
        RAISE EXCEPTION 'Client already has an overlapping booking';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION public.check_session_consistency() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_booking_type VARCHAR(12);
    v_duration SMALLINT;
    v_requires_staff BOOLEAN;
    v_service_active BOOLEAN;
    v_room_capacity SMALLINT;
    v_room_active BOOLEAN;
    v_staff_active BOOLEAN;
    v_taken BIGINT;
BEGIN
    SELECT booking_type, duration_minutes, requires_staff, is_active
      INTO v_booking_type, v_duration, v_requires_staff, v_service_active
      FROM services WHERE id = NEW.service_id;
    SELECT max_capacity, is_active INTO v_room_capacity, v_room_active
      FROM rooms WHERE id = NEW.room_id;

    IF NEW.capacity > v_room_capacity THEN
        RAISE EXCEPTION 'Session capacity % exceeds room maximum %', NEW.capacity, v_room_capacity;
    END IF;
    IF v_booking_type = 'individual' AND NEW.capacity <> 1 THEN
        RAISE EXCEPTION 'Individual service must have capacity = 1';
    END IF;
    IF v_booking_type = 'group' AND NEW.capacity < 2 THEN
        RAISE EXCEPTION 'Group class must have capacity >= 2';
    END IF;
    IF EXTRACT(EPOCH FROM (NEW.ends_at - NEW.starts_at)) <> v_duration * 60 THEN
        RAISE EXCEPTION 'Session duration differs from service duration';
    END IF;
    IF NEW.status = 'open' THEN
        IF NOT v_service_active OR NOT v_room_active THEN
            RAISE EXCEPTION 'Cannot publish session for inactive service or room';
        END IF;
        IF v_requires_staff AND NEW.staff_id IS NULL THEN
            RAISE EXCEPTION 'This service requires a staff member';
        END IF;
        IF NEW.staff_id IS NOT NULL THEN
            SELECT is_active INTO v_staff_active FROM staff WHERE id = NEW.staff_id;
            IF NOT v_staff_active THEN
                RAISE EXCEPTION 'Cannot publish a session with inactive staff';
            END IF;
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        SELECT count(*) INTO v_taken FROM bookings
         WHERE session_id = NEW.id AND status <> 'cancelled';
        IF NEW.capacity < v_taken THEN
            RAISE EXCEPTION 'Cannot lower capacity below % existing bookings', v_taken;
        END IF;
        IF v_taken > 0 AND (
           NEW.service_id IS DISTINCT FROM OLD.service_id OR
           NEW.starts_at IS DISTINCT FROM OLD.starts_at OR
           NEW.ends_at IS DISTINCT FROM OLD.ends_at OR
           NEW.room_id IS DISTINCT FROM OLD.room_id OR
           NEW.staff_id IS DISTINCT FROM OLD.staff_id
        ) THEN
            RAISE EXCEPTION 'Cancel and rebook clients before moving a booked session';
        END IF;
        IF v_taken > 0 AND NEW.status = 'cancelled' AND OLD.status <> 'cancelled' THEN
            RAISE EXCEPTION 'Cancel linked bookings before cancelling a session';
        END IF;
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION public.protect_room_capacity() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM sessions s WHERE s.room_id = OLD.id
        AND s.status <> 'cancelled' AND s.capacity > NEW.max_capacity
    ) THEN
        RAISE EXCEPTION 'Existing session capacity exceeds new room capacity';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION public.protect_service_mode() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM sessions s
      WHERE s.service_id = OLD.id AND s.status <> 'cancelled')
      AND (NEW.booking_type IS DISTINCT FROM OLD.booking_type OR
           NEW.duration_minutes IS DISTINCT FROM OLD.duration_minutes OR
           NEW.requires_staff IS DISTINCT FROM OLD.requires_staff) THEN
        RAISE EXCEPTION 'Cannot change service type/duration/staff requirement with scheduled sessions';
    END IF;
    RETURN NEW;
END; $$;

CREATE INDEX IF NOT EXISTS ix_bookings_client_booked ON public.bookings USING btree (client_id, booked_at DESC);

CREATE INDEX IF NOT EXISTS ix_bookings_session_active ON public.bookings USING btree (session_id) WHERE ((status)::text <> 'cancelled'::text);

CREATE INDEX IF NOT EXISTS ix_sessions_open_start ON public.sessions USING btree (starts_at) WHERE ((status)::text = 'open'::text);

CREATE INDEX IF NOT EXISTS ix_sessions_service_start ON public.sessions USING btree (service_id, starts_at);

CREATE INDEX IF NOT EXISTS ix_sessions_staff_start ON public.sessions USING btree (staff_id, starts_at) WHERE (staff_id IS NOT NULL);

CREATE INDEX IF NOT EXISTS ix_staff_services_service ON public.staff_services USING btree (service_id);

CREATE UNIQUE INDEX IF NOT EXISTS ux_bookings_client_session_active ON public.bookings USING btree (client_id, session_id) WHERE ((status)::text <> 'cancelled'::text);

CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email_ci ON public.users USING btree (lower((email)::text));

DROP TRIGGER IF EXISTS trg_booking_consistency ON public.bookings;
CREATE TRIGGER trg_booking_consistency BEFORE INSERT OR UPDATE OF client_id, session_id, service_id, price_at_booking, currency_at_booking, status ON public.bookings FOR EACH ROW EXECUTE FUNCTION public.check_booking_consistency();

DROP TRIGGER IF EXISTS trg_protect_room_capacity ON public.rooms;
CREATE TRIGGER trg_protect_room_capacity BEFORE UPDATE OF max_capacity ON public.rooms FOR EACH ROW EXECUTE FUNCTION public.protect_room_capacity();

DROP TRIGGER IF EXISTS trg_protect_service_mode ON public.services;
CREATE TRIGGER trg_protect_service_mode BEFORE UPDATE OF booking_type, duration_minutes, requires_staff ON public.services FOR EACH ROW EXECUTE FUNCTION public.protect_service_mode();

DROP TRIGGER IF EXISTS trg_session_consistency ON public.sessions;
CREATE TRIGGER trg_session_consistency BEFORE INSERT OR UPDATE OF service_id, room_id, staff_id, starts_at, ends_at, capacity, status ON public.sessions FOR EACH ROW EXECUTE FUNCTION public.check_session_consistency();

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.bookings'::regclass AND conname='bookings_pkey') THEN
ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='ex_session_room_overlap') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT ex_session_room_overlap EXCLUDE USING gist (room_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE (((status)::text <> 'cancelled'::text));
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='ex_session_staff_overlap') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT ex_session_staff_overlap EXCLUDE USING gist (staff_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((((status)::text <> 'cancelled'::text) AND (staff_id IS NOT NULL)));
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.roles'::regclass AND conname='roles_code_key') THEN
ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_code_key UNIQUE (code);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.roles'::regclass AND conname='roles_pkey') THEN
ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.rooms'::regclass AND conname='rooms_code_key') THEN
ALTER TABLE ONLY public.rooms
    ADD CONSTRAINT rooms_code_key UNIQUE (code);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.rooms'::regclass AND conname='rooms_pkey') THEN
ALTER TABLE ONLY public.rooms
    ADD CONSTRAINT rooms_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.services'::regclass AND conname='services_code_key') THEN
ALTER TABLE ONLY public.services
    ADD CONSTRAINT services_code_key UNIQUE (code);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.services'::regclass AND conname='services_pkey') THEN
ALTER TABLE ONLY public.services
    ADD CONSTRAINT services_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='sessions_pkey') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.staff'::regclass AND conname='staff_pkey') THEN
ALTER TABLE ONLY public.staff
    ADD CONSTRAINT staff_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.staff_services'::regclass AND conname='staff_services_pkey') THEN
ALTER TABLE ONLY public.staff_services
    ADD CONSTRAINT staff_services_pkey PRIMARY KEY (staff_id, service_id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.staff'::regclass AND conname='staff_user_id_key') THEN
ALTER TABLE ONLY public.staff
    ADD CONSTRAINT staff_user_id_key UNIQUE (user_id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='uq_session_id_service') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT uq_session_id_service UNIQUE (id, service_id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.users'::regclass AND conname='users_pkey') THEN
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.bookings'::regclass AND conname='bookings_client_id_fkey') THEN
ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.users(id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.bookings'::regclass AND conname='fk_booking_session_service') THEN
ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT fk_booking_session_service FOREIGN KEY (session_id, service_id) REFERENCES public.sessions(id, service_id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='fk_session_staff_service') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT fk_session_staff_service FOREIGN KEY (staff_id, service_id) REFERENCES public.staff_services(staff_id, service_id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='sessions_room_id_fkey') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_room_id_fkey FOREIGN KEY (room_id) REFERENCES public.rooms(id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.sessions'::regclass AND conname='sessions_service_id_fkey') THEN
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_service_id_fkey FOREIGN KEY (service_id) REFERENCES public.services(id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.staff_services'::regclass AND conname='staff_services_service_id_fkey') THEN
ALTER TABLE ONLY public.staff_services
    ADD CONSTRAINT staff_services_service_id_fkey FOREIGN KEY (service_id) REFERENCES public.services(id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.staff_services'::regclass AND conname='staff_services_staff_id_fkey') THEN
ALTER TABLE ONLY public.staff_services
    ADD CONSTRAINT staff_services_staff_id_fkey FOREIGN KEY (staff_id) REFERENCES public.staff(id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.staff'::regclass AND conname='staff_user_id_fkey') THEN
ALTER TABLE ONLY public.staff
    ADD CONSTRAINT staff_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE RESTRICT;
END IF; END $migration$;

DO $migration$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.users'::regclass AND conname='users_role_id_fkey') THEN
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id) ON DELETE RESTRICT;
END IF; END $migration$;
