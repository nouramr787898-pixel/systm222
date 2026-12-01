"""Employee insurance, performance, task approvals and attendance reminders."""
from contextlib import closing
import datetime as dt
import json
import threading

import hr


def migrate(c):
    if c.execute("SELECT 1 FROM schema_migrations WHERE version='workforce-v1'").fetchone():
        return
    for table, fields in {
        'employees': {'graduation_year':'INTEGER'},
        'companies': {'overtime_requires_request':'INTEGER NOT NULL DEFAULT 0'},
        'notifications': {'punch_day':'TEXT','punch_kind':'TEXT'},
    }.items():
        existing = {column[1] for column in c.execute('PRAGMA table_info('+table+')')}
        for name, kind in fields.items():
            if name not in existing:
                c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {kind}')
    c.execute('CREATE INDEX IF NOT EXISTS punch_notifications ON notifications(user_id,punch_day,punch_kind,id)')
    c.execute('''CREATE TABLE IF NOT EXISTS employee_insurance(
        employee_id INTEGER PRIMARY KEY REFERENCES employees(id),
        start_date TEXT NOT NULL,end_date TEXT NOT NULL,family TEXT NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS employee_evaluations(
        id INTEGER PRIMARY KEY,employee_id INTEGER NOT NULL REFERENCES employees(id),
        start_date TEXT NOT NULL,end_date TEXT NOT NULL,scores TEXT NOT NULL,
        evaluator_id INTEGER NOT NULL REFERENCES users(id),created_at TEXT NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS work_tasks(
        id INTEGER PRIMARY KEY,employee_id INTEGER NOT NULL REFERENCES employees(id),
        day TEXT NOT NULL,title TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'assigned',
        created_by INTEGER NOT NULL REFERENCES users(id),note TEXT NOT NULL DEFAULT '')''')
    c.execute('CREATE INDEX IF NOT EXISTS tasks_employee_day ON work_tasks(employee_id,day)')
    c.execute('''CREATE TABLE IF NOT EXISTS punch_reminder_settings(
        id INTEGER PRIMARY KEY CHECK(id=1),start_day TEXT NOT NULL)''')
    c.execute('INSERT OR IGNORE INTO punch_reminder_settings VALUES(1,?)',(dt.date.today().isoformat(),))
    c.execute("INSERT INTO schema_migrations VALUES('workforce-v1')")


def graduation_year(data, core):
    if 'graduation_year' not in data:
        return
    year = str(data['graduation_year'] or '').strip()
    if year and (len(year) != 4 or not year.isdecimal() or not 1900 <= int(year) <= core.TODAY().year):
        core.fail('سنة التخرج غير صالحة')
    data['graduation_year'] = int(year) if year else None


def date_range(data, core):
    start = core.normalize_date(data.get('start_date'))
    end = core.normalize_date(data.get('end_date'))
    if not start or not end or end < start:
        core.fail('أدخل تاريخ بداية ونهاية صالحين')
    return start, end


def save_insurance(c, eid, data, core):
    if data is None:
        c.execute('DELETE FROM employee_insurance WHERE employee_id=?',(eid,))
        return
    if not isinstance(data, dict):
        core.fail('بيانات التأمين غير صالحة')
    start, end = date_range(data, core)
    relatives = data.get('family', [])
    if not isinstance(relatives, list) or len(relatives) > 30:
        core.fail('بيانات الأسرة غير صالحة')
    family = []
    for relative in relatives:
        if not isinstance(relative, dict):
            core.fail('بيانات فرد الأسرة غير صالحة')
        row = {key:str(relative.get(key) or '').strip() for key in
               ('name_ar','name_en','identity_no','nationality')}
        row['birth_date'] = core.normalize_date(relative.get('birth_date'))
        if any(not value or len(value) > 200 for value in row.values()) or row['birth_date'] > core.TODAY().isoformat():
            core.fail('أكمل بيانات كل فرد من أفراد الأسرة')
        family.append(row)
    c.execute('''INSERT INTO employee_insurance VALUES(?,?,?,?)
        ON CONFLICT(employee_id) DO UPDATE SET start_date=excluded.start_date,
        end_date=excluded.end_date,family=excluded.family''',(eid,start,end,json.dumps(family,ensure_ascii=False)))


def task_blocked(c, eid, day):
    counts = c.execute("SELECT COUNT(*),COUNT(CASE WHEN status='approved' THEN 1 END) FROM work_tasks WHERE employee_id=? AND day=?",(eid,day)).fetchone()
    return counts[0] == 0 or counts[0] != counts[1]


