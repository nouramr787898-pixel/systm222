self.addEventListener('push', event => {
 let data = {};
 try { data = event.data?.json() || {}; } catch {}
 const target = Number.isSafeInteger(data.request_id) && data.request_id > 0
  ? '/#request-' + data.request_id : '/#notifications';
 event.waitUntil(self.registration.showNotification('إحكام المسار', {
  body: typeof data.body === 'string' ? data.body : 'عندك تحديث جديد في إحكام المسار.',
  icon: '/ehkam-app-192.png',
  tag: Number.isSafeInteger(data.id) ? 'ehkam-' + data.id : undefined,
  data: {target},
 }));
});

self.addEventListener('notificationclick', event => {
 event.notification.close();
 const target = event.notification.data?.target;
 const url = new URL(typeof target === 'string' && /^\/#(?:request-\d+|notifications)$/.test(target) ? target : '/', self.location.origin);
 event.waitUntil((async () => {
  const windows = await self.clients.matchAll({type:'window'});
  const current = windows.find(client => new URL(client.url).origin === self.location.origin);
  if (current) {
   if (current.url === url.href) {
    current.postMessage({type:'ehkam-notification-open',hash:url.hash});
    return current.focus();
   }
   try {
    const updated = await current.navigate(url.href);
    if (updated) return updated.focus();
   } catch {}
  }
  return self.clients.openWindow(url.href);
 })());
});
