/*
 * Radar de Pautas: layout de app no celular (até 768px) para Painel, Feed e Estatísticas PNCP.
 * Mesmo padrão da aba Transparência: navegação inferior fixa (Feed, Painel, PNCP,
 * Transparência, Menu), tabelas em cartões, janelas como folha de baixo e "puxar para
 * atualizar" no Painel e nas Estatísticas. Liga a classe body.rm-on (ver radar_mobile.css)
 * em qualquer aba que não seja a Transparência, que tem o layout próprio (body.mt-on).
 * Só muda a apresentação: os dados, filtros e botões são os mesmos do desktop.
 */
(function () {
  'use strict';

  var MQ = window.matchMedia ? window.matchMedia('(max-width: 768px)') : { matches: false };
  var TABELAS = ['pncp-ultimos-tbody', 'stats-top-contratos-tbody', 'pncp-modal-tbody'];
  var MODAIS = ['stitch-modal', 'pncp-modal', 'fontes-modal', 'pendencias-modal', 'pncp-edit-modal'];

  function $(id) { return document.getElementById(id); }
  function visivel(id) { var v = $(id); return !!v && !v.classList.contains('hidden'); }

  function vistaAtual() {
    if (visivel('view-transparencia')) { return 'transp'; }
    if (visivel('view-pncp-stats')) { return 'pncp'; }
    return document.body.classList.contains('feed-only') ? 'feed' : 'painel';
  }

  // ---- Navegação inferior
  var ITENS = [
    ['feed', 'feed', 'Feed'],
    ['painel', 'dashboard', 'Painel'],
    ['pncp', 'query_stats', 'PNCP'],
    ['transp', 'account_balance', 'Transparência'],
    ['menu', 'menu', 'Menu'],
  ];

  function irPara(k) {
    var trocar = window.switchMainView;
    if (k === 'menu') {
      if (typeof window.toggleMobileSidebar === 'function') { window.toggleMobileSidebar(true); }
      return;
    }
    if (typeof trocar !== 'function') { return; }
    if (k === vistaAtual()) { window.scrollTo({ top: 0, behavior: 'smooth' }); return; }
    if (k === 'feed') { trocar('feed', $('nav-btn-feed')); }
    else if (k === 'painel') { trocar('dashboard', $('nav-btn-dashboard')); window.scrollTo({ top: 0 }); }
    else if (k === 'pncp') { trocar('pncp-stats', $('nav-btn-pncp-stats')); }
    else if (k === 'transp') { trocar('transparencia', $('nav-btn-transparencia')); }
  }

  function montarNav() {
    if ($('rm-nav')) { return; }
    var nav = document.createElement('nav');
    nav.id = 'rm-nav';
    nav.className = 'rm-nav';
    nav.setAttribute('aria-label', 'Navegação do Radar');
    nav.innerHTML = ITENS.map(function (it) {
      return '<button type="button" data-rm="' + it[0] + '">' +
        '<span class="material-symbols-outlined" aria-hidden="true">' + it[1] + '</span><span>' + it[2] + '</span></button>';
    }).join('');
    nav.addEventListener('click', function (e) {
      var b = e.target.closest('[data-rm]');
      if (b) { irPara(b.dataset.rm); }
    });
    document.body.appendChild(nav);

    var ind = document.createElement('div');
    ind.id = 'rm-ptr';
    ind.className = 'rm-ptr';
    ind.setAttribute('aria-hidden', 'true');
    ind.innerHTML = '<span class="material-symbols-outlined">refresh</span>';
    document.body.appendChild(ind);
  }

  function marcarAtual() {
    var atual = vistaAtual();
    document.querySelectorAll('#rm-nav [data-rm]').forEach(function (b) {
      if (b.dataset.rm === atual) { b.setAttribute('aria-current', 'page'); } else { b.removeAttribute('aria-current'); }
    });
  }

  function sincronizar() {
    var on = MQ.matches && vistaAtual() !== 'transp';
    document.body.classList.toggle('rm-on', on);
    marcarAtual();
  }

  // ---- Tabelas largas viram cartões (a classe só tem efeito no celular; ver CSS)
  function marcarTabelas() {
    TABELAS.forEach(function (id) {
      var tb = $(id);
      var caixa = tb && tb.closest('.overflow-x-auto');
      if (caixa) { caixa.classList.add('rm-tabela'); }
    });
  }

  // ---- Puxar para atualizar no Painel e nas Estatísticas (o Feed já tem o seu, radar_feed.js)
  async function atualizar() {
    var tarefas = [];
    if (typeof window.radarAutoAtualizar === 'function') { tarefas.push(window.radarAutoAtualizar()); }
    if (vistaAtual() === 'pncp') {
      if (typeof window.loadPncpEstatisticas === 'function') { tarefas.push(window.loadPncpEstatisticas()); }
    } else if (typeof window.loadPautasAndStats === 'function') {
      tarefas.push(window.loadPautasAndStats());
    }
    try { await Promise.all(tarefas); } catch (e) { /* cada bloco mostra o próprio erro */ }
  }

  function algumModalAberto() { return MODAIS.some(visivel); }

  function ligarPuxar() {
    var ind = $('rm-ptr');
    var y0 = null, x0 = 0, dy = 0, puxando = false, ocupado = false;
    var LIM = 72;
    function pode() {
      var v = vistaAtual();
      return document.body.classList.contains('rm-on') && (v === 'painel' || v === 'pncp');
    }
    document.addEventListener('touchstart', function (e) {
      if (!pode() || ocupado || algumModalAberto() || window.scrollY > 0) { y0 = null; return; }
      if (e.target.closest('#rm-nav, #app-sidebar, header, .overflow-x-auto, #hero-selos, #hero-acoes')) { y0 = null; return; }
      y0 = e.touches[0].clientY; x0 = e.touches[0].clientX; dy = 0; puxando = false;
    }, { passive: true });
    document.addEventListener('touchmove', function (e) {
      if (y0 === null) { return; }
      dy = e.touches[0].clientY - y0;
      if (!puxando && Math.abs(e.touches[0].clientX - x0) > Math.abs(dy)) { y0 = null; return; }
      if (dy <= 0 || window.scrollY > 0) { if (puxando) { ind.style.opacity = '0'; } puxando = false; return; }
      puxando = true;
      if (e.cancelable) { e.preventDefault(); }
      var d = Math.min(dy * 0.5, LIM + 20);
      ind.classList.remove('settle');
      ind.style.opacity = String(Math.min(1, d / LIM));
      ind.style.transform = 'translateY(' + d + 'px) rotate(' + (d * 4) + 'deg)';
    }, { passive: false });
    document.addEventListener('touchend', async function () {
      if (y0 === null) { return; }
      y0 = null;
      if (!puxando) { return; }
      puxando = false;
      ind.classList.add('settle');
      if (dy * 0.5 < LIM) { ind.style.opacity = '0'; ind.style.transform = ''; return; }
      ocupado = true;
      ind.style.transform = 'translateY(' + LIM + 'px)';
      ind.classList.add('go');
      try { await atualizar(); } finally {
        ind.classList.remove('go');
        ind.style.opacity = '0';
        ind.style.transform = '';
        ocupado = false;
      }
    });
  }

  // ---- Atalho do app instalado: /?aba=pncp abre direto nas Estatísticas PNCP.
  function abrirPorLink() {
    var q = new URLSearchParams(window.location.search);
    if (q.get('aba') === 'pncp' && typeof window.switchMainView === 'function') {
      window.switchMainView('pncp-stats', $('nav-btn-pncp-stats'));
    }
  }

  // ---- Sino: no celular abre o mesmo painel "Alertas" que sobe de baixo na Transparência
  // (radar_transp_mobile.js, window.radarAlertas). A lista e as ações são as mesmas do
  // dropdown do desktop (renderNotifications e a linha de avisos do radar_push.js).
  function ligarSino() {
    var original = window.toggleNotificationsDropdown;
    if (typeof original !== 'function') { return; }
    window.toggleNotificationsDropdown = function (forcar) {
      var sheet = window.radarAlertas && window.radarAlertas.abrir;
      if (forcar !== false && document.body.classList.contains('rm-on') && typeof sheet === 'function') {
        original(false); // garante o dropdown fechado
        sheet({ tema: 'light' });
        return;
      }
      return original.apply(this, arguments);
    };
  }

  function iniciar() {
    montarNav();
    ligarSino();
    marcarTabelas();
    // Envolve a troca de aba (já envolvida pela Transparência) para manter a barra em dia.
    var trocarOriginal = window.switchMainView;
    if (typeof trocarOriginal === 'function') {
      window.switchMainView = function () {
        var r = trocarOriginal.apply(this, arguments);
        sincronizar();
        return r;
      };
    }
    // O botão "Capa & Feed" da barra lateral rola até o feed sem trocar de aba.
    var botaoPainel = $('nav-btn-dashboard');
    if (botaoPainel) { botaoPainel.addEventListener('click', function () { setTimeout(sincronizar, 0); }); }
    if (MQ.addEventListener) { MQ.addEventListener('change', sincronizar); } else if (MQ.addListener) { MQ.addListener(sincronizar); }
    ligarPuxar();
    abrirPorLink();
    sincronizar();
  }

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', iniciar); } else { iniciar(); }

  window.radarMobile = { ativo: function () { return document.body.classList.contains('rm-on'); }, irPara: irPara, sincronizar: sincronizar };
})();
