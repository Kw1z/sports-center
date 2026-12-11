"""Apply immutable SQL migrations atomically, recording their checksums."""
import hashlib
from pathlib import Path

from sqlalchemy import text
from database import engine

MIGRATIONS = Path(__file__).resolve().parents[1] / "database" / "migrations"


def migration_payload(path):
    # Git may check out CRLF on Windows and LF on Linux; SQL identity is unchanged.
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").encode("utf-8")


def migrate(connection_engine=engine):
    applied = []
    with connection_engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(768349210)"))
        if conn.scalar(text("SELECT to_regclass('public.users')")) is None:
            raise RuntimeError("Сначала инициализируйте пустую БД через docker compose up -d db")
        conn.execute(text("""CREATE TABLE IF NOT EXISTS public.schema_migrations (
            version TEXT PRIMARY KEY, checksum VARCHAR(64) NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"""))
        existing = dict(conn.execute(text("SELECT version, checksum FROM public.schema_migrations")).all())
        for path in sorted(MIGRATIONS.glob("*.sql")):
            content = migration_payload(path)
            checksum = hashlib.sha256(content).hexdigest()
            if path.name in existing:
                if existing[path.name] != checksum:
                    raise RuntimeError(f"Изменена уже применённая миграция {path.name}")
                continue
            # SQL files are repository-owned; use the driver's multi-statement support.
            conn.connection.driver_connection.execute(content.decode("utf-8-sig"))
            conn.execute(text("INSERT INTO public.schema_migrations(version, checksum) VALUES (:v,:c)"),
                         {"v": path.name, "c": checksum})
            applied.append(path.name)
    return applied


if __name__ == "__main__":
    print("Применены миграции:", ", ".join(migrate()) or "изменений нет")
