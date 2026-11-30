"""Web Push tests use fake subscriptions and a local transport only."""
import base64
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import server
import web_push
import test_mobile_api as fixture


def encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


class WebPushTests(unittest.TestCase):
    setUp = fixture.MobileApiTests.setUp
    tearDown = fixture.MobileApiTests.tearDown
    client = fixture.MobileApiTests.client
    call = fixture.MobileApiTests.call
    mobile = fixture.MobileApiTests.mobile

    def register(self, token, suffix='first'):
        keys = {
            'p256dh': encode(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
                Encoding.X962, PublicFormat.UncompressedPoint)),
            'auth': encode(b'a' * 16),
        }
        info = {'endpoint': 'https://fcm.googleapis.com/fcm/send/test-' + suffix, 'keys': keys}
        self.assertEqual(self.call('web-push/subscribe', info, token)[0], 200)
        return info

    def deliver(self, c, sent):
        def sender(info, payload):
            sent.append((info['endpoint'], payload))
            return 201
        return web_push.deliver(c, sender)

    def test_authentication_durable_key_and_transport(self):
        self.assertEqual(self.call('web-push/key')[0], 401)
        token = self.mobile()
        public = self.call('web-push/key', token=token)[1]['public_key']
        self.assertEqual(len(public), 87)
        self.assertEqual(self.call('web-push/key', token=token)[1]['public_key'], public)
        info = self.register(token)
        for endpoint in ['http://fcm.googleapis.com/fcm/send/test', 'https://localhost/path',
                         'https://fcm.googleapis.com@localhost/path', 'https://fcm.googleapis.com:443/fcm/send/test']:
            self.assertEqual(self.call('web-push/subscribe', {**info, 'endpoint': endpoint}, token)[0], 400)
        with server.conn() as c:
            key, _ = web_push.identity(c)
        with patch('requests.Session.post', return_value=Mock(status_code=201)) as post:
            self.assertEqual(web_push.send(info, {'body': 'اختبار'}, key), 201)
            self.assertEqual(post.call_args.args[0], info['endpoint'])
            self.assertFalse(post.call_args.kwargs['allow_redirects'])
            self.assertIn('vapid ', post.call_args.kwargs['headers']['authorization'])

    def test_request_decisions_notify_authorized_owner_and_logout_stops_delivery(self):
        token = self.mobile()
        self.register(token)
        code, request = self.employee('requests', {'employee_id': 2, 'type': 'open', 'notes': 'بيانات خاصة'})
        self.assertEqual(code, 201)
        rid = request['id']
        self.assertEqual(self.admin(f'requests/{rid}', {'status': 'approved'})[0], 200)
        self.assertEqual(self.admin(f'requests/{rid}', {'status': 'cancelled'})[0], 200)
        sent = []
        with server.conn() as c:
            self.assertEqual(self.deliver(c, sent), 3)
            self.assertEqual(self.deliver(c, sent), 0)
        self.assertEqual([item[1]['body'] for item in sent], ['تسجّل طلب جديد.', 'تم اعتماد الطلب.', 'تم إلغاء الطلب.'])
        self.assertTrue(all(item[1]['request_id'] == rid for item in sent))
        self.assertEqual(self.employee('requests', {'employee_id': 2, 'type': 'open', 'notes': 'طلب آخر'})[0], 201)
        self.assertEqual(self.call('logout', {}, token)[0], 200)
        with server.conn() as c:
            self.assertEqual(self.deliver(c, sent), 0)
            self.assertEqual(c.execute("SELECT count(*) FROM web_push_outbox WHERE status='cancelled'").fetchone()[0], 1)

    def test_attendance_notice_after_shift_once_and_without_absence_decision(self):
        self.register(self.mobile())
        with server.conn() as c:
            now = dt.datetime(2026, 11, 29, 15, tzinfo=dt.timezone.utc)
            c.execute("UPDATE employees SET hire_date='2026-01-01',contract_start='2026-01-01',contract_end='2027-01-01',workweek='6',work_start='09:00',work_end='17:00' WHERE id=2")
            c.commit()
            web_push.attendance_notices(c, server, now - dt.timedelta(hours=2))
            self.assertEqual(c.execute('SELECT count(*) FROM web_push_outbox').fetchone()[0], 0)
            web_push.attendance_notices(c, server, now)
            web_push.attendance_notices(c, server, now)
            self.assertEqual(c.execute('SELECT count(*) FROM web_push_outbox').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT count(*) FROM absences').fetchone()[0], 0)
            sent = []
            self.assertEqual(self.deliver(c, sent), 1)
            self.assertEqual(sent[0][1]['body'], web_push.NOTICE)

    def test_request_preference_keeps_history_but_suppresses_push(self):
        token=self.mobile()
        self.register(token)
        preferences={'requests':False,'attendance':True,'digest':False,'quiet_start':None,'quiet_end':None}
        self.assertEqual(self.call('web-push/preferences',preferences,token)[0],200)
        self.assertEqual(self.call('web-push/preferences',token=token)[1]['requests'],0)
        status,response=self.employee('requests',{'employee_id':2,'type':'open','notes':'اختبار التفضيلات'})
        self.assertEqual(status,201)
        with server.conn() as c:
            self.assertEqual(self.deliver(c,[]),0)
            self.assertEqual(c.execute("SELECT count(*) FROM web_push_outbox WHERE status='cancelled'").fetchone()[0],1)
            self.assertGreater(c.execute('SELECT count(*) FROM notifications WHERE request_id=?',(response['id'],)).fetchone()[0],0)

    def test_test_delivery_only_reaches_requesting_device(self):
        one, two = self.mobile(), self.mobile()
        first = self.register(one)
        self.register(two, 'second')
        self.assertEqual(self.call('web-push/test', {'endpoint': first['endpoint']}, two)[0], 429)
        self.assertEqual(self.call('web-push/test', {'endpoint': first['endpoint']}, one)[0], 200)
        self.assertEqual(self.call('web-push/test', {'endpoint': first['endpoint']}, one)[0], 429)
        sent = []
        with server.conn() as c:
            self.assertEqual(self.deliver(c, sent), 1)
        self.assertEqual(sent[0][0], first['endpoint'])
