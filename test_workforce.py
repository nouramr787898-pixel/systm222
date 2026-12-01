"""Regression tests for attendance, employee data and approval workflows."""
import datetime as dt
import unittest

import server
import test_workflow as fixture
import workforce


class WorkforceTests(unittest.TestCase):
    setUp = fixture.WorkflowTests.setUp
    tearDown = fixture.WorkflowTests.tearDown
    client = fixture.WorkflowTests.client
    create = fixture.WorkflowTests.create
    request = fixture.WorkflowTests.request

    def test_attendance_requires_approved_task_and_rejects_replays(self):
        gps = {'latitude':30.1390381,'longitude':31.2558794,'accuracy':10}
        check_in = {**gps,'action':'check_in'}
        check_out = {**gps,'action':'check_out'}
        self.assertEqual(self.employee('attendance',gps)[0],400)
        self.assertEqual(self.employee('attendance',check_in)[0],200)
        self.assertEqual(self.employee('attendance',check_in)[0],409)
        self.assertEqual(self.employee('attendance',check_out)[0],409)
        day = server.TODAY().isoformat()
        manager_tasks = 'work-tasks?employee_id=2'
        status, rows = self.manager(manager_tasks,{'action':'assign','day':day,'title':'مراجعة المستندات'})
        self.assertEqual(status,200,rows)
        task = {'id':rows[0]['id']}
        self.assertEqual(self.employee('work-tasks',{**task,'action':'submitted'})[0],200)
        self.assertTrue(any('أكمل' in row['message'] for row in self.manager('notifications')[1]))
        self.assertEqual(self.employee('attendance',check_out)[0],409)
        self.assertEqual(self.manager(manager_tasks,{**task,'action':'rejected','note':'أكمل المراجعة'})[0],200)
        self.assertEqual(self.employee('attendance',check_out)[0],409)
        self.assertEqual(self.employee('work-tasks',{**task,'action':'submitted'})[0],200)
        self.assertEqual(self.manager(manager_tasks,{**task,'action':'approved'})[0],200)
        self.assertEqual(self.employee('attendance',check_out)[0],200)
        self.assertEqual(self.employee('attendance',check_out)[0],409)

    def test_insurance_and_evaluations_are_scoped(self):
        insurance = {'start_date':'2026-01-01','end_date':'2026-12-31','family':[
            {'name_ar':'ليلى','name_en':'Laila','identity_no':'Test ID','nationality':'مصرية','birth_date':'2011-01-01'}
        ]}
        self.assertEqual(self.admin('employees/2',{'graduation_year':2020,'insurance':insurance})[0],200)
        employee = self.employee('employees')[1][0]
        self.assertEqual(employee['graduation_year'],2020)
        self.assertNotIn('insurance',employee)
        self.assertEqual(self.employee('insurance')[1],insurance)
        self.assertEqual(self.manager('insurance?employee_id=2')[0],403)
        self.assertEqual(self.employee('insurance?employee_id=1')[0],403)
        evaluation = {'start_date':'2026-07-01','end_date':'2026-10-01','scores':[4]*20}
        self.assertEqual(self.employee('evaluations',evaluation)[0],403)
        self.assertEqual(self.manager('evaluations?employee_id=2',{**evaluation,'scores':[6]*20})[0],400)
        self.assertEqual(self.manager('evaluations?employee_id=2',evaluation)[0],200)
        self.assertEqual(self.employee('evaluations')[1][0]['scores'],[4]*20)

    def test_overtime_policy_and_approval_only_count_requested_date(self):
        day = server.TODAY().isoformat()
        payload = {'type':'overtime','start_date':day,'overtime_minutes':120}
        self.assertEqual(self.employee('requests',payload)[0],400)
        self.assertEqual(self.admin('policy?company_id=1',{'overtime_requires_request':1})[0],200)
        rid = self.create('overtime',start_date=day,overtime_minutes=120)
        self.assertEqual(self.employee('overtime')[1],[])
        self.assertEqual(self.employee('requests',payload)[0],400)
        self.assertEqual(self.manager(f'requests/{rid}',{'status':'approved'})[0],200)
        self.assertEqual(self.employee('overtime')[1][0]['minutes'],120)
        rows = self.admin(f'reports?type=attendance&employee_id=2&from={day}&to={day}')[1]
        self.assertEqual([(row['day'],row['overtime_approved_minutes']) for row in rows],[(day,120)])
        self.assertEqual(self.admin(f'requests/{rid}',{'status':'cancelled'})[0],200)
        self.assertEqual(self.employee('overtime')[1],[])

    def test_missing_punch_reminders_repeat_and_stop_per_punch(self):
        day = '2026-10-25'
        first = dt.datetime(2026,10,27)
        with server.conn() as c:
            c.execute('UPDATE punch_reminder_settings SET start_day=?',(day,))
            c.execute("UPDATE employees SET contract_start='2026-01-01',hire_date='2026-01-01',workweek='6' WHERE id=2")
            c.execute('DELETE FROM attendance WHERE employee_id=2 AND day=?',(day,))
            workforce.reminder_pass(c,server,first-dt.timedelta(seconds=1))
        def reminders():
            return [row for row in self.employee('notifications')[1] if row['punch_day']==day]
        self.assertEqual(reminders(),[])
        with server.conn() as c:
            workforce.reminder_pass(c,server,first)
            workforce.reminder_pass(c,server,first+dt.timedelta(hours=4))
        self.assertEqual(len(reminders()),2)
        with server.conn() as c:
            workforce.reminder_pass(c,server,first+dt.timedelta(hours=5))
        self.assertEqual(len(reminders()),4)
        self.create('punch_fix',start_date=day,correction_type='check_out')
        self.assertEqual({row['punch_kind'] for row in reminders()},{'check_in'})

    def test_admin_can_send_numbered_delegation_for_employee_decision(self):
        day = server.TODAY().isoformat()
        status, result = self.admin('requests',{'employee_id':2,'type':'delegation','start_date':day,'end_date':day,'destination':'المقر'})
        self.assertEqual(status,201,result)
        self.assertEqual(result['number'],f"EH-{result['id']:06d}")
        url = f"requests/{result['id']}"
        self.assertEqual(self.manager(url,{'status':'review'})[0],200)
        self.assertEqual(self.employee(url,{'status':'accepted'})[0],200)
        self.assertEqual(self.request(result['id'])['status'],'accepted')
