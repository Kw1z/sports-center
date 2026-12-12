"""Read-only upgrade diagnostics. No repair, deletion or credential output."""
import json
from sqlalchemy import text
from database import engine


def diagnostics(db_engine=engine):
    checks = {
        'open_inactive_service': "SELECT s.id FROM sessions s JOIN services v ON v.id=s.service_id WHERE s.status='open' AND NOT v.is_active",
        'open_inactive_room': "SELECT s.id FROM sessions s JOIN rooms r ON r.id=s.room_id WHERE s.status='open' AND NOT r.is_active",
        'live_capacity_exceeds_room': "SELECT s.id FROM sessions s JOIN rooms r ON r.id=s.room_id WHERE s.status='open' AND s.ends_at>now() AND s.capacity>r.max_capacity",
        'completed_with_reserved': "SELECT DISTINCT s.id FROM sessions s JOIN bookings b ON b.session_id=s.id WHERE s.status='completed' AND b.status='reserved'",
        'past_open_pending': "SELECT DISTINCT s.id FROM sessions s JOIN bookings b ON b.session_id=s.id WHERE s.status='open' AND s.ends_at<=now() AND b.status='reserved'",
        'trainer_replacement_needed': "SELECT s.id FROM sessions s JOIN staff t ON t.id=s.staff_id LEFT JOIN users u ON u.id=t.user_id WHERE s.status='open' AND s.starts_at>now() AND (NOT t.is_active OR NOT coalesce(u.is_active,true))",
    }
    with db_engine.connect() as conn:
        return {key: list(conn.scalars(text(query))) for key, query in checks.items()}


if __name__ == '__main__':
    print(json.dumps(diagnostics(), ensure_ascii=False))
