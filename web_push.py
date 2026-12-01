"""Account-scoped Web Push for installed browsers."""
import base64
import contextlib
import datetime as dt
import json
import re
import threading
import time
from urllib.parse import urlsplit

import hr
import security
import workforce_extension
import workforce

NOTICE = 'ما تسجّلت بصمة حضور بعد نهاية دوامك. راجع سجل الحضور.'
SUBJECT = 'https://systemehkam.online'


def migrate(c):
    c.execute("""CREATE TABLE IF NOT EXISTS web_notification_preferences(
        user_id INTEGER PRIMARY KEY REFERENCES users(id), requests INTEGER NOT NULL DEFAULT 1,
        attendance INTEGER NOT NULL DEFAULT 1, digest INTEGER NOT NULL DEFAULT 0,
        quiet_start INTEGER, quiet_end INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS web_notification_reminders(
        user_id INTEGER NOT NULL REFERENCES users(id), category TEXT NOT NULL,
        event_key TEXT NOT NULL, PRIMARY KEY(user_id,category,event_key))""")
    c.execute('CREATE TABLE IF NOT EXISTS web_push_identity(id INTEGER PRIMARY KEY CHECK(id=1), private_key TEXT NOT NULL)')
    c.execute("""CREATE TABLE IF NOT EXISTS web_push_devices(
        id INTEGER PRIMARY KEY, endpoint TEXT UNIQUE NOT NULL, keys_json TEXT NOT NULL,
        user_id INTEGER NOT NULL REFERENCES users(id), session_hash TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1, last_test INTEGER NOT NULL DEFAULT 0)""")
    c.execute('CREATE INDEX IF NOT EXISTS web_push_devices_user ON web_push_devices(user_id,enabled)')
    c.execute("""CREATE TABLE IF NOT EXISTS web_push_outbox(
        id INTEGER PRIMARY KEY, notification_id INTEGER NOT NULL REFERENCES notifications(id),
        device_id INTEGER NOT NULL REFERENCES web_push_devices(id), user_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt INTEGER NOT NULL DEFAULT 0, UNIQUE(notification_id,device_id))""")
    columns = {row[1] for row in c.execute('PRAGMA table_info(web_push_outbox)')}
    for column in ('attempts', 'next_attempt'):
        if column not in columns:
            c.execute(f'ALTER TABLE web_push_outbox ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0')
    c.execute('CREATE INDEX IF NOT EXISTS web_push_pending ON web_push_outbox(status,id)')
    c.execute("""CREATE TRIGGER IF NOT EXISTS web_push_device_disabled AFTER UPDATE OF enabled ON web_push_devices
        WHEN NEW.enabled=0 BEGIN
        UPDATE web_push_outbox SET status='cancelled' WHERE device_id=NEW.id AND status='pending';
    END""")
    c.execute("""CREATE TABLE IF NOT EXISTS web_push_attendance_notices(
        user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL, PRIMARY KEY(user_id,day))""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS notifications_web_push AFTER INSERT ON notifications BEGIN
        INSERT INTO web_push_outbox(notification_id,device_id,user_id)
        SELECT NEW.id,id,NEW.user_id FROM web_push_devices WHERE user_id=NEW.user_id AND enabled=1;
    END""")


def identity(c):
    from py_vapid import Vapid
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    row = c.execute('SELECT private_key FROM web_push_identity WHERE id=1').fetchone()
    if row is None:
        key = Vapid()
        key.generate_keys()
        raw = key.private_key.private_numbers().private_value.to_bytes(32, 'big')
        c.execute('INSERT OR IGNORE INTO web_push_identity VALUES(1,?)', (base64.urlsafe_b64encode(raw).decode(),))
        c.commit()
        row = c.execute('SELECT private_key FROM web_push_identity WHERE id=1').fetchone()
    key = Vapid.from_raw(row[0].encode())
    public = key.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return key, base64.urlsafe_b64encode(public).decode().rstrip('=')


