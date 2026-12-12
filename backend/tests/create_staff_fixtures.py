"""Create synthetic portal fixtures in an explicitly isolated localhost PostgreSQL.

Historical bookings use the owner-only import context in ONE transaction.
Never run this against a user database. No secrets are printed or stored in Git.
"""
import json
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))
from security import hash_password


def create_fixtures():
    port = int(os.environ['BLUEPULSE_TEST_DB_PORT'])
    output = Path(os.environ['BLUEPULSE_STAFF_FIXTURE']).resolve()
    if os.getenv('BLUEPULSE_ISOLATED_TESTS') != '1' or port == 5432:
        raise RuntimeError('Explicit isolated-test opt-in and a separate DB port are required')
    if output.is_relative_to(ROOT):
        raise RuntimeError('Private fixture manifest must be outside the repository')
    config = dotenv_values(ROOT / '.env')
    engine = create_engine(URL.create('postgresql+psycopg', username=config['POSTGRES_USER'],
        password=config['POSTGRES_PASSWORD'], host='127.0.0.1', port=port,
        database=os.environ['BLUEPULSE_TEST_DB_NAME']))
    suffix = secrets.token_hex(5)
    password = secrets.token_urlsafe(24)
    fixture = {'accounts': {}, 'service_name': 'Staff portal fixture ' + suffix}
    with engine.begin() as conn:
        # Owner-only context expires on commit/rollback; CHECK, FK and exclusion
        # constraints remain enabled throughout historical fixture creation.
        conn.execute(text("SET LOCAL bluepulse.history_import = 'on'"))
        for role in ('staff', 'other_staff', 'empty_staff', 'inactive_staff', 'client', 'other_client', 'admin'):
            email = f'{role}.{suffix}@example.com'
            user_id = conn.scalar(text('INSERT INTO users(role_id,full_name,email,password_hash) '
                'SELECT id,:name,:email,:hash FROM roles WHERE code=:role RETURNING id'),
                {'name':role+' fixture', 'email':email, 'hash':hash_password(password),
                 'role':'staff' if role.endswith('staff') else role.removeprefix('other_')})
            fixture[role+'_id'] = user_id
            fixture['accounts'][role] = {'email':email,'password':password}
        service = conn.scalar(text("INSERT INTO services(code,name,booking_type,duration_minutes,price,currency_code) "
            "VALUES (:code,:name,'group',60,100,'RUB') RETURNING id"),
            {'code':'staff_'+suffix,'name':fixture['service_name']})
        room = conn.scalar(text("INSERT INTO rooms(code,name,max_capacity) VALUES (:code,'Staff fixture room',2) RETURNING id"),
            {'code':'staff_'+suffix})
        for key in ('staff','other_staff','empty_staff','inactive_staff'):
            fixture[key+'_id'] = conn.scalar(text("INSERT INTO staff(user_id,display_name,position,is_active) "
                "VALUES (:uid,:name,'Trainer',:active) RETURNING id"),
                {'uid':fixture[key+'_id'],'name':key+' fixture','active':key != 'inactive_staff'})
            conn.execute(text('INSERT INTO staff_services(staff_id,service_id) VALUES (:staff,:service)'),
                {'staff':fixture[key+'_id'],'service':service})
        for key, days, staff in [('past',-2,'staff'),('future',2,'staff'),('foreign',3,'other_staff'),('ui_past',-4,'other_staff')]:
            start = datetime.now(timezone.utc) + timedelta(days=days)
            lesson = conn.scalar(text("INSERT INTO sessions(service_id,room_id,staff_id,starts_at,ends_at,capacity,status) "
                "VALUES (:service,:room,:staff,:start,:end,2,'open') RETURNING id"),
                {'service':service,'room':room,'staff':fixture[staff+'_id'],'start':start,'end':start+timedelta(hours=1)})
            fixture[key] = lesson
            booking = conn.scalar(text("INSERT INTO bookings(client_id,session_id,service_id,price_at_booking,currency_at_booking) "
                "VALUES (:client,:lesson,:service,100,'RUB') RETURNING id"),
                {'client':fixture['client_id' if staff=='staff' else 'other_client_id'],'lesson':lesson,'service':service})
            fixture['booking' if key=='past' else key+'_booking'] = booking
        fixture.update(service_id=service, room_id=room)
        # Dedicated multi-role UI scenarios; dates never collide with existing fixtures.
        for key, days, assigned in [('ui_correction', -8, fixture['staff_id']), ('ui_nostaff', -10, None)]:
            target_service = service
            if assigned is None:
                target_service = conn.scalar(text("INSERT INTO services(code,name,booking_type,duration_minutes,requires_staff,price,currency_code) "
                    "VALUES (:code,:name,'group',60,false,100,'RUB') RETURNING id"),
                    {'code':'self_'+suffix, 'name':'Self service fixture '+suffix})
            start = datetime.now(timezone.utc) + timedelta(days=days)
            lesson = conn.scalar(text("INSERT INTO sessions(service_id,room_id,staff_id,starts_at,ends_at,capacity,status) "
                "VALUES (:service,:room,:staff,:start,:end,2,'open') RETURNING id"),
                {'service':target_service,'room':room,'staff':assigned,'start':start,'end':start+timedelta(hours=1)})
            booking = conn.scalar(text("INSERT INTO bookings(client_id,session_id,service_id,price_at_booking,currency_at_booking) "
                "VALUES (:client,:lesson,:service,100,'RUB') RETURNING id"),
                {'client':fixture['client_id'],'lesson':lesson,'service':target_service})
            fixture[key] = lesson
            fixture[key+'_booking'] = booking
    engine.dispose()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(fixture), encoding='utf-8')
    print('Synthetic staff fixtures created; private manifest saved outside Git')


if __name__ == '__main__':
    create_fixtures()
