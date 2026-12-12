"""Migrate as the owner, then provision a separate least-privilege app role.

Reads secrets locally; never prints passwords or connection URLs.
"""
import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from migrate import migrate


def provision():
    root = Path(__file__).resolve().parents[1]
    # CLI usage must read the same local app settings as the backend. Explicit
    # environment overrides (including isolated test DBs) still take precedence.
    load_dotenv(root / "backend" / ".env")
    docker = dotenv_values(root / ".env")
    app_user = os.getenv("APP_DB_USER", "bluepulse_app")
    owner = os.getenv("DB_MIGRATION_USER", docker.get("POSTGRES_USER"))
    owner_password = os.getenv("DB_MIGRATION_PASSWORD", docker.get("POSTGRES_PASSWORD"))
    password = os.getenv("APP_DB_PASSWORD", os.getenv("DB_PASSWORD"))
    if not owner or not owner_password or not password or app_user == owner:
        raise RuntimeError("Укажите отдельные роли владельца и приложения и их локальные пароли")
    if password == owner_password:
        raise RuntimeError("Пароль приложения должен отличаться от POSTGRES_PASSWORD владельца. Измените DB_PASSWORD в backend/.env")
    url = URL.create("postgresql+psycopg", username=owner, password=owner_password,
                     host=os.getenv("DB_HOST", "127.0.0.1"), port=int(os.getenv("DB_PORT", "5432")),
                     database=os.getenv("DB_NAME", "sports_center"))
    owner_engine = create_engine(url)
    applied = migrate(owner_engine)
    with owner_engine.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (app_user,)).fetchone() is None:
            raw.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(app_user), sql.Literal(password)))
        # Refuse to demote an existing privileged role silently.
        flags = raw.execute("SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=%s", (app_user,)).fetchone()
        if any(flags):
            raise RuntimeError("Выбранная роль приложения имеет привилегии владельца; задайте новую APP_DB_USER")
        raw.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(app_user), sql.Literal(password)))
        raw.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(url.database),sql.Identifier(app_user)))
        raw.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(app_user)))
        # The startup guard reads migration history; only the owner may change it.
        raw.execute(sql.SQL("GRANT SELECT ON TABLE public.schema_migrations TO {}").format(sql.Identifier(app_user)))
        for table in ("roles", "users", "staff", "services", "rooms", "staff_services", "sessions", "bookings", "login_attempts", "business_events"):
            raw.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON public.{} TO {}").format(sql.Identifier(table),sql.Identifier(app_user)))
        raw.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(sql.Identifier(app_user)))
    owner_engine.dispose()
    print("Миграции:", ", ".join(applied) or "актуальны")
    print(f"Ограниченная роль готова. Укажите DB_USER={app_user} в backend/.env.")


if __name__ == "__main__":
    provision()
