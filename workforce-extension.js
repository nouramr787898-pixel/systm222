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
    if (!form.querySelector('.insurance-fields')) return values;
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


function graduationControl(employee={}) {
    return field('graduation_year','سنة التخرج','number',employee.graduation_year || '', 'min="1900" step="1"');
}

async function editInsurance(id) {
    const url='/employee-insurance?employee_id='+id;
    try {
        const row=await api(url);
        if ($('#modal').open) $('#modal').close();
        openModal('التأمين الصحي (اختياري)', formwrap([insuranceFields(row)]),
          values=>api(url,{insurance:employeeInsuranceValues(values).insurance}));
        bindInsuranceForm();
    } catch(error) {notify(error.message,true)}
}

function appraisalScores(values) {
    return evaluationCriteria.map((_,index)=>Number(values['criterion_'+index]));
}

function criterionInputs() {
    return evaluationCriteria.map((label,index)=>field('criterion_'+index,label,'number','','required min="1" max="5" step="1"'));
}

function attendanceReminders(state) {
    return '<div id="punchReminders" role="status">' + state.alerts.map(label=>'<p class="punch-overdue">'+esc(label)+'</p>').join('') + '</div>';
}

let refreshingWorkforce = false;
let lastWorkforceActivity;
async function syncWorkforce() {
    if (!me || document.hidden || refreshingWorkforce || $('#modal').open) return;
    const page=view, account=me;
    refreshingWorkforce=true;
    try {
        const state=account.role==='employee'&&account.employee_id?await api('/attendance-state'):null;
        if (view!==page || me!==account || $('#modal').open) return;
        const banner=$('#workspacePunchReminders');
        if (banner) {
            banner.hidden=!state?.alerts.length||page==='attendance';
            banner.textContent=(state?.alerts||[]).map(tr).join(' · ');
        }
        const before=JSON.stringify([employees,requests,companies]);
        const taskView=['supervisor_tasks','notifications'].includes(page);
        const data=taskView?await api(page==='notifications'?'/notifications':'/supervisor-tasks'):null;
        if (['requests','my_requests','hr_contact','profile','employees','dashboard','companies'].includes(page))await refresh();
        if (view!==page || me!==account || $('#modal').open) return;
        const key=JSON.stringify([page,data,state]);
        const changed=before!==JSON.stringify([employees,requests,companies]);
        if (changed || (taskView&&key!==lastWorkforceActivity) ||
            (page==='attendance'&&state&&key!==lastWorkforceActivity&&!$('#geoPunch')?.dataset.busy)) await render();
        lastWorkforceActivity=key;
    } catch {
        // Retry transient errors on the next poll.
    } finally {refreshingWorkforce=false}
}
setInterval(syncWorkforce,10000);
document.addEventListener('visibilitychange',syncWorkforce);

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
