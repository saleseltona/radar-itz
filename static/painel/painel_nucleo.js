/*
 * Painel do Radar (painel_nucleo.js): Estado do painel, utilitários, carregamento inicial, capa do dia e feed de pautas.
 * Script clássico (não módulo): as funções ficam globais porque o HTML as chama em onclick.
 * Os arquivos de static/painel/ carregam em ordem, sem defer, onde antes ficava o <script> embutido.
 */
let pautasData = [];
let archivedPautasData = [];
let fontesData = [];
let pendenciasData = [];
let currentCategory = 'todas';
let currentTimeDays = 7;
let currentSortOrder = 'recentes';
let showingArchivedPautas = false;
let archivedPautasCount = 0;
let ultimasPautasVisiveis = [];
let ultimasNovas = [];
const CARDS_POR_VEZ = 60;
let limiteCards = CARDS_POR_VEZ;
let currentOpenPautaId = '';
let currentPncpYear = '';
let currentPncpOrgao = '';
let currentStatsYear = '';
let currentStatsOrgao = '';
let currentPncpModalUnidade = '';
let pncpStatsLoaded = false;
let pncpModalPage = 1;
let pncpModalTimer = null;
let pncpShowOnlyIgnored = false;
let currentStorageBackend = 'sqlite';
const pncpContractsCache = {};

let transparenciaLoaded = false;
let currentTranspYear = '2026';
let currentTranspSubtab = 'receitas';
let currentTranspAlerta = 'TODOS';
let currentTranspCruzPage = 1;
let currentTranspDispPage = 1;
let currentTranspDispCat = '';
let transpCruzTimer = null;
let transpDispTimer = null;

const DEFAULT_KEYWORDS = ['dispensa', 'inexigibilidade', 'alagamento', 'socorrão', 'interdição'];

// ---------------------------
// Utilitários
// ---------------------------
function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

// Só deixa passar links http(s): bloqueia javascript:, data: e afins vindos de dados coletados.
function safeUrl(u, fallback = '#') {
  const txt = String(u == null ? '' : u).trim();
  if (!txt) return fallback;
  try {
    const parsed = new URL(txt, window.location.href);
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:') ? parsed.href : fallback;
  } catch (e) {
    return fallback;
  }
}

// Argumento seguro para atributos onclick="f(...)": vira literal JS entre aspas e escapado para HTML.
function jsArg(v) {
  return escapeHtml(JSON.stringify(String(v == null ? '' : v)));
}

function formatBRL(val) {
  const n = Number(val || 0);
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 2 });
}

function formatBRLCompact(val) {
  const n = Number(val || 0);
  if (n >= 1_000_000_000) return 'R$ ' + (n / 1_000_000_000).toFixed(2).replace('.', ',') + ' BI';
  if (n >= 1_000_000) return 'R$ ' + (n / 1_000_000).toFixed(1).replace('.', ',') + ' MI';
  if (n >= 1_000) return 'R$ ' + (n / 1_000).toFixed(1).replace('.', ',') + ' mil';
  return formatBRL(n);
}

function parsePautaDate(p) {
  const raw = (p.data_publicacao || p.data_hora_coleta || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return { raw: '', days: 9999, label: 'Sem data', badgeClass: 'bg-surface-container text-on-surface-variant' };
  const [y, m, d] = raw.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffDays = Math.round((today - dt) / 86400000);
  const brDate = `${String(d).padStart(2, '0')}/${String(m).padStart(2, '0')}/${y}`;
  if (diffDays <= 0) return { raw, days: 0, label: `HOJE • ${brDate}`, badgeClass: 'bg-emerald-100 text-emerald-800' };
  if (diffDays <= 2) return { raw, days: diffDays, label: `HÁ ${diffDays}D • ${brDate}`, badgeClass: 'bg-emerald-100 text-emerald-800' };
  if (diffDays <= 7) return { raw, days: diffDays, label: `HÁ ${diffDays}D • ${brDate}`, badgeClass: 'bg-primary-fixed text-on-primary-fixed' };
  if (diffDays <= 15) return { raw, days: diffDays, label: brDate, badgeClass: 'bg-surface-container text-on-surface-variant' };
  return { raw, days: diffDays, label: `Arquivo • ${brDate}`, badgeClass: 'bg-amber-100 text-amber-900' };
}

// ---------------------------
// "Chegaram agora": as pautas que entraram no Radar desde a última visita a este aparelho (as que
// as notificações avisaram) ficam no topo do feed, em qualquer filtro de cascata/período.
// O link da notificação traz ?novas=id1,id2: essas vêm primeiro, com destaque, e a tela rola até
// elas. Sempre entram as das últimas NOVAS_MIN_HORAS; na primeira visita, as de NOVAS_PRIMEIRA_HORAS.
// Sair do app (aba escondida) marca a visita; "Já vi" esvazia o bloco na hora.
// ---------------------------
const NOVAS_MIN_HORAS = 2;
const NOVAS_PRIMEIRA_HORAS = 12;
const NOVAS_VISTO_CHAVE = 'radar_feed_visto_em';
const pautasNotificadas = new Set();
let notificadasBuscando = false;   // aviso tocado, mas a pauta ainda não está na lista da tela
let notificadasRolou = false;

function lerVistoEm() {
  try { return Number(localStorage.getItem(NOVAS_VISTO_CHAVE)) || 0; } catch (_) { return 0; }
}
function gravarVistoEm(t) {
  try { localStorage.setItem(NOVAS_VISTO_CHAVE, String(t)); } catch (_) { /* sem storage */ }
}
// Fixo enquanto a tela está aberta, para o bloco não encolher durante a leitura.
let novasVistoEm = lerVistoEm();

(function lerPautasNotificadas() {
  try {
    const q = new URLSearchParams(window.location.search);
    const bruto = q.get('novas') || '';
    bruto.split(',').map(t => t.trim()).filter(t => /^[A-Za-z0-9_-]{1,64}$/.test(t)).slice(0, 50)
      .forEach(id => pautasNotificadas.add(id));
    if (pautasNotificadas.size) {
      notificadasBuscando = true;
      // Tira o ?novas= da barra: recarregar a página não repete o destaque.
      q.delete('novas');
      const resto = q.toString();
      history.replaceState(null, '', window.location.pathname + (resto ? '?' + resto : '') + window.location.hash);
    }
  } catch (_) { /* navegador sem URLSearchParams/history */ }
})();

// Sair do app conta como visita. Voltar depois de mais de 10 min recomeça o bloco a partir dela.
(function marcarVisitas() {
  let escondidoEm = 0;
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') {
      escondidoEm = Date.now();
      if (feedJaMostrado && !showingArchivedPautas) gravarVistoEm(escondidoEm);
    } else if (escondidoEm && Date.now() - escondidoEm > 10 * 60 * 1000) {
      novasVistoEm = lerVistoEm();
      pautasNotificadas.clear();
      if (typeof filterPautas === 'function' && pautasData.length) filterPautas();
    }
  });
})();

