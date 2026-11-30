"""Focused HR screens: pending actions, daily attendance and supervisor accounts.

These routes do not initialize databases, send messages, or change payroll policy.
"""
import datetime as dt
import re
import permissions
import security
import workforce

TYPE_NAMES = {'annual_leave':'إجازة سنوية','sick_leave':'إجازة مرضية','unpaid_leave':'إجازة غير مدفوعة','advance':'سلفة','permission':'استئذان','punch_fix':'تصحيح حضور وانصراف','termination':'إنهاء تعاقد','delegation':'انتداب','hr_contact':'تواصل مع الموارد البشرية','investigation':'تحقيق','open':'طلب'}


def request_progress(c,row,core):
    e=c.execute('SELECT * FROM employees WHERE id=?',(row['employee_id'],)).fetchone()
    mode=c.execute('SELECT approval_mode FROM companies WHERE id=?',(row['company_id'],)).fetchone()[0]
    decisions=[dict(d) for d in c.execute('SELECT status,decided_at,username FROM request_decisions WHERE request_id=? ORDER BY id',(row['id'],))]
    final=row['status'] not in ('new','review')
    sensitive=row['type'] in ('advance','sick_leave','termination','investigation','hr_contact')
    reviewed=any(d['status']=='manager_approved' for d in decisions)
    role='none' if final else 'employee' if row['type']=='delegation' else 'admin' if sensitive or mode=='admin_only' or (mode=='supervisor_then_admin' and (reviewed or not e['manager_id'])) else 'manager' if mode=='supervisor_then_admin' else 'manager_or_admin'
    label={'none':'لا إجراء معلق','employee':'الموظف المعني','admin':'الإدارة المختصة','manager':'المشرف المباشر','manager_or_admin':'المشرف المباشر أو الإدارة المختصة'}[role]
    if role in ('manager','manager_or_admin') and e['manager_id']:
        manager=c.execute('SELECT name FROM employees WHERE id=?',(e['manager_id'],)).fetchone()
        if manager:label=manager[0]+(' أو الإدارة المختصة' if role=='manager_or_admin' else ' · المشرف المباشر')
    def parse(value):
        try:
            stamp=dt.datetime.fromisoformat(value)
            return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)
        except (ValueError,TypeError):return None
    now=dt.datetime.now(dt.timezone.utc);previous=parse(row['created_at']);stages=[]
    for d in decisions:
        stamp=parse(d['decided_at']);seconds=max(0,int((stamp-previous).total_seconds())) if stamp and previous else None
        stages.append({**d,'elapsed_seconds':seconds});previous=stamp or previous
    return {'next_role':role,'responsible':label,'stage_started_at':previous.isoformat() if previous else None,'stage_elapsed_seconds':max(0,int((now-previous).total_seconds())) if previous and not final else None,'stages':stages,'delay_threshold_seconds':None,'delay_policy_note':'لم تُحدد مهلة معتمدة لهذه المرحلة؛ المعروض زمن انتظار فعلي فقط'}


def action_items(c,u,core):
    if permissions.profile(c,u)=='auditor':return []
    rows=core.visible_requests(c,u,False)
    result=[]
    for row in rows:
        if row['status'] not in ('new','review'):continue
        if u['role']!='employee' and (row['employee_id']==u['employee_id'] or row['type']=='delegation'):continue
        if u['role']=='manager' and row['approval_mode']=='supervisor_then_admin' and c.execute("SELECT 1 FROM request_decisions d JOIN employees e ON e.id=? JOIN users actor ON actor.id=d.user_id WHERE d.request_id=? AND d.status='manager_approved' AND COALESCE(d.effective_manager_id,actor.employee_id)=e.manager_id",(row['employee_id'],row['id'])).fetchone():continue
        progress=request_progress(c,row,core)
        profile=permissions.profile(c,u)
        if profile=='hr' and row['type']=='advance':continue
        if profile=='payroll' and row['type']!='advance':continue
        if u['role']=='manager' and progress['next_role'] not in ('manager','manager_or_admin'):continue
        if u['role']=='admin' and progress['next_role'] in ('manager','employee'):continue
        result.append({'progress':progress,'id':row['id'],'company_id':row['company_id'],'employee_id':row['employee_id'],'employee_name':row['employee_name'],'employee_no':row['employee_no'],'type':row['type'],'status':row['status'],'created_at':row['created_at'],'message':row['employee_name']+' طلب '+TYPE_NAMES.get(row['type'],'طلب')})
    return result


