"""Business regressions: explicit isolated database only; never disable constraints."""
import json
import os
import secrets
import sys
import time
import unittest
from queue import Queue
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import psycopg
from dotenv import dotenv_values
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@unittest.skipUnless(os.getenv('BLUEPULSE_STAFF_FIXTURE'), 'Requires isolated fixtures')
class BusinessLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.getenv('BLUEPULSE_ISOLATED_TESTS') != '1' or os.getenv('BLUEPULSE_TEST_DB_PORT') == '5432':
            raise RuntimeError('Separate isolated DB port required')
        cls.fixture = json.loads(Path(os.environ['BLUEPULSE_STAFF_FIXTURE']).read_text())
        config = dotenv_values(Path(__file__).resolve().parents[2] / '.env')
        cls.db_args = dict(host='127.0.0.1', port=int(os.environ['BLUEPULSE_TEST_DB_PORT']),
            dbname=os.environ['BLUEPULSE_TEST_DB_NAME'], user=config['POSTGRES_USER'], password=config['POSTGRES_PASSWORD'])
        if not cls.db_args['dbname'].startswith('business_fix'):
            raise RuntimeError('Business tests require an explicitly named business_fix database')
        cls.http = httpx.Client(base_url=os.environ['BLUEPULSE_TEST_BASE'], timeout=25)
        response=cls.http.post('/api/auth/login',json=cls.fixture['accounts']['admin'])
        response.raise_for_status()
        cls.admin_token=response.json()['access_token']

    @classmethod
    def tearDownClass(cls):
        cls.http.close()

    def call(self, method, path, body=None, role='admin'):
        return self.http.request(method, '/api'+path, json=body,
            headers={'Authorization': 'Bearer '+self.tokens[role]})

    def created(self, path, data):
        response = self.call('POST', path, data)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def login(self, credentials):
        response = self.http.post('/api/auth/login', json=credentials)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['access_token']

    def setUp(self):
        self.tag = secrets.token_hex(5)
        self.tokens = {'admin': self.admin_token}
        self.admin_id = self.call('GET', '/auth/me').json()['id']
        self.credentials = {'full_name': 'Business client', 'email': f'biz.{self.tag}@example.com',
                            'password': secrets.token_urlsafe(24)}
        self.client = self.http.post('/api/auth/register', json=self.credentials).json()
        self.tokens['client'] = self.login(self.credentials)
        self.service = self.created('/admin/services', dict(code='biz_'+self.tag, name='Business '+self.tag,
            booking_type='group', duration_minutes=60, requires_staff=True, price=100, currency_code='RUB'))
        self.room = self.created('/admin/rooms', {'name': 'Room '+self.tag, 'max_capacity': 4})
        self.staff = self.trainer('staff')
        self.start = datetime.now(timezone.utc)+timedelta(days=120)

    def trainer(self, key):
        staff = self.created('/admin/staff', {'display_name': key+' '+self.tag, 'position': 'Trainer'})
        credentials = {'email':f'{key}.{self.tag}@example.com', 'password':secrets.token_urlsafe(24)}
        self.created(f"/admin/staff/{staff['id']}/account", credentials)
        self.created(f"/admin/staff/{staff['id']}/services", {'service_id':self.service['id']})
        self.tokens[key] = self.login(credentials)
        return staff

    def lesson(self, status='open', start=None, **changes):
        start = start or self.start
        data = dict(service_id=self.service['id'], room_id=self.room['id'], staff_id=self.staff['id'],
                    starts_at=start.isoformat(), ends_at=(start+timedelta(hours=1)).isoformat(), capacity=4, status=status)
        data.update(changes)
        return self.created('/admin/sessions', data)

    def book(self, lesson):
        response = self.call('POST', '/bookings', {'session_id':lesson['id']}, 'client')
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def conn(self, actor=None, importing=False):
        c = psycopg.connect(**self.db_args)
        c.execute("SELECT set_config('bluepulse.actor_id',%s,true)", (str(actor or self.admin_id),))
        if importing:
            c.execute("SET LOCAL bluepulse.history_import='on'")
        return c

    def historical(self, staff=True, status='open', booking_status='reserved'):
        self._history_index = getattr(self, '_history_index', 0) + 1
        start = datetime.now(timezone.utc)-timedelta(days=3*self._history_index)
        if not staff:
            service = self.created('/admin/services', dict(code='solo_'+self.tag,name='Self service '+self.tag,
                booking_type='group',duration_minutes=60,requires_staff=False,price=100,currency_code='RUB'))
        else:
            service = self.service
        with self.conn(importing=True) as c:
            sid = c.execute("INSERT INTO sessions(service_id,room_id,staff_id,starts_at,ends_at,capacity,status) "
                "VALUES (%s,%s,%s,%s,%s,4,%s) RETURNING id",
                (service['id'],self.room['id'],self.staff['id'] if staff else None,start,start+timedelta(hours=1),status)).fetchone()[0]
            bid = c.execute("INSERT INTO bookings(client_id,session_id,service_id,price_at_booking,currency_at_booking,status) "
                "VALUES (%s,%s,%s,100,'RUB',%s) RETURNING id",(self.client['id'],sid,service['id'],booking_status)).fetchone()[0]
        return sid,bid

    def test_bl007_010_drafts_publish_delete_past_and_no_resource_hold(self):
        a = self.lesson('draft')
        b = self.lesson('draft')
        self.assertEqual(self.http.get(f"/api/sessions/{a['id']}").status_code,404)
        self.assertEqual(self.call('POST','/bookings',{'session_id':a['id']},'client').status_code,409)
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda l:self.call('PATCH',f"/admin/sessions/{l['id']}/status",{'status':'open'}).status_code,[a,b]))
        self.assertEqual(sorted(outcomes),[200,409])
        published=next(lesson for lesson,result in zip([a,b],outcomes) if result==200)
        status_path=f"/admin/sessions/{published['id']}/status"
        self.assertEqual(self.call('PATCH',status_path,{'status':'draft'}).status_code,200)
        self.assertEqual(self.call('PATCH',status_path,{'status':'open'}).status_code,200)
        booking=self.book(published)
        self.assertEqual(self.call('PATCH',status_path,{'status':'draft'}).status_code,409)
        self.assertEqual(self.call('PATCH',f"/bookings/{booking['id']}/cancel",role='client').status_code,200)
        self.assertEqual(self.call('PATCH',status_path,{'status':'draft'}).status_code,409)
        self.assertEqual(self.call('DELETE',f"/admin/sessions/{published['id']}").status_code,409)
        past = self.lesson('draft',start=datetime.now(timezone.utc)-timedelta(days=10))
        self.assertEqual(self.call('PATCH',f"/admin/sessions/{past['id']}",{'starts_at':(self.start+timedelta(days=1)).isoformat(),
            'ends_at':(self.start+timedelta(days=1,hours=1)).isoformat()}).status_code,200)
        self.assertEqual(self.call('DELETE',f"/admin/sessions/{past['id']}").status_code,204)

    def test_bl002_012_substitution_ownership_and_cancelled_snapshot(self):
        lesson = self.lesson();booking = self.book(lesson);old_start=lesson['starts_at']
        next_staff = self.trainer('replacement')
        room = self.created('/admin/rooms',{'name':'Replacement '+self.tag,'max_capacity':4})
        base=f"/admin/sessions/{lesson['id']}"
        self.assertEqual(self.call('PATCH',base,{'starts_at':(self.start+timedelta(days=1)).isoformat(),
            'ends_at':(self.start+timedelta(days=1,hours=1)).isoformat()}).status_code,409)
        response=self.call('PATCH',base,{'room_id':room['id'],'staff_id':next_staff['id']})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.call('GET',f"/staff/me/lessons/{lesson['id']}",role='staff').status_code,404)
        self.assertEqual(self.call('GET',f"/staff/me/lessons/{lesson['id']}",role='replacement').status_code,200)
        detail=next(b for b in self.call('GET','/bookings/my',role='client').json() if b['id']==booking['id'])
        self.assertEqual(detail['session']['room_name'],room['name']);self.assertEqual(detail['price_at_booking'],'100.00')
        self.assertEqual(len(detail['changes']),1)
        self.assertEqual(self.call('PATCH',f"/bookings/{booking['id']}/cancel",role='client').status_code,200)
        response=self.call('PATCH',base,{'starts_at':(self.start+timedelta(days=1)).isoformat(),
            'ends_at':(self.start+timedelta(days=1,hours=1)).isoformat()})
        self.assertEqual(response.status_code,200,response.text)
        history=next(b for b in self.call('GET','/bookings/my',role='client').json() if b['id']==booking['id'])
        self.assertEqual(datetime.fromisoformat(history['session']['starts_at']),datetime.fromisoformat(old_start))

    def test_bl005_block_cancels_only_future_and_does_not_revive_jwt(self):
        future=self.lesson();booking=self.book(future);sid,bid=self.historical()
        path=f"/admin/users/{self.client['id']}/status"
        self.assertEqual(self.call('PATCH',path,{'is_active':False}).status_code,200)
        self.assertEqual(self.call('GET','/auth/me',role='client').status_code,401)
        self.assertEqual(self.call('PATCH',path,{'is_active':False}).status_code,200)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT status,cancelled_at IS NOT NULL FROM bookings WHERE id=%s',(booking['id'],)).fetchone(),('cancelled',True))
            self.assertEqual(c.execute('SELECT status FROM bookings WHERE id=%s',(bid,)).fetchone()[0],'reserved')
            self.assertEqual(c.execute('SELECT token_version FROM users WHERE id=%s',(self.client['id'],)).fetchone()[0],1)
        self.assertEqual(self.call('PATCH',path,{'is_active':True}).status_code,200)
        self.assertEqual(self.call('GET','/auth/me',role='client').status_code,401)
        self.tokens['client']=self.login(self.credentials)
        self.assertEqual(self.call('GET','/auth/me',role='client').status_code,200)
        self.assertEqual(self.http.get(f"/api/sessions/{future['id']}").json()['booked_count'],0)
        self.assertNotEqual(self.book(future)['id'],booking['id'])

    def test_bl003_004_admin_fallback_corrections_and_permissions(self):
        for with_staff in [True,False]:
            with self.subTest(staff=with_staff):
                sid,bid=self.historical(staff=with_staff)
                prefix=f'/admin/sessions/{sid}'
                self.assertEqual(self.call('POST',prefix+'/complete').status_code,409)
                attendance=prefix+f'/bookings/{bid}/attendance'
                self.assertEqual(self.call('PATCH',attendance,{'status':'attended'},'client').status_code,403)
                self.assertEqual(self.call('PATCH',attendance,{'status':'attended'}).status_code,200)
                self.assertEqual(self.call('PATCH',attendance,{'status':'no_show'}).status_code,422)
                self.assertEqual(self.call('PATCH',attendance,{'status':'no_show','reason':'Ошибка списка'}).status_code,200)
                self.assertEqual(self.call('POST',prefix+'/complete').status_code,200)
                self.assertEqual(self.call('PATCH',attendance,{'status':'attended','reason':'Проверен журнал'}).status_code,200)
                self.assertEqual(self.call('PATCH',f'/staff/me/lessons/{sid}/bookings/{bid}/attendance',{'status':'no_show','reason':'test'},'staff').status_code,409 if with_staff else 404)
                events=self.call('GET',prefix+'/participants').json()['events']
                self.assertEqual([e['reason'] for e in events if e['previous_value']['status']!='reserved'],['Ошибка списка','Проверен журнал'])

    def test_bl001_013_014_016_resource_history_and_soft_assignment(self):
        draft=self.lesson('draft')
        self.assertEqual(self.call('PATCH',f"/admin/services/{self.service['id']}/status",{'is_active':False}).status_code,200)
        self.assertEqual(self.call('PATCH',f"/admin/sessions/{draft['id']}/status",{'status':'open'}).status_code,409)
        self.call('PATCH',f"/admin/services/{self.service['id']}/status",{'is_active':True})
        sid,bid=self.historical(booking_status='attended',status='completed')
        self.assertEqual(self.call('PATCH',f"/admin/rooms/{self.room['id']}/capacity",{'max_capacity':2}).status_code,200)
        self.assertEqual(self.call('DELETE',f"/admin/staff/{self.staff['id']}/services/{self.service['id']}").status_code,204)
        self.created(f"/admin/staff/{self.staff['id']}/services",{'service_id':self.service['id']})
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM staff_services WHERE staff_id=%s AND service_id=%s',(self.staff['id'],self.service['id'])).fetchone()[0],1)
            self.assertEqual(c.execute('SELECT capacity FROM sessions WHERE id=%s',(sid,)).fetchone()[0],4)
        self.assertEqual(self.call('PATCH',f"/admin/staff/{self.staff['id']}/status",{'is_active':False}).status_code,200)
        self.assertEqual(self.call('GET','/staff/me/lessons',role='staff').status_code,401)
        historic=next(row for row in self.call('GET','/admin/sessions').json() if row['id']==sid)
        self.assertFalse(historic['requires_staff_replacement'])
        self.assertEqual(self.call('PATCH',f"/admin/staff/{self.staff['id']}/status",{'is_active':True}).status_code,200)
        self.assertEqual(self.call('GET','/staff/me/lessons',role='staff').status_code,401)

    def test_bl015_staff_account_block_pauses_sales_and_admin_closes_backlog(self):
        future=self.lesson();booking=self.book(future)
        uid=self.call('GET','/auth/me',role='staff').json()['id']
        self.assertEqual(self.call('PATCH',f"/admin/staff/{self.staff['id']}/status",{'is_active':False}).status_code,409)
        self.assertEqual(self.call('PATCH',f'/admin/users/{uid}/status',{'is_active':False}).status_code,200)
        row=next(x for x in self.call('GET','/admin/sessions').json() if x['id']==future['id'])
        self.assertTrue(row['requires_staff_replacement']);self.assertFalse(row['booking_available']);self.assertEqual(row['booked_count'],1)
        self.assertEqual(self.call('POST','/bookings',{'session_id':future['id']},'client').status_code,409)
        new_staff=self.trainer('replacement')
        response=self.call('PATCH',f"/admin/sessions/{future['id']}",{'staff_id':new_staff['id']})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()['booking_available'])

    def test_dec005_no_cancellation_after_start(self):
        sid,bid=self.historical()
        self.assertEqual(self.call('PATCH',f'/admin/sessions/{sid}/status',{'status':'cancelled'}).status_code,409)
        self.assertEqual(self.call('PATCH',f'/admin/bookings/{bid}/cancel').status_code,409)
        self.assertEqual(self.call('PATCH',f'/bookings/{bid}/cancel',role='client').status_code,409)

    def test_bl019_sql_cannot_complete_early_reopen_or_forge_correction(self):
        lesson=self.lesson();booking=self.book(lesson)
        with self.conn() as c:
            with self.assertRaises(psycopg.Error):
                c.execute("UPDATE sessions SET status='completed' WHERE id=%s",(lesson['id'],))
            c.rollback()
        sid,bid=self.historical(booking_status='attended',status='completed')
        for query,args in [("UPDATE sessions SET status='open' WHERE id=%s",(sid,)),
                           ("UPDATE bookings SET status='no_show' WHERE id=%s",(bid,)),
                           ('DELETE FROM bookings WHERE id=%s',(bid,))]:
            with self.conn() as c:
                with self.assertRaises(psycopg.Error):c.execute(query,args)
                c.rollback()

    def test_bl019_null_actor_and_compound_completion_are_rejected(self):
        sid,bid=self.historical()
        with psycopg.connect(**self.db_args) as c:
            with self.assertRaises(psycopg.Error):
                c.execute("UPDATE bookings SET status='attended' WHERE id=%s",(bid,))
            c.rollback()
        lesson=self.lesson()
        for actor in [self.admin_id,self.call('GET','/auth/me',role='staff').json()['id']]:
            with self.conn(actor) as c:
                with self.assertRaises(psycopg.Error):
                    c.execute("UPDATE sessions SET starts_at=now()-interval '2 hours',ends_at=now()-interval '1 hour',status='completed' WHERE id=%s",(lesson['id'],))
                c.rollback()

    def test_owner_import_preserves_explicit_price_and_unknown_time(self):
        lesson=self.lesson()
        with self.conn(importing=True) as c:
            bid=c.execute("INSERT INTO bookings(client_id,session_id,service_id,price_at_booking,currency_at_booking) VALUES (%s,%s,%s,75,'RUB') RETURNING id",(self.client['id'],lesson['id'],self.service['id'])).fetchone()[0]
            row=c.execute('SELECT price_at_booking,starts_at_booking,ends_at_booking FROM bookings WHERE id=%s',(bid,)).fetchone()
            self.assertEqual(str(row[0]),'75.00');self.assertEqual(row[1:],(None,None))

    def test_bl005_sql_cannot_restore_revoked_token_generation(self):
        uid=self.client['id']
        self.assertEqual(self.call('PATCH',f'/admin/users/{uid}/status',{'is_active':False}).status_code,200)
        with self.conn() as c:
            with self.assertRaises(psycopg.Error) as failure:
                c.execute('UPDATE users SET token_version=0 WHERE id=%s',(uid,))
            self.assertEqual(failure.exception.sqlstate,'P0001');c.rollback()
        self.assertEqual(self.call('PATCH',f'/admin/users/{uid}/status',{'is_active':True}).status_code,200)
        self.assertEqual(self.call('GET','/auth/me',role='client').status_code,401)

    def test_bl005_block_failure_rolls_back_user_tokens_and_cancellations(self):
        lesson=self.lesson();booking=self.book(lesson)
        function='test_block_failure_'+self.tag
        with self.conn() as c:
            c.execute(f"""CREATE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                  IF NEW.id={booking['id']} AND NEW.status='cancelled' THEN
                    RAISE EXCEPTION 'test block rollback';
                  END IF;
                  RETURN NEW;
                END $$""")
            c.execute(f'CREATE TRIGGER {function} BEFORE UPDATE ON bookings FOR EACH ROW EXECUTE FUNCTION {function}()')
        try:
            response=self.call('PATCH',f"/admin/users/{self.client['id']}/status",{'is_active':False})
            self.assertEqual(response.status_code,409,response.text)
            self.assertEqual(self.call('GET','/auth/me',role='client').status_code,200)
            with self.conn() as c:
                self.assertEqual(c.execute('SELECT is_active,token_version FROM users WHERE id=%s',(self.client['id'],)).fetchone(),(True,0))
                self.assertEqual(c.execute('SELECT status,cancelled_at FROM bookings WHERE id=%s',(booking['id'],)).fetchone(),('reserved',None))
        finally:
            with self.conn() as c:
                c.execute(f'DROP TRIGGER {function} ON bookings');c.execute(f'DROP FUNCTION {function}()')

    def test_bl008_010_021_working_metrics_use_published_bookable_period(self):
        from zoneinfo import ZoneInfo
        zone=ZoneInfo(os.getenv('CLUB_TIMEZONE','Europe/Moscow'))
        now=datetime.now(timezone.utc);start=now+timedelta(minutes=5)
        baseline=self.call('GET','/admin/dashboard').json()
        draft=self.lesson('draft',start=start)
        self.assertEqual(self.call('GET','/staff/me/schedule-summary',role='staff').json()['today'],0)
        self.assertEqual(self.call('GET','/admin/dashboard').json()['sessions_today'],baseline['sessions_today'])
        response=self.call('PATCH',f"/admin/sessions/{draft['id']}/status",{'status':'open'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['available_spots'],4)
        today=int(start.astimezone(zone).date()==now.astimezone(zone).date())
        self.assertEqual(self.call('GET','/staff/me/schedule-summary',role='staff').json()['today'],today)
        self.assertEqual(self.call('GET','/admin/dashboard').json()['available_today'],baseline['available_today']+4*today)
        uid=self.call('GET','/auth/me',role='staff').json()['id']
        self.assertEqual(self.call('PATCH',f'/admin/users/{uid}/status',{'is_active':False}).status_code,200)
        row=next(x for x in self.call('GET','/admin/sessions').json() if x['id']==draft['id'])
        self.assertEqual(row['available_spots'],0)
        self.assertEqual(self.call('GET','/admin/dashboard').json()['available_today'],baseline['available_today'])

    def test_time_start_and_end_boundaries_remain_strict(self):
        start=datetime.now(timezone.utc)+timedelta(seconds=2)
        lesson=self.lesson(start=start);booking=self.book(lesson)
        self.assertEqual(self.call('PATCH',f"/staff/me/lessons/{lesson['id']}/bookings/{booking['id']}/attendance",{'status':'attended'},'staff').status_code,409)
        time.sleep(max(0,(start-datetime.now(timezone.utc)).total_seconds())+.03)
        self.assertEqual(self.call('PATCH',f"/bookings/{booking['id']}/cancel",role='client').status_code,409)
        self.assertEqual(self.call('PATCH',f"/admin/sessions/{lesson['id']}/status",{'status':'cancelled'}).status_code,409)
        self.assertEqual(self.call('PATCH',f"/staff/me/lessons/{lesson['id']}/bookings/{booking['id']}/attendance",{'status':'attended'},'staff').status_code,200)
        self.assertEqual(self.call('POST',f"/staff/me/lessons/{lesson['id']}/complete",role='staff').status_code,409)
        service=self.created('/admin/services',dict(code='end_'+self.tag,name='End boundary '+self.tag,booking_type='group',duration_minutes=60,requires_staff=False,price=100,currency_code='RUB'))
        room=self.created('/admin/rooms',{'name':'End boundary '+self.tag,'max_capacity':4})
        end=datetime.now(timezone.utc)+timedelta(seconds=1)
        with self.conn(importing=True) as c:
            sid=c.execute("INSERT INTO sessions(service_id,room_id,starts_at,ends_at,capacity,status) VALUES (%s,%s,%s,%s,4,'open') RETURNING id",(service['id'],room['id'],end-timedelta(hours=1),end)).fetchone()[0]
        self.assertEqual(self.call('POST',f'/admin/sessions/{sid}/complete').status_code,409)
        time.sleep(max(0,(end-datetime.now(timezone.utc)).total_seconds())+.03)
        self.assertEqual(self.call('POST',f'/admin/sessions/{sid}/complete').status_code,200)

    def test_time_month_year_week_summary_uses_club_boundaries(self):
        from sqlalchemy import create_engine
        from sqlalchemy.engine import URL
        from sqlalchemy.orm import Session
        from unittest.mock import patch
        from routers import staff_portal
        from models import Staff
        with self.conn(importing=True) as c:
            for value,status in [('2026-12-31T20:30:00Z','completed'),('2026-12-31T21:30:00Z','completed'),
                                 ('2027-01-03T20:30:00Z','open'),('2027-01-03T21:30:00Z','open')]:
                stamp=datetime.fromisoformat(value)
                c.execute("INSERT INTO sessions(service_id,room_id,staff_id,starts_at,ends_at,capacity,status) VALUES (%s,%s,%s,%s,%s,4,%s)",
                    (self.service['id'],self.room['id'],self.staff['id'],stamp,stamp+timedelta(hours=1),status))
        class Clock(datetime):
            value=datetime.fromisoformat('2027-01-01T01:00:00+03:00')
            @classmethod
            def now(cls,tz=None):return cls.value.astimezone(tz) if tz else cls.value.replace(tzinfo=None)
        engine=create_engine(URL.create('postgresql+psycopg',username=self.db_args['user'],password=self.db_args['password'],
            host='127.0.0.1',port=self.db_args['port'],database=self.db_args['dbname']))
        try:
            with Session(engine) as db,patch.object(staff_portal,'datetime',Clock),patch.dict(os.environ,{'CLUB_TIMEZONE':'Europe/Moscow'}):
                summary=staff_portal.schedule_summary(db.get(Staff,self.staff['id']),db)
                self.assertEqual(summary,{'today':1,'week':3,'completed_month':1})
                Clock.value=datetime.fromisoformat('2027-01-04T01:00:00+03:00')
                self.assertEqual(staff_portal.schedule_summary(db.get(Staff,self.staff['id']),db),{'today':1,'week':1,'completed_month':1})
        finally:engine.dispose()

    def test_bl019_admin_status_matrix_and_terminal_idempotence(self):
        expected={'draft':{'draft':200,'open':200,'cancelled':200,'completed':422},
                  'open':{'draft':200,'open':200,'cancelled':200,'completed':422},
                  'cancelled':{'draft':409,'open':409,'cancelled':200,'completed':422},
                  'completed':{'draft':409,'open':409,'cancelled':409,'completed':422}}
        index=0
        for origin,targets in expected.items():
            for target,status in targets.items():
                index+=1
                start=(datetime.now(timezone.utc)-timedelta(days=index+30)) if origin=='completed' else self.start+timedelta(days=index)
                with self.conn(importing=True) as c:
                    sid=c.execute("INSERT INTO sessions(service_id,room_id,staff_id,starts_at,ends_at,capacity,status) VALUES (%s,%s,%s,%s,%s,4,%s) RETURNING id",
                        (self.service['id'],self.room['id'],self.staff['id'],start,start+timedelta(hours=1),origin)).fetchone()[0]
                with self.subTest(origin=origin,target=target):
                    self.assertEqual(self.call('PATCH',f'/admin/sessions/{sid}/status',{'status':target}).status_code,status)
                    if origin=='completed':self.assertEqual(self.call('POST',f'/admin/sessions/{sid}/complete').status_code,200)

    def test_risk003_block_vs_booking_atomic(self):
        lesson=self.lesson()
        with ThreadPoolExecutor(2) as pool:
            block=pool.submit(self.call,'PATCH',f"/admin/users/{self.client['id']}/status",{'is_active':False})
            book=pool.submit(self.call,'POST','/bookings',{'session_id':lesson['id']},'client')
            self.assertEqual(block.result().status_code,200)
            self.assertIn(book.result().status_code,[201,401,403,409])
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM bookings WHERE client_id=%s AND status='reserved' AND session_id=%s",(self.client['id'],lesson['id'])).fetchone()[0],0)

    def test_bl017_018_gate_serializes_room_deactivate_and_capacity(self):
        for column,value in [('is_active',False),('max_capacity',2)]:
            room=self.created('/admin/rooms',{'name':'Gate '+self.tag+column,'max_capacity':4})
            c=self.conn()
            c.execute(f'UPDATE rooms SET {column}=%s WHERE id=%s',(value,room['id']))
            with ThreadPoolExecutor(1) as pool:
                data=dict(service_id=self.service['id'],room_id=room['id'],staff_id=self.staff['id'],starts_at=self.start.isoformat(),ends_at=(self.start+timedelta(hours=1)).isoformat(),capacity=4,status='open')
                future=pool.submit(self.call,'POST','/admin/sessions',data)
                time.sleep(.15);self.assertFalse(future.done());c.commit();c.close()
                self.assertIn(future.result().status_code,[409,422])

    def test_bl017_sql_statement_gate_checks_fresh_resource_after_wait(self):
        c=self.conn();c.execute('UPDATE rooms SET is_active=false WHERE id=%s',(self.room['id'],))
        ready=Queue()
        def direct_sql():
            try:
                with self.conn() as other:
                    ready.put(other.info.backend_pid)
                    other.execute("INSERT INTO sessions(service_id,room_id,staff_id,starts_at,ends_at,capacity,status) VALUES (%s,%s,%s,%s,%s,4,'open')",
                        (self.service['id'],self.room['id'],self.staff['id'],self.start,self.start+timedelta(hours=1)))
                return 'committed'
            except psycopg.Error as error:return error.sqlstate
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(direct_sql)
            pid=ready.get(timeout=3);blocked=False;deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                c.execute('SELECT pg_stat_clear_snapshot()')
                state=c.execute('SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s',(pid,)).fetchone()
                if state and state[0]=='Lock':blocked=True;break
                time.sleep(.02)
            try:self.assertTrue(blocked,'SQL writer did not reach the shared statement gate')
            finally:c.commit();c.close()
            self.assertEqual(future.result(),'P0001')

    def test_risk001_http_deadlock_victim_is_retried_without_duplicate(self):
        lesson=self.lesson();c=self.conn(self.client['id'])
        # Deliberately violate the supported gate-first protocol to force a victim.
        c.execute("SET LOCAL deadlock_timeout='10s'")
        c.execute('SELECT 1 FROM users WHERE id=%s FOR UPDATE',(self.client['id'],))
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.call,'POST','/bookings',{'session_id':lesson['id']},'client')
            time.sleep(.25)
            c.execute("INSERT INTO bookings(client_id,session_id,service_id,price_at_booking,currency_at_booking) VALUES (%s,%s,%s,100,'RUB')",(self.client['id'],lesson['id'],self.service['id']))
            c.commit();c.close();response=future.result()
        self.assertEqual(response.status_code,409,response.text)
        self.assertGreaterEqual(int(response.headers['x-bluepulse-attempts']),2)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM bookings WHERE session_id=%s',(lesson['id'],)).fetchone()[0],1)

    def test_risk003_resource_publication_and_replacement_matrix(self):
        for index,(kind,operation) in enumerate((kind,operation) for kind in ['service','staff','assignment','account'] for operation in ['create','publish']):
            with self.subTest(kind=kind,operation=operation):
                self.call('PATCH',f"/admin/services/{self.service['id']}/status",{'is_active':True})
                trainer=self.trainer('matrix'+str(index))
                draft=self.lesson('draft',staff_id=trainer['id'],start=self.start+timedelta(days=index+1))
                c=self.conn()
                if kind=='service':c.execute('UPDATE services SET is_active=false WHERE id=%s',(self.service['id'],))
                elif kind=='staff':c.execute('UPDATE staff SET is_active=false WHERE id=%s',(trainer['id'],))
                elif kind=='assignment':c.execute('UPDATE staff_services SET is_active=false WHERE staff_id=%s AND service_id=%s',(trainer['id'],self.service['id']))
                else:
                    uid=c.execute('SELECT user_id FROM staff WHERE id=%s',(trainer['id'],)).fetchone()[0]
                    c.execute('UPDATE users SET is_active=false WHERE id=%s',(uid,))
                with ThreadPoolExecutor(1) as pool:
                    if operation=='publish':
                        future=pool.submit(self.call,'PATCH',f"/admin/sessions/{draft['id']}/status",{'status':'open'})
                    else:
                        data={key:value for key,value in draft.items() if key in ['service_id','room_id','staff_id','capacity','starts_at','ends_at']}
                        future=pool.submit(self.call,'POST','/admin/sessions',{**data,'status':'open'})
                    time.sleep(.1);self.assertFalse(future.done());c.commit();c.close()
                    self.assertIn(future.result().status_code,[409,422])
        self.call('PATCH',f"/admin/services/{self.service['id']}/status",{'is_active':True})
        lesson=self.lesson()
        room=self.created('/admin/rooms',{'name':'Replacement race '+self.tag,'max_capacity':4})
        c=self.conn();c.execute('UPDATE rooms SET is_active=false WHERE id=%s',(room['id'],))
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.call,'PATCH',f"/admin/sessions/{lesson['id']}",{'room_id':room['id']})
            time.sleep(.1);c.commit();c.close();self.assertEqual(future.result().status_code,409)
        trainer=self.trainer('raceresource')
        c=self.conn();c.execute('UPDATE staff SET is_active=false WHERE id=%s',(trainer['id'],))
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.call,'PATCH',f"/admin/sessions/{lesson['id']}",{'staff_id':trainer['id']})
            time.sleep(.1);c.commit();c.close();self.assertEqual(future.result().status_code,409)

    def test_risk003_capacity_update_vs_booking(self):
        lesson=self.lesson(capacity=2)
        c=self.conn();c.execute('UPDATE rooms SET max_capacity=2 WHERE id=%s',(self.room['id'],))
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.call,'POST','/bookings',{'session_id':lesson['id']},'client')
            time.sleep(.1);c.commit();c.close();self.assertEqual(future.result().status_code,201)
        row=self.http.get(f"/api/sessions/{lesson['id']}").json()
        self.assertEqual(row['capacity'],2);self.assertEqual(row['booked_count'],1)

    def test_risk002_staff_account_created_at_is_absolute_in_both_db_zones(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import URL
        from sqlalchemy.orm import Session
        from unittest.mock import patch
        from routers import admin_staff_accounts
        from schemas import StaffAccountCreate
        from models import User
        stamp=datetime(2026,12,31,21,30,tzinfo=timezone.utc)
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return stamp.astimezone(tz) if tz else stamp.replace(tzinfo=None)
        engine=create_engine(URL.create('postgresql+psycopg',username=self.db_args['user'],password=self.db_args['password'],
            host='127.0.0.1',port=self.db_args['port'],database=self.db_args['dbname']))
        try:
            for index,zone in enumerate(['UTC','Europe/Moscow']):
                staff=self.created('/admin/staff',{'display_name':'Timezone '+self.tag+str(index),'position':'Trainer'})
                with Session(engine) as db,patch.object(admin_staff_accounts,'datetime',Clock):
                    db.execute(text("SELECT set_config('bluepulse.actor_id',:actor,true)"),{'actor':str(self.admin_id)})
                    db.execute(text("SELECT set_config('TimeZone',:zone,true)"),{'zone':zone})
                    result=admin_staff_accounts.create_admin_staff_account(staff['id'],StaffAccountCreate(
                        email=f'tz.{self.tag}.{index}@example.com',password=secrets.token_urlsafe(24)),db.get(User,self.admin_id),db)
                    self.assertEqual(db.get(User,result.user_id).created_at,stamp)
        finally:engine.dispose()

    def test_risk001_serialization_retry_is_whole_transaction_and_bounded(self):
        # A test-only fault trigger never removes/bypasses production constraints.
        suffix=self.tag
        sequence='test_retry_sequence_'+suffix
        function='test_retry_function_'+suffix
        trigger='test_retry_trigger_'+suffix
        with self.conn() as c:
            c.execute(f'CREATE SEQUENCE {sequence}')
            c.execute(f'GRANT USAGE ON SEQUENCE {sequence} TO bluepulse_app')
            c.execute(f"""CREATE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                  IF NEW.name LIKE 'fault_{suffix}%' AND
                    (NEW.name LIKE '%always' OR nextval('{sequence}')=1) THEN
                    RAISE EXCEPTION 'test serialization conflict' USING ERRCODE='40001';
                  END IF;
                  RETURN NEW;
                END $$""")
            c.execute(f'CREATE TRIGGER {trigger} BEFORE INSERT ON rooms FOR EACH ROW EXECUTE FUNCTION {function}()')
        try:
            response=self.call('POST','/admin/rooms',{'name':'fault_'+suffix,'max_capacity':4})
            self.assertEqual(response.status_code,201,response.text)
            self.assertEqual(response.headers['x-bluepulse-attempts'],'2')
            failure=self.call('POST','/admin/rooms',{'name':'fault_'+suffix+'_always','max_capacity':4})
            self.assertEqual(failure.status_code,409,failure.text)
            self.assertEqual(failure.headers['x-bluepulse-attempts'],'3')
            with self.conn() as c:
                rows=c.execute('SELECT name FROM rooms WHERE name LIKE %s',('fault_'+suffix+'%',)).fetchall()
                self.assertEqual(rows,[('fault_'+suffix,)])
        finally:
            with self.conn() as c:
                c.execute(f'DROP TRIGGER {trigger} ON rooms')
                c.execute(f'DROP FUNCTION {function}()')
                c.execute(f'DROP SEQUENCE {sequence}')
