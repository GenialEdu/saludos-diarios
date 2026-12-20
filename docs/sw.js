/* Service worker de JJ Genial Labs · Saludos diarios.
   Network-first: siempre intenta la red; solo usa caché si no hay conexión.
   Así nunca se muestran páginas viejas "congeladas". */
const CACHE = 'saludos-diarios-v3';

self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) {
    return c.addAll(['./', './index.html', './estilos.css', './comun.js', './compartir.js', './manifest.webmanifest']);
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.hostname !== self.location.hostname) return;  // no tocar Supabase/Gemini/Telegram

  e.respondWith(
    fetch(e.request).then(function (r) {
      if (r && r.status === 200) {
        const copia = r.clone();
        caches.open(CACHE).then(function (c) { c.put(e.request, copia); });
      }
      return r;
    }).catch(function () {
      return caches.match(e.request).then(function (resp) {
        return resp || caches.match('./index.html');
      });
    })
  );
});
