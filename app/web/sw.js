/* Asks the server for the newest version each time, so files from two versions never mix. */
/* Keeps only the app's own files, so it opens without a connection. Nothing from /api is ever stored. */
const CACHE = 'lumina-shell-8', FILES = ['/', '/app.css', '/app.js', '/hints.js', '/abbr.js', '/labcheck.js', '/claims.js', '/fhir.js', '/jsqr.js', '/labpdf.js', '/pdf.min.js', '/pdf.worker.min.js', '/baloo2.woff2', '/figtree.woff2', '/icon-192.png', '/manifest.webmanifest'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES))); self.skipWaiting(); });
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== CACHE).map(x => caches.delete(x)))).then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !FILES.includes(u.pathname)) return;
  e.respondWith(fetch(u.href, {cache: 'no-cache'}).then(r => { if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(u.pathname, copy)); } return r; }).catch(() => caches.match(u.pathname)));
});
