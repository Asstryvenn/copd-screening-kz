// Простой кэш статических файлов; модель и API всегда с сети.
const CACHE = 'tynys-v22';
const ASSETS = ['/', '/style.css', '/app.js', '/risk.js', '/account.js', '/i18n.js', '/kk.js', '/chat.js', '/settings.js', '/onboard.js', '/doctor.js', '/mascot.js', '/motion.js', '/admin.js', '/plans.js', '/qr.js', '/screening.js', '/dicom.js', '/ct.js', '/night.js', '/rehab.js', '/streak.js', '/pharm.js', '/sos.js', '/coach.js', '/icon.svg', '/manifest.webmanifest', '/fonts/onest-cyrillic.woff2', '/fonts/onest-cyrillic-ext.woff2', '/fonts/onest-latin.woff2', '/fonts/literata-cyrillic.woff2', '/fonts/literata-cyrillic-ext.woff2', '/fonts/literata-latin.woff2'];
self.addEventListener('install', (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting())));
self.addEventListener('activate', (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname.startsWith('/api/') || u.pathname === '/model.json') return;
  e.respondWith(fetch(e.request).then((r) => { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); return r; }).catch(() => caches.match(e.request)));
});

// ---------- напоминания о серии (Web Push) ----------
self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { body: e.data && e.data.text() }; }
  e.waitUntil(self.registration.showNotification(d.title || 'Tynys', { body: d.body || '', icon: '/icon.svg', badge: '/icon.svg', tag: d.tag || 'tynys', renotify: true, data: { url: d.url || '/' } }));
});
self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((cs) => {
    for (const c of cs) { if ('focus' in c) { c.navigate(url).catch(() => {}); return c.focus(); } }
    return self.clients.openWindow(url);
  }));
});
