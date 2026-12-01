import datetime as dt
import unittest

import server
import test_workflow as fixture
import workforce_extension


class WorkforceExtensionTests(unittest.TestCase):
    setUp = fixture.WorkflowTests.setUp
    tearDown = fixture.WorkflowTests.tearDown
    client = fixture.WorkflowTests.client

    def test_overtime_counts_only_requested_day_and_keeps_legacy_policy(self):
        day='2026-10-27'
        req={'employee_id':2,'type':'overtime','start_date':day,'overtime_minutes':75}
        self.assertEqual(self.employee('requests',req)[0],400)
        self.assertEqual(self.admin('policy?company_id=1',{'overtime_requires_request':1})[0],200)
        code,result=self.employee('requests',req)
        self.assertEqual(code,201,result)
        self.assertEqual(self.employee('overtime')[1],[])
        self.assertEqual(self.employee('requests',req)[0],400)
        self.assertEqual(self.manager(f"requests/{result['id']}",{'status':'approved'})[0],200)
        self.assertEqual(self.employee('overtime')[1][0]['minutes'],75)
        code,report=self.admin(f'reports?type=attendance&company_id=1&employee_id=2&from={day}&to={day}')
        self.assertEqual(code,200,report)
        self.assertEqual([(r['day'],r['overtime_approved_minutes']) for r in report],[(day,75)])

    def test_insurance_and_appraisal_permissions(self):
        policy={'start_date':'2026-01-01','end_date':'2026-12-31','family':[
            {'name_ar':'ليلى','name_en':'Layla','identity_no':'Sample','birth_date':'2015-01-01','nationality':'مصرية'}]}
        self.assertEqual(self.employee('employee-insurance',{'insurance':policy})[0],200)
        self.assertEqual(self.employee('employee-insurance')[1],policy)
        self.assertEqual(self.manager('employee-insurance?employee_id=2')[0],403)
        self.assertEqual(self.admin('employees/2',{'graduation_year':2020,'change_reason':'تحديث المؤهل'})[0],200)
        self.assertEqual(self.employee('employees')[1][0]['graduation_year'],2020)
        appraisal={'employee_id':2,'reviewer_id':2,'start_date':'2026-08-01','end_date':'2026-10-01','objectives':'اختبار'}
        code,result=self.admin('appraisals',appraisal)
        self.assertEqual(code,201,result)
        url=f"appraisals/{result['id']}"
        self.assertEqual(self.manager(url,{'action':'submit','review':'اختبار','criterion_scores':[6]*20})[0],400)
        self.assertEqual(self.manager(url,{'action':'submit','review':'اختبار','criterion_scores':[4]*20})[0],200)
        self.assertEqual(self.employee('appraisals')[1][0]['criterion_scores'],[4]*20)

    def test_missing_punch_reminders_repeat_then_disappear_with_queued_push(self):
        day='2026-10-25'
        with server.conn() as c:
            c.execute('UPDATE punch_reminder_settings SET start_day=?',(day,))
            c.execute("UPDATE employees SET workweek='6',hire_date='2026-01-01',contract_start='2026-01-01' WHERE id=2")
            c.execute('DELETE FROM attendance WHERE employee_id=2 AND day=?',(day,))
            uid=c.execute("SELECT id FROM users WHERE employee_id=2 AND role='employee'").fetchone()[0]
            c.execute("INSERT INTO web_push_devices(endpoint,keys_json,user_id,session_hash) VALUES('https://example.invalid/test','{}',?,'test')",(uid,))
            first=dt.datetime(2026,10,26,21,tzinfo=dt.timezone.utc)
            workforce_extension.reminder_pass(c,server,first)
            workforce_extension.reminder_pass(c,server,first+dt.timedelta(hours=4))
            self.assertEqual(c.execute('SELECT count(*) FROM notifications WHERE punch_day=?',(day,)).fetchone()[0],2)
            workforce_extension.reminder_pass(c,server,first+dt.timedelta(hours=5))
            self.assertEqual(c.execute('SELECT count(*) FROM notifications WHERE punch_day=?',(day,)).fetchone()[0],4)
        code,result=self.employee('requests',{'type':'punch_fix','start_date':day,'correction_type':'check_out','notes':'تصحيح'})
        self.assertEqual(code,201,result)
        self.assertEqual({row['punch_kind'] for row in self.employee('notifications')[1] if row['punch_day']==day},{'check_in'})
