-- Non-destructive support for the staff portal's owner/date and roster queries.
-- Statuses attended/no_show/completed already exist; do not rewrite historical rows.
CREATE INDEX IF NOT EXISTS idx_sessions_staff_starts
    ON public.sessions (staff_id, starts_at);
CREATE INDEX IF NOT EXISTS idx_bookings_session_client
    ON public.bookings (session_id, client_id);
