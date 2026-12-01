"""Scoped insurance records and attendance/overtime extensions."""
import datetime as dt
import json
from urllib.parse import parse_qs, urlparse

import hr
import workforce
import permissions

VERSION="workforce-attendance-v1"


def migrate(c):
    for table, columns in {
        'employees': {'graduation_year':'INTEGER'},
        'companies': {'overtime_requires_request':'INTEGER NOT NULL DEFAULT 0'},
        'notifications': {'punch_day':'TEXT','punch_kind':'TEXT'},
    }.items():
        existing = {row[1] for row in c.execute('PRAGMA table_info('+table+')')}
        for name, kind in columns.items():
            if name not in existing:
                c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {kind}')
    c.execute('CREATE INDEX IF NOT EXISTS punch_notification_period ON notifications(user_id,punch_day,punch_kind,created_at)')
    c.execute("""CREATE TABLE IF NOT EXISTS employee_insurance(
        employee_id INTEGER PRIMARY KEY REFERENCES employees(id),
        start_date TEXT NOT NULL,end_date TEXT NOT NULL,family TEXT NOT NULL)""")
    c.execute('CREATE TABLE IF NOT EXISTS punch_reminder_settings(id INTEGER PRIMARY KEY CHECK(id=1),start_day TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO punch_reminder_settings VALUES(1,?)',(dt.date.today().isoformat(),))
    c.execute('INSERT OR IGNORE INTO schema_migrations VALUES(?)',(VERSION,))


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


def clear_punch_reminders(c, eid, day, kind):
    match = """SELECT id FROM notifications WHERE user_id IN
        (SELECT id FROM users WHERE employee_id=?) AND punch_day=?
        AND (?='both' OR punch_kind=?)"""
    args = (eid,day,kind,kind)
    for table in ('web_push_outbox','push_outbox'):
        c.execute(f'DELETE FROM {table} WHERE notification_id IN ({match})',args)
    c.execute(f'DELETE FROM notifications WHERE id IN ({match})',args)


def handle(h,c,u,path,method,core):
    if path not in ('/api/employee-insurance','/api/attendance-state'):
        return False
    args = parse_qs(urlparse(h.path).query)
    if path == '/api/attendance-state':
        if method != 'GET' or u['role']!='employee':core.fail('غير مصرح',403)
        e = core.user_allowed_emp(c,u,u['employee_id'])
        h.write(attendance_state(c,e,core))
        return True
    if u['role']!='employee' and (u['role']!='admin' or permissions.profile(c,u) not in ('owner','hr')):
        core.fail('بيانات التأمين خاصة بالموظف والإدارة المختصة',403)
    if method not in ('GET','POST'):core.fail('طريقة غير مسموحة',405)
    eid = int(args.get('employee_id',[u['employee_id'] or 0])[0])
    if method=='POST':c.execute('BEGIN IMMEDIATE')
    core.user_allowed_emp(c,u,eid)
    if method=='POST':
        data = h.input()
        if 'insurance' not in data:core.fail('بيانات التأمين مطلوبة')
        save_insurance(c,eid,data['insurance'],core)
        core.record(c,u,'insurance_update','employee',eid)
        c.commit()
    row = c.execute('SELECT start_date,end_date,family FROM employee_insurance WHERE employee_id=?',(eid,)).fetchone()
    h.write({**dict(row),'family':json.loads(row['family'])} if row else {})
    return True


def shift(c,e,date):
    terms=workforce.terms_at(c,e,date.isoformat())
    zone=workforce.zone(c,e['company_id'])
    start,end=map(dt.time.fromisoformat,(terms['work_start'],terms['work_end']))
    return (dt.datetime.combine(date,start,zone),
            dt.datetime.combine(date+dt.timedelta(days=end<=start),end,zone))


def workday(c,e,day,core):
    return (all(not value or day>=value for value in (e['hire_date'],e['contract_start']))
            and (hr.employment_end(c,e) or '9999-12-31')>=day and core.business_days(e,day,day,c)
            and hr.coverage(c,e['id'],day)<1)


