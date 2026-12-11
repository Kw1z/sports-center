"""Run integration regressions only with explicit isolated-environment opt-in."""
import os
import secrets
import sys
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


class MigrationChecksumTests(unittest.TestCase):
    def test_windows_and_linux_line_endings_have_the_same_checksum(self):
        from migrate import migration_payload
        with TemporaryDirectory() as directory:
            path = Path(directory) / "migration.sql"
            path.write_bytes(b"SELECT 1;\nSELECT 2;\n")
            linux = migration_payload(path)
            path.write_bytes(b"\xef\xbb\xbfSELECT 1;\r\nSELECT 2;\r\n")
            self.assertEqual(migration_payload(path), linux)


@unittest.skipUnless(os.getenv("BLUEPULSE_TEST_BASE"), "Требуется отдельное BLUEPULSE_TEST_BASE")
class AuditRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = os.environ["BLUEPULSE_TEST_BASE"]
        if os.getenv("BLUEPULSE_ISOLATED_TESTS") != "1":
            raise RuntimeError("Подтвердите изолированное окружение: BLUEPULSE_ISOLATED_TESTS=1")
        cls.http = httpx.Client(base_url=cls.base, timeout=20)
        cls.password = secrets.token_urlsafe(24)
        cls.email = f"regression.{secrets.token_hex(6)}@example.com"
        r = cls.http.post("/api/auth/register", json={"full_name":"Регрессия", "email":cls.email,"password":cls.password})
        if r.status_code != 201:
            raise RuntimeError(f"Не удалось создать изолированный fixture: HTTP {r.status_code}")
        cls.client_id = r.json()["id"]
        cls.client_token = cls.http.post("/api/auth/login", json={"email":cls.email,"password":cls.password}).json()["access_token"]
        cls.admin_token = cls.http.post("/api/auth/login", json={"email":"bluepulse.admin.test2026@example.com", "password":os.environ["DEMO_ADMIN_PASSWORD"]}).json()["access_token"]

    @classmethod
    def tearDownClass(cls):
        cls.http.close()

    def call(self, method, path, body=None, admin=False, token=None):
        return self.http.request(method, path, json=body, headers={"Authorization":"Bearer "+(token or (self.admin_token if admin else self.client_token))})

    def test_booking_last_place_and_duplicates(self):
        from concurrent.futures import ThreadPoolExecutor
        suffix = secrets.token_hex(5)
        service = self.call('POST','/api/admin/services',{'code':'race_'+suffix,'name':'Race regression','booking_type':'group','duration_minutes':60,'requires_staff':False,'price':100,'currency_code':'RUB'},admin=True).json()
        room = self.call('POST','/api/admin/rooms',{'name':'Race room '+suffix,'max_capacity':2},admin=True).json()
        start = datetime.now(timezone.utc) + timedelta(days=45)
        response = self.call('POST','/api/admin/sessions',{'service_id':service['id'],'room_id':room['id'],'capacity':2,'status':'open','starts_at':start.isoformat(),'ends_at':(start+timedelta(hours=1)).isoformat()},admin=True)
        self.assertEqual(response.status_code,201)
        lesson = response.json()
        tokens = [self.client_token]
        for index in range(2):
            credentials = {'full_name':'Race client','email':f'race.{suffix}.{index}@example.com','password':secrets.token_urlsafe(24)}
            self.assertEqual(self.http.post('/api/auth/register',json=credentials).status_code,201)
            tokens.append(self.http.post('/api/auth/login',json=credentials).json()['access_token'])
        self.assertEqual(self.call('POST','/api/bookings',{'session_id':lesson['id']},token=tokens[2]).status_code,201)
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda token:self.call('POST','/api/bookings',{'session_id':lesson['id']},token=token),tokens[:2]))
        self.assertEqual(sorted(r.status_code for r in responses),[201,409])
        winner = next(token for token,response in zip(tokens,responses) if response.status_code==201)
        self.assertEqual(self.call('POST','/api/bookings',{'session_id':lesson['id']},token=winner).status_code,409)
        saved = self.call('GET',f"/api/sessions/{lesson['id']}")
        self.assertEqual(saved.status_code,200)
        self.assertEqual(saved.json()['booked_count'],2)

    def test_password_change_revokes_old_token(self):
        old = self.client_token
        r = self.call("PATCH", "/api/auth/password", {"current_password":self.password,"new_password":self.password+"x"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.call("GET", "/api/auth/me", token=old).status_code, 401)
        type(self).client_token = r.json()["access_token"]
        type(self).password += "x"
        self.assertEqual(self.call("GET", "/api/auth/me").status_code, 200)

    def test_room_edit_is_atomic(self):
        suffix=secrets.token_hex(5)
        service=self.call("POST","/api/admin/services",{"code":"atomic_"+suffix,"name":"Атомарная услуга","booking_type":"group","duration_minutes":60,"requires_staff":False,"price":100,"currency_code":"RUB"},admin=True).json()
        room=self.call("POST","/api/admin/rooms",{"name":"Атомарный зал "+suffix,"max_capacity":5},admin=True).json()
        start=datetime.now(timezone.utc)+timedelta(days=30)
        r=self.call("POST","/api/admin/sessions",{"service_id":service['id'],"room_id":room['id'],"capacity":5,"starts_at":start.isoformat(),"ends_at":(start+timedelta(hours=1)).isoformat(),"status":"open"},admin=True)
        self.assertEqual(r.status_code,201)
        r=self.call("PATCH",f"/api/admin/rooms/{room['id']}",{"name":"Не должно сохраниться","max_capacity":1,"is_active":False},admin=True)
        self.assertEqual(r.status_code,409)
        actual=next(x for x in self.call("GET","/api/admin/rooms",admin=True).json() if x['id']==room['id'])
        self.assertEqual(actual['name'],room['name'])
        self.assertEqual(actual['max_capacity'],5)
        self.assertTrue(actual['is_active'])

    def test_staff_edit_and_assignments_are_atomic(self):
        r=self.call("POST","/api/admin/staff",{"display_name":"Атомарный тренер","position":"Инструктор"},admin=True)
        self.assertEqual(r.status_code,201)
        staff=r.json()
        r=self.call("PATCH",f"/api/admin/staff/{staff['id']}",{"display_name":"Не сохранять","position":"Инструктор","service_ids":[2147483647]},admin=True)
        self.assertEqual(r.status_code,409)
        actual=next(x for x in self.call("GET","/api/admin/staff",admin=True).json() if x['id']==staff['id'])
        self.assertEqual(actual['display_name'],staff['display_name'])

    def test_staff_boundaries_and_phone_validation(self):
        for data in ({"display_name":"A","position":"Инструктор"},{"display_name":"Тренер","position":"a"*61}):
            self.assertEqual(self.call("POST","/api/admin/staff",data,admin=True).status_code,422)
        self.assertEqual(self.call("PATCH","/api/auth/me",{"phone":"not-a-phone"}).status_code,422)
        self.assertEqual(self.call("PATCH","/api/auth/me",{"phone":"+7 (999) 123-45-67"}).status_code,200)

    def test_huge_ids_never_reach_database(self):
        for path in ("/api/services/2147483648","/api/sessions/9223372036854775808","/api/services/"+"9"*100):
            self.assertEqual(self.http.get(path).status_code,422)
        self.assertEqual(self.call("PATCH","/api/admin/users/9223372036854775808/status",{"is_active":False},admin=True).status_code,422)

    def test_corrupt_png_rejected(self):
        r=self.http.post("/api/admin/staff/1/photo",headers={"Authorization":"Bearer "+self.admin_token},files={"photo":("bad.png",b"\x89PNG\r\n\x1a\nBAD","image/png")})
        self.assertEqual(r.status_code,422)

    def test_login_throttle(self):
        email=f"invalid.{secrets.token_hex(6)}@example.com"
        codes=[self.http.post("/api/auth/login",json={"email":email,"password":"incorrect"}).status_code for _ in range(12)]
        self.assertIn(429,codes)

    def test_dashboard_and_staff_assignments_contract(self):
        data=self.call("GET","/api/admin/dashboard",admin=True).json()
        for field in ("sessions_today","bookings_today","available_today","active_services"):
            self.assertIsInstance(data[field],int)
            self.assertGreaterEqual(data[field],0)
        for staff in self.call("GET","/api/admin/staff",admin=True).json():
            self.assertIn("service_ids",staff)


if __name__ == "__main__":
    unittest.main()
