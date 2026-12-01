// Run only against a disposable demo.py instance; never a real employee database.
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
try{const context=await browser.newContext({viewport:{width:1440,height:1100},permissions:['geolocation'],geolocation:{latitude:30.1390381,longitude:31.2558794,accuracy:10}});const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
async function login(role,user,password){await page.goto(process.env.EHKAM_TEST_URL||'http://127.0.0.1:8896');await page.locator(`[name=account_role][value=${role}]`).check();await page.locator('[name=username]').fill(user);await page.locator('[name=password]').fill(password);await page.locator('#loginForm [type=submit]').click();await page.locator('#shell').waitFor({state:'visible'});await page.locator('#nav button').first().waitFor()}
async function logout(){await page.locator('#logout').click();await page.locator('#login').waitFor({state:'visible'})}
await login('employee','employee_demo','DemoEmp@2026');await page.locator('.emp-profile').waitFor();assert((await page.locator('.emp-profile').innerText()).includes('سارة'));
await page.locator('[data-nav=my_requests]').click();await page.locator('#personalRequest').click();await page.locator('[name=type]').selectOption('open');await page.locator('[name=title]').fill('اختبار إصدار تجريبي');await page.locator('[name=notes]').fill('طلب متصفح تجريبي');await page.locator('#modal [type=submit]').click();await page.locator('#modal').waitFor({state:'hidden'});
await page.locator('[data-nav=attendance]').click();
await page.locator('#geoPunch').click();
await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('تم تسجيل الحضور بنجاح'));
await page.locator('#geoCheckout:disabled').waitFor();await logout();
await login('manager','supervisor_demo','DemoSuper@2026');
await page.locator('[data-nav=work_tasks]').click();await page.locator('[name=taskEmployee]').selectOption('2');await page.locator('#assignTask').click();
await page.locator('[name=title]').fill('مهمة المتصفح التجريبية');
await page.locator('#modal [type=submit]').click();await page.locator('#modal').waitFor({state:'hidden'});await logout();
await login('employee','employee_demo','DemoEmp@2026');await page.locator('[data-nav=work_tasks]').click();
await page.locator('[data-task-action=submitted]').click();await page.locator('#main').getByText('بانتظار الاعتماد',{exact:false}).waitFor();await logout();
await login('manager','supervisor_demo','DemoSuper@2026');
await page.locator('[data-nav=work_tasks]').click();await page.locator('[name=taskEmployee]').selectOption('2');await page.locator('[data-task-action=approved]').click();
await page.locator('#main').getByText('معتمدة',{exact:false}).waitFor();await logout();
await login('employee','employee_demo','DemoEmp@2026');await page.locator('[data-nav=attendance]').click();
await page.locator('#geoCheckout').click();await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('تم تسجيل الانصراف بنجاح'));await logout();
await login('manager','supervisor_demo','DemoSuper@2026');await page.locator('#main button',{hasText:'التفاصيل'}).first().click();page.once('dialog',d=>d.accept('موافقة تجريبية'));await page.locator('[data-status=approved]').click();await page.locator('#modal').waitFor({state:'hidden'});await page.locator('#main button',{hasText:'التفاصيل'}).first().click();await page.locator('#modal').waitFor({state:'visible'});assert((await page.locator('#modal').innerText()).includes('supervisor_demo'));await page.locator('#closeModal').click();await logout();
await login('admin','director_demo','DemoDirector@2026');await page.locator('.grid').waitFor();await logout();await login('admin','admin_demo','DemoAdmin@2026');await page.locator('.grid').waitFor();await page.screenshot({path:'/workspace/ehkam-demo-screen.png',fullPage:true});assert.deepEqual(errors,[]);console.log('PASS: all four demo logins, employee request, supervisor approval/history, geofence check-in and checkout; no browser JS errors');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