def send_notice(c, recipients, message, core):
    c.executemany('INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)',
                  [(uid,message,core.now()) for uid in recipients])


def workday(c, e, day, core):
    return (all(not value or day >= value for value in (e['hire_date'],e['contract_start']))
            and (hr.employment_end(c,e) or '9999-12-31') >= day
            and core.business_days(e,day,day,c) and hr.coverage(c,e['id'],day) < 1)


def attendance_state(c, e, core):
    day = core.TODAY().isoformat()
    stamp = dt.datetime.now().strftime('%H:%M:%S')
    row = c.execute('SELECT check_in,check_out FROM attendance WHERE employee_id=? AND day=?',(e['id'],day)).fetchone()
    pending = [kind for kind in ('check_in','check_out') if row is None or not row[kind]]
    alerts = []
    if workday(c,e,day,core):
        for kind, time, label in [('check_in',e['work_start'],'سجّل حضورك'),('check_out',e['work_end'],'سجّل انصرافك')]:
            if kind in pending and time and stamp >= time:
                alerts.append(label)
    return {'day':day,'pending':pending,'alerts':alerts,'checkout_blocked':task_blocked(c,e['id'],day)}


def reminder_pass(c, core, current):
    rollout = c.execute('SELECT start_day FROM punch_reminder_settings WHERE id=1').fetchone()[0]
    cutoff = (current - dt.timedelta(days=2)).date()
    cooldown = (current - dt.timedelta(hours=5)).isoformat(timespec='seconds')
    employees = c.execute("""SELECT e.*,u.id AS recipient FROM employees e
        JOIN companies co ON co.id=e.company_id AND co.archived=0
        JOIN users u ON u.employee_id=e.id AND u.role='employee'
        WHERE e.archived=0""").fetchall()
    for e in employees:
        day = max(dt.date.fromisoformat(rollout),dt.date.fromisoformat(e['hire_date'] or rollout))
        while day <= cutoff:
            iso = day.isoformat()
            if workday(c,e,iso,core):
                row = c.execute('SELECT check_in,check_out FROM attendance WHERE employee_id=? AND day=?',(e['id'],iso)).fetchone()
                corrections = [json.loads(r[0]).get('correction_type','both') for r in c.execute(
                    """SELECT details FROM requests WHERE employee_id=? AND start_date=?
                    AND type='punch_fix' AND status NOT IN ('rejected','closed','cancelled')""",(e['id'],iso))]
                for kind,label in [('check_in','حضور'),('check_out','انصراف')]:
                    key = (e['recipient'],iso,kind)
                    if (row and row[kind]) or kind in corrections or 'both' in corrections:
                        c.execute('DELETE FROM notifications WHERE user_id=? AND punch_day=? AND punch_kind=?',key)
                    elif not c.execute('''SELECT 1 FROM notifications WHERE user_id=? AND punch_day=?
                         AND punch_kind=? AND created_at>?''',(*key,cooldown)).fetchone():
                        c.execute('''INSERT INTO notifications(user_id,punch_day,punch_kind,message,created_at)
                            VALUES(?,?,?,?,?)''',(*key,f'يوجد بصمة {label} مفقودة بتاريخ {iso}، نأمل تسجيل طلب تصحيح بصمة',current.isoformat(timespec='seconds')))
            day += dt.timedelta(days=1)


def clear_punch_reminders(c, eid, day, kind):
    c.execute('''DELETE FROM notifications WHERE user_id IN
        (SELECT id FROM users WHERE employee_id=?) AND punch_day=?
        AND (?='both' OR punch_kind=?)''',(eid,day,kind,kind))


def start_reminders(core):
    stop = threading.Event()

    def run():
        while not stop.is_set():
            try:
                with closing(core.conn()) as c, c:
                    c.execute('BEGIN IMMEDIATE')
                    reminder_pass(c,core,dt.datetime.now())
            except Exception:
                import logging
                logging.exception('Attendance reminder pass failed')
            stop.wait(300)

    threading.Thread(target=run,daemon=True,name='attendance-reminders').start()
    return stop