function jaViNovas() {
  novasVistoEm = Date.now();
  gravarVistoEm(novasVistoEm);
  pautasNotificadas.clear();
  notificadasBuscando = false;
  // "Já vi" esvazia o bloco agora, sem esperar as horas mínimas.
  novasJaVistasAgora = true;
  filterPautas();
}
let novasJaVistasAgora = false;

function momentoChegada(p) {
  const iso = p && (p.chegou_em || '');
  let t = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(t) && p && p.data_hora_coleta) t = Date.parse(String(p.data_hora_coleta).replace(' ', 'T'));
  return Number.isNaN(t) ? 0 : t;
}

function limiteNovas() {
  const agora = Date.now();
  if (novasJaVistasAgora) return novasVistoEm;
  if (!novasVistoEm) return agora - NOVAS_PRIMEIRA_HORAS * 3600 * 1000;
  return Math.min(novasVistoEm, agora - NOVAS_MIN_HORAS * 3600 * 1000);
}

function pautasRecemChegadas(fonte) {
  const limite = limiteNovas();
  const avisada = p => (pautasNotificadas.has(pautaIdDe(p)) ? 1 : 0);
  return (fonte || [])
    .filter(p => !p.arquivada && (momentoChegada(p) > limite || avisada(p)))
    .sort((a, b) => (avisada(b) - avisada(a)) || (momentoChegada(b) - momentoChegada(a)));
}

function textoChegada(p) {
  const t = momentoChegada(p);
  if (!t) return '';
  const min = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (min < 1) return 'agora';
  if (min < 60) return `há ${min} min`;
  const h = Math.floor(min / 60);
  return h < 24 ? `há ${h} h` : 'ontem';
}

function pautaIdDe(p) { return String((p && (p.id_pauta || p.id)) || ''); }

// ---------------------------
// Carregamento Inicial
// ---------------------------
async function loadAllData() {
  limparEstadoLegado();
  await Promise.all([
    loadPautasAndStats(),
    loadPncpSummary(),
    loadFontes(),
    loadPendencias(),
    loadTelemetria(),
  ]);
  renderKeywords();
}

// Feed guardado no aparelho (painel_guardado.js): na primeira carga a tela aparece na hora com o
// último feed conhecido; o servidor responde depois e substitui. Só sai do feed o que foi arquivado.
let feedJaMostrado = false;

function aplicarPautasEStats(pautas, stats, arquivadas) {
  pautasData = Array.isArray(pautas) ? pautas : [];
  archivedPautasData = Array.isArray(arquivadas) ? arquivadas : [];
  if (typeof renderGeoBarra === 'function') renderGeoBarra();
  if (stats) updateHeroAndSidebarStats(stats);

  const arqBanner = document.getElementById('pautas-archived-banner');
  if (arqBanner) arqBanner.classList.toggle('hidden', !showingArchivedPautas);

  // Se filtro inicial 7 dias não tiver itens recentes, ajusta automaticamente para Arquivo (0) com aviso claro
  const geoAtivo = typeof geoModoAtivo === 'function' && geoModoAtivo();
  if (!showingArchivedPautas && currentTimeDays > 0 && !geoAtivo) {
    const hasRecent = pautasData.some(p => parsePautaDate(p).days <= currentTimeDays);
    const fallbackEl = document.getElementById('temporal-fallback-banner');
    if (!hasRecent && pautasData.length > 0) {
      currentTimeDays = 0;
      syncTimeButtons();
      if (fallbackEl) {
        document.getElementById('temporal-fallback-text').innerText =
          'Sem matérias nos últimos 7 dias no cache atual; exibindo histórico completo. Clique em "Buscar Recentes" para varrer feeds ao vivo.';
        fallbackEl.classList.remove('hidden');
      }
    } else if (fallbackEl) {
      fallbackEl.classList.add('hidden');
    }
  }

  renderCapaPrincipal();
  updateCategoryCounts();
  filterPautas();
  renderNotifications();
}