def attendance_calendar(c,e,start,end,core,clock=None):
    a=dt.date.fromisoformat(start);b=dt.date.fromisoformat(end)
    if b<a or (b-a).days>366:core.fail('اختر فترة صحيحة لا تتجاوز سنة')
    clock=clock or dt.datetime.now(workforce.zone(c,e['company_id']))
    today=clock.date();b=min(b,today)
    raw={r['day']:dict(r) for r in c.execute('SELECT * FROM attendance WHERE employee_id=? AND day BETWEEN ? AND ?',(e['id'],str(a),str(b)))}
    decisions={r['day']:dict(r) for r in c.execute('SELECT * FROM absences WHERE employee_id=? AND day BETWEEN ? AND ?',(e['id'],str(a),str(b)))}
    reviewable={r['day'] for r in core.hr.scan_absences(c,e,str(a),str(b),core) if r['status']=='pending'} if b>=a else set()
    names=('الاثنين','الثلاثاء','الأربعاء','الخميس','الجمعة','السبت','الأحد');result=[]
    service_end=core.hr.employment_end(c,e)
    for offset in range(max(0,(b-a).days+1)):
        day=a+dt.timedelta(days=offset);iso=day.isoformat();terms=workforce.terms_at(c,e,iso);entry=raw.get(iso);decision=decisions.get(iso)
        item={'employee_id':e['id'],'employee_name':e['name'],'day':iso,'weekday':names[day.weekday()],'check_in':entry['check_in'] if entry else None,'check_out':entry['check_out'] if entry else None,'can_review':False}
        if entry and entry['check_in']:status='present'
        elif (terms['hire_date'] and iso<terms['hire_date']) or (service_end and iso>service_end):status='outside_service'
        elif terms['contract_start'] and iso<terms['contract_start'] and not c.execute('SELECT 1 FROM contracts WHERE employee_id=? AND start_date<=? AND end_date>=?',(e['id'],iso,iso)).fetchone():status='outside_service'
        elif day.weekday() not in {int(x) for x in terms['workweek'].split(',')}:status='rest'
        elif core.hr.holiday(c,terms,iso):status='holiday'
        elif core.hr.coverage(c,e['id'],iso)>=1:status='leave'
        elif decision and decision['status']=='excused':status='excused'
        elif entry and entry['check_out']:status='incomplete'
        else:
            finish=dt.datetime.combine(day,dt.time.fromisoformat(terms['work_end']),tzinfo=clock.tzinfo)
            if terms['work_end']<=terms['work_start']:finish+=dt.timedelta(days=1)
            status='awaiting' if clock<finish else 'absent'
            item['can_review']=status=='absent' and iso in reviewable
            if decision and decision['status']=='approved':status='approved_absence';item['can_review']=False
        item['duration_seconds']=workforce.attendance_metrics(c,e,entry)['duration_seconds'] if entry else 0
        item['status']=status;result.append(item)
    return result


