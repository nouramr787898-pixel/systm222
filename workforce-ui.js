names.work_tasks = ['المهام والعهد والتنبيهات', 'Tasks, assets and alerts'];

const evaluationCriteria = [
    'الالتزام بالحضور والانصراف', 'الالتزام بأنظمة وسياسات الشركة', 'الالتزام بأهداف الشركة',
    'جودة ودقة العمل', 'الالتزام بإنجاز المهام', 'الالتزام بالمواعيد', 'تحمل المسؤولية',
    'الانضباط المهني', 'السلوك والأخلاق المهنية', 'حسن التعامل مع الزملاء', 'التواصل الفعّال',
    'التعاون والعمل الجماعي', 'المبادرة', 'حل المشكلات', 'اتخاذ القرارات المناسبة',
    'إدارة الوقت', 'التعامل مع ضغوط العمل', 'المرونة والتكيف', 'المحافظة على سرية المعلومات',
    'التطور وتحسين الأداء'
];

const insuranceFamilyFields = {
    name_ar: 'الاسم بالعربية', name_en: 'الاسم بالإنجليزية',
    identity_no: 'رقم الهوية / الإقامة', nationality: 'الجنسية', birth_date: 'تاريخ الميلاد'
};

function familyFields(relative = {}) {
    return `<fieldset class="insurance-family">
        <legend>بيانات فرد الأسرة</legend>
        ${Object.entries(insuranceFamilyFields).map(([key, label]) =>
            field('family_' + key, label, key === 'birth_date' ? 'date' : 'text', relative[key], 'required', false)).join('')}
        <button type="button" class="secondary" data-remove-relative>حذف فرد الأسرة</button>
    </fieldset>`;
}

function insuranceFields(insurance = {}) {
    return `<section class="full insurance-fields">
        <label><input type="checkbox" name="insurance_enabled" ${insurance.start_date ? 'checked' : ''}>
            تأمين إحكام المسار الصحي (اختياري)</label>
        <fieldset data-insurance-fields>
            ${field('insurance_start', 'بداية وثيقة التأمين', 'date', insurance.start_date, 'required', false)}
            ${field('insurance_end', 'نهاية وثيقة التأمين', 'date', insurance.end_date, 'required', false)}
            <div data-family-list>${(insurance.family || []).map(familyFields).join('')}</div>
            <button class="secondary" type="button" data-add-relative>إضافة فرد من الأسرة</button>
        </fieldset>
    </section>`;
}

function bindInsuranceForm() {
    const section = $('#modal .insurance-fields');
    const enabled = section.querySelector('[name=insurance_enabled]');
    const fields = section.querySelector('[data-insurance-fields]');
    const familyList = section.querySelector('[data-family-list]');
    const toggle = () => { fields.hidden = !enabled.checked; fields.disabled = !enabled.checked; };
    enabled.onchange = toggle;
    toggle();
    section.addEventListener('click', event => {
        if (event.target.matches('[data-add-relative]')) {
            if (familyList.children.length >= 30) return notify('الحد الأقصى 30 فردًا', true);
            familyList.insertAdjacentHTML('beforeend', familyFields());
        }
        if (event.target.matches('[data-remove-relative]')) event.target.closest('fieldset').remove();
    });
}

function employeeInsuranceValues(values) {
    const form = $('#modal form');
    const insurance = values.insurance_enabled ? {
        start_date: values.insurance_start,
        end_date: values.insurance_end,
        family: Array.from(form.querySelectorAll('.insurance-family'), row =>
            Object.fromEntries(Object.keys(insuranceFamilyFields).map(key => {
                const value = row.querySelector('[name=family_' + key + ']').value;
                return [key, key === 'birth_date' ? dateISO(value) : value];
            })))
    } : null;
    for (const key of ['insurance_enabled','insurance_start','insurance_end',
                       ...Object.keys(insuranceFamilyFields).map(name => 'family_' + name)]) delete values[key];
    return {...values, insurance};
}

