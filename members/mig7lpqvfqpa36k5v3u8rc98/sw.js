// Service worker do DashAgro (área de membros) — PWA pra uso pessoal.
// Escopo definido pela própria localização deste arquivo (mesma pasta do
// index.html). Cache com nome versionado; caches de versões antigas são
// apagados no evento "activate".

const CACHE_VERSION = 'dashagro-cache-v1';

const CORE_ASSETS = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icon-192.png',
  './icon-512.png',
  './icon-512-maskable.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => cache.addAll(CORE_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== CACHE_VERSION)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

function isChartJsCdn(url) {
  return url.hostname === 'cdnjs.cloudflare.com' && url.pathname.includes('/Chart.js/');
}

function isLocalStaticAsset(url) {
  return /\/(manifest\.webmanifest|icon-192\.png|icon-512\.png|icon-512-maskable\.png)$/.test(
    url.pathname
  );
}

// network-first: os dados do dashboard são atualizados toda sexta-feira —
// com internet, nunca deve servir uma versão velha do cache por engano.
// Só cai pro cache quando a rede falha (offline).
async function networkFirst(request) {
  const cache = await caches.open(CACHE_VERSION);
  try {
    const response = await fetch(request);
    if (response && response.ok) {
      cache.put(request, response.clone());
    }
    return response;
  } catch (err) {
    const cached = await cache.match(request);
    if (cached) return cached;
    throw err;
  }
}

// cache-first: assets estáticos que não mudam (lib externa, ícones,
// manifesto) — evita rebuscar da rede toda vez e garante que o app abra
// offline depois da primeira visita.
async function cacheFirst(request) {
  const cache = await caches.open(CACHE_VERSION);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  // respostas "opaque" (recurso cross-origin sem CORS, como o <script> do
  // Chart.js servido pelo cdnjs) sempre vêm com ok:false e status:0 mesmo
  // quando a busca deu certo — não dá pra inspecionar o conteúdo, mas ainda
  // dá, e precisa, cachear mesmo assim, senão o CDN nunca fica disponível
  // offline.
  if (response && (response.ok || response.type === 'opaque')) {
    cache.put(request, response.clone());
  }
  return response;
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // navegação (abrir/recarregar o app) e o próprio index.html
  if (req.mode === 'navigate' || url.pathname.endsWith('/index.html')) {
    event.respondWith(networkFirst(req));
    return;
  }

  // Chart.js via CDN (cdnjs)
  if (isChartJsCdn(url)) {
    event.respondWith(cacheFirst(req));
    return;
  }

  // ícones e manifesto, servidos do mesmo site
  if (url.origin === self.location.origin && isLocalStaticAsset(url)) {
    event.respondWith(cacheFirst(req));
    return;
  }
});