def handle(h,c,u,path,method,core):
    if path not in ('/api/insurance','/api/evaluations','/api/work-tasks','/api/attendance-state'):
        return False
    from urllib.parse import parse_qs, urlparse

    qs = parse_qs(urlparse(h.path).query)
    data = h.input() if method == 'POST' else {}
    if method == 'POST':
        c.execute('BEGIN IMMEDIATE')
    eid = int(data.get('employee_id') or qs.get('employee_id',[u['employee_id'] or 0])[0])
    e = core.user_allowed_emp(c,u,eid)
    role = u['role']
    if path == '/api/attendance-state' and method == 'GET':
        h.write(attendance_state(c,e,core))
        return True
    if path == '/api/insurance':
        if role == 'manager':
            core.fail('بيانات التأمين متاحة للموظف والإدارة فقط',403)
        if method == 'POST':
            if 'insurance' not in data:core.fail('بيانات التأمين مطلوبة')
            save_insurance(c,eid,data['insurance'],core)
            core.record(c,u,'insurance_update','employee',eid)
            c.commit()
        row = c.execute('SELECT start_date,end_date,family FROM employee_insurance WHERE employee_id=?',(eid,)).fetchone()
        h.write({**dict(row),'family':json.loads(row['family'])} if row else {})
        return True
    if path == '/api/evaluations':
        if method == 'POST':
            if role == 'employee' or eid == u['employee_id']:
                core.fail('إنشاء التقييم من صلاحيات الإدارة أو المشرف المباشر',403)
            scores = data.get('scores')
            if not isinstance(scores,list) or len(scores)!=20 or any(type(n) is not int or not 1<=n<=5 for n in scores):
                core.fail('أدخل درجة من 1 إلى 5 لكل بند')
            start,end = date_range(data,core)
            c.execute('INSERT INTO employee_evaluations(employee_id,start_date,end_date,scores,evaluator_id,created_at) VALUES(?,?,?,?,?,?)',
                      (eid,start,end,json.dumps(scores),u['id'],core.now()))
            core.record(c,u,'evaluation_create','employee',eid)
            c.commit()
        rows = c.execute('SELECT * FROM employee_evaluations WHERE employee_id=? ORDER BY end_date DESC,id DESC',(eid,))
        h.write([{**dict(row),'scores':json.loads(row['scores'])} for row in rows])
        return True
    if method == 'POST':
        action = data.get('action')
        if action == 'assign':
            if role == 'employee' or eid == u['employee_id']:
                core.fail('تعيين المهام من صلاحيات الإدارة أو المشرف المباشر',403)
            title = str(data.get('title') or '').strip()
            day = core.normalize_date(data.get('day'))
            if not title or len(title)>500 or not day or day<core.TODAY().isoformat():
                core.fail('أدخل وصف المهمة وتاريخًا صالحًا')
            if c.execute('SELECT 1 FROM attendance WHERE employee_id=? AND day=? AND check_out IS NOT NULL',(eid,day)).fetchone():
                core.fail('تم تسجيل الانصراف لهذا اليوم')
            c.execute('INSERT INTO work_tasks(employee_id,day,title,created_by) VALUES(?,?,?,?)',(eid,day,title,u['id']))
            send_notice(c,[r[0] for r in c.execute('SELECT id FROM users WHERE employee_id=?',(eid,))],f'تم تعيين مهمة: {title}',core)
        else:
            row = c.execute('SELECT * FROM work_tasks WHERE id=? AND employee_id=?',(data.get('id'),eid)).fetchone()
            if not row:
                core.fail('المهمة غير موجودة',404)
            note = str(data.get('note') or '').strip()
            if action == 'submitted' and role == 'employee' and row['status'] in ('assigned','rejected'):
                recipients = [r[0] for r in c.execute("SELECT id FROM users WHERE role='admin' OR (role='manager' AND employee_id=? AND company_id=?)",(e['manager_id'],e['company_id']))]
                send_notice(c,recipients,f"أكمل {e['name']} المهمة: {row['title']}",core)
            elif action in ('approved','rejected') and role != 'employee' and eid != u['employee_id'] and row['status']=='submitted':
                if action=='rejected' and not note:
                    core.fail('سبب الرفض مطلوب')
                label = 'اعتماد' if action=='approved' else 'رفض'
                send_notice(c,[r[0] for r in c.execute('SELECT id FROM users WHERE employee_id=?',(eid,))],f"تم {label} المهمة: {row['title']}",core)
            else:
                core.fail('لا يمكن تنفيذ هذا الإجراء على المهمة',403)
            c.execute('UPDATE work_tasks SET status=?,note=? WHERE id=?',(action,note,row['id']))
        core.record(c,u,'task_'+action,'employee',eid)
        c.commit()
    h.write([dict(row) for row in c.execute('SELECT * FROM work_tasks WHERE employee_id=? ORDER BY day DESC,id DESC',(eid,))])
    return True