def allowed_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 2048 or not re.fullmatch(r'https://[A-Za-z0-9.%_/?=&:~+-]+', endpoint):
        return False
    try:
        url = urlsplit(endpoint)
        if url.netloc != url.hostname or not url.path.strip('/'):
            return False
    except ValueError:
        return False
    host = url.hostname or ''
    return ((host == 'fcm.googleapis.com' and url.path.startswith('/fcm/send/'))
            or host == 'web.push.apple.com' or host.endswith('.push.apple.com')
            or host == 'updates.push.services.mozilla.com')


def subscription(data, core):
    endpoint, keys = data.get('endpoint'), data.get('keys')
    if not allowed_endpoint(endpoint) or not isinstance(keys, dict):
        core.fail('اشتراك الإشعارات غير صالح')
    clean = {}
    for name, size in [('p256dh', 65), ('auth', 16)]:
        value = keys.get(name)
        if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,88}', value):
            core.fail('مفتاح اشتراك الإشعارات غير صالح')
        try:
            raw = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
        except ValueError:
            core.fail('مفتاح اشتراك الإشعارات غير صالح')
        if len(raw) != size or (name == 'p256dh' and raw[0] != 4):
            core.fail('مفتاح اشتراك الإشعارات غير صالح')
        clean[name] = value
    return endpoint, json.dumps(clean, sort_keys=True)


def handle(h, c, u, path, method, core):
    if path=='/api/web-push/preferences' and method in ('GET','POST'):
        if method=='POST':
            data=h.input()
            hours=[data.get(key) for key in ('quiet_start','quiet_end')]
            if any(value is not None and (type(value) is not int or not 0<=value<=23) for value in hours) or (hours[0] is None)!=(hours[1] is None):
                core.fail('حدد بداية ونهاية ساعات الهدوء أو اتركهما فارغتين')
            c.execute("""INSERT INTO web_notification_preferences VALUES(?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET requests=excluded.requests,attendance=excluded.attendance,
                digest=excluded.digest,quiet_start=excluded.quiet_start,quiet_end=excluded.quiet_end""",
                (u['id'],data.get('requests') is True,data.get('attendance') is True,data.get('digest') is True,*hours))
            c.commit()
        row=c.execute('SELECT requests,attendance,digest,quiet_start,quiet_end FROM web_notification_preferences WHERE user_id=?',(u['id'],)).fetchone()
        h.write(dict(row) if row else {'requests':1,'attendance':1,'digest':0,'quiet_start':None,'quiet_end':None})
        return True
    if path == '/api/web-push/key' and method == 'GET':
        h.write({'public_key': identity(c)[1]})
        return True
    if path not in ('/api/web-push/subscribe', '/api/web-push/test') or method != 'POST':
        return False
    data = h.input()
    session = security.digest(security.request_token(h, core))
    if path.endswith('/subscribe'):
        endpoint, keys = subscription(data, core)
        c.execute('BEGIN IMMEDIATE')
        old = c.execute('SELECT * FROM web_push_devices WHERE endpoint=?', (endpoint,)).fetchone()
        if old and (old['user_id'] != u['id'] or old['keys_json'] != keys):
            c.execute("UPDATE web_push_outbox SET status='cancelled' WHERE device_id=? AND status='pending'", (old['id'],))
        c.execute("""INSERT INTO web_push_devices(endpoint,keys_json,user_id,session_hash) VALUES(?,?,?,?)
            ON CONFLICT(endpoint) DO UPDATE SET keys_json=excluded.keys_json,user_id=excluded.user_id,
            session_hash=excluded.session_hash,enabled=1""", (endpoint, keys, u['id'], session))
    else:
        stamp = int(time.time())
        updated = c.execute("""UPDATE web_push_devices SET last_test=? WHERE endpoint=? AND user_id=?
            AND enabled=1 AND session_hash=? AND last_test<?""", (stamp, data.get('endpoint') if isinstance(data.get('endpoint'), str) else '', u['id'], session, stamp - 60))
        if not updated.rowcount:
            core.fail('فعّل إشعارات هالجهاز أو انتظر دقيقة قبل إعادة التجربة', 429)
        notice = c.execute("INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)",
                           (u['id'], 'هذي رسالة تجريبية من إحكام المسار.', core.now())).lastrowid
        c.execute("DELETE FROM push_outbox WHERE notification_id=?", (notice,))
        c.execute("""DELETE FROM web_push_outbox WHERE notification_id=? AND device_id NOT IN
            (SELECT id FROM web_push_devices WHERE endpoint=?)""", (notice, data['endpoint']))
    c.commit()
    h.write({'ok': True})
    return True