async function mostrarFeedGuardado() {
  if (feedJaMostrado || showingArchivedPautas || typeof feedGuardadoLer !== 'function') return false;
  const g = await feedGuardadoLer();
  if (!g || !Array.isArray(g.pautas) || !g.pautas.length || feedJaMostrado) return false;
  if (typeof aplicarCascata === 'function') aplicarCascata(g.cascata || null);
  aplicarPautasEStats(g.pautas, g.stats, []);
  feedJaMostrado = true;
  return true;
}

async function loadPautasAndStats() {
  const guardadoNaTela = await mostrarFeedGuardado();
  try {
    // As três respostas saem juntas, mas o feed aparece assim que as pautas chegam: estatísticas e
    // cascata (mais lentas no servidor) entram depois, sem segurar a lista.
    const pedidoPautas = pncpFetch(`/api/pautas?sort=${encodeURIComponent(currentSortOrder)}&campos=painel`);
    const pedidoStats = pncpFetch('/api/stats').then(r => (r.ok ? r.json() : null)).catch(() => null);
    const pedidoArq = showingArchivedPautas
      ? pncpFetch(`/api/pautas?sort=${encodeURIComponent(currentSortOrder)}&arquivadas=only&campos=painel`)
      : null;
    // Feed em cascata geográfica (painel_cascata.js); falha nele não derruba o feed.
    const cascataPronta = typeof buscarCascata === 'function' ? buscarCascata() : Promise.resolve(null);

    const resPautas = await pedidoPautas;
    if (!resPautas.ok) throw new Error('HTTP ' + resPautas.status);
    const pautas = await resPautas.json();
    let arquivadas = [];
    if (pedidoArq) {
      const resArq = await pedidoArq;
      arquivadas = resArq.ok ? await resArq.json() : [];
    }
    // Até a cascata nova chegar, vale a que já estava na tela (do feed guardado); as pautas que
    // chegaram agora aparecem de qualquer jeito no bloco "Chegaram agora".
    // Resposta do servidor: se a pauta avisada não veio (já arquivada), para de "buscar".
    notificadasBuscando = false;
    aplicarPautasEStats(pautas, null, arquivadas);
    feedJaMostrado = true;

    const [stats, cascata] = await Promise.all([pedidoStats, cascataPronta]);
    if (stats) updateHeroAndSidebarStats(stats);
    if (typeof aplicarCascata === 'function' && (cascata || !cascataData)) {
      aplicarCascata(cascata);
      updateCategoryCounts();
      filterPautas();
    }
    if (!showingArchivedPautas && typeof feedGuardadoSalvar === 'function') {
      const parte = { pautas };
      if (stats) parte.stats = stats;
      if (cascata) parte.cascata = cascata;
      feedGuardadoSalvar(parte);
    }
  } catch (err) {
    console.error('Erro ao carregar pautas:', err);
    if (guardadoNaTela || (feedJaMostrado && pautasData.length)) {
      // Sem servidor agora: o feed guardado continua na tela.
      notificadasBuscando = false;
      if (typeof showPncpToast === 'function') showPncpToast('Sem conexão com o servidor; mostrando o feed guardado.', true);
      filterPautas();
      return;
    }
    const container = document.getElementById('pautas-cards-container');
    if (container) {
      container.innerHTML = '<div class="p-6 text-center text-error bg-surface-container-lowest rounded-lg">Erro ao carregar pautas do servidor.</div>';
    }
  }
}

function updateHeroAndSidebarStats(stats) {
  if (stats.storage_backend) {
    currentStorageBackend = String(stats.storage_backend);
    const hdrPill = document.getElementById('header-pncp-pill');
    if (hdrPill) {
      hdrPill.title = currentStorageBackend === 'supabase'
        ? 'Persistência ativa: Supabase PostgreSQL (nuvem)'
        : 'Persistência ativa: SQLite local';
    }
  }
  archivedPautasCount = Number(stats.pautas_arquivadas || 0);
  updatePautasArquivadasToggle(archivedPautasCount);
  const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.innerText = val; };
  setTxt('kpi-total-pautas', `${stats.total_pautas} Pautas`);
  setTxt('kpi-emergencias-sub', `${stats.pautas_48h || 0} últimas 48h • ${stats.pautas_7d || 0} em 7d • ${stats.emergencias || 0} emergências`);
  setTxt('kpi-total-fontes', `${stats.total_fontes || 22} Fontes`);
  setTxt('kpi-pendencias-sub', `${stats.total_pendencias || 0} dossiês em apuração`);
  setTxt('hero-fontes-count', String(stats.total_fontes || 22));
  // Com fontes falhando, o selo mostra quantas funcionam de fato (stats.fontes_status).
  const fs = stats.fontes_status || null;
  const probFontes = fs ? (fs.falhando || 0) + (fs.parada || 0) : 0;
  setTxt('sidebar-fontes-pill', probFontes ? `${fs.ok || 0}/${fs.total} ok` : `${stats.total_fontes || 22} Fontes`);
  setTxt('nav-badge-pautas', String(stats.total_pautas || 0));
  setTxt('nav-badge-fontes', String(stats.total_fontes || 22));
  setTxt('nav-badge-pendencias', String(stats.total_pendencias || 0));
  setTxt('nav-badge-pncp', String(stats.total_contratos_pncp || 0));

  if (stats.ultima_execucao) {
    setTxt('sidebar-last-run', stats.ultima_execucao.replace('T', ' ').slice(0, 16));
  }

  const p2026 = (stats.por_ano_pncp && stats.por_ano_pncp['2026']) || { contratos: 0, valor_global: 0 };
  setTxt('kpi-pncp-2026-valor', formatBRLCompact(p2026.valor_global));
  setTxt('kpi-pncp-2026-qtd', `${p2026.contratos} contratos em 2026`);
}

