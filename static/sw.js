/*
 * Service worker do Radar de Pautas (app instalado na Tela de Início).
 *
 * Notificações push e um cache básico para abrir sem internet:
 * - páginas (/ e /dashboard) e arquivos de /static/ (inclui o Tailwind compilado): rede primeiro; o cache só
 *   entra quando não há conexão, então com internet o painel mostra sempre o servidor;
 * - fontes do Google (CDN): usa o que já foi baixado e renova em segundo plano.
 * - quando chega a notificação de pautas novas, baixa o feed e guarda (radar-feed-v1), para o
 *   app abrir já com elas, mesmo antes de o servidor responder.
 * As demais respostas da API não passam por aqui: o último carregamento da aba
 * Transparência fica no próprio aparelho (radar_transp_mobile.js), com "dados de [data/hora]".
 */
var CACHE = 'radar-shell-v12';
// Feed guardado (mesmo formato de static/painel/painel_guardado.js).
var FEED_CACHE = 'radar-feed-v1';
var FEED_CHAVE = '/__radar/feed-guardado';
var CDN = ['https://fonts.googleapis.com', 'https://fonts.gstatic.com'];

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (nomes) {
      return Promise.all(nomes.filter(function (n) { return n.indexOf('radar-shell-') === 0 && n !== CACHE; })
        .map(function (n) { return caches.delete(n); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function guardar(req, res) {
  if (res && (res.ok || res.type === 'opaque')) {
    var copia = res.clone();
    caches.open(CACHE).then(function (c) { c.put(req, copia); });
  }
  return res;
}

function redePrimeiro(req, chave) {
  return fetch(req).then(function (res) { return guardar(chave || req, res); }).catch(function () {
    return caches.match(chave || req).then(function (r) { return r || Response.error(); });
  });
}

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') { return; }
  var url = new URL(req.url);
  if (url.origin === self.location.origin) {
    if (url.pathname.indexOf('/api/') === 0) { return; }
    if (req.mode === 'navigate' && (url.pathname === '/' || url.pathname === '/dashboard')) {
      // Uma cópia só da página, qualquer que seja a query (?aba=transparencia).
      event.respondWith(redePrimeiro(req, new Request(url.origin + url.pathname)));
      return;
    }
    if (url.pathname.indexOf('/static/') === 0 || url.pathname === '/manifest.webmanifest' || url.pathname === '/apple-touch-icon.png') {
      event.respondWith(redePrimeiro(req));
    }
    return;
  }
  if (CDN.some(function (o) { return req.url.indexOf(o) === 0; })) {
    event.respondWith(caches.match(req).then(function (hit) {
      var rede = fetch(req).then(function (res) { return guardar(req, res); }).catch(function () { return hit || Response.error(); });
      return hit || rede;
    }));
  }
});

function json(url) {
  return fetch(url, { cache: 'no-store', credentials: 'same-origin' }).then(function (r) {
    if (!r.ok) { throw new Error('HTTP ' + r.status); }
    return r.json();
  });
}

function renovarFeedGuardado() {
  return Promise.all([
    json('/api/pautas?sort=recentes&campos=painel'),
    json('/api/stats').catch(function () { return null; }),
    json('/api/pautas/cascata').catch(function () { return null; })
  ]).then(function (r) {
    var dados = { pautas: r[0], stats: r[1], cascata: r[2], salvo_em: new Date().toISOString() };
    return caches.open(FEED_CACHE).then(function (c) {
      return c.put(FEED_CHAVE, new Response(JSON.stringify(dados), { headers: { 'Content-Type': 'application/json; charset=utf-8' } }));
    });
  }).catch(function () { /* sem rede agora: o app busca ao abrir */ });
}

self.addEventListener('push', function (event) {
  var dados = {};
  try { dados = event.data ? event.data.json() : {}; } catch (e) { dados = { body: event.data ? event.data.text() : '' }; }
  var titulo = dados.title || 'Radar de Pautas';
  var opcoes = {
    body: dados.body || 'Há novidades no Radar.',
    icon: '/static/icons/icon-192.png',
    badge: '/static/icons/icon-192.png',
    tag: dados.tag || 'radar',
    renotify: true,
    data: { url: dados.url || '/' }
  };
  var tarefas = [self.registration.showNotification(titulo, opcoes)];
  if ((dados.tag || '') === 'radar-pautas') { tarefas.push(renovarFeedGuardado()); }
  event.waitUntil(Promise.all(tarefas));
});

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var destino = new URL((event.notification.data && event.notification.data.url) || '/', self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (janelas) {
      for (var i = 0; i < janelas.length; i++) {
        var j = janelas[i];
        if (new URL(j.url).origin === self.location.origin && 'focus' in j) {
          if ('navigate' in j) { j.navigate(destino); }
          return j.focus();
        }
      }
      return self.clients.openWindow(destino);
    })
  );
});
