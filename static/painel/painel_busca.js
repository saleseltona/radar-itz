/*
 * Busca de verdade (GET /api/pautas/busca, src/busca_pautas.py).
 * O filtro do feed continua na hora, nos cards carregados, agora sem acento e por termo.
 * Com 3+ letras, depois de uma pausa na digitação, o servidor procura em TODAS as pautas
 * (ativas fora do período/cascata e arquivadas, texto inteiro) e o bloco "Em todo o Radar"
 * mostra o que não está no feed visível. Tocar num resultado abre o dossiê.
 */
function radarSemAcento(t) {
  return String(t || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');
}

function radarBuscaTermos(q) {
  const base = radarSemAcento(q).slice(0, 200);
  const frases = [...base.matchAll(/"([^"]+)"/g)].map(m => m[1].trim()).filter(Boolean);
  const resto = base.replace(/"[^"]*"/g, ' ').split(/\s+/).map(w => w.replace(/^[.,]+|[.,]+$/g, '')).filter(w => w.length >= 2);
  return [...frases, ...resto];
}

let radarBuscaTimer = null;
let radarBuscaSeq = 0;
let radarBuscaResultados = [];

function radarBuscaAgendar(q, visiveis) {
  clearTimeout(radarBuscaTimer);
  const termo = String(q || '').trim();
  if (termo.length < 3 || (typeof showingArchivedPautas !== 'undefined' && showingArchivedPautas)) {
    radarBuscaResultados = [];
    radarBuscaDesenhar(null);
    return;
  }
  const idsVisiveis = new Set((visiveis || []).map(pautaIdDe));
  radarBuscaTimer = setTimeout(() => radarBuscaExecutar(termo, idsVisiveis), 350);
}

async function radarBuscaExecutar(q, idsVisiveis) {
  const seq = ++radarBuscaSeq;
  radarBuscaDesenhar({ carregando: true, q });
  try {
    const res = await fetch('/api/pautas/busca?q=' + encodeURIComponent(q) + '&limite=40', { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    if (seq !== radarBuscaSeq) return; // chegou uma busca mais nova
    radarBuscaResultados = data.itens || [];
    const fora = radarBuscaResultados.filter(p => !idsVisiveis.has(pautaIdDe(p)));
    radarBuscaDesenhar({ q, total: data.total || 0, fora, noFeed: radarBuscaResultados.length - fora.length });
  } catch (err) {
    if (seq !== radarBuscaSeq) return;
    radarBuscaDesenhar({ q, erro: true });
  }
}

function radarBuscaBloco() {
  let el = document.getElementById('rb-busca');
  if (el) return el;
  const cont = document.getElementById('pautas-cards-container');
  if (!cont || !cont.parentNode) return null;
  el = document.createElement('section');
  el.id = 'rb-busca';
  el.className = 'rb-busca';
  el.setAttribute('aria-live', 'polite');
  cont.parentNode.insertBefore(el, cont.nextSibling);
  return el;
}

function radarBuscaDesenhar(estado) {
  const el = radarBuscaBloco();
  if (!el) return;
  if (!estado) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  if (estado.carregando) {
    el.innerHTML = `<header class="rb-cab"><span class="material-symbols-outlined" aria-hidden="true">travel_explore</span><strong>Em todo o Radar</strong><span class="rb-sub">procurando “${escapeHtml(estado.q)}”…</span></header>`;
    return;
  }
  if (estado.erro) {
    el.innerHTML = `<header class="rb-cab"><span class="material-symbols-outlined" aria-hidden="true">travel_explore</span><strong>Em todo o Radar</strong><span class="rb-sub">a busca no servidor falhou; o filtro acima continua valendo.</span></header>`;
    return;
  }
  const fora = estado.fora || [];
  const arq = fora.filter(p => p.arquivada).length;
  const sub = estado.total
    ? `${estado.total} resultado${estado.total === 1 ? '' : 's'}${estado.noFeed ? ` · ${estado.noFeed} já no feed acima` : ''}${arq ? ` · ${arq} arquivada${arq === 1 ? '' : 's'}` : ''}`
    : 'nenhuma pauta com todos esses termos';
  const itens = fora.map(p => `
      <li>
        <button type="button" class="rb-item" onclick="radarBuscaAbrir(${jsArg(pautaIdDe(p))})">
          <span class="rb-meta">${escapeHtml(p.fonte_principal || '')} · ${escapeHtml(p.data_publicacao || '')}${p.arquivada ? ' · <span class="rb-arq">Arquivada</span>' : ''}</span>
          <span class="rb-tit">${escapeHtml(p.titulo_jornalistico || '')}</span>
          <span class="rb-trecho">${escapeHtml(p.busca_trecho || '')}</span>
        </button>
      </li>`).join('');
  el.innerHTML = `
    <header class="rb-cab"><span class="material-symbols-outlined" aria-hidden="true">travel_explore</span><strong>Em todo o Radar</strong><span class="rb-sub">${sub}</span></header>
    ${fora.length ? `<ul class="rb-lista">${itens}</ul>` : ''}`;
}

function radarBuscaAbrir(id) {
  const p = radarBuscaResultados.find(x => pautaIdDe(x) === String(id));
  if (!p) return;
  const conhecida = [...pautasData, ...archivedPautasData].some(x => pautaIdDe(x) === String(id));
  if (!conhecida) {
    // Abre o dossiê de uma pauta que não estava carregada (arquivada ou fora do período).
    (p.arquivada ? archivedPautasData : pautasData).push(p);
  }
  openModal(id);
}