// ---------------------------
// Capa do Dia (Em destaque logo abaixo do Hero)
// ---------------------------
function renderCapaPrincipal() {
  const card = document.getElementById('capa-principal-card');
  if (!card) return;
  if (!pautasData.length) {
    card.innerHTML = '<div class="p-6 text-center text-on-surface-variant text-sm">Nenhuma pauta cadastrada.</div>';
    return;
  }

  // Prioriza matérias recentes (últimos 7 dias) com foto de capa real; fallback para a mais recente geral
  const withRecentImg = pautasData.filter(p => parsePautaDate(p).days <= 7 && p.imagem_capa);
  const recentAny = pautasData.filter(p => parsePautaDate(p).days <= 7);
  const pool = withRecentImg.length ? withRecentImg : (recentAny.length ? recentAny : pautasData);

  const sortedByRecency = [...pool].sort((a, b) => {
    const da = parsePautaDate(a).raw || '0000-00-00';
    const db = parsePautaDate(b).raw || '0000-00-00';
    if (db !== da) return db.localeCompare(da);
    const hasImgA = a.imagem_capa ? 1 : 0;
    const hasImgB = b.imagem_capa ? 1 : 0;
    if (hasImgB !== hasImgA) return hasImgB - hasImgA;
    return (b.pontuacao_editorial || 0) - (a.pontuacao_editorial || 0);
  });
  const top = sortedByRecency[0];
  const dtInfo = parsePautaDate(top);
  const pautaId = top.id_pauta || top.id || '';
  const score = top.pontuacao_editorial ?? top.score_relevancia ?? 0;

  const mediaHtml = top.imagem_capa
    ? `<div class="lg:col-span-5 relative min-h-[220px] lg:min-h-[270px] bg-surface-container-high overflow-hidden">
         <img src="${escapeHtml(safeUrl(top.imagem_capa))}" alt="Capa: ${escapeHtml(top.titulo_jornalistico)}" data-cat="${escapeHtml(top.categoria)}" data-fonte="${escapeHtml(top.fonte_principal)}" data-date="${escapeHtml(dtInfo.label)}" class="w-full h-full object-cover" onerror="handleCapaImgError(this)"/>
         <div class="absolute top-3 left-3 px-3 py-1 rounded-full bg-on-surface/80 backdrop-blur-md text-surface font-label-sm text-label-sm font-bold uppercase tracking-wider">
           Capa do Radar
         </div>
       </div>`
    : `<div class="lg:col-span-5 min-h-[220px] lg:min-h-[270px]">
         ${buildFallbackCapaVisual(top.categoria || '', top.fonte_principal || '', dtInfo.label)}
       </div>`;

  card.innerHTML = `
    <div class="grid grid-cols-1 lg:grid-cols-12 items-stretch">
      ${mediaHtml}
      <div class="lg:col-span-7 p-5 lg:p-6 flex flex-col justify-between gap-4">
        <div class="flex flex-col gap-2.5">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="px-2.5 py-0.5 rounded-full bg-primary text-on-primary font-label-sm text-label-sm font-bold uppercase tracking-wider">Manchete Mais Recente</span>
            <span class="px-2.5 py-0.5 rounded-full ${dtInfo.badgeClass} font-label-sm text-label-sm font-bold">${escapeHtml(dtInfo.label)}</span>
            ${top.triagem ? radarSelosTriagem(top) : `<span class="px-2.5 py-0.5 rounded-full bg-surface-container text-on-surface-variant font-label-sm text-label-sm font-bold">${escapeHtml(top.prioridade)} • ${score}/100</span>`}
            <span class="text-xs font-semibold text-primary">${escapeHtml(top.fonte_principal)}</span>
          </div>
          <h2 onclick="openModal(${jsArg(pautaId)})" class="cursor-pointer font-headline-lg text-headline-lg text-on-surface hover:text-primary transition-colors leading-snug">
            ${escapeHtml(top.titulo_jornalistico)}
          </h2>
          <p class="font-body-md text-body-md text-on-surface-variant leading-relaxed">
            ${escapeHtml(top.resumo_3_linhas)}
          </p>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-surface-container">
          <div class="flex items-center gap-1.5 text-xs text-on-surface-variant font-medium">
            <span class="material-symbols-outlined text-[16px] text-tertiary">location_on</span>
            <span>${escapeHtml(top.bairros_locais_instituicoes || 'Imperatriz - MA')}</span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <a href="${escapeHtml(safeUrl(top.url_original, '#'))}" target="_blank" rel="noopener noreferrer" class="px-3.5 py-2 rounded-full bg-surface-container hover:bg-surface-container-high text-on-surface font-label-sm text-label-sm font-bold flex items-center gap-1 transition-colors">
              <span class="material-symbols-outlined text-[16px]">open_in_new</span>
              Matéria Original
            </a>
            <button onclick="arquivarPauta(${jsArg(pautaId)})" class="px-3.5 py-2 rounded-full bg-surface-container hover:bg-amber-100 text-on-surface-variant hover:text-amber-950 font-label-sm text-label-sm font-bold flex items-center gap-1 transition-colors" type="button" title="Arquivar esta pauta e destacar a próxima matéria na capa">
              <span class="material-symbols-outlined text-[16px]">archive</span>
              Arquivar
            </button>
            <button onclick="openModal(${jsArg(pautaId)})" class="px-4 py-2 rounded-full bg-primary hover:bg-primary-container text-on-primary font-label-sm text-label-sm font-bold shadow-sm flex items-center gap-1 transition-colors" type="button">
              <span>Abrir Dossiê Completo</span>
              <span class="material-symbols-outlined text-[16px]">arrow_forward</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  `;
}