function mountProfileOptions(employee) {
    const actions = document.createElement('div');
    actions.className = 'actions';
    actions.innerHTML = '<button id="profileEvaluations" class="secondary">تقييمات الأداء</button>' +
        (me.role === 'manager' ? '' : '<button id="profileInsurance" class="secondary">التأمين الصحي (اختياري)</button>');
    $('#main .emp-profile').append(actions);
    actions.querySelector('#profileEvaluations').onclick = () => showEvaluations(employee.id);
    const insurance = actions.querySelector('#profileInsurance');
    if (insurance) insurance.onclick = async () => {
        try {
            const url = '/insurance?employee_id=' + employee.id;
            const current = await api(url);
            openModal('التأمين الصحي (اختياري)', formwrap([insuranceFields(current)]),
                values => api(url, {insurance: employeeInsuranceValues(values).insurance}));
            bindInsuranceForm();
        } catch (error) { notify(error.message, true); }
    };
}

async function showEvaluations(id) {
    try {
        const url = '/evaluations?employee_id=' + id;
        const rows = await api(url);
        const manage = me.role !== 'employee' && me.employee_id !== id;
        if ($('#modal').open) $('#modal').close();
        openModal('تقييمات الأداء', (manage ? '<button id="newEvaluation" class="primary">تقييم جديد</button>' : '') +
            (rows.map(row => `<details class="panel">
                <summary>${esc(dateDisplay(row.start_date))} – ${esc(dateDisplay(row.end_date))}</summary>
                <ol>${evaluationCriteria.map((label, index) => `<li>${esc(label)} · ${row.scores[index]}/5</li>`).join('')}</ol>
            </details>`).join('') || '<p class="empty">لا توجد تقييمات</p>'));
        if (manage) $('#newEvaluation').onclick = () => {
            $('#modal').close();
            openModal('تقييم جديد', formwrap([
                field('start_date', 'بداية فترة التقييم', 'date', '', 'required', false),
                field('end_date', 'انتهاء فترة التقييم', 'date', '', 'required', false),
                ...evaluationCriteria.map((label, index) =>
                    field('score_' + index, label, 'number', '', 'required min="1" max="5" step="1"'))
            ]), values => api(url, {
                start_date: values.start_date, end_date: values.end_date,
                scores: evaluationCriteria.map((_, index) => Number(values['score_' + index]))
            }));
        };
    } catch (error) { notify(error.message, true); }
}

function attendanceActions(state) {
    return '<div class="actions">' + state.pending.map(action => {
        const checkIn = action === 'check_in';
        const label = checkIn ? 'سجّل حضورك' : 'سجّل انصرافك';
        const blocked = !checkIn && state.checkout_blocked;
        return `<button class="${state.alerts.includes(label) ? 'punch-overdue' : 'primary'}"
            id="${checkIn ? 'geoPunch' : 'geoCheckout'}" data-punch-action="${action}"
            ${blocked ? 'disabled' : ''}>${label}</button>`;
    }).join('') + (state.checkout_blocked ? '<p class="muted">يلزم اعتماد مهام اليوم قبل الانصراف.</p>' : '') +
    (state.pending.length ? '' : '<p>تم تسجيل الحضور والانصراف لهذا اليوم</p>') + '</div>';
}

let selectedTaskEmployee;
const taskStatuses = {assigned:'مكلّف بها', submitted:'بانتظار الاعتماد', approved:'معتمدة', rejected:'مرفوضة'};

