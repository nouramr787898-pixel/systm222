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

 const preference = 'ehkam_push_opt_in';
 let wantsPush = false;
 let setup;
 let subscribed;

 function remember(value) {
  try { localStorage.setItem(preference, String(value)); } catch {}
 }
 function optedIn() {
  if (wantsPush) return true;
  try {
   const value = localStorage.getItem(preference);
   return value === 'pending' || value === String(me.id);
  } catch { return false; }
 }
 function updateBanner() {
  banner.hidden = Notification.permission !== 'default';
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
   const subscription = current || await worker.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});
   await api('/web-push/subscribe', subscription.toJSON());
   subscribed = subscription;
   remember(me.id);
   updateBanner();
   enable.hidden = true;
   test.hidden = false;
   showStatus('إشعارات الجوال مفعّلة على هالجهاز.');
  })();
  try { await setup; } finally { setup = null; }
 }
 async function restore() {
  updateBanner();
  if (!me || me.must_change_password || Notification.permission !== 'granted' || !optedIn()) return;
  try { await subscribe(); }
  catch { showStatus('ما قدرنا نفعّل الإشعارات الحين. جرّب مرة ثانية.'); }
 }
 function openSettings() {
  const denied = Notification.permission === 'denied';
  showStatus(denied ? 'الإشعارات مقفّلة من إعدادات جهازك.' :
   subscribed ? 'إشعارات الجوال مفعّلة على هالجهاز.' : '');
  enable.hidden = denied || Boolean(subscribed);
  test.hidden = denied || !subscribed;
  guide.showModal();
 }
 window.addEventListener('focus', () => {
  updateBanner();
  if (guide.open) enable.hidden = Notification.permission === 'denied' || Boolean(subscribed);
 });
 const showNotifications = notificationsPage;
 notificationsPage = async function () {
  await showNotifications();
  if (view !== 'notifications') return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'secondary';
  button.textContent = 'إشعارات الجوال';
  button.onclick = openSettings;
  document.getElementById('main').prepend(button);
 };
 async function allowNotifications() {
  launch.disabled = enable.disabled = true;
  try {
   const permission = Notification.permission === 'default' ? await Notification.requestPermission() : Notification.permission;
   updateBanner();
   if (permission !== 'granted') {
    enable.hidden = permission === 'denied';
    if (guide.open && permission === 'denied') showStatus('الإشعارات مقفّلة من إعدادات جهازك.');
    return;
   }
   wantsPush = true;
   remember('pending');
   if (!me || me.must_change_password) return;
   await subscribe();
  } catch {
   const message = 'ما قدرنا نفعّل الإشعارات الحين. جرّب مرة ثانية.';
   if (guide.open) showStatus(message);
   else notify(message, true);
  } finally {
   launch.disabled = enable.disabled = false;
  }
 }
 launch.onclick = enable.onclick = allowNotifications;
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
