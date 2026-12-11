// SpoorTracker Service Worker — safe PWA shell + immutable asset cache.
// Runtime API/WebSocket traffic is never intercepted, so live data cannot go stale.
const CACHE = 'spoortracker-v86-stitch-transplant';
const APP_SHELL = '/';
const STATIC = [APP_SHELL, '/manifest.json', '/favicon.svg', '/favicon.ico', '/icon-192.png', '/icon-512.png'];
// Hashed assets in een eigen, begrensde cache: trimmen raakt zo nooit de
// app-shell (die moet offline beschikbaar blijven), en assets van oude builds
// stapelen niet op tot een handmatige cache-bump.
const ASSET_CACHE = `${CACHE}-assets`;
const OWN_CACHES = new Set([CACHE, ASSET_CACHE]);
const MAX_ASSET_ENTRIES = 70;

async function notifyClients(message) {
  const clients = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
  clients.forEach(client => {
    try { client.postMessage(message); } catch (_) {}
  });
}

self.addEventListener('install', event => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE)
      .then(cache => Promise.allSettled(STATIC.map(path => cache.add(path))))
      .catch(() => undefined)
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    Promise.resolve()
      .then(() => (self.registration.navigationPreload ? self.registration.navigationPreload.enable() : undefined))
      .then(() => caches.keys())
      .then(async keys => {
        const oldSpoorCaches = keys.filter(key => key.startsWith('spoortracker-') && !OWN_CACHES.has(key));
        await Promise.all(oldSpoorCaches.map(key => caches.delete(key)));
        if (oldSpoorCaches.length > 0) {
          await notifyClients({ type: 'SW_UPDATED', cache: CACHE, previousCaches: oldSpoorCaches });
        }
      })
      .catch(() => undefined)
  );
  self.clients.claim();
});

self.addEventListener('message', event => {
  if (event.data && event.data.type === 'SKIP_WAITING') self.skipWaiting();
});

function safeRequestUrl(request) {
  try { return new URL(request.url, self.location.origin); } catch (_) { return null; }
}

function isRuntimeRequest(request) {
  const url = safeRequestUrl(request);
  if (!url) return true;
  return (
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/ws/') ||
    url.pathname === '/health' ||
    url.pathname.startsWith('/webhook/')
  );
}

function isCacheableRequest(request) {
  const url = safeRequestUrl(request);
  if (!url) return false;
  if (!['http:', 'https:'].includes(url.protocol)) return false;
  if (url.protocol !== self.location.protocol) return false;
  if (url.origin !== self.location.origin) return false;
  if (isRuntimeRequest(request)) return false;
  if (request.method !== 'GET') return false;
  if (request.headers.has('range')) return false;
  if (request.cache === 'only-if-cached' && request.mode !== 'same-origin') return false;
  return true;
}

function isImmutableAsset(request) {
  const url = safeRequestUrl(request);
  if (!url) return false;
  return url.pathname.startsWith('/assets/') || /\/(icon-(192|512)\.png|favicon\.(svg|ico))$/.test(url.pathname);
}

function shouldStoreResponse(response) {
  if (!response || !response.ok || response.type === 'opaque' || response.status === 206 || response.status === 304) return false;
  const cacheControl = response.headers.get('Cache-Control') || '';
  if (/no-store/i.test(cacheControl)) return false;
  return true;
}

async function trimAssetCache(cache) {
  // cache.keys() geeft invoegvolgorde: de oudste (vorige builds) gaan eerst.
  const keys = await cache.keys();
  if (keys.length <= MAX_ASSET_ENTRIES) return;
  await Promise.all(keys.slice(0, keys.length - MAX_ASSET_ENTRIES).map(key => cache.delete(key)));
}

async function cacheFirst(request) {
  const cached = await caches.match(request, { ignoreSearch: request.mode === 'navigate' });
  if (cached) return cached;
  const response = await fetch(request, { cache: 'no-cache' });
  if (shouldStoreResponse(response)) {
    const clone = response.clone();
    caches.open(ASSET_CACHE).then(async cache => {
      await cache.put(request, clone);
      await trimAssetCache(cache);
    }).catch(() => {});
  }
  return response;
}

async function networkFirst(request, preloadResponsePromise) {
  const preloaded = await preloadResponsePromise;
  const response = preloaded || await fetch(request, { cache: request.mode === 'navigate' ? 'no-cache' : 'default' });
  if (shouldStoreResponse(response)) {
    const clone = response.clone();
    const cacheKey = request.mode === 'navigate' ? APP_SHELL : request;
    // Shell en andere niet-gehashte bestanden: vaste set sleutels, geen trim.
    caches.open(CACHE).then(cache => cache.put(cacheKey, clone)).catch(() => {});
  }
  return response;
}

async function offlineFallback(request) {
  const cached = await caches.match(request);
  if (cached) return cached;

  // Deep-linked SPA routes zoals /board?train=... moeten offline terugvallen
  // op de app shell in plaats van een lege browserfout te tonen.
  if (request.mode === 'navigate') {
    const shell = await caches.match(APP_SHELL, { ignoreSearch: true });
    if (shell) return shell;
    return new Response('SpoorTracker is offline en de app-shell is nog niet gecachet.', {
      status: 503,
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' },
    });
  }

  return new Response('Offline', {
    status: 503,
    headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' },
  });
}

self.addEventListener('fetch', event => {
  if (!isCacheableRequest(event.request)) return;

  event.respondWith(
    (isImmutableAsset(event.request) ? cacheFirst(event.request) : networkFirst(event.request, event.preloadResponse))
      .catch(() => offlineFallback(event.request))
  );
});