def attendance_notices(c, core, at=None):
    at = at or dt.datetime.now(dt.timezone.utc)
    employees = c.execute("""SELECT e.*, u.id AS notice_user FROM users u
        JOIN employees e ON e.id=u.employee_id AND e.company_id=u.company_id
        JOIN companies co ON co.id=e.company_id
        WHERE u.disabled=0 AND u.role IN ('employee','manager') AND e.archived=0 AND co.archived=0
        AND EXISTS (SELECT 1 FROM web_push_devices d WHERE d.user_id=u.id AND d.enabled=1)""").fetchall()
    for e in employees:
        local = at.astimezone(workforce.zone(c, e['company_id']))
        for date in (local.date() - dt.timedelta(days=1), local.date()):
            day = date.isoformat()
            if c.execute('SELECT 1 FROM web_push_attendance_notices WHERE user_id=? AND day=?', (e['notice_user'], day)).fetchone():
                continue
            terms = workforce.terms_at(c, e, day)
            if not terms['work_start'] or not terms['work_end']:
                continue
            start, end = map(dt.time.fromisoformat, (terms['work_start'], terms['work_end']))
            end_date = date + dt.timedelta(days=end <= start)
            shift_end = dt.datetime.combine(end_date, end, local.tzinfo)
            if not dt.timedelta(minutes=15) <= local - shift_end <= dt.timedelta(hours=12):
                continue
            rows = hr.scan_absences(c, e, day, day, core, through=date)
            if not rows or rows[0]['status'] != 'pending':
                continue
            created = c.execute('INSERT OR IGNORE INTO web_push_attendance_notices VALUES(?,?)', (e['notice_user'], day))
            if created.rowcount:
                c.execute('INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)',
                          (e['notice_user'], NOTICE + ' · ' + day, core.now()))
            c.commit()


def payload(row):
    message = row['message']
    body = 'عندك تحديث جديد. افتح إحكام المسار وشوف التفاصيل.'
    phrases = (
        ('تم تسجيل طلب جديد', 'تسجّل طلب جديد.'),
        ('تم تحديث الطلب: موافقة المشرف بانتظار الإدارة', 'المشرف وافق على الطلب، وباقي اعتماد الإدارة.'),
        ('تم تحديث الطلب: موافقة', 'تم اعتماد الطلب.'),
        ('تم تحديث الطلب: رفض الموظف', 'الموظف رفض الطلب.'),
        ('تم تحديث الطلب: رفض', 'تم رفض الطلب.'),
        ('تم تحديث الطلب: إلغاء', 'تم إلغاء الطلب.'),
        ('تم تحديث الطلب: مراجعة', 'الطلب صار تحت المراجعة.'),
        ('تم تحديث الطلب: إغلاق', 'تم إغلاق الطلب.'),
        ('تم تحديث الطلب: قبول', 'تم قبول الطلب.'),
        ('تم تسجيل الحضور', 'تسجّلت بصمة حضورك.'),
        ('تم تسجيل الانصراف', 'تسجّلت بصمة انصرافك.'),
        ('تم اعتماد الغياب', 'تم اعتماد الغياب. راجع سجل الحضور.'),
        ('تم قبول عذر الغياب', 'تم قبول عذر الغياب.'),
        (NOTICE, NOTICE),
        ('هذي رسالة تجريبية', 'إشعارات إحكام المسار شغّالة على جهازك.'),
    )
    if message.startswith(('عندك ','تذكير:')):body=message
    for prefix, text in phrases:
        if message.startswith(prefix):
            body = text
            break
    return {'title': 'إحكام المسار', 'body': body, 'id': row['notification_id'], 'request_id': row['request_id']}