function handleCapaImgError(imgEl) {
  if (!imgEl || !imgEl.parentElement) return;
  imgEl.parentElement.innerHTML = buildFallbackCapaVisual(
    imgEl.dataset.cat || '',
    imgEl.dataset.fonte || '',
    imgEl.dataset.date || ''
  );
}

function buildFallbackCapaVisual(categoria, fonte, dataLabel) {
  return `
    <div class="w-full h-full min-h-[220px] bg-gradient-to-br from-primary to-primary-container text-on-primary p-6 flex flex-col justify-between relative overflow-hidden">
      <div class="flex items-center justify-between">
        <span class="px-3 py-1 rounded-full bg-white/15 text-white font-label-sm text-label-sm font-bold uppercase tracking-wider">Capa Editorial • Imperatriz</span>
        <span class="material-symbols-outlined text-white/80 text-[26px]">breaking_news</span>
      </div>
      <div class="my-4">
        <p class="text-xs uppercase tracking-widest text-on-primary-container font-bold">${escapeHtml(categoria || 'Jornalismo Público')}</p>
        <p class="font-headline-md text-headline-md text-white font-extrabold mt-1">${escapeHtml(fonte || 'Radar de Pautas ITZ')}</p>
      </div>
      <div class="flex items-center justify-between text-xs text-white/85">
        <span>${escapeHtml(dataLabel)}</span>
        <span>Fonte sem imagem og:image pública</span>
      </div>
    </div>
  `;
}

// ---------------------------
// Filtros & Feed de Pautas
// ---------------------------
function syncTimeButtons() {
  document.querySelectorAll('#time-filter-bar .time-btn').forEach(btn => {
    const d = Number(btn.dataset.days);
    if (d === currentTimeDays) {
      btn.className = 'time-btn px-2.5 py-1 rounded-full bg-primary text-on-primary font-label-sm text-label-sm font-semibold transition-all';
    } else {
      btn.className = 'time-btn px-2.5 py-1 rounded-full bg-surface-container text-on-surface-variant hover:bg-surface-container-high font-label-sm text-label-sm font-semibold transition-all';
    }
  });
}

function setTimeFilter(days) {
  currentTimeDays = Number(days);
  // Escolher período sai da cascata (que tem janela própria) e volta ao feed completo.
  if (typeof geoModoAtivo === 'function' && geoModoAtivo()) {
    geoFiltro = 'todas';
    try { localStorage.setItem('radar_geo_filtro', 'todas'); } catch (_) { /* sem storage */ }
    renderGeoBarra();
  }
  const fallbackEl = document.getElementById('temporal-fallback-banner');
  if (fallbackEl) fallbackEl.classList.add('hidden');
  syncTimeButtons();
  updateCategoryCounts();
  filterPautas();
}

function setSortOrder(mode) {
  currentSortOrder = mode;
  loadPautasAndStats();
}

function setCategoryFilter(cat) {
  currentCategory = cat;
  document.querySelectorAll('#filter-buttons-bar .filter-btn').forEach(btn => {
    if (btn.dataset.cat === cat) {
      btn.className = 'filter-btn active-filter px-3 py-1 rounded-full bg-primary text-on-primary font-label-sm text-label-sm font-semibold transition-all';
    } else {
      btn.className = 'filter-btn px-3 py-1 rounded-full bg-surface-container text-on-surface-variant hover:bg-surface-container-high font-label-sm text-label-sm font-medium transition-all';
    }
  });
  filterPautas();
}

function updatePautasArquivadasToggle(totalArq = 0) {
  const btn = document.getElementById('btn-pautas-toggle-arquivadas');
  if (!btn) return;
  if (showingArchivedPautas) {
    btn.className = 'inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-950 border border-amber-300 font-label-sm text-label-sm font-bold transition-colors';
    btn.innerHTML = `<span class="material-symbols-outlined text-[14px]">unarchive</span><span>Arquivadas (${totalArq}) • Voltar</span>`;
  } else {
    btn.className = 'inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-surface-container hover:bg-amber-100 text-on-surface-variant hover:text-amber-900 font-label-sm text-label-sm font-bold transition-colors';
    btn.innerHTML = `<span class="material-symbols-outlined text-[14px]">inventory_2</span><span>Arquivadas (${totalArq})</span>`;
  }
}

function togglePautasArquivadasView() {
  showingArchivedPautas = !showingArchivedPautas;
  loadPautasAndStats();
}

function getTimeFilteredPautas() {
  const source = showingArchivedPautas ? archivedPautasData : pautasData;
  const geo = typeof radarGeoFiltrar === 'function' ? radarGeoFiltrar(source) : null;
  if (geo) return geo;
  if (showingArchivedPautas || currentTimeDays <= 0) return source;
  return source.filter(p => parsePautaDate(p).days <= currentTimeDays);
}

function updateCategoryCounts() {
  const base = getTimeFilteredPautas();
  const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.innerText = v; };
  setTxt('count-todas', base.length);
  setTxt('count-urgentes', base.filter(p => p.prioridade === 'Emergência' || p.categoria === 'Pautas urgentes').length);
  setTxt('count-denuncias', base.filter(p => p.categoria === 'Pautas de denúncia e apuração').length);
  setTxt('count-servico', base.filter(p => p.categoria === 'Pautas de serviço público').length);
  setTxt('count-cidade', base.filter(p => p.categoria === 'Pautas de cultura, economia e cidade').length);
}

