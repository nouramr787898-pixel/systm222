function leavePreviewMarkup(result) {
 const labels={holiday:'عطلة رسمية',rest:'راحة أسبوعية',work:'يوم عمل'};
 return `الأيام المخصومة: ${fmt(result.days)}<br>الرصيد الإجمالي الحالي: ${fmt(result.available)} · المتوقع بعد الاعتماد إجماليًا: ${fmt(result.after_approval)}
 <p>يوم الرجوع المتوقع: ${esc(dateDisplay(result.return_date)||'—')}</p>
 <ul class="leave-day-grid">${(result.breakdown||[]).map(day=>`<li class="${day.deducted?'charged':'excluded'}"><b>${esc(dateDisplay(day.date))}</b>
 <span>${labels[day.kind]} · ${day.deducted?'خصم '+fmt(day.deducted):'مستبعد'}</span></li>`).join('')}</ul>`;
}

function reportHeader(title, period, total) {
 return `<header class="report-brand"><img src="/ehkam-logo-full.png" alt="إحكام المسار"><div><h3>${esc(title)}</h3><p>${esc(period)}</p>
 <p>تاريخ الإصدار ${esc(dateDisplay(currentDate()))} · ${esc(total)}</p></div></header>`;
}
function printCurrentReport(html) {
 const report=document.createElement('section');
 report.className='portal-print-sheet';
 report.innerHTML=html;
 document.body.append(report);
 try{window.print()}finally{report.remove()}
}

async function openLeaveMovements(id) {
 const out=await api('/leave/evidence?employee_id='+id);
 const labels={opening:'الرصيد الافتتاحي',accrual:'استحقاق شهري',annual:'إجازة سنوية معتمدة',absence:'غياب معتمد',settlement:'تسوية الرصيد'};
 const dates=[out.balance.monthly_history[0]?.date,currentDate()].filter(Boolean).map(dateDisplay).join(' – ');
 const markup=reportHeader('كشف حركة رصيد الإجازات',dates,'الرصيد المتاح '+fmt(out.balance.available))+
  '<p>الكشف يعرض الحركات المؤثرة حاليًا على رصيد العقد، مرتبة حسب تاريخها.</p>'+
  '<div class="table-wrap"><table><thead><tr><th>التاريخ</th><th>الحركة</th><th>الطلب</th><th>قبل</th><th>التغيير</th><th>بعد</th></tr></thead><tbody>'+
  (out.movements||[]).map(row=>`<tr><td>${esc(dateDisplay(row.date)||'—')}</td><td>${esc(labels[row.kind])}</td><td>${row.request_id?requestNumber(row.request_id):'—'}</td><td>${fmt(row.before)}</td><td>${fmt(row.delta)}</td><td>${fmt(row.after)}</td></tr>`).join('')+'</tbody></table></div>';
 openModal('كشف حركة رصيد الإجازات',markup);
 $('#modalBody').append(actionButton('طباعة الكشف',()=>printCurrentReport(markup)));
}

function requestNumber(id){return 'EH-'+String(id).padStart(6,'0')}

function actionPanel(rows){
 const section=document.createElement('section');
 section.className='panel request-action-panel';
 section.innerHTML='<h3>طلبات تحتاج إجراء</h3>';
 if(!rows.length)section.append(Object.assign(document.createElement('p'),{textContent:'لا توجد طلبات تحتاج إجراء'}));
 for(const row of rows){
  const article=document.createElement('article');
  article.className='notification-item';
  const info=document.createElement('div');
  info.innerHTML=`<strong>${requestNumber(row.id)} · ${esc(types[row.type]||row.type)} · ${esc(row.employee_name)}</strong>
  <small>${esc(row.progress.responsible)} · زمن الانتظار ${fmt((row.progress.stage_elapsed_seconds||0)/3600)} ساعة</small>`;
  article.append(info,actionButton('عرض الطلب',()=>requestDetail(row.id)));
  section.append(article);
 }
 return section;
}

async function openTeamCalendar(request) {
 const query=new URLSearchParams({company_id:request.company_id,from:request.start_date,to:request.end_date});
 const rows=await api('/team-leave?'+query);
 openModal('تقويم إجازات الفريق',`<p>${esc(dateDisplay(request.start_date))} إلى ${esc(dateDisplay(request.end_date))}</p>
  ${simpleTable(rows)}`);
}