async function workTasksPage() {
    const own = me.role === 'employee';
    const available = employees.filter(e => !e.archived && (own || e.id !== me.employee_id));
    const id = own ? me.employee_id :
        available.find(e => e.id === selectedTaskEmployee)?.id || available[0]?.id;
    if (!id) { $('#main').innerHTML = '<p class="empty">لا يوجد موظفون متاحون</p>'; return; }
    const url = '/work-tasks?employee_id=' + id;
    const rows = await api(url);
    if (view !== 'work_tasks' || (!own && selectedTaskEmployee && selectedTaskEmployee !== id &&
        available.some(e => e.id === selectedTaskEmployee))) return;
    $('#main').innerHTML = `<div class="page-intro"><h3>المهام اليومية</h3>
        ${own ? '' : dropdown('taskEmployee','الموظف',available.map(e => [e.id,e.name]),id) +
          '<button id="assignTask" class="primary">إضافة مهمة</button>'}</div>
        <div class="panel">${rows.map(row => {
            const actions = own && ['assigned','rejected'].includes(row.status) ? [['submitted','تم إكمال المهمة']] :
                !own && row.status === 'submitted' ? [['approved','اعتماد'],['rejected','رفض']] : [];
            return `<article class="panel"><h4>${esc(row.title)}</h4>
                <p>${esc(dateDisplay(row.day))} · ${taskStatuses[row.status]}</p>
                ${row.note ? '<p>' + esc(row.note) + '</p>' : ''}
                ${actions.map(([action,label]) => `<button class="secondary" data-task-action="${action}" data-task-id="${row.id}">${label}</button>`).join('')}
            </article>`;
        }).join('') || '<p class="empty">لا توجد مهام</p>'}</div>`;
    if (!own) {
        $('[name=taskEmployee]').onchange = event => {
            selectedTaskEmployee = Number(event.target.value);
            workTasksPage().catch(error => notify(error.message,true));
        };
        $('#assignTask').onclick = () => openModal('إضافة مهمة', formwrap([
            field('title','وصف المهمة','text','','required maxlength="500"'),
            field('day','تاريخ المهمة','date','','required')
        ]), values => api(url,{action:'assign',...values}));
    }
    $('#main').querySelectorAll('[data-task-action]').forEach(button => {
        button.onclick = async () => {
            const action = button.dataset.taskAction;
            const note = action === 'rejected' ? prompt('سبب الرفض (إلزامي):') : '';
            if (note === null || (action === 'rejected' && !note.trim())) return;
            button.disabled = true;
            try {
                await api(url,{action,id:Number(button.dataset.taskId),note});
                await workTasksPage();
            } catch (error) {
                notify(error.message,true);
                button.disabled = false;
            }
        };
    });
}

let liveState;
let liveRefreshing = false;

async function refreshLiveWorkspace() {
    if (!me || document.hidden || liveRefreshing) return;
    liveRefreshing = true;
    const account = me;
    try {
        const [notices, attendance] = await Promise.all([
            api('/notifications'),
            me.role === 'employee' && me.employee_id ? api('/attendance-state') : null
        ]);
        if (me !== account) return;
        const selected = view;
        const modalOpen = $('#modal').open;
        const statusKey = JSON.stringify(attendance);
        const unseen = notices.filter(row => !row.read_at).length;
        const nav = $('[data-nav=notifications]');
        if (nav) nav.textContent = '♧  ' + names.notifications[lang === 'ar' ? 0 : 1] + (unseen ? ' (' + unseen + ')' : '');
        const reminder = $('#punchReminder');
        if (reminder) {
            reminder.hidden = !attendance?.alerts.length;
            reminder.textContent = (attendance?.alerts || []).map(tr).join(' · ');
        }
        if (modalOpen || !['requests','my_requests','hr_contact','work_tasks','notifications','attendance','profile',
                           'dashboard','employees','companies'].includes(selected)) return;
        const before = JSON.stringify([employees,requests,companies]);
        await refresh();
        if (view !== selected || $('#modal').open || me !== account) return;
        const changed = before !== JSON.stringify([employees,requests,companies]);
        const noticeKey = JSON.stringify(notices);
        const taskKey = selected === 'work_tasks' ? JSON.stringify(await api('/work-tasks?employee_id=' +
            (me.role === 'employee' ? me.employee_id : $('[name=taskEmployee]')?.value || me.employee_id || 0))) : '';
        if (view !== selected || $('#modal').open || me !== account) return;
        if (changed && ['requests','my_requests','hr_contact','profile','dashboard','employees','companies'].includes(selected)
            || selected === 'attendance' && attendance && statusKey !== liveState?.statusKey && !$('#main [data-punch-busy]')
            || selected === 'notifications' && noticeKey !== liveState?.noticeKey
            || selected === 'work_tasks' && taskKey !== liveState?.taskKey) await render();
        liveState = {statusKey,noticeKey,taskKey};
    } catch {
        // A later poll retries transient connection or session failures.
    } finally { liveRefreshing = false; }
}

