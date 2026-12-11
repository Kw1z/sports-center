"""Media HTTP regressions; opt in only against an isolated API."""
import json
import os
import secrets
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import httpx
from dotenv import load_dotenv
from PIL import Image

load_dotenv(Path(__file__).resolve().parents[1] / '.env')


def png(color='red', size=(3000, 100)):
    output = BytesIO()
    Image.new('RGB', size, color).save(output, 'PNG')
    return output.getvalue()


@unittest.skipUnless(os.getenv('BLUEPULSE_TEST_BASE') and os.getenv('BLUEPULSE_ISOLATED_TESTS') == '1', 'Requires isolated test API')
class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = httpx.Client(base_url=os.environ['BLUEPULSE_TEST_BASE'], timeout=30)
        cls.suffix = secrets.token_hex(5)
        cls.headers = {}
        for role,email,key in [('admin','bluepulse.admin.test2026@example.com','DEMO_ADMIN_PASSWORD'),('staff','bluepulse.staff.anna.test2026@example.com','DEMO_STAFF_PASSWORD')]:
            response = cls.http.post('/api/auth/login',json={'email':email,'password':os.environ[key]})
            if response.status_code != 200: raise RuntimeError(f'Test login {role}: {response.status_code}')
            cls.headers[role] = {'Authorization':'Bearer '+response.json()['access_token']}
        password = secrets.token_urlsafe(24)
        credentials = {'full_name':'Media client','email':f'media.{cls.suffix}@example.com','password':password}
        cls.http.post('/api/auth/register',json=credentials).raise_for_status()
        cls.headers['client']={'Authorization':'Bearer '+cls.http.post('/api/auth/login',json=credentials).json()['access_token']}
        cls.staff=[]
        cls.originals = cls.http.get('/api/admin/staff',headers=cls.headers['admin']).json()[:6]
        for index in (7,8):
            data={'display_name':f'Media trainer {index} {cls.suffix}','position':'Trainer','direction':'Fitness','specialization':'Mobility','experience_years':3,'description':'Public media fixture'}
            response=cls.http.post('/api/admin/media/staff',headers=cls.headers['admin'],data={'data':json.dumps(data)},files={'photo':('portrait.png',png(), 'image/png')})
            response.raise_for_status();cls.staff.append(response.json())
        body={'code':'media_'+cls.suffix,'name':'Arbitrary image '+cls.suffix,'booking_type':'group','duration_minutes':60,'requires_staff':False,'price':100,'currency_code':'RUB'}
        response=cls.http.post('/api/admin/media/services',headers=cls.headers['admin'],data={'data':json.dumps(body)},files={'photo':('cover.png',png('green'),'image/png')})
        response.raise_for_status();cls.service=response.json()

    @classmethod
    def tearDownClass(cls):
        if os.getenv('BLUEPULSE_MEDIA_RESULTS'):
            Path(os.environ['BLUEPULSE_MEDIA_RESULTS']).write_text(json.dumps({'staff':cls.staff,'service':cls.service}),encoding='utf-8')
        cls.http.close()

    def test_new_trainers_and_existing_photos(self):
        self.assertNotEqual(self.staff[0]['photo_url'], self.staff[1]['photo_url'])
        self.assertTrue(all(s['id'] > 6 for s in self.staff))
        for employee in self.staff:
            response=self.http.get(employee['photo_url']);self.assertEqual(response.status_code,200)
            image=Image.open(BytesIO(response.content));self.assertEqual(image.format,'WEBP');self.assertLessEqual(max(image.size),1600)
            self.assertFalse(image.getexif())
        trainers=self.http.get('/api/trainers').json()
        for employee in self.staff:self.assertTrue(any(t['id']==employee['id'] and t['photo_url']==employee['photo_url'] for t in trainers))
        originals=[t for t in trainers if t['id'] in {s['id'] for s in self.originals}]
        self.assertEqual(len(originals),6)
        for original in originals:self.assertEqual(self.http.get(original['photo_url']).status_code,200)

    def test_create_without_photo_and_atomic_failure(self):
        before=self.http.get('/api/admin/staff',headers=self.headers['admin']).json()
        response=self.http.post('/api/admin/media/staff',headers=self.headers['admin'],data={'data':json.dumps({'display_name':'Broken image fixture','position':'Trainer'})},files={'photo':('broken.png',b'\x89PNG\r\n\x1a\nBAD','image/png')})
        self.assertEqual(response.status_code,422)
        self.assertEqual(len(self.http.get('/api/admin/staff',headers=self.headers['admin']).json()),len(before))
        created=self.http.post('/api/admin/media/staff',headers=self.headers['admin'],data={'data':json.dumps({'display_name':'Without photo '+self.suffix,'position':'Trainer'})})
        self.assertEqual(created.status_code,201);self.assertIsNone(created.json()['photo_url'])
        path=f"/api/admin/staff/{created.json()['id']}/photo"
        uploaded=self.http.post(path,headers=self.headers['admin'],files={'photo':('existing.png',png(),'image/png')})
        self.assertEqual(uploaded.status_code,200)
        self.assertEqual(self.http.delete(f"/api/admin/staff/{created.json()['id']}",headers=self.headers['admin']).status_code,204)
        self.assertEqual(self.http.get(uploaded.json()['photo_url']).status_code,404)

    def test_lifecycle_and_unused_files(self):
        for kind,item,field,suffix in [('staff',self.staff[0],'photo_url','photo'),('services',self.service,'image_url','image')]:
            path=f"/api/admin/{kind}/{item['id']}/{suffix}";old=item[field]
            result=self.http.post(path,headers=self.headers['admin'],files={'photo':('replacement.png',png('blue'),'image/png')})
            self.assertEqual(result.status_code,200);new=result.json()[field];self.assertNotEqual(new,old)
            self.assertEqual(self.http.get(old).status_code,404)
            removed=self.http.delete(path,headers=self.headers['admin']);self.assertEqual(removed.status_code,200);self.assertIsNone(removed.json()[field])
            self.assertEqual(self.http.get(new).status_code,404)
            restored=self.http.post(path,headers=self.headers['admin'],files={'photo':('persistent.png',png(),'image/png')}).json()
            item[field]=restored[field]

    def test_validation_retains_existing_image(self):
        path=f"/api/admin/staff/{self.staff[1]['id']}/photo";old=self.staff[1]['photo_url']
        for content,mime,expected in [(b'<svg/>','image/svg+xml',415),(b'<script/>','image/png',422),(b'','image/png',422),(b'x'*(5*1024*1024+1),'image/png',413),(png(size=(6001,1)),'image/png',422),(png(),'image/jpeg',422)]:
            with self.subTest(expected=expected):
                result=self.http.post(path,headers=self.headers['admin'],files={'photo':('test.png',content,mime)})
                self.assertEqual(result.status_code,expected)
        self.assertEqual(self.http.get(old).status_code,200)

    def test_permissions(self):
        for path in [f"/api/admin/staff/{self.staff[0]['id']}/photo",f"/api/admin/services/{self.service['id']}/image"]:
            for role in ('guest','client','staff'):
                headers=self.headers.get(role,{})
                self.assertEqual(self.http.post(path,headers=headers,files={'photo':('test.png',png(),'image/png')}).status_code,401 if role=='guest' else 403)
                self.assertEqual(self.http.delete(path,headers=headers).status_code,401 if role=='guest' else 403)
        for kind in ('staff','services'):
            self.assertEqual(self.http.post('/api/admin/media/'+kind,headers=self.headers['staff'],data={'data':'{}'}).status_code,403)

    def test_session_inherits_service_image_and_staff_photo(self):
        employee=self.staff[1];service=self.service
        self.http.post(f"/api/admin/staff/{employee['id']}/services",headers=self.headers['admin'],json={'service_id':service['id']}).raise_for_status()
        room=self.http.post('/api/admin/rooms',headers=self.headers['admin'],json={'name':'Media room '+self.suffix,'max_capacity':5}).json()
        start=datetime.now(timezone.utc)+timedelta(days=2)
        lesson=self.http.post('/api/admin/sessions',headers=self.headers['admin'],json={'service_id':service['id'],'staff_id':employee['id'],'room_id':room['id'],'capacity':5,'starts_at':start.isoformat(),'ends_at':(start+timedelta(hours=1)).isoformat(),'status':'open'})
        self.assertEqual(lesson.status_code,201)
        public=self.http.get(f"/api/sessions/{lesson.json()['id']}").json()
        self.assertEqual(public['service_image_url'],service['image_url']);self.assertEqual(public['staff_photo_url'],employee['photo_url'])


if __name__ == '__main__':unittest.main()
