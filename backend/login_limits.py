"""Database-backed limits shared by all backend workers; no raw emails/IPs stored."""
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import text
from database import engine
from security import JWT_SECRET_KEY

WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "60"))
MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "10"))
if WINDOW_SECONDS <= 0 or MAX_ATTEMPTS <= 0:
    raise RuntimeError("LOGIN_WINDOW_SECONDS и LOGIN_MAX_ATTEMPTS должны быть положительными")

def keys_for(email, address):
    return [hmac.new(JWT_SECRET_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()
            for value in ("account:" + email, "ip:" + address)]


def check_login_limit(email, address):
    keys = keys_for(email, address)
    window = WINDOW_SECONDS
    maximum = MAX_ATTEMPTS
    now = datetime.now(timezone.utc)
    blocked = False
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM login_attempts WHERE window_start < :cutoff"), {"cutoff": now-timedelta(days=1)})
        # Same order for every worker prevents lock-order inversion.
        for key, limit in sorted(zip(keys, (maximum, maximum * 10))):
            conn.execute(text("INSERT INTO login_attempts(key_hash) VALUES (:k) ON CONFLICT DO NOTHING"), {"k":key})
            attempts, start = conn.execute(text("SELECT attempts,window_start FROM login_attempts WHERE key_hash=:k FOR UPDATE"), {"k":key}).one()
            if now-start >= timedelta(seconds=window):
                attempts = 0
                conn.execute(text("UPDATE login_attempts SET attempts=0,window_start=:now WHERE key_hash=:k"), {"now":now,"k":key})
            if attempts >= limit:
                blocked = True
            else:
                conn.execute(text("UPDATE login_attempts SET attempts=attempts+1 WHERE key_hash=:k"), {"k":key})
    if blocked:
        raise HTTPException(429, "Слишком много попыток входа. Попробуйте позже", headers={"Retry-After":str(window)})


def clear_account_limit(email, address):
    # Successful login clears the account counter, never the global IP budget.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM login_attempts WHERE key_hash=:k"), {"k":keys_for(email,address)[0]})