def reminder_notices(c, core, now=None):
    from ui_workflows import action_items
    from zoneinfo import ZoneInfo

    local=(now or dt.datetime.now(dt.timezone.utc)).astimezone(ZoneInfo('Asia/Riyadh'))
    users=c.execute("""SELECT u.* FROM users u WHERE u.disabled=0 AND u.role IN ('admin','manager')
        AND EXISTS(SELECT 1 FROM web_push_devices d WHERE d.user_id=u.id AND d.enabled=1)""").fetchall()
    for u in users:
        preferences=c.execute('SELECT requests,digest FROM web_notification_preferences WHERE user_id=?',(u['id'],)).fetchone()
        if preferences and not preferences['requests']:continue
        items=action_items(c,u,core)
        if preferences and preferences['digest'] and local.hour>=9 and items:
            key=local.date().isoformat()
            if c.execute("INSERT OR IGNORE INTO web_notification_reminders VALUES(?,'digest',?)",(u['id'],key)).rowcount:
                c.execute('INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)',
                          (u['id'],f"عندك {len(items)} طلبات تنتظر مراجعتك",core.now()))
        for row in items:
            progress=row['progress']
            if (progress['stage_elapsed_seconds'] or 0)<48*3600:continue
            key=f"{row['id']}:{progress['stage_started_at']}"
            if c.execute("INSERT OR IGNORE INTO web_notification_reminders VALUES(?,'overdue',?)",(u['id'],key)).rowcount:
                c.execute('INSERT INTO notifications(user_id,request_id,message,created_at) VALUES(?,?,?,?)',
                          (u['id'],row['id'],'تذكير: الطلب ينتظر قرارك من أكثر من 48 ساعة',core.now()))
        c.commit()


def notification_preference(c,row):
    from zoneinfo import ZoneInfo
    pref=c.execute('SELECT * FROM web_notification_preferences WHERE user_id=?',(row['user_id'],)).fetchone()
    if not pref:return 'send'
    message=row['message']
    if message.startswith('هذي رسالة تجريبية'):return 'send'
    request_notice=bool(row['request_id']) or message.startswith('عندك ')
    attendance_notice=message.startswith(('تم تسجيل الحضور','تم تسجيل الانصراف','تم اعتماد الغياب','تم قبول عذر الغياب','يوجد بصمة ',NOTICE))
    if (request_notice and not pref['requests']) or (attendance_notice and not pref['attendance']):return 'cancel'
    if row['request_type'] in ('sick_leave','punch_fix'):return 'send'
    if pref['digest'] and row['recipient_role'] in ('manager','admin') and message.startswith('تم تسجيل طلب جديد'):return 'cancel'
    start,end=pref['quiet_start'],pref['quiet_end']
    hour=dt.datetime.now(ZoneInfo('Asia/Riyadh')).hour
    if start is not None and start!=end and (start<=hour<end if start<end else hour>=start or hour<end):return 'defer'
    return 'send'


