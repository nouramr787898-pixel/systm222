(() => {
 const banner = document.getElementById('pushBanner');
 const guide = document.getElementById('pushGuide');
 const enable = document.getElementById('pushEnable');
 const launch = document.getElementById('pushOpen');
 const test = document.getElementById('pushTest');
 const status = document.getElementById('pushStatus');
 const installed = navigator.standalone === true || matchMedia('(display-mode: standalone), (display-mode: fullscreen), (display-mode: minimal-ui)').matches;
 if (!installed || !window.isSecureContext || !('Notification' in window) ||
     !('PushManager' in window) || !('serviceWorker' in navigator)) return;

 const isIOS = navigator.standalone === true || /iPhone|iPad|iPod/.test(navigator.userAgent) ||
  (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
 document.getElementById(isIOS ? 'pushIOSSteps' : 'pushAndroidSteps').hidden = false;
 let wantsPush = false;
 let setup;
 let subscribed;

 function remember(id) {
  try { localStorage.setItem('ehkam_push_opt_in', String(id)); } catch {}
 }
 function remembered(id) {
  try { return localStorage.getItem('ehkam_push_opt_in') === String(id); } catch { return false; }
 }
 function showStatus(message) {
  status.textContent = message;
  translatePage();
 }
 async function subscribe() {
  if (setup) return setup;
  setup = (async () => {
   const {public_key} = await api('/web-push/key');
   await navigator.serviceWorker.register('/web-push-worker.js');
   const worker = await navigator.serviceWorker.ready;
   const value = public_key.replace(/-/g, '+').replace(/_/g, '/');
   const key = Uint8Array.from(atob(value + '='.repeat((4 - value.length % 4) % 4)), c => c.charCodeAt(0));
   let current = await worker.pushManager.getSubscription();
   const previous = current?.options.applicationServerKey;
   const priorKey = previous ? new Uint8Array(previous) : null;
   if (priorKey && (priorKey.length !== key.length || !key.every((byte, index) => byte === priorKey[index]))) {
    await current.unsubscribe();
    current = null;
   }
   subscribed = current || await worker.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});
   await api('/web-push/subscribe', subscribed.toJSON());
   remember(me.id);
   banner.hidden = true;
   enable.hidden = true;
   test.hidden = false;
   showStatus('إشعارات الجوال مفعّلة على هالجهاز.');
  })();
  try { await setup; } finally { setup = null; }
 }
 async function restore() {
  if (!me || me.must_change_password || Notification.permission !== 'granted' || !(wantsPush || remembered(me.id))) return;
  try { await subscribe(); }
  catch { banner.hidden = false; }
 }
 banner.hidden = false;
 function openGuide() {
  const denied = Notification.permission === 'denied';
  showStatus(denied ? 'الإذن مقفّل. اتبع الخطوات من إعدادات جهازك، وبعدها ارجع وجرب مرة ثانية.' :
   subscribed ? 'إشعارات الجوال مفعّلة على هالجهاز.' : '');
  enable.hidden = denied || Boolean(subscribed);
  test.hidden = denied || !subscribed;
  guide.showModal();
 }
 launch.onclick = openGuide;
 window.addEventListener('focus', () => {
  if (guide.open && !subscribed) enable.hidden = Notification.permission === 'denied';
 });
 const showNotifications = notificationsPage;
 notificationsPage = async function () {
  await showNotifications();
  if (view !== 'notifications') return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'secondary';
  button.textContent = 'إشعارات الجوال';
  button.onclick = openGuide;
  document.getElementById('main').prepend(button);
 };
 enable.onclick = async () => {
  enable.disabled = true;
  try {
   const permission = Notification.permission === 'default' ? await Notification.requestPermission() : Notification.permission;
   if (permission !== 'granted') {
    enable.hidden = permission === 'denied';
    showStatus('الإذن ما تفعّل. تقدر تفعّله من إعدادات جهازك بالخطوات اللي فوق.');
    return;
   }
   wantsPush = true;
   if (typeof me === 'undefined' || !me || me.must_change_password) {
    showStatus('سجّل دخولك عشان نربط إشعارات هالجهاز بحسابك.');
    return;
   }
   await subscribe();
  } catch {
   showStatus('ما قدرنا نفعّل الإشعارات الحين. جرّب مرة ثانية.');
  } finally {
   enable.disabled = false;
  }
 };
 test.onclick = async () => {
  test.disabled = true;
  try {
   await api('/web-push/test',{endpoint:subscribed.endpoint});
   showStatus('أرسلنا طلب إشعار تجريبي. شيّك على إشعارات الجوال.');
  } catch (error) { showStatus(error.message); }
  finally { test.disabled = false; }
 };
 document.addEventListener('ehkam:login', restore);
 if (typeof me !== 'undefined') restore();
})();
