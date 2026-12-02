// Простой кэш статических файлов; модель и API всегда с сети.
const CACHE = 'tynys-v17';
const ASSETS = ['/', '/style.css', '/app.js', '/risk.js', '/account.js', '/i18n.js', '/kk.js', '/chat.js', '/settings.js', '/onboard.js', '/doctor.js', '/mascot.js', '/admin.js', '/plans.js', '/qr.js', '/screening.js', '/dicom.js', '/ct.js', '/night.js', '/rehab.js', '/icon.svg', '/manifest.webmanifest', '/fonts/onest-cyrillic.woff2', '/fonts/onest-latin.woff2'];
self.addEventListener('install', (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting())));
self.addEventListener('activate', (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname.startsWith('/api/') || u.pathname === '/model.json') return;
  e.respondWith(fetch(e.request).then((r) => { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); return r; }).catch(() => caches.match(e.request)));
});