def deliver(c, sender=None, core=None):
    rows = c.execute("""SELECT q.*, d.endpoint,d.keys_json, n.message,n.request_id,r.type request_type,r.status request_status,u.role recipient_role FROM web_push_outbox q
        JOIN web_push_devices d ON d.id=q.device_id JOIN notifications n ON n.id=q.notification_id
        JOIN users u ON u.id=q.user_id LEFT JOIN requests r ON r.id=n.request_id
        WHERE q.status='pending' AND q.next_attempt<=? ORDER BY q.id LIMIT 50""", (int(time.time()),)).fetchall()
    if not rows:
        return 0
    if sender is None:
        key, _ = identity(c)
        sender = lambda info, data: send(info, data, key)
    sent = 0
    for row in rows:
        stale_reminder=row['message'].startswith('تذكير:') and row['request_status'] not in ('new','review')
        if core and not stale_reminder and row['message'].startswith('تذكير:'):
            from ui_workflows import action_items
            recipient=c.execute('SELECT * FROM users WHERE id=?',(row['user_id'],)).fetchone()
            stale_reminder=not recipient or not any(item['id']==row['request_id'] for item in action_items(c,recipient,core))
        preference='cancel' if stale_reminder else notification_preference(c,row)
        if preference!='send':
            if preference=='cancel':c.execute("UPDATE web_push_outbox SET status='cancelled' WHERE id=? AND status='pending'",(row['id'],))
            else:c.execute("UPDATE web_push_outbox SET next_attempt=? WHERE id=? AND status='pending'",(int(time.time())+900,row['id']))
            c.commit()
            continue
        endpoint = row['endpoint']
        claim = c.execute("""UPDATE web_push_outbox SET status='sending',attempts=attempts+1 WHERE id=? AND status='pending'
            AND EXISTS (SELECT 1 FROM web_push_devices d JOIN users u ON u.id=d.user_id
                LEFT JOIN employees e ON e.id=u.employee_id AND e.company_id=u.company_id
                LEFT JOIN companies co ON co.id=e.company_id
                WHERE d.id=web_push_outbox.device_id AND d.user_id=web_push_outbox.user_id AND d.endpoint=? AND d.keys_json=?
                AND d.enabled=1 AND u.disabled=0 AND (u.role='admin' OR (e.archived=0 AND co.archived=0)))
            AND EXISTS (SELECT 1 FROM notifications n WHERE n.id=web_push_outbox.notification_id AND n.read_at IS NULL
                AND julianday('now')-julianday(n.created_at)<1)""", (row['id'], endpoint, row['keys_json']))
        if not claim.rowcount or not allowed_endpoint(endpoint):
            c.execute("UPDATE web_push_outbox SET status='cancelled' WHERE id=? AND status IN ('pending','sending') AND status=?", (row['id'], 'sending' if claim.rowcount else 'pending'))
            c.commit()
            continue
        c.commit()
        try:
            status = sender({'endpoint': endpoint, 'keys': json.loads(row['keys_json'])}, payload(row))
        except Exception:
            status = 0
        if status in (429, 503) and row['attempts'] < 3:
            c.execute("UPDATE web_push_outbox SET status='pending',next_attempt=? WHERE id=? AND status='sending'",
                      (int(time.time()) + 30 * 4 ** row['attempts'], row['id']))
            c.commit()
            continue
        state = 'sent' if 200 <= status <= 202 else 'invalid_device' if status in (404, 410) else 'needs_review'
        if state == 'invalid_device':
            c.execute('UPDATE web_push_devices SET enabled=0 WHERE id=? AND user_id=? AND endpoint=? AND keys_json=?',
                      (row['device_id'], row['user_id'], endpoint, row['keys_json']))
        c.execute('UPDATE web_push_outbox SET status=? WHERE id=?', (state, row['id']))
        c.commit()
        sent += state == 'sent'
    return sent


def send(info, data, key):
    from pywebpush import WebPushException, webpush
    from requests import Session

    class PushSession(Session):
        def post(self, url, *args, **kwargs):
            return super().post(url, *args, **kwargs, allow_redirects=False)

    with PushSession() as session:
        try:
            response = webpush(info, json.dumps(data, ensure_ascii=False), vapid_private_key=key,
                               vapid_claims={'sub': SUBJECT}, ttl=3600, timeout=8, requests_session=session)
        except WebPushException as error:
            return error.response.status_code if error.response is not None else 0
        return response.status_code


def start_background(connect, core):
    def loop():
        next_attendance_scan = 0
        while True:
            try:
                with contextlib.closing(connect()) as c:
                    if time.monotonic() >= next_attendance_scan:
                        next_attendance_scan = time.monotonic() + 60
                        attendance_notices(c, core)
                        reminder_notices(c, core)
                        with c:
                            c.execute("BEGIN IMMEDIATE")
                            workforce_extension.reminder_pass(c, core, dt.datetime.now(dt.timezone.utc))
                    deliver(c, core=core)
            except Exception:
                print('WEB PUSH: worker check failed', flush=True)
            time.sleep(10)
    threading.Thread(target=loop, name='web-push', daemon=True).start()