def attendance_state(c,e,core):
    local=dt.datetime.now(workforce.zone(c,e['company_id']))
    date=local.date()
    yesterday=date-dt.timedelta(days=1)
    previous=c.execute('SELECT * FROM attendance WHERE employee_id=? AND day=? AND check_in IS NOT NULL AND check_out IS NULL',(e['id'],yesterday.isoformat())).fetchone()
    if previous:
        start,end=shift(c,e,yesterday)
        if start.date()!=end.date() and local.time()<start.time():date=yesterday
    day=date.isoformat()
    row=c.execute('SELECT check_in,check_out FROM attendance WHERE employee_id=? AND day=?',(e['id'],day)).fetchone()
    start,end=shift(c,e,date)
    pending=[kind for kind in ('check_in','check_out') if not row or not row[kind]]
    alerts=[]
    if workday(c,e,day,core):
        if 'check_in' in pending and local>=start:alerts.append('سجّل حضورك')
        if 'check_out' in pending and local>=end:alerts.append('سجّل انصرافك')
    action=('check_out' if row and row['check_in'] else 'check_in')
    blocked=action=='check_out' and bool(core.requested_batch.checkout_issue(c,e['id'],day))
    return {'day':day,'action':action if action in pending else None,'alerts':alerts,'blocked':blocked}


def reminder_pass(c,core,current):
    rollout=dt.date.fromisoformat(c.execute('SELECT start_day FROM punch_reminder_settings WHERE id=1').fetchone()[0])
    cooldown=(current-dt.timedelta(hours=5)).isoformat(timespec='seconds')
    employees=c.execute("""SELECT e.*,u.id recipient FROM employees e
        JOIN companies co ON co.id=e.company_id AND co.archived=0
        JOIN users u ON u.employee_id=e.id AND u.company_id=e.company_id AND u.role='employee' AND u.disabled=0
        WHERE e.archived=0""").fetchall()
    for e in employees:
        local=current.astimezone(workforce.zone(c,e['company_id']))
        date=max(rollout,dt.date.fromisoformat(e['contract_start'] or rollout.isoformat()))
        cutoff=local.date()-dt.timedelta(days=2)
        while date<=cutoff:
            day=date.isoformat()
            if workday(c,e,day,core):
                rows=c.execute('SELECT check_in,check_out FROM attendance WHERE employee_id=? AND day=?',(e['id'],day)).fetchone()
                corrections={json.loads(r[0]).get('correction_type','both') for r in c.execute(
                    "SELECT details FROM requests WHERE employee_id=? AND start_date=? AND type='punch_fix' AND status IN ('new','review','approved')",(e['id'],day))}
                for kind,label in (('check_in','حضور'),('check_out','انصراف')):
                    key=(e['recipient'],day,kind)
                    if (rows and rows[kind]) or kind in corrections or 'both' in corrections:
                        clear_punch_reminders(c,e['id'],day,kind)
                    elif not c.execute('SELECT 1 FROM notifications WHERE user_id=? AND punch_day=? AND punch_kind=? AND created_at>?',(*key,cooldown)).fetchone():
                        c.execute('INSERT INTO notifications(user_id,punch_day,punch_kind,message,created_at) VALUES(?,?,?,?,?)',
                                  (*key,f'يوجد بصمة {label} مفقودة بتاريخ {day}، نأمل تسجيل طلب تصحيح بصمة',current.isoformat(timespec='seconds')))
            date+=dt.timedelta(days=1)


def overtime_details(c,e,start,end,data,core):
    if not c.execute('SELECT overtime_requires_request FROM companies WHERE id=?',(e['company_id'],)).fetchone()[0]:
        core.fail('الشركة لا تستخدم طلب اعتماد الساعات الإضافية')
    if not start or (end and start!=end):core.fail('حدد تاريخًا واحدًا للساعات الإضافية')
    minutes=int(str(data.get('overtime_minutes',0)))
    if not 1<=minutes<=1440:core.fail('أدخل عدد دقائق بين 1 و1440')
    if c.execute("SELECT 1 FROM requests WHERE employee_id=? AND start_date=? AND type='overtime' AND status IN ('new','review','approved')",(e['id'],start)).fetchone():
        core.fail('يوجد طلب ساعات إضافية لهذا التاريخ')
    return minutes


def overtime_rows(c,eid):
    rows=[dict(row) for row in c.execute('SELECT * FROM overtime_reviews WHERE employee_id=?',(eid,))]
    for request in c.execute("SELECT id,start_date,details,status,decision_note FROM requests WHERE employee_id=? AND type='overtime' AND status IN ('approved','rejected')",(eid,)):
        rows.append({'day':request['start_date'],'minutes':json.loads(request['details'])['overtime_minutes'],
                     'status':request['status'],'note':request['decision_note'],'request_id':request['id']})
    return sorted(rows,key=lambda row:row['day'],reverse=True)
