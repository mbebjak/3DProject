// Keeps the app itself on the phone: answers from the stored copy and refreshes it in the background (a new version shows at the
// next start). The models are stored by data.js.
const CACHE = 'app', FILES = ['./', 'style.css', 'app.js', 'data.js', 'build.js', 'view.js', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png',
  'vendor/three/three.module.min.js', 'vendor/three/controls/OrbitControls.js', 'vendor/three/loaders/GLTFLoader.js',
  'vendor/three/environments/RoomEnvironment.js', 'vendor/three/utils/BufferGeometryUtils.js',
  ...[400, 500, 600].flatMap(w => [`vendor/barlow/barlow-latin-${w}-normal.woff2`, `vendor/barlow/barlow-latin-ext-${w}-normal.woff2`])];
const MODELS = new URL('models/', self.registration.scope).href;
addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES)).then(() => skipWaiting())));
addEventListener('activate', e => e.waitUntil(clients.claim()));
addEventListener('fetch', e => {
  const u = e.request.url;
  if (e.request.method !== 'GET' || !u.startsWith(self.registration.scope) || u.startsWith(MODELS)) return;
  const key = e.request.mode === 'navigate' ? self.registration.scope : u;
  e.respondWith(caches.open(CACHE).then(async c => {
    const old = await c.match(key), fresh = fetch(key, {cache: 'no-cache'}).then(async r => { if (r.ok) await c.put(key, r.clone()); return r });
    if (!old) return fresh;
    e.waitUntil(fresh.catch(() => {}));
    return old;
  }));
});
