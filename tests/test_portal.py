import json
import os
import re
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from portal_store import CST, PortalStore, account_key, digest
from portal_sync import observe

try:
    import portal_notify
except ModuleNotFoundError:
    portal_notify = None

try:
    from portal import create_app
except ModuleNotFoundError as exc:
    if exc.name != 'flask':
        raise
    create_app = None

SECRET = 'test-only-secret-for-attendance-portal'
PHONE = '13000000001'
OTHER_PHONE = '13000000002'
ORIGIN = 'https://portal.example.test'


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.store = PortalStore(self.path / 'state.sqlite3')
        self.key = account_key(SECRET, PHONE)
        self.today = datetime.now(CST).date().isoformat()

    def test_scheduler_observes_only_actual_result(self):
        with patch.dict(os.environ, ATTENDANCE_PORTAL_SECRET=SECRET, ATTENDANCE_PORTAL_DB=str(self.store.path)):
            observe(PHONE, 'plan', {'type': 'START'}, {'verification_type': '304'}, self.today)
        row, = self.store.rows(self.key)
        self.assertEqual((row['status'], row['plan'], row['day']), ('face', 'plan', self.today))
        self.assertEqual(self.store.rows(account_key(SECRET, OTHER_PHONE)), [])
        self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)

    def test_one_time_token_is_atomic_and_expires(self):
        self.store.save_token('token', self.key, 'binding', int(time.time()) + 60)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.store.consume_token, ['token', 'token']))
        self.assertEqual(sum(row is not None for row in results), 1)
        self.store.save_token('expired', self.key, 'binding', int(time.time()) - 1)
        self.assertIsNone(self.store.consume_token('expired'))

    def test_challenge_is_cleared_by_new_result_and_cannot_confirm_old_snapshot(self):
        self.store.record_attempt(self.key, self.today, 'START', 'plan', 'face')
        row, = self.store.rows(self.key)
        self.assertTrue(self.store.update_challenge(row, 'challenge', 'https://example.test', 100, 'binding'))
        old, = self.store.rows(self.key)
        self.store.record_attempt(self.key, self.today, 'START', 'plan', 'face')
        self.assertFalse(self.store.transition(old, 'confirmed'))
        row, = self.store.rows(self.key)
        self.assertIsNone(row['url'])

    def test_reusable_token_can_be_used_more_than_once(self):
        self.store.save_token('reusable-token', 'account', 'binding',
                              int(time.time()) + 86400, reusable=True)
        self.assertIsNotNone(self.store.consume_token('reusable-token'))
        self.assertIsNotNone(self.store.consume_token('reusable-token'))

    def test_face_task_metadata_and_link_are_stored(self):
        meta = {
            'attendance_id': 'attendance-1',
            'certify_id': 'certify-1',
            'request_data': {'type': 'START', 'planId': 'plan'},
        }
        with patch.dict(os.environ, ATTENDANCE_PORTAL_SECRET=SECRET, ATTENDANCE_PORTAL_DB=str(self.store.path)):
            observe(PHONE, 'plan', {'type': 'START'}, {'verification_type': '304'},
                    self.today, portal_meta=meta, user_index=2)
        row, = self.store.rows(self.key)
        self.assertEqual(row['attendance_id'], 'attendance-1')
        self.assertEqual(row['certify_id'], 'certify-1')
        self.assertEqual(row['account_index'], 2)
        self.assertIn('"type": "START"', row['request_data'])
        self.assertTrue(self.store.set_face_link(
            row, 'out-register-1', 'alipays://platformapi/startapp', 100, 'viewer-binding'))
        row, = self.store.rows(self.key)
        self.assertEqual(row['challenge'], 'out-register-1')
        self.assertEqual(row['binding'], 'viewer-binding')


class NotifyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name)
        self.db = path / 'state.sqlite3'
        self.config = path / 'accounts.json'
        self.config.write_text(json.dumps([{'config': {
            'user': {'phone': '13000000003'},
            'portal': {'login_email': 'owner@example.test'},
            'smtp': {'enable': True, 'host': 'smtp.example.test', 'port': 465,
                     'username': 'mailer@example.test', 'password': 'x'},
        }}]), encoding='utf-8')
        self.captured = {}

    def test_face_notification_contains_24h_login_link(self):
        if portal_notify is None:
            self.skipTest('portal_notify unavailable')

        def fake(title, text, html, to_list=None, smtp_config=None, private=False):
            self.captured.update(title=title, text=text, html=html,
                                 to_list=to_list, private=private)
            return True

        with patch.dict(os.environ, {
            'ATTENDANCE_PORTAL_SECRET': SECRET,
            'ATTENDANCE_PORTAL_DB': str(self.db),
            'ATTENDANCE_PORTAL_CONFIG': str(self.config),
            'ATTENDANCE_PORTAL_ORIGIN': ORIGIN,
        }), patch.object(portal_notify, '_send_mail', fake):
            ok = portal_notify.notify_face_required('13000000003', 'START', '上班', '需要人脸认证')

        self.assertTrue(ok)
        self.assertEqual(self.captured['to_list'], ['owner@example.test'])
        self.assertTrue(self.captured['private'])
        self.assertIn('24 小时内有效', self.captured['text'])
        self.assertIn('不要打开工学云', self.captured['html'])
        self.assertIn('#b91c1c', self.captured['html'])
        match = re.search(r'https://portal\.example\.test/confirm#([A-Za-z0-9_-]+)',
                          self.captured['text'])
        self.assertIsNotNone(match)
        store = PortalStore(str(self.db))
        with store.connection() as db:
            row = db.execute('SELECT expires, reusable FROM login_token WHERE hash=?',
                             (digest(match.group(1)),)).fetchone()
        self.assertIsNotNone(row)
        self.assertGreater(row['expires'], int(time.time()) + 86000)
        self.assertEqual(row['reusable'], 1)