def handle(h,c,u,path,method,core):
    from urllib.parse import parse_qs,urlparse
    q=parse_qs(urlparse(h.path).query)
    def reply(data,status=200):h.write(data,status);return True
    if path=='/api/team-leave' and method=='GET':
        if permissions.profile(c,u) not in ('owner','hr','manager'):core.fail('غير مصرح',403)
        start=core.normalize_date(q.get('from',[''])[0]);end=core.normalize_date(q.get('to',[''])[0])
        if not start or not end or end<start:core.fail('حدد فترة صحيحة')
        company_id=int(q.get('company_id',[u['company_id'] or 0])[0])
        permissions.company(c,u,company_id,core)
        rows=[]
        for e in core.visible_employees(c,u):
            if e['company_id']!=company_id or e['archived']:continue
            rows.extend({'employee_name':e['name'],**dict(row)} for row in c.execute("""SELECT start_date,end_date FROM requests
                WHERE employee_id=? AND company_id=? AND start_date<=? AND end_date>=? AND
                ((status='approved' AND type IN ('annual_leave','sick_leave','unpaid_leave'))
                  OR (status='accepted' AND type='delegation')) ORDER BY start_date""",(e['id'],company_id,end,start)))
        return reply(rows)
    if path=='/api/month-review' and method=='GET':
        if permissions.profile(c,u) not in ('owner','hr'):core.fail('مراجعة الشهر للإدارة',403)
        raw=q.get('month',[''])[0]
        if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])',raw) or raw.startswith('0000'):core.fail('اختر شهرًا صالحًا')
        first,last=core.payroll.bounds(raw)
        company_id=int(q.get('company_id',[0])[0])
        permissions.company(c,u,company_id,core)
        rows=[]
        for employee_row in core.visible_employees(c,u):
            if employee_row['company_id']!=company_id:continue
            eid=employee_row['id']
            e=c.execute('SELECT * FROM employees WHERE id=?',(eid,)).fetchone()
            calendar=attendance_calendar(c,e,str(first),str(last),core)
            absences={r['day']:r for r in c.execute('SELECT day,status,salary_deduction FROM absences WHERE employee_id=? AND day BETWEEN ? AND ?',(eid,str(first),str(last)))}
            sick=list(c.execute("SELECT id,start_date,end_date,status FROM requests WHERE employee_id=? AND company_id=? AND type='sick_leave' AND status IN ('new','review','approved') AND start_date<=? AND end_date>=?",(eid,company_id,str(last),str(first))))
            for day in calendar:
                iso=day['day'];medical=[r for r in sick if r['start_date']<=iso<=r['end_date']]
                absent=absences.get(iso)
                if day['status'] not in ('absent','approved_absence','incomplete') and not (day['check_in'] and not day['check_out'] and iso<core.TODAY().isoformat()) and not medical:continue
                charge=absent['salary_deduction'] if absent and absent['status']=='approved' else 0
                rows.append({**day,'employee_name':e['name'],'missing_checkout':bool(day['check_in'] and not day['check_out'] and iso<core.TODAY().isoformat()),'medical':[dict(r) for r in medical],
                    'absence_charge':charge if permissions.profile(c,u)=='owner' else None})
        return reply(rows)
    if path=='/api/notification-delivery' and method=='GET':
        if permissions.profile(c,u)!='owner':core.fail('سجل الإرسال للإدارة العامة فقط',403)
        rid=int(q.get('request_id',[0])[0])
        request=c.execute('SELECT * FROM requests WHERE id=?',(rid,)).fetchone()
        if not request:core.fail('الطلب غير موجود',404)
        core.request_access(c,u,request)
        rows=[]
        for n in c.execute("SELECT n.id,n.created_at,n.read_at,u.display_name,u.username FROM notifications n JOIN users u ON u.id=n.user_id WHERE n.request_id=? ORDER BY n.id DESC",(rid,)):
            delivery=[dict(r) for r in c.execute("SELECT 'web' channel,status FROM web_push_outbox WHERE notification_id=? UNION ALL SELECT 'mobile',status FROM push_outbox WHERE notification_id=?",(n['id'],n['id']))]
            rows.append({**dict(n),'delivery':delivery})
        return reply(rows)
    if path=='/api/leave/evidence' and method=='GET':
        eid=int(q.get('employee_id',[u['employee_id'] or 0])[0]);e=core.user_allowed_emp(c,u,eid)
        if u['role']=='manager' and eid!=u['employee_id']:core.fail('تفاصيل الرصيد للموظف والإدارة',403)
        balance=core.leave(c,e);cid=balance['contract_id']
        annual=[dict(r) for r in c.execute("SELECT id,start_date,end_date,days,status FROM requests WHERE employee_id=? AND contract_id IS ? AND type='annual_leave' AND status='approved' ORDER BY id",(eid,cid))]
        absences=[dict(r) for r in c.execute("SELECT id,day,leave_days FROM absences WHERE employee_id=? AND contract_id IS ? AND status='approved' ORDER BY day",(eid,cid))]
        settlements=[dict(r) for r in c.execute('SELECT id,days FROM settlements WHERE employee_id=? AND contract_id IS ? ORDER BY id',(eid,cid))]
        movements=[{'kind':'opening','date':None,'delta':e['carryover']}]
        movements.extend({'kind':'accrual','date':r['date'],'delta':r['days']} for r in balance['monthly_history'])
        movements.extend({'kind':'annual','date':r['decided_at'] or r['created_at'],'delta':-r['days'],'request_id':r['id']} for r in c.execute("""SELECT r.id,r.days,r.created_at,
            (SELECT MAX(decided_at) FROM request_decisions WHERE request_id=r.id AND status='approved') decided_at
            FROM requests r WHERE employee_id=? AND contract_id IS ? AND type='annual_leave' AND status='approved'""",(eid,cid)))
        movements.extend({'kind':'absence','date':r['decided_at'] or r['day'],'delta':-r['leave_days']} for r in c.execute("SELECT day,decided_at,leave_days FROM absences WHERE employee_id=? AND contract_id IS ? AND status='approved'",(eid,cid)))
        movements.extend({'kind':'settlement','date':r['created_at'],'delta':-r['days'],'request_id':r['request_id']} for r in c.execute('SELECT created_at,days,request_id FROM settlements WHERE employee_id=? AND contract_id IS ?',(eid,cid)))
        movements.sort(key=lambda row:row['date'] or '')
        running=0
        for row in movements:
            row['before']=running
            running=round(running+row['delta'],4)
            row['after']=running
        return reply({'balance':balance,'movements':movements,'opening_recorded':e['carryover'],'opening_provenance':'قيمة افتتاحية مسجلة؛ لا يثبت النظام مصدرًا أقدم غير موثق','approved_leave':annual,'approved_absences':absences,'settlements':settlements,'automatic_changes':False})
    if path=='/api/data-quality' and method=='GET':
        if permissions.profile(c,u) not in ('owner','hr','auditor'):core.fail('مركز جودة البيانات للإدارة والمراجع فقط',403)
        issues=[]
        for e in core.visible_employees(c,u):
            def add(code,message):issues.append({'employee_id':e['id'],'employee_name':e['name'],'employee_no':e['employee_no'],'company_id':e['company_id'],'code':code,'message':message})
            for key,label in [('contract_start','بداية العقد'),('contract_end','نهاية العقد'),('department','القسم'),('manager_id','المشرف المباشر')]:
                if not e.get(key):add('missing_'+key,'بيان غير مسجل: '+label)
            if not e.get('schedule_id'):add('no_named_schedule','يعتمد على جدول الموظف الخاص؛ لا يوجد جدول دوام مسمّى')
            if e.get('contract_end') and e['contract_end']<core.TODAY().isoformat():add('expired_contract','انتهى العقد المسجل')
            if e.get('contract_start') and e.get('contract_end') and e['contract_end']<e['contract_start']:add('contract_order','نهاية العقد تسبق بدايته')
            if e.get('manager_id') and not c.execute('SELECT 1 FROM employees WHERE id=? AND company_id=? AND archived=0',(e['manager_id'],e['company_id'])).fetchone():add('invalid_manager','المشرف غير نشط أو يتبع شركة أخرى')
            balance=core.leave(c,c.execute('SELECT * FROM employees WHERE id=?',(e['id'],)).fetchone())
            if balance['available']<0:add('negative_leave','رصيد الإجازة سالب؛ يحتاج مطابقة دون تصحيح تلقائي')
            if c.execute("SELECT 1 FROM requests WHERE employee_id=? AND type='advance' AND status IN ('new','review','approved') AND installment<=0",(e['id'],)).fetchone():add('missing_repayment_plan','سلفة بلا خطة سداد محددة؛ لا يُفترض قسط تلقائي')
        return reply({'issues':issues,'automatic_changes':False})
    if path=='/api/request-progress' and method=='GET':
        row=c.execute('SELECT * FROM requests WHERE id=?',(int(q.get('request_id',[0])[0]),)).fetchone()
        if not row:core.fail('الطلب غير موجود',404)
        core.request_access(c,u,row)
        return reply(request_progress(c,row,core))
    if path=='/api/action-items' and method=='GET':return reply(action_items(c,u,core))
    if path=='/api/notifications/unread' and method=='GET':
        assets=c.execute("SELECT COUNT(*) FROM employee_assets WHERE employee_id=? AND receipt_status='pending' AND returned_on IS NULL",(u['employee_id'],)).fetchone()[0] if u['role']=='employee' else 0
        task_count=c.execute("SELECT COUNT(*) FROM supervisor_tasks WHERE employee_id=? AND status='assigned'",(u['employee_id'],)).fetchone()[0] if u['role']=='employee' else c.execute("SELECT COUNT(*) FROM supervisor_tasks WHERE supervisor_id=? AND status='submitted'",(u['id'],)).fetchone()[0] if u['role']=='manager' else 0
        return reply({'count':len(action_items(c,u,core))+assets+task_count})
    if path=='/api/attendance-calendar' and method=='GET':
        e=core.user_allowed_emp(c,u,int(q.get('employee_id',[u['employee_id'] or 0])[0]))
        start=core.normalize_date(q.get('from',[core.TODAY().replace(day=1).isoformat()])[0]);end=core.normalize_date(q.get('to',[core.TODAY().isoformat()])[0])
        if not start or not end:core.fail('حدد بداية الفترة ونهايتها')
        return reply(attendance_calendar(c,e,start,end,core))
    if path=='/api/supervisor-candidates' and method=='GET':
        if u['role']!='admin':core.fail('إدارة حسابات المشرفين للإدارة فقط',403)
        rows=c.execute("SELECT e.id,e.name,e.name_en,e.employee_no,e.identity_no,e.company_id,co.name company_name,EXISTS(SELECT 1 FROM users a WHERE a.employee_id=e.id AND a.role='manager') has_supervisor FROM employees e JOIN companies co ON co.id=e.company_id WHERE e.archived=0 AND co.archived=0 ORDER BY e.name")
        return reply(permissions.filter_rows(c,u,rows))
    if path=='/api/supervisor-accounts' and method=='POST':
        if u['role']!='admin':core.fail('إدارة حسابات المشرفين للإدارة فقط',403)
        d=h.input();security.attempt(c,u['username'],security.peer(h),core)
        full=c.execute('SELECT password_hash FROM users WHERE id=?',(u['id'],)).fetchone()
        if not core.verifypw(str(d.get('password','')),full[0]):core.fail('كلمة مرور المسؤول الحالية غير صحيحة',403)
        c.execute('BEGIN IMMEDIATE');e=core.user_allowed_emp(c,u,int(d['employee_id']))
        if e['archived'] or not c.execute('SELECT 1 FROM companies WHERE id=? AND archived=0',(e['company_id'],)).fetchone():core.fail('الموظف أو الشركة غير نشط')
        if int(d.get('company_id',e['company_id']))!=e['company_id']:core.fail('حساب المشرف يجب أن يتبع شركة الموظف الحالية')
        username=str(d.get('username','')).strip();password=str(d.get('new_password',''))
        if not re.fullmatch(r'[A-Za-z0-9_.-]{3,64}',username) or not core.security.valid_password(password):core.fail('اسم دخول مستقل 3–64 حرفًا وكلمة مرور 8–128 حرفًا مطلوبان')
        if c.execute("SELECT 1 FROM users WHERE employee_id=? AND role='manager'",(e['id'],)).fetchone():core.fail('الموظف له حساب مشرف بالفعل',409)
        if c.execute('SELECT 1 FROM users WHERE username=?',(username,)).fetchone():core.fail('اسم الدخول مستخدم بالفعل',409)
        cur=c.execute("INSERT INTO users(username,password_hash,role,employee_id,company_id,display_name,must_change_password) VALUES(?,?,'manager',?,?,?,1)",(username,core.hashpw(password),e['id'],e['company_id'],e['name']))
        core.record(c,u,'supervisor_account_create','employee',e['id'],{'user_id':cur.lastrowid,'username':username});c.commit()
        return reply({'id':cur.lastrowid,'employee_id':e['id'],'must_change_password':True},201)
    if path=='/api/company-employee-move' and method=='POST':
        if permissions.profile(c,u)!='owner':core.fail('النقل بين الشركات للإدارة العامة فقط',403)
        d=h.input();c.execute('BEGIN IMMEDIATE');e=core.user_allowed_emp(c,u,int(d['employee_id']));target=int(d['company_id']);reason=str(d.get('reason','')).strip();today=core.TODAY().isoformat()
        if e['archived'] or target==e['company_id']:core.fail('اختر موظفًا نشطًا من شركة أخرى')
        if not c.execute('SELECT 1 FROM companies WHERE id=? AND archived=0',(target,)).fetchone():core.fail('الشركة الجديدة غير متاحة')
        if not reason or len(reason)>2000:core.fail('مبرر النقل مطلوب')
        if c.execute("SELECT 1 FROM requests WHERE employee_id=? AND status IN ('new','review')",(e['id'],)).fetchone():core.fail('راجع الطلبات المعلقة قبل نقل الموظف')
        if c.execute('SELECT 1 FROM employees WHERE manager_id=? AND archived=0',(e['id'],)).fetchone():core.fail('أعد إسناد موظفي المشرف قبل نقله')
        if c.execute("SELECT 1 FROM supervisor_tasks WHERE employee_id=? AND status!='approved'",(e['id'],)).fetchone():core.fail('اعتمد مهام المشرف المعلقة قبل نقل الموظف',409)
        if c.execute('SELECT 1 FROM employee_assets WHERE employee_id=? AND returned_on IS NULL',(e['id'],)).fetchone():core.fail('راجع العهد القائمة قبل النقل')
        if core.payroll.commitments(c,e['id'])[0]>0:core.fail('راجع السلف والالتزامات القائمة قبل النقل')
        core.payroll.assert_open(c,e['id'],today,today,core)
        if c.execute("SELECT 1 FROM payroll_runs WHERE company_id=? AND month=? AND status IN ('approved','paid')",(target,today[:7])).fetchone():core.fail('مسير الشركة الجديدة مغلق لهذه الفترة',409)
        c.execute('UPDATE employees SET company_id=?,manager_id=NULL,site_id=NULL,schedule_id=NULL WHERE id=?',(target,e['id']))
        c.execute('UPDATE users SET company_id=? WHERE employee_id=?',(target,e['id']))
        fresh=c.execute('SELECT * FROM employees WHERE id=?',(e['id'],)).fetchone();workforce.save_terms(c,e,fresh,today,u['id'],reason,core)
        c.execute('DELETE FROM auth_sessions WHERE user_id IN (SELECT id FROM users WHERE employee_id=?)',(e['id'],))
        core.record(c,u,'employee_company_move','employee',e['id'],{'from_company':e['company_id'],'to_company':target,'effective_on':today,'reason':reason});c.commit()
        return reply({'ok':True,'employee_id':e['id'],'effective_on':today})
    return False