setInterval(refreshLiveWorkspace, 10000);
document.addEventListener('visibilitychange', refreshLiveWorkspace);

Object.assign(uiEnglish, {
    'سنة التخرج':'Graduation year',
    'تأمين إحكام المسار الصحي (اختياري)':'Ehkam Al Masar health insurance (optional)',
    'التأمين الصحي (اختياري)':'Health insurance (optional)',
    'بداية وثيقة التأمين':'Policy start date',
    'نهاية وثيقة التأمين':'Policy end date',
    'بيانات فرد الأسرة':'Family member details',
    'إضافة فرد من الأسرة':'Add family member',
    'حذف فرد الأسرة':'Remove family member',
    'تقييمات الأداء':'Performance evaluations',
    'تقييم جديد':'New evaluation',
    'بداية فترة التقييم':'Evaluation period starts',
    'انتهاء فترة التقييم':'Evaluation period ends',
    'لا توجد تقييمات':'No evaluations',
    'سجّل حضورك':'Check in',
    'سجّل انصرافك':'Check out',
    'مدة الحضور في آخر يوم':'Time worked on the latest day',
    'حالة واتساب':'WhatsApp status',
    'يوجد بصمة حضور مفقودة بتاريخ':'Missing check-in on',
    'يوجد بصمة انصراف مفقودة بتاريخ':'Missing check-out on',
    'نأمل تسجيل طلب تصحيح بصمة':'Please submit a punch correction request',
    'مدة الحضور':'Time worked',
    'مدة الحضور 0 ثانية':'Time worked: 0 seconds',
    'لم يسجل حضور':'No check-in recorded',
    'غائب — لم يسجل حضور':'Absent — no check-in recorded',
    'حاضر — لم يسجل الانصراف بعد':'Present — no check-out recorded yet',
    'اختر موقع الحضور أو الانصراف':'Choose the check-in or check-out location',
    'اسمح للمتصفح باستخدام الموقع. يلزم أن تكون دقة الموقع 100 متر أو أفضل وأن تكون داخل نطاق الموقع المختار.':'Allow location access in your browser. Your location must be accurate to within 100 metres and inside the selected site.',
    'موقع الحضور':'Check-in location',
    'موقع الانصراف':'Check-out location',
    'يلزم اعتماد مهام اليوم قبل الانصراف.':'Get today’s tasks approved before checking out.',
    'تم تسجيل الحضور والانصراف لهذا اليوم':'Today’s check-in and check-out are recorded',
    'ساعات إضافية':'Overtime',
    'مدة العمل الإضافي بالدقائق':'Overtime in minutes',
    'اعتماد الساعات الإضافية':'Overtime approval',
    'المراجعة اليدوية':'Manual review',
    'طلب اعتماد':'Require an approval request',
    'تمت المراجعة':'Mark as reviewed',
    'المهام اليومية':'Daily tasks',
    'لا توجد مهام':'No tasks',
    'إضافة مهمة':'Assign task',
    'وصف المهمة':'Task description',
    'تاريخ المهمة':'Task date',
    'مكلّف بها':'Assigned',
    'بانتظار الاعتماد':'Awaiting approval',
    'معتمدة':'Approved',
    'مرفوضة':'Rejected',
    'تم إكمال المهمة':'Submit completed task',
    'اعتماد':'Approve'
});
const englishCriteria = [
    'Attendance and punctuality', 'Compliance with company policies', 'Alignment with company goals',
    'Quality and accuracy of work', 'Task completion', 'Meeting deadlines', 'Accountability',
    'Professional discipline', 'Professional conduct and ethics', 'Respectful treatment of colleagues',
    'Effective communication', 'Teamwork and collaboration', 'Initiative', 'Problem solving',
    'Sound decision-making', 'Time management', 'Handling work pressure', 'Flexibility and adaptability',
    'Confidentiality', 'Development and performance improvement'
];
evaluationCriteria.forEach((label,index) => { uiEnglish[label] = englishCriteria[index]; });