function filterPautas() {
  const searchEl = document.getElementById('stitch-search-input');
  const q = searchEl ? searchEl.value.trim() : '';
  // Busca sem acento e por termo (todos precisam aparecer); "entre aspas" = frase exata.
  const termos = typeof radarBuscaTermos === 'function' ? radarBuscaTermos(q) : (q ? [q.toLowerCase()] : []);
  const timeFiltered = getTimeFilteredPautas();

  const passa = p => {
    let matchCat = true;
    if (currentCategory === 'Pautas urgentes') {
      matchCat = (p.prioridade === 'Emergência' || p.categoria === 'Pautas urgentes');
    } else if (currentCategory !== 'todas') {
      matchCat = (p.categoria === currentCategory);
    }

    let matchQ = true;
    if (termos.length) {
      const alvo = typeof radarSemAcento === 'function'
        ? radarSemAcento([p.titulo_jornalistico, p.resumo_3_linhas, p.bairros_locais_instituicoes, p.fonte_principal,
            p.fontes_complementares, p.angulo_jornalistico, p.identificadores_documentos, p.municipio, p.tema_especifico].join(' \n '))
        : [p.titulo_jornalistico, p.resumo_3_linhas].join(' ').toLowerCase();
      matchQ = termos.every(t => alvo.includes(t));
    }
    return matchCat && matchQ;
  };

  // "Chegaram agora" vem de todas as ativas (a cascata e o período não escondem o que acabou de
  // chegar); categoria e busca continuam valendo. Abaixo, o feed normal sem repeti-las.
  // Mesmo fato em várias pautas: um card só (painel_grupos.js); as outras vão dentro dele.
  const colapsar = l => (!showingArchivedPautas && typeof radarGruposColapsar === 'function') ? radarGruposColapsar(l) : l;
  ultimasNovas = showingArchivedPautas ? [] : colapsar(pautasRecemChegadas(pautasData).filter(passa));
  const idsNovas = new Set(ultimasNovas.map(pautaIdDe));
  const gruposNovas = new Set(ultimasNovas.map(p => p.grupo_fato).filter(Boolean));
  const filtered = colapsar(timeFiltered.filter(p => passa(p) && !idsNovas.has(pautaIdDe(p)) && !(p.grupo_fato && gruposNovas.has(p.grupo_fato))));
  if (notificadasBuscando && [...pautasNotificadas].some(id => idsNovas.has(id))) notificadasBuscando = false;

  const total = filtered.length + ultimasNovas.length;
  const badgeEl = document.getElementById('pautas-count-badge');
  if (badgeEl) badgeEl.innerText = `${total} exibidas`;

  ultimasPautasVisiveis = [...ultimasNovas, ...filtered];
  const tudoBtn = document.getElementById('btn-pautas-arquivar-tudo');
  if (tudoBtn) tudoBtn.classList.toggle('hidden', showingArchivedPautas || !total);
  const selBtn = document.getElementById('btn-pautas-selecionar');
  if (selBtn) selBtn.classList.toggle('hidden', showingArchivedPautas || !total);

  limiteCards = CARDS_POR_VEZ;
  renderCards(filtered);
  // Busca no servidor (ativas fora do filtro e arquivadas): painel_busca.js.
  if (typeof radarBuscaAgendar === 'function') radarBuscaAgendar(q, ultimasPautasVisiveis);
}

function mostrarMaisPautas() {
  limiteCards += CARDS_POR_VEZ;
  renderCards(ultimasPautasVisiveis);
}

function renderCards(list) {
  const container = document.getElementById('pautas-cards-container');
  if (!container) return;

  const novas = showingArchivedPautas ? [] : ultimasNovas;
  if (!list.length && !novas.length && typeof radarGeoVazio === 'function' && radarGeoVazio(container)) return;
  if (!list.length && !novas.length) {
    container.innerHTML = showingArchivedPautas
      ? `
      <div class="bg-surface-container-lowest rounded-lg p-6 text-center shadow-sm flex flex-col items-center gap-2">
        <span class="material-symbols-outlined text-[34px] text-on-surface-variant">inventory_2</span>
        <p class="font-headline-sm text-headline-sm text-on-surface">Nenhuma pauta arquivada</p>
        <p class="font-body-sm text-body-sm text-on-surface-variant">Pautas antigas arquivadas ficam aqui caso você precise consultá-las ou restaurá-las.</p>
        <button onclick="togglePautasArquivadasView()" class="mt-1 px-4 py-1.5 rounded-full bg-primary-fixed text-on-primary-fixed font-label-sm text-label-sm font-bold" type="button">Voltar às ativas</button>
      </div>
      `
      : `
      <div class="bg-surface-container-lowest rounded-lg p-6 text-center shadow-sm flex flex-col items-center gap-2">
        <span class="material-symbols-outlined text-[34px] text-on-surface-variant">search_off</span>
        <p class="font-headline-sm text-headline-sm text-on-surface">Nenhuma pauta nesta janela/filtro</p>
        <p class="font-body-sm text-body-sm text-on-surface-variant">Tente ampliar o período para 30 dias / Arquivo ou clique em "Buscar Recentes".</p>
        <button onclick="setTimeFilter(0)" class="mt-1 px-4 py-1.5 rounded-full bg-primary-fixed text-on-primary-fixed font-label-sm text-label-sm font-bold" type="button">Mostrar Arquivo Completo</button>
      </div>
      `;
    return;
  }

  const restantes = Math.max(0, list.length - limiteCards);
  const cartoes = list.slice(0, limiteCards).map(cartaoPautaHtml).join('');
  container.innerHTML = blocoNovasHtml(novas)
    + (novas.length && list.length ? '<p class="rf-novas-resto">Restante do feed</p>' : '')
    + cartoes
    + (restantes ? `
    <div class="col-span-full flex justify-center py-2">
      <button onclick="mostrarMaisPautas()" class="px-4 py-2 rounded-full bg-surface-container hover:bg-surface-container-high text-on-surface font-label-md text-label-md font-semibold" type="button">Mostrar mais ${Math.min(restantes, CARDS_POR_VEZ)} de ${restantes}</button>
    </div>` : '');
  if (typeof radarSelecaoAplicar === 'function') radarSelecaoAplicar();
  rolarParaNotificadas(container);
}