async function openMonthReview(){
 openModal('مراجعة الحضور قبل إقفال الشهر',`<div class="filterbar">${companyControl('reviewCompany',companyPageChoices.get('attendance')||'')}
 <label>الشهر<input type="month" name="reviewMonth" value="${currentDate().slice(0,7)}"></label></div><div id="monthReviewRows"></div>`);
 const root=$('#modalBody');
 root.querySelector('.filterbar').append(actionButton('عرض الحالات',async()=>{
  const values=new URLSearchParams({month:root.querySelector('[name=reviewMonth]').value,company_id:root.querySelector('[name=reviewCompany]').value});
  if(!values.get('company_id')||!values.get('month'))throw Error('اختر الشركة والشهر');
  const rows=await api('/month-review?'+values),target=root.querySelector('#monthReviewRows');
  if(!target)return;
  target.replaceChildren();
  if(!rows.length)target.textContent='لا توجد حالات في الفترة المحددة';
  for(const row of rows){
   const article=document.createElement('article');article.className='notification-item';
   const medical=row.medical.some(x=>x.status==='approved');
   const pending=row.medical.some(x=>x.status!=='approved');
   const title=medical?'اليوم مغطّى بإجازة مرضية معتمدة':pending?'عذر طبي بانتظار المراجعة':row.missing_checkout?'نقص بصمة الانصراف':'غياب يحتاج مراجعة';
   const text=document.createElement('div');
   text.innerHTML=`<strong>${esc(row.employee_name)} · ${esc(dateDisplay(row.day))}</strong><small>${title}${row.absence_charge===null?'':' · خصم الغياب المسجل '+fmt(row.absence_charge)+' ريال'+(pending&&row.absence_charge?' · إذا اعتُمد العذر لليوم، خصم الغياب المتوقع صفر':'')}</small>`;
   article.append(text);
   if(row.medical.length)for(const request of row.medical)article.append(actionButton(requestNumber(request.id),()=>requestDetail(request.id)));
   else article.append(actionButton('عرض الموظف',()=>employeeDetail(row.employee_id)));
   target.append(article);
  }
 }));
}

async function openDeliveryLookup(){
 openModal('سجل إرسال الإشعارات',`<div class="filterbar">${field('deliveryRequest','رقم الطلب')}</div><div id="deliveryResults"></div>`);
 $('#modalBody .filterbar').append(actionButton('بحث',async()=>{
  const number=$('[name=deliveryRequest]').value.trim().replace(/^EH-/i,'');
  if(!/^\d+$/.test(number))throw Error('أدخل رقم الطلب');
  const rows=await api('/notification-delivery?request_id='+Number(number));
  const states={sent:'قبله مزود الإرسال',needs_review:'تعذّر تأكيد الإرسال',invalid_device:'رفضه مزود الإرسال',pending:'بانتظار الإرسال',sending:'جارٍ الإرسال',cancelled:'أُلغي الإرسال'};
  $('#deliveryResults').innerHTML=simpleTable(rows.map(r=>({
   recipient:r.display_name||r.username,created_at:r.created_at,read_at:r.read_at||'غير مقروء',
   details:r.delivery.map(d=>states[d.status]||d.status).join(' · ')||'لا توجد محاولة إرسال للجوال',
  })));
 }));
}

function openPortalSearch(){
 openModal('بحث في السيستم',`<label>اسم الموظف أو رقم الطلب<input id="portalSearch" type="search" autofocus></label><div id="portalSearchResults"></div>`);
 const input=$('#portalSearch'),results=$('#portalSearchResults');
 input.oninput=()=>{
  const query=input.value.trim().toLowerCase(),id=query.replace(/^eh-/,'');
  results.replaceChildren();
  if(!query)return;
  if(/^\d+$/.test(id))for(const r of requests.filter(r=>r.id===Number(id)))
   results.append(actionButton(requestNumber(r.id),()=>requestDetail(r.id)));
  if(me.role!=='employee')for(const e of employees.filter(e=>!e.archived&&String(e.name).toLowerCase().includes(query)).slice(0,20))
   results.append(actionButton(e.name,()=>employeeDetail(e.id)));
  if(!results.children.length)results.textContent='ما فيه نتائج في نطاق حسابك';
 };
 input.focus();
}

const detailBeforeTeamCalendar=window.requestDetail;
window.requestDetail=async function(id){
 await detailBeforeTeamCalendar(id);
 const row=requests.find(r=>r.id===id);
 if(row?.start_date&&row.end_date&&['owner','hr','manager'].includes(me.profile)&&$('#modal').open)
  $('#modalBody').append(actionButton('تقويم إجازات الفريق',()=>openTeamCalendar(row)));
};

