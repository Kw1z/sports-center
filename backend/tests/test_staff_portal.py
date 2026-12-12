"""HTTP regression tests. Fixtures are created by the isolated test runner.

Run with BLUEPULSE_TEST_BASE, BLUEPULSE_ISOLATED_TESTS=1 and
BLUEPULSE_STAFF_FIXTURE pointing to a private fixture manifest outside Git.
"""
import json
import os
import unittest
from pathlib import Path

import httpx


@unittest.skipUnless(os.getenv("BLUEPULSE_STAFF_FIXTURE"), "Requires isolated staff fixtures")
class StaffPortalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.getenv("BLUEPULSE_ISOLATED_TESTS") != "1":
            raise RuntimeError("An explicitly isolated environment is required")
        cls.fixture = json.loads(Path(os.environ["BLUEPULSE_STAFF_FIXTURE"]).read_text())
        cls.http = httpx.Client(base_url=os.environ["BLUEPULSE_TEST_BASE"], timeout=20)
        cls.tokens = {}
        for role, credentials in cls.fixture["accounts"].items():
            response = cls.http.post('/api/auth/login', json=credentials)
            if response.status_code != 200:
                cls.http.close()
                raise RuntimeError(f"Fixture login failed for {role}: {response.status_code}")
            cls.tokens[role] = response.json()['access_token']

    @classmethod
    def tearDownClass(cls):
        cls.http.close()

    def call(self, method, path, body=None, role='staff'):
        return self.http.request(method, '/api' + path, json=body,
                                 headers={'Authorization': 'Bearer ' + self.tokens[role]})

    def test_role_matrix(self):
        for path in ('/schedule-summary', '/profile', '/lessons'):
            with self.subTest(path=path):
                self.assertEqual(self.http.get('/api/staff/me' + path).status_code, 401)
                for role in ('client', 'admin'):
                    self.assertEqual(self.call('GET', '/staff/me' + path, role=role).status_code, 403)
                self.assertEqual(self.call('GET', '/staff/me' + path).status_code, 200)
        for path in ('services', 'rooms', 'staff', 'users', 'bookings', 'sessions'):
            self.assertEqual(self.call('GET', '/admin/' + path).status_code, 403)

    def test_private_projection_and_ownership(self):
        f = self.fixture
        lessons = self.call('GET', '/staff/me/lessons').json()
        self.assertTrue(all(row['staff_id'] == f['staff_id'] for row in lessons))
        detail = self.call('GET', f"/staff/me/lessons/{f['past']}").json()
        self.assertEqual(set(detail['participants'][0]), {'booking_id','full_name','status'})
        for method, suffix, body in [('GET','',None), ('POST','/complete',None),
                                     ('PATCH',f"/bookings/{f['booking']}/attendance",{'status':'attended'})]:
            self.assertEqual(self.call(method,f"/staff/me/lessons/{f['foreign']}"+suffix,body).status_code,404)

    def test_future_and_invalid_marks(self):
        f = self.fixture
        self.assertEqual(self.call('PATCH',f"/staff/me/lessons/{f['future']}/bookings/{f['future_booking']}/attendance",{'status':'attended'}).status_code,409)
        self.assertEqual(self.call('POST',f"/staff/me/lessons/{f['future']}/complete").status_code,409)
        self.assertEqual(self.call('PATCH',f"/staff/me/lessons/{f['past']}/bookings/{f['booking']}/attendance",{'status':'reserved'}).status_code,422)
        self.assertEqual(self.call('PATCH',f"/staff/me/lessons/{f['past']}/bookings/{f['future_booking']}/attendance",{'status':'attended'}).status_code,404)
        self.assertEqual(self.call('PATCH',f"/staff/me/lessons/{f['past']}/bookings/{f['booking']}/attendance",{'status':'attended','staff_id':f['staff_id']}).status_code,422)

    def test_period_validation_and_empty_schedule(self):
        self.assertEqual(self.call('GET','/staff/me/lessons?starts_from=2026-01-01').status_code,422)
        self.assertEqual(self.call('GET','/staff/me/lessons?starts_from=2026-02-01T00:00:00Z&starts_before=2026-01-01T00:00:00Z').status_code,422)
        self.assertEqual(self.call('GET','/staff/me/lessons?starts_from=1900-01-01T00:00:00Z&starts_before=1901-01-01T00:00:00Z').json(),[])

    def test_removed_client_and_analytics_endpoints(self):
        for path in ('clients','statistics','dashboard'):
            self.assertEqual(self.http.get('/api/staff/me/'+path).status_code,404)
            for role in self.tokens:
                self.assertEqual(self.call('GET','/staff/me/'+path,role=role).status_code,404)

    def test_empty_and_disabled_staff(self):
        for path in ('/schedule-summary','/profile','/lessons','/sessions'):
            self.assertEqual(self.call('GET','/staff/me'+path,role='inactive_staff').status_code,403)
        self.assertEqual(self.call('GET','/staff/me/schedule-summary',role='empty_staff').json(),{'today':0,'week':0,'completed_month':0})

    def test_profile_cannot_change_public_staff_fields_or_role(self):
        before = self.call('GET','/staff/me/profile').json()
        self.call('PATCH','/auth/me',{'full_name':'Updated account name','role':'admin','role_id':1,'display_name':'Forged public name'})
        after = self.call('GET','/staff/me/profile').json()
        self.assertEqual(before,after)
        self.assertEqual(self.call('GET','/auth/me').json()['role'],'staff')

    def test_z_attendance_completion_and_real_summary(self):
        f = self.fixture
        path = f"/staff/me/lessons/{f['past']}"
        self.assertEqual(self.call('POST',path+'/complete').status_code,409)
        attendance = path+f"/bookings/{f['booking']}/attendance"
        self.assertEqual(self.call('PATCH',attendance,{'status':'attended'}).status_code,200)
        self.assertEqual(self.call('PATCH',attendance,{'status':'attended'}).status_code,200)
        self.assertEqual(self.call('PATCH',attendance,{'status':'no_show'}).status_code,422)
        self.assertEqual(self.call('PATCH',attendance,{'status':'no_show','reason':'Ошибка отметки'}).status_code,200)
        self.assertEqual(self.call('PATCH',attendance,{'status':'attended','reason':'Уточнено посещение'}).status_code,200)
        self.assertEqual(self.call('POST',path+'/complete').status_code,200)
        self.assertEqual(self.call('POST',path+'/complete').status_code,200)
        detail = self.call('GET',path).json()
        self.assertEqual(detail['lesson']['status'],'completed')
        self.assertEqual(detail['participants'][0]['status'],'attended')
        summary = self.call('GET','/staff/me/schedule-summary').json()
        from datetime import datetime
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(os.getenv('CLUB_TIMEZONE','Europe/Moscow'))
        now = datetime.now(zone)
        starts = datetime.fromisoformat(detail['lesson']['starts_at']).astimezone(zone)
        self.assertEqual(summary['completed_month'],int((starts.year, starts.month)==(now.year,now.month)))
        self.assertEqual(set(summary),{'today','week','completed_month'})


if __name__ == '__main__':
    unittest.main()