function blocoNovasHtml(novas) {
  if (!novas.length && !notificadasBuscando) return '';
  const buscando = notificadasBuscando
    ? `<div class="rf-novas-buscando" role="status"><span class="material-symbols-outlined" aria-hidden="true">sync</span>Buscando a pauta da notificação…</div>`
    : '';
  const n = novas.length;
  return `
    <section class="rf-novas" aria-label="Chegaram agora">
      <header class="rf-novas-cab">
        <span class="material-symbols-outlined" aria-hidden="true">notifications_active</span>
        <strong>Chegaram agora</strong>
        <span class="rf-novas-n">${n}</span>
        <span class="rf-novas-dica">desde a sua última visita</span>
        ${n ? '<button type="button" class="rf-novas-visto" onclick="jaViNovas()">Já vi</button>' : ''}
      </header>
      ${buscando}
      ${novas.map(cartaoPautaHtml).join('')}
    </section>`;
}

// Depois de tocar na notificação: rola até a primeira pauta avisada (uma vez só).
function rolarParaNotificadas(container) {
  if (notificadasRolou || !pautasNotificadas.size) return;
  const alvo = container.querySelector('article.rf-notificada') || (notificadasBuscando ? container.querySelector('.rf-novas') : null);
  if (!alvo) return;
  if (!notificadasBuscando) notificadasRolou = true;
  requestAnimationFrame(() => {
    const topo = alvo.getBoundingClientRect().top + window.scrollY - 96;
    window.scrollTo({ top: Math.max(0, topo), behavior: 'smooth' });
  });
}