const notificationsBeforeHistory=notificationsPage;
notificationsPage=async function(){
 await notificationsBeforeHistory();
 if(view!=='notifications')return;
 const rows=await api('/notifications');
 if(view!=='notifications')return;
 const box=document.createElement('section');box.className='panel notification-inbox';box.innerHTML='<h3>سجل التنبيهات</h3>';
 for(const row of rows){
  const article=document.createElement('article');article.className='notification-item';
  const text=document.createElement('div');text.innerHTML=`<strong>${esc(row.message)}</strong><small>${esc(dateDisplay(row.created_at))}</small>`;
  article.append(text);
  if(row.request_id)article.append(actionButton('عرض الطلب',async()=>{
   await requestDetail(row.request_id);
   if($('#modal').open&&!row.read_at)await api('/notifications/read',{notification_id:row.id});
  }));
  box.append(article);
 }
 box.prepend(actionButton('خيارات تنبيهات الويب',openNotificationPreferences));
 if(me.profile==='owner')box.prepend(actionButton('سجل إرسال الإشعارات',openDeliveryLookup));
 $('#main').append(box);
};

const renderBeforePortalImprovements=render;
render=async function(){
 await renderBeforePortalImprovements();
 if(!me||me.must_change_password)return;
 const current=view,main=$('#main'),header=$('.workspace');
 if(!$('#portalSearchButton')){
  const button=actionButton('بحث في السيستم',openPortalSearch,'ghost');
  button.id='portalSearchButton';header.querySelector('.topbar').after(button);
 }
 if(current==='requests'&&['manager','admin'].includes(me.role)){
  const rows=await api('/action-items');
  if(view===current){const company=companyPageChoices.get('requests');main.prepend(actionPanel(rows.filter(row=>!company||String(row.company_id)===String(company))))}
 }
 if(current==='profile'&&me.role==='employee'){
  const [rows,balance]=await Promise.all([api('/attendance?day='+currentDate()),api('/leave/'+me.employee_id)]);
  if(view!==current)return;
  const home=document.createElement('section');home.className='panel';
  const last=requests[0];
  home.innerHTML=`<h3>دوام اليوم</h3><p>${rows.some(r=>r.check_out)?'تم تسجيل الانصراف':rows.some(r=>r.check_in)?'تم تسجيل الحضور':'لم تسجّل حضورك بعد'}</p><p>رصيد الإجازات ${fmt(balance.available)} يوم</p>`;
  if(last)home.append(actionButton('آخر طلب · '+requestNumber(last.id)+' · '+(statuses[last.status]||last.status),()=>requestDetail(last.id)));
  home.append(actionButton('كشف حركة رصيد الإجازات',()=>openLeaveMovements(me.employee_id)));main.prepend(home);
 }
 if(['owner','hr'].includes(me.profile)&&['dashboard','absence','data_quality','payroll'].includes(current)&&view===current)
  main.prepend(actionButton('مراجعة الحضور قبل إقفال الشهر',openMonthReview));
 if(current==='data_quality'&&view===current){
  const rows=(await api('/data-quality')).issues.filter(r=>!companyPageChoices.get(current)||String(r.company_id)===String(companyPageChoices.get(current)));
  if(view!==current)return;
  const panel=main.querySelector('section.panel');
  if(panel&&!panel.classList.contains('company-first-gate')){
   panel.replaceChildren();
   for(const row of rows){const p=document.createElement('p');p.textContent=row.message+' ';p.append(actionButton(row.employee_name,()=>employeeDetail(row.employee_id)));panel.append(p)}
  }
 }
 if(current==='attendance'&&view===current&&$('#attendanceRows')){
  main.append(actionButton('طباعة كشف الحضور',()=>{
   const rows=$('#attendanceRows');
   const days=[...rows.querySelectorAll('tbody tr td:first-child')].map(el=>el.textContent).filter(Boolean).sort((a,b)=>dateISO(a).localeCompare(dateISO(b)));
   printCurrentReport(reportHeader('كشف الحضور والانصراف',days.length?days[0]+' – '+days.at(-1):'الفترة المعروضة','عدد السجلات '+days.length)+rows.innerHTML);
  }));
 }
 if(current==='leave'&&view===current&&selectedEmployee&&['owner','hr','employee'].includes(me.profile))
  main.append(actionButton('كشف حركة رصيد الإجازات',()=>openLeaveMovements(selectedEmployee)));
 showPortalCompany(current);
 translatePage();
};

function showPortalCompany(page, explicit){
 const main=$('#main'),chosen=explicit??companyPageChoices.get(page)??$('[name=requestCompany]')?.value;
 const company=companies.find(c=>String(c.id)===String(chosen));
 main.querySelector('.portal-company')?.remove();
 if(company){const badge=document.createElement('p');badge.className='portal-company';badge.textContent=company.name;main.prepend(badge)}
}
$('#main').addEventListener('change',event=>{
 if(event.target.matches('[name=page_company_id],[name=requestCompany],[name=companySearch]')){
  const current=view,value=event.target.value;
  if(event.target.name==='companySearch')companyPageChoices.set('employees',value);
  showPortalCompany(current,value);
  if(current==='requests'&&me.role==='admin')api('/action-items').then(rows=>{
   if(view!==current||companyPageChoices.get('requests')!==value)return;
   $('#main .request-action-panel')?.remove();
   $('#main').prepend(actionPanel(rows.filter(row=>!value||String(row.company_id)===value)));
   translatePage();
  }).catch(error=>notify(error.message,true));
 }
});

