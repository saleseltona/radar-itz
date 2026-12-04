/*
 * Painel do Radar (painel_cascata.js): feed de pautas em cascata geográfica.
 * Lê GET /api/pautas/cascata (ordem, nível, motivo do fallback e contadores) e filtra o feed:
 *   cascata (padrão) → as pautas que a cascata escolheu, na ordem dela;
 *   N1 / N2 / N3 / N4 / A_CONFIRMAR → só aquele nível dentro da cascata;
 *   todas → feed antigo (todas as ativas, com os botões de período).
 * Script clássico carregado depois de painel_nucleo.js; as funções ficam globais.
 */
let cascataData = null;
let cascataPorId = {};
let geoFiltro = 'cascata';
try { geoFiltro = localStorage.getItem('radar_geo_filtro') || 'cascata'; } catch (_) { /* sem storage */ }

const GEO_CLASSE = { N1: 'rc-n1', N2a: 'rc-n2a', N2b: 'rc-n2b', N3: 'rc-n3', N4: 'rc-n4', A_CONFIRMAR: 'rc-ac' };
const GEO_CHIPS = [
  { id: 'cascata', rotulo: 'Cascata', niveis: null },
  { id: 'N1', rotulo: 'Imperatriz', niveis: ['N1'] },
  { id: 'N2', rotulo: 'Região', niveis: ['N2a', 'N2b'] },
  { id: 'N3', rotulo: 'Maranhão', niveis: ['N3'] },
  { id: 'N4', rotulo: 'Nacional', niveis: ['N4'] },
  { id: 'A_CONFIRMAR', rotulo: 'A confirmar', niveis: ['A_CONFIRMAR'] },
  { id: 'todas', rotulo: 'Todas', niveis: null },
];

async function buscarCascata() {
  try {
    const res = await pncpFetch('/api/pautas/cascata');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return await res.json();
  } catch (err) {
    console.warn('Feed em cascata indisponível; exibindo todas as pautas.', err);
    return null;
  }
}

function aplicarCascata(dados) {
  cascataData = dados || null;
  cascataPorId = {};
  ((cascataData && cascataData.itens) || []).forEach(i => { cascataPorId[i.id_pauta] = i; });
  renderGeoBarra();
}

async function carregarCascata() {
  aplicarCascata(await buscarCascata());
}

function geoModoAtivo() {
  return !showingArchivedPautas && cascataData && geoFiltro !== 'todas';
}

/* Usado por getTimeFilteredPautas (painel_nucleo.js). Devolve null para manter o feed antigo. */
function radarGeoFiltrar(source) {
  if (!geoModoAtivo()) return null;
  const chip = GEO_CHIPS.find(c => c.id === geoFiltro) || GEO_CHIPS[0];
  const porId = {};
  source.forEach(p => { porId[p.id_pauta] = p; });
  return (cascataData.itens || [])
    .filter(i => !chip.niveis || chip.niveis.includes(i.nivel_geografico))
    .map(i => porId[i.id_pauta])
    .filter(Boolean);
}

function setGeoFiltro(id) {
  geoFiltro = id;
  try { localStorage.setItem('radar_geo_filtro', id); } catch (_) { /* sem storage */ }
  renderGeoBarra();
  updateCategoryCounts();
  filterPautas();
}

function contagemChip(chip) {
  const c = (cascataData && cascataData.contagem_por_nivel) || {};
  if (chip.id === 'cascata') return (cascataData && cascataData.itens || []).length;
  if (chip.id === 'todas') return (pautasData || []).length;
  return chip.niveis.reduce((s, n) => s + (c[n] || 0), 0);
}