function cartaoPautaHtml(p) {
    const pautaId = p.id_pauta || p.id || '';
    const score = p.pontuacao_editorial ?? p.score_relevancia ?? 0;
    const dtInfo = parsePautaDate(p);

    let borderClass = 'bg-outline-variant';
    let badgeClass = 'bg-surface-container text-on-surface-variant';
    const tri = p.triagem;
    if (tri) {
      borderClass = tri.urgencia === 'critica' ? 'bg-error'
        : tri.relevancia_faixa === 'Alta' ? 'bg-tertiary'
        : tri.relevancia_faixa === 'Média' ? 'bg-primary' : 'bg-outline-variant';
    } else if (p.prioridade === 'Emergência') {
      borderClass = 'bg-error';
      badgeClass = 'bg-error-container text-on-error-container';
    } else if (p.prioridade === 'Alta') {
      borderClass = 'bg-tertiary';
      badgeClass = 'bg-tertiary-fixed text-on-tertiary-fixed';
    } else if (p.prioridade === 'Média') {
      borderClass = 'bg-primary';
      badgeClass = 'bg-secondary-container text-on-secondary-container';
    }

    const thumbHtml = p.imagem_capa
      ? `<img src="${escapeHtml(safeUrl(p.imagem_capa))}" alt="" class="w-20 h-16 rounded-lg object-cover shrink-0 bg-surface-container-low" onerror="this.style.display='none'"/>`
      : '';
    const notificada = pautasNotificadas.has(String(pautaId)) && !p.arquivada;
    const chegada = !p.arquivada && ultimasNovas.includes(p) ? textoChegada(p) : '';
    const chegadaBadge = notificada
      ? `<span class="rf-selo-notif"><span class="material-symbols-outlined" aria-hidden="true">notifications_active</span>Notificada${chegada ? ' · ' + escapeHtml(chegada) : ''}</span>`
      : (chegada ? `<span class="rf-selo-chegou">Chegou ${escapeHtml(chegada)}</span>` : '');
    const archivedBadge = p.arquivada
      ? `<span class="bg-amber-100 text-amber-950 font-label-sm text-label-sm px-2 py-0.5 rounded-full font-bold">Arquivada</span>`
      : '';
    const cardArchiveBtn = p.arquivada
      ? `<button onclick="event.stopPropagation(); restaurarPautaArquivada(${jsArg(pautaId)})" class="px-2.5 py-1 rounded-full bg-emerald-100 hover:bg-emerald-200 text-emerald-950 font-label-sm text-label-sm font-bold transition-colors flex items-center gap-1" type="button" title="Devolver pauta ao feed ativo">
           <span class="material-symbols-outlined text-[14px]">unarchive</span>
           Restaurar
         </button>`
      : `<button onclick="event.stopPropagation(); arquivarPauta(${jsArg(pautaId)})" class="px-2.5 py-1 rounded-full bg-surface-container hover:bg-amber-100 text-on-surface-variant hover:text-amber-950 font-label-sm text-label-sm font-semibold transition-colors flex items-center gap-1" type="button" title="Arquivar/remover do feed para destacar novas">
           <span class="material-symbols-outlined text-[14px]">archive</span>
           Arquivar
         </button>`;

    return `
      <article data-pauta-id="${escapeHtml(pautaId)}"${p.arquivada ? ' data-arquivada="1"' : ''} class="${notificada ? 'rf-notificada ' : ''}bg-surface-container-lowest rounded-lg p-4 shadow-sm relative overflow-hidden flex flex-col gap-2.5 group hover:shadow-md transition-all cursor-pointer" onclick="openModal(${jsArg(pautaId)})">
        <div class="absolute left-0 top-0 bottom-0 w-1.5 ${borderClass}"></div>
        <span class="rf-sel-marca" aria-hidden="true"><span class="material-symbols-outlined">check</span></span>

        <div class="flex items-center justify-between pl-2 gap-2 flex-wrap">
          <div class="flex items-center gap-1.5 flex-wrap">
            ${p.triagem ? radarSelosTriagem(p) : `<span class="${badgeClass} font-label-sm text-label-sm px-2 py-0.5 rounded-full font-bold uppercase flex items-center gap-1">
              ${p.prioridade === 'Emergência' ? '<span class="w-1.5 h-1.5 rounded-full bg-error animate-ping"></span>' : ''}
              ${escapeHtml(p.prioridade)} • ${score}
            </span>`}
            <span class="${dtInfo.badgeClass} font-label-sm text-label-sm px-2 py-0.5 rounded-full font-bold">${escapeHtml(dtInfo.label)}</span>
            ${typeof radarSeloEscopo === 'function' ? radarSeloEscopo(p) : ''}
            ${chegadaBadge}
            ${archivedBadge}
          </div>
          <span class="text-on-surface-variant font-label-sm text-label-sm font-semibold truncate max-w-[140px]">${escapeHtml(p.fonte_principal)}</span>
        </div>

        <div class="pl-2 flex items-start gap-3 justify-between">
          <div class="flex-1 min-w-0">
            <h3 class="font-headline-sm text-headline-sm text-on-surface leading-snug group-hover:text-primary transition-colors">
              ${escapeHtml(p.titulo_jornalistico)}
            </h3>
            <p class="font-body-sm text-body-sm text-on-surface-variant mt-1 line-clamp-2">
              ${escapeHtml(p.resumo_3_linhas)}
            </p>
            ${typeof radarLinhasCascata === 'function' ? radarLinhasCascata(p) : ''}
            ${typeof radarGrupoHtml === 'function' ? radarGrupoHtml(p) : ''}
          </div>
          ${thumbHtml}
        </div>

        <div class="pl-2 pt-1 flex items-center justify-between gap-2 text-on-surface-variant font-label-sm text-label-sm">
          <div class="flex items-center gap-1 min-w-0">
            <span class="material-symbols-outlined text-[15px] text-tertiary shrink-0">location_on</span>
            <span class="truncate">${escapeHtml(p.bairros_locais_instituicoes || 'Imperatriz • MA')}</span>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            ${cardArchiveBtn}
            <button onclick="event.stopPropagation(); window.open(${jsArg(safeUrl(p.url_original))}, '_blank', 'noopener')" class="px-2 py-1 rounded-full bg-surface-container hover:bg-surface-container-high text-on-surface font-label-sm text-label-sm font-semibold transition-colors flex items-center gap-1" type="button">
              <span class="material-symbols-outlined text-[14px]">open_in_new</span>
              Fonte
            </button>
            <button onclick="event.stopPropagation(); openModal(${jsArg(pautaId)})" class="px-2.5 py-1 rounded-full bg-primary text-on-primary font-label-sm text-label-sm font-semibold hover:bg-primary-container transition-colors flex items-center gap-1" type="button">
              <span>Dossiê</span>
              <span class="material-symbols-outlined text-[14px]">arrow_forward</span>
            </button>
          </div>
        </div>
      </article>
    `;
}

/*
 * Selos da triagem em três eixos (src/triagem.py). No cartão: relevância, verificação e a urgência
 * só quando há prazo (crítica, hoje ou esta semana). No dossiê (completo): os três sempre.
 */
const RT_FAIXA_CLASSE = { 'Alta': 'rt-rel-alta', 'Média': 'rt-rel-media', 'Baixa': 'rt-rel-baixa' };
function radarSelosTriagem(p, opcoes = {}) {
  const t = p && p.triagem;
  if (!t) return '';
  const partes = [];
  partes.push(`<span class="rc-selo ${RT_FAIXA_CLASSE[t.relevancia_faixa] || 'rt-rel-baixa'}" title="Relevância ${escapeHtml(String(t.relevancia))}/100">Relevância ${escapeHtml(String(t.relevancia_faixa || '').toLowerCase())} · ${escapeHtml(String(t.relevancia))}</span>`);
  if (opcoes.completo || t.urgencia !== 'sem_prazo') {
    partes.push(`<span class="rc-selo rt-urg-${escapeHtml(t.urgencia)}" title="Urgência">${escapeHtml(t.urgencia_rotulo || '')}</span>`);
  }
  const falta = Array.isArray(t.falta_confirmar) && t.falta_confirmar.length ? ` title="${escapeHtml(t.falta_confirmar.join(' '))}"` : '';
  partes.push(`<span class="rc-selo rt-ver-${escapeHtml(t.verificacao)}"${falta}>${escapeHtml(t.verificacao_rotulo || '')}</span>`);
  return partes.join('');
}