async function requestDraftStore(mode, work){
 const db=await new Promise((resolve,reject)=>{
  const request=indexedDB.open('ehkam-request-drafts',1);
  request.onupgradeneeded=()=>request.result.createObjectStore('drafts');
  request.onsuccess=()=>resolve(request.result);
  request.onerror=()=>reject(request.error);
 });
 try{return await new Promise((resolve,reject)=>{
  const transaction=db.transaction('drafts',mode);
  const operation=work(transaction.objectStore('drafts'));
  transaction.oncomplete=()=>resolve(operation.result);
  transaction.onerror=transaction.onabort=()=>reject(transaction.error);
 })}finally{db.close()}
}
function bindRequestDraft(form,contact){
 const key=String(me.id)+':'+(contact?'contact':'request');
 const box=document.createElement('div');box.className='actions';
 const status=document.createElement('span');status.setAttribute('role','status');
 status.textContent='المسودة ومرفقاتها محفوظة على هذا الجهاز فقط عند اختيار الحفظ.';
 const inputs=()=>[...form.elements].filter(el=>el.name&&el.type!=='password');
 const remove=()=>requestDraftStore('readwrite',store=>store.delete(key));
 box.append(actionButton('حفظ كمسودة',async()=>{
  if(!navigator.onLine)status.textContent='الحفظ على هذا الجهاز';
  const draft=inputs().map(el=>({name:el.name,value:el.type==='file'?[...el.files]:el.value,checked:el.checked}));
  await requestDraftStore('readwrite',store=>store.put(draft,key));
  status.textContent='مسودة محفوظة على هذا الجهاز';
 }),actionButton('استرجاع المسودة',async()=>{
  const draft=await requestDraftStore('readonly',store=>store.get(key));
  if(!Array.isArray(draft)){status.textContent='ما فيه مسودة محفوظة';return}
  const update=entry=>{
   const el=inputs().find(item=>item.name===entry.name);
   if(!el)return;
   if(el.type==='file'){
    const files=new DataTransfer();
    for(const file of entry.value)files.items.add(file);
    el.files=files.files;
   }else if(el.type==='checkbox')el.checked=entry.checked;
   else el.value=entry.value;
   el.dispatchEvent(new Event('change',{bubbles:true}));
  };
  const ordered=['company_id','selection_company_id','filter_company_id','employee_id','type'];
  for(const name of ordered){const value=draft.find(entry=>entry.name===name);if(value)update(value)}
  for(const entry of draft)if(!ordered.includes(entry.name))update(entry);
  status.textContent='تم استرجاع المسودة';
 }),actionButton('حذف المسودة',async()=>{await remove();status.textContent='تم حذف المسودة'}),status);
 form.querySelector('.form-actions').before(box);
 return remove;
}

async function openNotificationPreferences(){
 const prefs=await api('/web-push/preferences');
 openModal('خيارات تنبيهات الويب',formwrap([
  `<label><input type="checkbox" name="requests" ${prefs.requests?'checked':''}> تحديثات الطلبات</label>`,
  `<label><input type="checkbox" name="attendance" ${prefs.attendance?'checked':''}> تنبيهات الحضور</label>`,
  ...(['manager','admin'].includes(me.role)?[`<label><input type="checkbox" name="digest" ${prefs.digest?'checked':''}> ملخص الطلبات العادية من الساعة 9 صباحًا بتوقيت السعودية</label>`]:[]),
  field('quiet_start','بداية الهدوء بالساعة (توقيت السعودية)','number',prefs.quiet_start??'','min="0" max="23" step="1"'),
  field('quiet_end','نهاية الهدوء بالساعة (توقيت السعودية)','number',prefs.quiet_end??'','min="0" max="23" step="1"'),
  '<p class="full">المرضية وتصحيح البصمة يُرسلان فورًا إذا كان نوع التنبيه مفعّلًا.</p>',
 ]),async values=>{
  const hour=key=>values[key]===''?null:Number(values[key]);
  await api('/web-push/preferences',{requests:Boolean(values.requests),attendance:Boolean(values.attendance),digest:Boolean(values.digest),
   quiet_start:hour('quiet_start'),quiet_end:hour('quiet_end')});
  notify('تم حفظ خيارات التنبيهات');
 });
}