function renderGeoBarra() {
  const bar = document.getElementById('geo-chips');
  const aviso = document.getElementById('geo-fallback-banner');
  const janela = document.getElementById('geo-janela');
  const bloco = document.getElementById('sec-feed-col');
  if (!bar) return;
  const indisponivel = !cascataData;
  bar.innerHTML = GEO_CHIPS.map(chip => {
    const n = indisponivel && chip.id !== 'todas' ? '–' : contagemChip(chip);
    const ativo = indisponivel ? chip.id === 'todas' : geoFiltro === chip.id;
    const classe = chip.niveis && chip.niveis.length ? GEO_CLASSE[chip.niveis[0]] : '';
    const ponto = classe ? '<i aria-hidden="true"></i>' : '';
    return `<button type="button" class="rc-chip ${classe}" data-geo="${chip.id}" aria-pressed="${ativo}" data-vazio="${n === 0 ? 1 : 0}"
      onclick="setGeoFiltro(${jsArg(chip.id)})"${indisponivel && chip.id !== 'todas' ? ' disabled' : ''}>${ponto}${escapeHtml(chip.rotulo)} <b>${n}</b></button>`;
  }).join('');

  const modo = geoModoAtivo();
  if (bloco) bloco.classList.toggle('rc-periodo-cascata', !!modo);
  if (janela) {
    if (modo) {
      const h = cascataData.janela_usada_horas || (cascataData.janelas_horas || [24])[0];
      janela.textContent = `Janela da cascata: últimas ${h} h · mínimo ${cascataData.minimo} pautas com nota ≥ ${cascataData.nota_minima}. Para outro período, toque em "Todas".`;
      janela.hidden = false;
    } else {
      janela.hidden = true;
    }
  }
  if (aviso) {
    const mostrar = modo && (cascataData.fallback_ativo || !cascataData.atingiu_minimo) && (cascataData.itens || []).length > 0;
    if (mostrar) {
      const falta = cascataData.atingiu_minimo ? '' :
        ` Mesmo assim, só ${cascataData.pautas_validas} de ${cascataData.minimo} pautas válidas em 72 h.`;
      document.getElementById('geo-fallback-texto').innerHTML =
        `<strong>Poucas pautas de Imperatriz.</strong> ${escapeHtml(cascataData.motivo_fallback || '')}${escapeHtml(falta)}`;
    }
    aviso.hidden = !mostrar;
  }
}

/* Selo de escopo e linhas extras do cartão (chamado por renderCards). */
function radarSeloEscopo(p) {
  const meta = cascataPorId[p.id_pauta] || {};
  const nivel = meta.nivel_geografico || p.nivel_geografico || '';
  if (!nivel) return '';
  const texto = meta.escopo || p.escopo || nivel;
  const titulo = meta.motivo_escopo ? ` title="${escapeHtml(meta.motivo_escopo)}"` : '';
  return `<span class="rc-selo ${GEO_CLASSE[nivel] || ''}"${titulo}>${escapeHtml(texto)}</span>`;
}

function radarLinhasCascata(p) {
  if (!geoModoAtivo()) return '';
  const meta = cascataPorId[p.id_pauta];
  if (!meta) return '';
  let html = '';
  if (meta.motivo_fallback) html += `<p class="rc-motivo">${escapeHtml(meta.motivo_fallback)}</p>`;
  if (meta.nivel_geografico === 'N4' && meta.por_que_importa_para_imperatriz) {
    html += `<p class="rc-motivo rc-porque"><strong>Por que importa para Imperatriz:</strong> ${escapeHtml(meta.por_que_importa_para_imperatriz)}</p>`;
  }
  if (meta.nivel_geografico === 'A_CONFIRMAR') {
    html += `<p class="rc-motivo">Escopo a confirmar: ${escapeHtml(meta.motivo_escopo || 'o texto não diz onde aconteceu')}. Não conta para o mínimo do feed.</p>`;
  }
  return html;
}

/* Estado vazio da cascata: feed limpo é o esperado quando não há nada novo. */
function radarGeoVazio(container) {
  if (!geoModoAtivo()) return false;
  const nivel = geoFiltro === 'cascata' ? 'em nenhum nível' : 'neste nível';
  container.innerHTML = `
    <div class="bg-surface-container-lowest rounded-lg p-6 text-center shadow-sm flex flex-col items-center gap-2">
      <span class="material-symbols-outlined text-[34px] text-on-surface-variant">done_all</span>
      <p class="font-headline-sm text-headline-sm text-on-surface">Nada novo nas últimas 72 h ${nivel}</p>
      <p class="font-body-sm text-body-sm text-on-surface-variant">O feed mostra pautas com nota a partir de ${cascataData.nota_minima} de Imperatriz, da região, do Maranhão e, se aprovadas, nacionais. Arquivadas não voltam.</p>
      <button onclick="setGeoFiltro('todas')" class="mt-1 px-4 py-1.5 rounded-full bg-primary-fixed text-on-primary-fixed font-label-sm text-label-sm font-bold" type="button">Ver todas as pautas ativas</button>
    </div>`;
  return true;
}