@unittest.skipUnless(create_app, 'Flask is not installed')
class PortalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name)
        self.store = PortalStore(path / 'state.sqlite3')
        self.config_path = path / 'accounts.json'
        self.config_path.write_text(json.dumps({'config': {'user': {'phone': PHONE}, 'portal': {
            'login_email': 'owner@example.test', 'provider_subject': 'owner-subject'}}}), encoding='utf-8')
        self.mail = []
        self.calls = []
        self.has_record = False
        self.day = datetime.now(CST).date().isoformat()
        self.owner = account_key(SECRET, PHONE)
        self.other = account_key(SECRET, OTHER_PHONE)
        self.store.record_attempt(self.owner, self.day, 'START', 'plan', 'face')
        self.store.record_attempt(self.other, self.day, 'END', 'other', 'face')
        self.task, = self.store.rows(self.owner)
        self.other_task, = self.store.rows(self.other)

    def start(self, subject, task):
        self.calls.append(('start', subject))
        return 'test-challenge', 'alipays://platformapi/startapp', int(time.time()) + 600

    def record(self, subject, task):
        self.calls.append(('record', subject))
        return self.has_record

    def verified(self, subject, task):
        self.calls.append(('verified', task['challenge']))
        return True

    def client(self, provider):
        app = create_app(secret=SECRET, origin=ORIGIN, config_path=self.config_path, store=self.store,
                         provider=provider, mail=lambda email, smtp, link: self.mail.append((email, link)))
        app.testing = True
        return app.test_client()

    def page(self, client, path='/'):
        return client.get(path, base_url=ORIGIN)

    def post(self, client, path, **fields):
        with client.session_transaction(base_url=ORIGIN) as session:
            csrf = session['csrf']
        return client.post(path, base_url=ORIGIN, data={'csrf': csrf, **fields}, headers={'Origin': ORIGIN})

    def login(self, client):
        self.page(client)
        unknown = self.post(client, '/login', phone=OTHER_PHONE)
        known = self.post(client, '/login', phone=PHONE)
        self.assertEqual((unknown.status_code, unknown.location), (known.status_code, known.location))
        (email, link), = self.mail
        self.assertEqual(email, 'owner@example.test')
        token = link.split('#', 1)[1]
        response = self.page(client, '/confirm')
        nonce = re.search(r'<script nonce="([^"]+)"', response.get_data(as_text=True)).group(1)
        self.assertIn(f"'nonce-{nonce}'", response.headers['Content-Security-Policy'])
        self.assertEqual(self.post(client, '/confirm', token=token).status_code, 303)
        return token

    def test_no_adapter_preserves_face_notice(self):
        client = self.client(None)
        self.login(client)
        content = self.page(client).get_data(as_text=True)
        self.assertIn('需要支付宝人脸识别', content)
        self.assertIn('请在工学云 App 内完成验证和签到', content)
        self.assertNotIn('下班卡', content)
        self.assertNotIn('开始识别', content)

    def test_provider_only_called_by_owner_post_and_record_confirms(self):
        client = self.client(self)
        token = self.login(client)
        path = f'/tasks/{self.task["id"]}'
        other = f'/tasks/{self.other_task["id"]}/start'
        self.page(client)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.post(client, other).status_code, 404)
        self.assertEqual(client.post(f'{path}/start', base_url=ORIGIN).status_code, 403)
        for _ in range(2):
            self.assertEqual(self.post(client, f'{path}/start').status_code, 303)
        self.assertEqual(self.calls, [('start', 'owner-subject')])
        self.assertIn('打开支付宝验证', self.page(client).get_data(as_text=True))
        self.assertIn('notice=verified', self.post(client, f'{path}/complete').location)
        self.assertEqual(self.store.rows(self.owner)[0]['status'], 'face')
        self.has_record = True
        self.assertEqual(self.post(client, f'{path}/complete').status_code, 303)
        self.assertEqual(self.store.rows(self.owner)[0]['status'], 'confirmed')
        self.assertEqual(self.post(client, '/confirm', token=token).status_code, 400)
