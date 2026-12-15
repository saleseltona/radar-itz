/*
 * Painel do Radar (painel_acoes.js): Arquivar/restaurar pautas, fontes, dossiês, telemetria, modal da pauta, varredura e navegação.
 * Script clássico (não módulo): as funções ficam globais porque o HTML as chama em onclick.
 * Os arquivos de static/painel/ carregam em ordem, sem defer, onde antes ficava o <script> embutido.
 */
// ---------------------------
// Arquivar / restaurar pautas: a lista muda na hora (otimista) e o servidor
// é avisado em segundo plano. Se o servidor recusar, a pauta volta e aparece o erro.
// ---------------------------
const PAUTA_MOTIVO_PADRAO = 'Arquivada pela redação';
const PAUTAS_LOTE_MAX = 200;


function ordenarPautasLocal() {
  const dataDe = p => String(p.data_publicacao || String(p.data_hora_coleta || '').slice(0, 10));
  const scoreDe = p => Number(p.pontuacao_editorial ?? p.score_relevancia ?? 0);
  const relDe = p => Number((p.triagem && p.triagem.relevancia) ?? 0);
  pautasData.sort((a, b) => currentSortOrder === 'score'
    ? (scoreDe(b) - scoreDe(a)) || dataDe(b).localeCompare(dataDe(a))
    : currentSortOrder === 'relevancia'
      ? (relDe(b) - relDe(a)) || dataDe(b).localeCompare(dataDe(a))
      : dataDe(b).localeCompare(dataDe(a)) || (scoreDe(b) - scoreDe(a)));
}

function atualizarFeedLocal() {
  updatePautasArquivadasToggle(archivedPautasCount);
  updateCategoryCounts();
  filterPautas();
  renderCapaPrincipal();
  renderNotifications();
}

// Move pautas entre o feed e o arquivo só na tela. Devolve os objetos movidos.
function moverPautasLocal(ids, arquivar, conhecidas = []) {
  const set = new Set(ids.map(String));
  const origem = arquivar ? pautasData : archivedPautasData;
  const movidas = origem.filter(p => set.has(pautaIdDe(p)));
  const vistos = new Set(movidas.map(pautaIdDe));
  conhecidas.forEach(p => {
    const id = pautaIdDe(p);
    if (set.has(id) && !vistos.has(id)) { movidas.push(p); vistos.add(id); }
  });
  const copias = movidas.map(p => ({ ...p, arquivada: arquivar }));
  const restoOrigem = origem.filter(p => !set.has(pautaIdDe(p)));
  const destino = (arquivar ? archivedPautasData : pautasData).filter(p => !set.has(pautaIdDe(p)));
  if (arquivar) {
    pautasData = restoOrigem;
    archivedPautasData = [...copias, ...destino];
  } else {
    archivedPautasData = restoOrigem;
    pautasData = [...copias, ...destino];
    ordenarPautasLocal();
  }
  archivedPautasCount = Math.max(0, archivedPautasCount + (arquivar ? 1 : -1) * movidas.length);
  atualizarFeedLocal();
  // O feed guardado no aparelho acompanha: arquivada sai, restaurada volta.
  if (typeof feedGuardadoAtualizarPautas === 'function') feedGuardadoAtualizarPautas(pautasData);
  return movidas;
}

// Recolhe os cartões antes de tirar da lista (rápido; sem animação se o sistema pedir).
function animarSaidaCartoes(ids) {
  const set = new Set(ids.map(String));
  const cards = Array.from(document.querySelectorAll('#pautas-cards-container article[data-pauta-id]'))
    .filter(el => set.has(el.dataset.pautaId));
  const reduz = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!cards.length || reduz) return Promise.resolve();
  cards.forEach(el => el.classList.add('rf-saindo'));
  return new Promise(resolve => setTimeout(resolve, 170));
}

async function enviarArquivamento(ids, arquivar, motivo = PAUTA_MOTIVO_PADRAO) {
  const lotes = [];
  for (let i = 0; i < ids.length; i += PAUTAS_LOTE_MAX) lotes.push(ids.slice(i, i + PAUTAS_LOTE_MAX));
  for (const lote of lotes) {
    const unico = lote.length === 1;
    const corpo = unico
      ? (arquivar ? { id_pauta: lote[0], motivo } : { id_pauta: lote[0], restaurar: true })
      : (arquivar ? { ids: lote, motivo } : { ids: lote, restaurar: true });
    const res = await pncpFetch(unico ? '/api/pautas/arquivar' : '/api/pautas/arquivar-lote', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corpo),
    });
    let data = {};
    try { data = await res.json(); } catch (e) {}
    if (!res.ok) throw new Error(data.erro || `HTTP ${res.status}`);
  }
}

async function arquivarPautas(ids, mensagem) {
  ids = Array.from(new Set((ids || []).map(String).filter(Boolean)));
  if (!ids.length) return false;
  await animarSaidaCartoes(ids);
  const movidas = moverPautasLocal(ids, true);
  const envio = enviarArquivamento(ids, true);
  showPncpToast(mensagem || (ids.length > 1 ? `${ids.length} pautas arquivadas.` : 'Pauta arquivada.'), false, 'Desfazer',
    () => restaurarPautas(ids, movidas, envio));
  try {
    await envio;
    return true;
  } catch (err) {
    moverPautasLocal(ids, false, movidas);
    showPncpToast(`Não foi possível arquivar: ${err.message}`, true);
    return false;
  }
}

async function restaurarPautas(ids, conhecidas = [], esperarAntes = null) {
  ids = Array.from(new Set((ids || []).map(String).filter(Boolean)));
  if (!ids.length) return false;
  if (showingArchivedPautas) await animarSaidaCartoes(ids);
  const movidas = moverPautasLocal(ids, false, conhecidas);
  showPncpToast(ids.length > 1 ? `${ids.length} pautas de volta ao feed.` : 'Pauta de volta ao feed.');
  try {
    // Desfazer logo após arquivar: espera o arquivamento chegar ao servidor antes de restaurar.
    if (esperarAntes) await esperarAntes.catch(() => {});
    await enviarArquivamento(ids, false);
    return true;
  } catch (err) {
    moverPautasLocal(ids, true, movidas);
    showPncpToast(`Não foi possível restaurar: ${err.message}`, true);
    return false;
  }
}

// ---------------------------
// Selecionar várias pautas e arquivar de uma vez. "Selecionar" no cabeçalho do feed liga o modo:
// tocar num cartão marca/desmarca (não abre o dossiê), e a barra embaixo arquiva as marcadas.
// ---------------------------
const radarSelecao = { ativo: false, ids: new Set() };

function idsSelecionaveis() {
  return Array.from(document.querySelectorAll('#pautas-cards-container article[data-pauta-id]:not([data-arquivada])'))
    .map(el => el.dataset.pautaId).filter(Boolean);
}

function barraSelecao() {
  let barra = document.getElementById('rf-sel-barra');
  if (barra) return barra;
  barra = document.createElement('div');
  barra.id = 'rf-sel-barra';
  barra.className = 'rf-sel-barra';
  barra.hidden = true;
  barra.setAttribute('role', 'toolbar');
  barra.setAttribute('aria-label', 'Pautas selecionadas');
  barra.innerHTML = `
    <span class="rf-sel-n" aria-live="polite">0 selecionadas</span>
    <button type="button" data-sel="todas">Todas</button>
    <button type="button" data-sel="arquivar" disabled><span class="material-symbols-outlined" aria-hidden="true">archive</span><span>Arquivar</span></button>
    <button type="button" data-sel="sair" aria-label="Cancelar a seleção" title="Cancelar"><span class="material-symbols-outlined" aria-hidden="true">close</span></button>`;
  barra.addEventListener('click', (e) => {
    const b = e.target.closest('[data-sel]');
    if (!b) return;
    if (b.dataset.sel === 'sair') sairSelecao();
    else if (b.dataset.sel === 'todas') selecionarTodasVisiveis();
    else if (b.dataset.sel === 'arquivar') arquivarSelecionadas();
  });
  document.body.appendChild(barra);
  return barra;
}

function iniciarSelecao(idInicial) {
  if (showingArchivedPautas) return;
  radarSelecao.ativo = true;
  radarSelecao.ids = new Set(idInicial ? [String(idInicial)] : []);
  document.body.classList.add('rf-selecionando');
  barraSelecao().hidden = false;
  const btn = document.getElementById('btn-pautas-selecionar');
  if (btn) btn.setAttribute('aria-pressed', 'true');
  radarSelecaoAplicar();
}

function sairSelecao() {
  radarSelecao.ativo = false;
  radarSelecao.ids.clear();
  document.body.classList.remove('rf-selecionando');
  const barra = document.getElementById('rf-sel-barra');
  if (barra) barra.hidden = true;
  const btn = document.getElementById('btn-pautas-selecionar');
  if (btn) btn.setAttribute('aria-pressed', 'false');
  document.querySelectorAll('#pautas-cards-container article.rf-sel').forEach(el => el.classList.remove('rf-sel'));
}

function alternarSelecao() {
  if (radarSelecao.ativo) sairSelecao(); else iniciarSelecao();
}

/* Chamado por renderCards (painel_nucleo.js) a cada redesenho: remarca os cartões e a contagem. */
function radarSelecaoAplicar() {
  if (!radarSelecao.ativo) return;
  if (showingArchivedPautas) { sairSelecao(); return; }
  const visiveis = new Set(idsSelecionaveis());
  radarSelecao.ids.forEach(id => { if (!visiveis.has(id)) radarSelecao.ids.delete(id); });
  document.querySelectorAll('#pautas-cards-container article[data-pauta-id]').forEach(el => {
    const marcado = radarSelecao.ids.has(el.dataset.pautaId);
    el.classList.toggle('rf-sel', marcado);
    el.setAttribute('aria-checked', marcado ? 'true' : 'false');
  });
  const n = radarSelecao.ids.size;
  const barra = barraSelecao();
  barra.querySelector('.rf-sel-n').textContent = n === 1 ? '1 selecionada' : `${n} selecionadas`;
  const arq = barra.querySelector('[data-sel="arquivar"]');
  arq.disabled = n === 0;
  arq.querySelector('span:last-child').textContent = n ? `Arquivar ${n}` : 'Arquivar';
  const todas = barra.querySelector('[data-sel="todas"]');
  const tudoMarcado = visiveis.size > 0 && n === visiveis.size;
  todas.textContent = tudoMarcado ? 'Nenhuma' : 'Todas';
}

function selecionarTodasVisiveis() {
  const ids = idsSelecionaveis();
  const tudoMarcado = ids.length > 0 && ids.every(id => radarSelecao.ids.has(id));
  radarSelecao.ids = tudoMarcado ? new Set() : new Set(ids);
  radarSelecaoAplicar();
}

async function arquivarSelecionadas() {
  const ids = Array.from(radarSelecao.ids);
  if (!ids.length) return;
  sairSelecao();
  await arquivarPautas(ids, `${ids.length} pauta${ids.length === 1 ? '' : 's'} arquivada${ids.length === 1 ? '' : 's'}.`);
}

// Com a seleção ligada, o toque no cartão marca/desmarca em vez de abrir o dossiê.
(function ligarToqueSelecao() {
  const ligar = () => {
    const box = document.getElementById('pautas-cards-container');
    if (!box) return;
    box.addEventListener('click', (e) => {
      if (!radarSelecao.ativo) return;
      const card = e.target.closest('article[data-pauta-id]');
      if (!card || card.dataset.arquivada) return;
      e.preventDefault();
      e.stopPropagation();
      const id = card.dataset.pautaId;
      if (radarSelecao.ids.has(id)) radarSelecao.ids.delete(id); else radarSelecao.ids.add(id);
      radarSelecaoAplicar();
    }, true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ligar); else ligar();
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && radarSelecao.ativo) sairSelecao(); });
})();

function arquivarPauta(idPauta) {
  // Card com o mesmo fato em várias matérias: arquiva o grupo inteiro (o fato sai do feed).
  const ids = typeof radarGrupoIds === 'function' ? radarGrupoIds(idPauta) : [idPauta];
  return arquivarPautas(ids, ids.length > 1 ? `Fato arquivado (${ids.length} matérias).` : undefined);
}

function restaurarPautaArquivada(idPauta) {
  return restaurarPautas([idPauta]);
}

// "Arquivar tudo": arquiva as pautas exibidas agora (período, categoria e busca atuais).
function abrirConfirmacaoArquivarTudo() {
  const ids = ultimasPautasVisiveis.map(pautaIdDe).filter(Boolean);
  if (!ids.length || showingArchivedPautas) return;
  fecharConfirmacaoArquivarTudo();
  const n = ids.length;
  const wrap = document.createElement('div');
  wrap.id = 'confirm-arquivar-tudo';
  wrap.className = 'fixed inset-0 z-[95] flex items-end sm:items-center justify-center bg-black/40 p-4';
  wrap.innerHTML = `
    <div role="dialog" aria-modal="true" aria-labelledby="confirm-arq-titulo" class="w-full max-w-sm bg-surface-container-lowest rounded-2xl shadow-2xl p-5 flex flex-col gap-3">
      <div class="flex items-center gap-2">
        <span class="material-symbols-outlined text-amber-700">archive</span>
        <h3 id="confirm-arq-titulo" class="font-headline-sm text-headline-sm text-on-surface">Arquivar ${n} pauta${n === 1 ? '' : 's'}?</h3>
      </div>
      <p class="font-body-sm text-body-sm text-on-surface-variant">Saem do feed todas as pautas exibidas agora, com o período, a categoria e a busca atuais. Elas ficam em Arquivadas e dá para desfazer logo em seguida.</p>
      <div class="flex justify-end gap-2 pt-1">
        <button type="button" data-acao="cancelar" class="px-4 py-2 rounded-full bg-surface-container text-on-surface font-label-sm text-label-sm font-bold">Cancelar</button>
        <button type="button" data-acao="ok" class="px-4 py-2 rounded-full bg-primary text-on-primary font-label-sm text-label-sm font-bold">Arquivar ${n}</button>
      </div>
    </div>`;
  wrap.addEventListener('click', (e) => {
    const acao = e.target.closest('[data-acao]');
    if (e.target === wrap || (acao && acao.dataset.acao === 'cancelar')) { fecharConfirmacaoArquivarTudo(); return; }
    if (acao && acao.dataset.acao === 'ok') {
      fecharConfirmacaoArquivarTudo();
      arquivarPautas(ids, `${n} pauta${n === 1 ? '' : 's'} arquivada${n === 1 ? '' : 's'}.`);
    }
  });
  document.body.appendChild(wrap);
  const ok = wrap.querySelector('[data-acao="ok"]');
  if (ok) ok.focus();
}

function fecharConfirmacaoArquivarTudo() {
  const el = document.getElementById('confirm-arquivar-tudo');
  if (el) el.remove();
}

async function toggleArquivarPautaDoModal() {
  if (!currentOpenPautaId) return;
  const p = [...pautasData, ...archivedPautasData].find(
    item => String(item.id_pauta || item.id) === String(currentOpenPautaId)
  );
  const id = currentOpenPautaId;
  closeModal('stitch-modal');
  if (p && p.arquivada) restaurarPautaArquivada(id); else arquivarPauta(id);
}

function openPncpEditModal(ctrl) {
  const c = pncpContractsCache[ctrl];
  if (!c) return;
  const origVal = c.valor_original_pncp !== null && c.valor_original_pncp !== undefined
    ? Number(c.valor_original_pncp)
    : Number(c.valor_global || 0);

  document.getElementById('pncp-edit-ctrl').value = c.numero_controle_pncp;
  document.getElementById('pncp-edit-fornecedor').innerText =
    (c.fornecedor_nome || 'Fornecedor não informado') + (c.fornecedor_cnpj ? ` (${c.fornecedor_cnpj})` : '');
  document.getElementById('pncp-edit-orgao').innerText =
    `${c.orgao_sigla || 'ITZ'} • ${c.unidade_nome || c.orgao_nome || ''}`;
  document.getElementById('pncp-edit-meta').innerText =
    `Contrato ${c.numero_contrato || '-'} • Proc. ${c.processo || '-'} • Controle ${c.numero_controle_pncp}`;
  document.getElementById('pncp-edit-objeto').innerText = c.objeto || 'Objeto não detalhado';
  document.getElementById('pncp-edit-link').href = safeUrl(c.url_pncp, 'https://pncp.gov.br');
  document.getElementById('pncp-edit-orig-valor').innerText = formatBRL(origVal);

  const valorInput = document.getElementById('pncp-edit-valor');
  valorInput.value = Number(c.valor_global || 0).toLocaleString('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  document.getElementById('pncp-edit-justificativa').value = c.justificativa_retificacao || '';

  const btnRestaurar = document.getElementById('btn-pncp-restaurar');
  if (btnRestaurar) btnRestaurar.classList.toggle('hidden', !c.retificado);

  updatePncpEditPreview();
  document.getElementById('pncp-edit-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
  setTimeout(() => { valorInput.focus(); valorInput.select(); }, 30);
}

function updatePncpEditPreview() {
  const val = parseBrlInput(document.getElementById('pncp-edit-valor')?.value);
  const preview = document.getElementById('pncp-edit-preview');
  if (!preview) return;
  if (val === null) {
    preview.innerText = 'Valor inválido';
    preview.className = 'text-error font-bold';
  } else {
    preview.innerText = formatBRL(val);
    preview.className = 'text-primary font-bold';
  }
}

function applyPncpDivisor(factor) {
  const ctrl = document.getElementById('pncp-edit-ctrl')?.value;
  const c = ctrl ? pncpContractsCache[ctrl] : null;
  const origVal = c
    ? Number((c.valor_original_pncp !== null && c.valor_original_pncp !== undefined) ? c.valor_original_pncp : c.valor_global)
    : 0;
  const currentVal = parseBrlInput(document.getElementById('pncp-edit-valor')?.value) || 0;
  const base = origVal > 0 ? origVal : currentVal;
  if (base <= 0) return;
  const nextVal = Math.round((base / factor) * 100) / 100;
  const input = document.getElementById('pncp-edit-valor');
  input.value = nextVal.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const just = document.getElementById('pncp-edit-justificativa');
  if (just && !just.value.trim()) {
    just.value = `Correção de escala PNCP (÷ ${factor.toLocaleString('pt-BR')}) conferida no instrumento contratual.`;
  }
  updatePncpEditPreview();
}

async function refreshAfterPncpEdit() {
  const jobs = [loadPncpSummary(), loadPautasAndStats()];
  const statsView = document.getElementById('view-pncp-stats');
  if (pncpStatsLoaded || (statsView && !statsView.classList.contains('hidden'))) {
    jobs.push(loadPncpEstatisticas());
  }
  const transpView = document.getElementById('view-transparencia');
  if (transparenciaLoaded || (transpView && !transpView.classList.contains('hidden'))) {
    jobs.push(loadTransparenciaView());
  }
  await Promise.all(jobs);
  const pncpModal = document.getElementById('pncp-modal');
  if (pncpModal && !pncpModal.classList.contains('hidden')) {
    await loadPncpModal(pncpModalPage);
  }
}

async function submitPncpEdit(event) {
  event.preventDefault();
  const ctrl = document.getElementById('pncp-edit-ctrl').value.trim();
  const val = parseBrlInput(document.getElementById('pncp-edit-valor').value);
  const just = document.getElementById('pncp-edit-justificativa').value.trim();
  if (val === null) {
    alert('Informe um valor válido maior que zero (ex.: 1.682.632,75).');
    return;
  }

  const btn = document.getElementById('btn-pncp-salvar-edit');
  if (btn) btn.disabled = true;
  try {
    const res = await pncpFetch('/api/pncp/retificar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        numero_controle_pncp: ctrl,
        valor_corrigido: val,
        justificativa: just,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.erro || 'Não foi possível salvar a retificação.');
      return;
    }
    if (data.contrato) pncpContractsCache[ctrl] = data.contrato;
    closeModal('pncp-edit-modal');
    await refreshAfterPncpEdit();
    showPncpToast(`Retificação salva: ${formatBRL(val)}`);
  } catch (err) {
    alert(`Erro ao salvar retificação: ${err.message}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function restaurarPncpContrato() {
  const ctrl = document.getElementById('pncp-edit-ctrl').value.trim();
  if (!ctrl) return;
  const btn = document.getElementById('btn-pncp-restaurar');
  if (btn) btn.disabled = true;
  try {
    const res = await pncpFetch('/api/pncp/retificar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ numero_controle_pncp: ctrl, restaurar: true }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.erro || 'Não foi possível restaurar o valor original.');
      return;
    }
    if (data.contrato) pncpContractsCache[ctrl] = data.contrato;
    closeModal('pncp-edit-modal');
    await refreshAfterPncpEdit();
    showPncpToast('Valor original do PNCP restaurado!');
  } catch (err) {
    alert(`Erro ao restaurar valor original: ${err.message}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function ignorarPncpContrato(ctrl) {
  if (!ctrl) return false;
  const c = pncpContractsCache[ctrl] || {};
  const fornTxt = c.fornecedor_nome || ctrl;
  const valTxt = c.valor_global !== undefined ? formatBRL(c.valor_global) : '';
  const confirmed = confirm(
    `Ignorar este contrato duplicado?\n\n• Fornecedor: ${fornTxt}\n${valTxt ? '• Valor: ' + valTxt + '\n' : ''}• Controle PNCP: ${ctrl}\n\nEle será ocultado das listas e removido dos totais, gráficos e estatísticas (você pode restaurá-lo depois no botão "Ignorados").`
  );
  if (!confirmed) return false;

  const motivo = 'Contrato duplicado no PNCP';
  try {
    const res = await pncpFetch('/api/pncp/ignorar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ numero_controle_pncp: ctrl, motivo }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.erro || 'Não foi possível ignorar o contrato.');
      return false;
    }
    if (data.contrato) pncpContractsCache[ctrl] = data.contrato;
    await refreshAfterPncpEdit();
    showPncpToast('Contrato ignorado e removido dos totais!');
    return true;
  } catch (err) {
    alert(`Erro ao ignorar contrato: ${err.message}`);
    return false;
  }
}

async function ignorarPncpDoModalEdit() {
  const ctrl = document.getElementById('pncp-edit-ctrl')?.value.trim();
  if (!ctrl) return;
  const ok = await ignorarPncpContrato(ctrl);
  if (ok) closeModal('pncp-edit-modal');
}

async function restaurarPncpIgnorado(ctrl) {
  if (!ctrl) return;
  try {
    const res = await pncpFetch('/api/pncp/ignorar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ numero_controle_pncp: ctrl, restaurar: true }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.erro || 'Não foi possível restaurar o contrato.');
      return;
    }
    if (data.contrato) pncpContractsCache[ctrl] = data.contrato;
    await refreshAfterPncpEdit();
    showPncpToast('Contrato restaurado aos totais ativos!');
  } catch (err) {
    alert(`Erro ao restaurar contrato: ${err.message}`);
  }
}

// Lê a resposta como texto e só então tenta JSON: um 504 de proxy ou do servidor (página HTML de erro)
// não quebra mais a tela com "Unexpected token 'A'".
function describePncpHttpFailure(status) {
  if (status === 504 || status === 408) return `Tempo esgotado no servidor (HTTP ${status}). O progresso salvo foi mantido; clique em "Continuar PNCP".`;
  if (status === 502 || status === 503) return `Servidor ou PNCP indisponível no momento (HTTP ${status}). Tente continuar em alguns minutos.`;
  if (status === 409) return 'Já existe uma sincronização do PNCP em andamento. Aguarde e tente de novo.';
  if (status === 413) return `Requisição grande demais para o servidor (HTTP ${status}).`;
  if (status >= 500) return `Erro interno do servidor (HTTP ${status}).`;
  if (status >= 400) return `O servidor recusou a requisição (HTTP ${status}).`;
  return `Resposta inesperada do servidor (HTTP ${status}).`;
}

function parsePncpSyncResponse(status, ok, text) {
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (_) { data = null; }
  if (!data || typeof data !== 'object') {
    return { ok: false, data: null, message: describePncpHttpFailure(status) };
  }
  if (!ok) {
    return { ok: false, data, message: data.erro || describePncpHttpFailure(status) };
  }
  return { ok: true, data, message: '' };
}

const PNCP_SYNC_STORAGE_KEY = 'radar_pncp_sync_estado';
const PNCP_SYNC_MAX_REQUESTS = 60;
// Pausas passageiras (trava ocupada, 502/503/504, timeout, falha do PNCP ou queda de conexão):
// o painel espera e continua sozinho, até este número de esperas seguidas sem progresso.
const PNCP_SYNC_MAX_RETRIES = 6;

// Devolve quantos ms esperar antes de tentar de novo, ou 0 se a falha não é passageira.
// status 0 = sem resposta (queda de conexão); 'pncp' = o PNCP falhou numa consulta do lote.
function pncpSyncRetryDelayMs(status, tentativa) {
  if (tentativa >= PNCP_SYNC_MAX_RETRIES) return 0;
  if (status === 409) return 20000; // trava do servidor ocupada: o TTL é de ~90 s
  if (status === 502 || status === 503 || status === 504 || status === 408 || status === 0 || status === 'pncp') {
    return Math.min(15000 + tentativa * 5000, 30000);
  }
  return 0;
}

function pncpSleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

function loadPncpSyncLocalState() {
  try { return JSON.parse(localStorage.getItem(PNCP_SYNC_STORAGE_KEY) || '{}') || {}; } catch (_) { return {}; }
}
function savePncpSyncLocalState(st) {
  try { localStorage.setItem(PNCP_SYNC_STORAGE_KEY, JSON.stringify(st)); } catch (_) { /* sem storage */ }
}
function setPncpSyncLabel(text) {
  const label = document.getElementById('pncp-sync-label');
  if (label) label.textContent = text;
}
function refreshPncpSyncLabel() {
  const st = loadPncpSyncLocalState();
  setPncpSyncLabel(st.proxima_janela ? 'Continuar PNCP' : 'Atualizar PNCP');
}

let pncpSyncRunning = false;
async function triggerPncpSync(refreshModal = false) {
  if (pncpSyncRunning) return;
  pncpSyncRunning = true;
  const btn = document.getElementById('btn-sync-pncp');
  const icon = document.getElementById('pncp-sync-spin');
  if (btn) btn.disabled = true;
  if (icon) icon.classList.add('animate-spin');

  const local = loadPncpSyncLocalState();
  let cursor = local.proxima_janela || null;
  const tot = { inseridos: 0, atualizados: 0, ignorados: 0 };
  let last = null;
  let failure = '';
  let errosPncp = [];
  let tentativas = 0;

  // Espera com contagem regressiva no botão; devolve false se a falha não for passageira.
  async function esperarParaContinuar(status, motivo) {
    const ms = pncpSyncRetryDelayMs(status, tentativas);
    if (!ms) return false;
    tentativas += 1;
    for (let s = Math.round(ms / 1000); s > 0; s--) {
      setPncpSyncLabel(`${motivo}: nova tentativa em ${s}s`);
      await pncpSleep(1000);
    }
    return true;
  }

  try {
    for (let i = 0; i < PNCP_SYNC_MAX_REQUESTS; i++) {
      let res;
      try {
        res = await pncpFetch('/api/pncp/sync', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            modo: 'auto',
            proxima_janela: cursor,
            estado_cliente: {
              carga_completa_concluida: !!local.carga_completa_concluida,
              ultima_data_sincronizada: local.ultima_data_sincronizada || null,
            },
          }),
        });
      } catch (_) {
        // Queda de conexão (ex.: Render acordando): espera e tenta de novo.
        if (await esperarParaContinuar(0, 'Sem conexão')) continue;
        throw _;
      }
      const text = await res.text();
      const parsed = parsePncpSyncResponse(res.status, res.ok, text);
      if (parsed.data && parsed.data.erro && /cursor/i.test(parsed.data.erro)) {
        cursor = null; // cursor salvo ficou inválido: recomeça pelo estado do servidor
        local.proxima_janela = null;
      }
      if (!parsed.ok) {
        const motivo = res.status === 409 ? 'Sincronização em andamento' : `Servidor ocupado (HTTP ${res.status})`;
        if (await esperarParaContinuar(res.status, motivo)) continue;
        failure = parsed.message;
        break;
      }

      const data = parsed.data;
      last = data;
      tot.inseridos += data.inseridos || 0;
      tot.atualizados += data.atualizados || 0;
      tot.ignorados += data.ignorados || 0;
      errosPncp = data.erros || [];
      cursor = data.parcial ? (data.proxima_janela || null) : null;
      local.proxima_janela = cursor;
      local.carga_completa_concluida = !!data.carga_completa_concluida;
      if (data.ultima_data_sincronizada) local.ultima_data_sincronizada = data.ultima_data_sincronizada;
      savePncpSyncLocalState(local);

      if (!data.parcial || !cursor) break;
      if (errosPncp.length) {
        // O progresso já foi salvo e o cursor aponta para a consulta que falhou: espera e retoma dali.
        if (await esperarParaContinuar('pncp', 'PNCP instável')) continue;
        failure = 'O PNCP falhou numa das consultas; o progresso foi salvo.';
        break;
      }
      tentativas = 0; // lote completo sem falha: zera as esperas seguidas
      setPncpSyncLabel(`PNCP ${Math.round(data.progresso_pct || 0)}%`);
    }
  } catch (err) {
    failure = 'Não foi possível conectar ao servidor. Verifique a conexão e tente de novo.';
  } finally {
    savePncpSyncLocalState(local);
    if (btn) btn.disabled = false;
    if (icon) icon.classList.remove('animate-spin');
    pncpSyncRunning = false;
    refreshPncpSyncLabel();
  }

  const resumo = `• Novos: ${tot.inseridos}\n• Atualizados: ${tot.atualizados}\n• Sem mudança: ${tot.ignorados}`;
  const ultima = last && last.ultima_data_sincronizada ? `\n• Sincronizado até: ${last.ultima_data_sincronizada}` : '';
  const aviso = last && last.aviso_armazenamento ? `\n\nAtenção: ${last.aviso_armazenamento}` : '';
  if (failure) {
    const pend = cursor ? '\nClique em "Continuar PNCP" para retomar de onde parou.' : '';
    alert(`Sincronização PNCP interrompida: ${failure}${pend}\n\nJá gravado nesta tentativa:\n${resumo}${aviso}`);
  } else if (cursor) {
    alert(`Sincronização PNCP pausada em ${Math.round(last?.progresso_pct || 0)}%.\nClique em "Continuar PNCP" para seguir.\n\n${resumo}${aviso}`);
  } else {
    alert(`Sincronização PNCP concluída!\n${resumo}${ultima}${aviso}`);
  }
  if (tot.inseridos || tot.atualizados) {
    try {
      await loadPncpSummary();
      await loadPautasAndStats();
      if (refreshModal) await loadPncpModal(1);
    } catch (_) { /* painel recarrega na próxima navegação */ }
  }
}
document.addEventListener('DOMContentLoaded', refreshPncpSyncLabel);

// ---------------------------
// Fontes Monitoradas & Cadastro
// ---------------------------
// Status real (GET /api/fontes traz `status_real` por fonte, as que falham primeiro).
const FONTE_ESTADO_CLS = {
  ok: 'bg-emerald-100 text-emerald-800',
  falhando: 'bg-error-container text-on-error-container',
  parada: 'bg-amber-100 text-amber-900',
  aguardando: 'bg-amber-100 text-amber-900',
  nunca: 'bg-surface-container text-on-surface-variant',
};
function statusFonte(f) {
  return f.status_real || { estado: 'nunca', rotulo: f.situacao_funcionamento || 'Cadastrada', detalhe: '' };
}
function pillFonte(f, extra) {
  const st = statusFonte(f);
  return `<span class="px-2 py-0.5 rounded-full ${FONTE_ESTADO_CLS[st.estado] || FONTE_ESTADO_CLS.nunca} ${extra || ''} font-bold shrink-0">${escapeHtml(st.rotulo)}</span>`;
}
function resumoFontes(lista) {
  const n = { ok: 0, falhando: 0, parada: 0, aguardando: 0, nunca: 0 };
  lista.forEach(f => { const e = statusFonte(f).estado; n[e] = (n[e] || 0) + 1; });
  return n;
}

async function loadFontes() {
  try {
    const res = await fetch('/api/fontes');
    fontesData = await res.json();
    const n = resumoFontes(fontesData);
    const problemas = n.falhando + n.parada;
    const badge = document.getElementById('fontes-right-badge');
    if (badge) {
      badge.innerText = problemas ? `${problemas} com problema` : `${n.ok} de ${fontesData.length} ok`;
      badge.classList.toggle('bg-error-container', problemas > 0);
      badge.classList.toggle('text-on-error-container', problemas > 0);
      badge.classList.toggle('bg-primary-fixed', !problemas);
      badge.classList.toggle('text-on-primary-fixed', !problemas);
    }
    const pill = document.getElementById('sidebar-fontes-pill');
    if (pill) pill.innerText = problemas ? `${n.ok}/${fontesData.length} ok` : `${fontesData.length} Fontes`;

    const preview = document.getElementById('fontes-preview-list');
    if (!preview) return;
    // As que pedem ação primeiro (a API já ordena); completa com as que funcionam.
    const sample = fontesData.slice(0, 6);
    preview.innerHTML = sample.map(f => {
      const st = statusFonte(f);
      return `
        <a href="${escapeHtml(safeUrl(f.url))}" target="_blank" rel="noopener noreferrer" class="p-2.5 rounded-xl bg-surface-container-low hover:bg-surface-container flex items-center justify-between gap-2 transition-colors" data-estado="${escapeHtml(st.estado)}">
          <div class="min-w-0">
            <p class="font-label-md text-label-md text-on-surface font-semibold truncate">${escapeHtml(f.nome)}</p>
            <p class="font-body-sm text-body-sm text-on-surface-variant truncate">${escapeHtml(st.detalhe || f.tipo || '')}</p>
          </div>
          ${pillFonte(f, 'font-label-sm text-label-sm')}
        </a>
      `;
    }).join('');
  } catch (err) {
    console.error('Erro ao carregar fontes:', err);
  }
}

function openFontesModal() {
  const list = document.getElementById('fontes-modal-list');
  if (list) {
    list.innerHTML = fontesData.map(f => {
      const st = statusFonte(f);
      return `
        <div class="p-3 rounded-xl bg-surface-container-low border border-surface-container flex flex-col justify-between gap-2" data-estado="${escapeHtml(st.estado)}">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <p class="font-headline-sm text-headline-sm text-on-surface truncate">${escapeHtml(f.nome)}</p>
              <p class="text-[11px] text-on-surface-variant">${escapeHtml(f.tipo)} • Prioridade ${escapeHtml(f.prioridade)}</p>
            </div>
            ${pillFonte(f, 'text-[10px]')}
          </div>
          <p class="text-xs ${st.estado === 'falhando' ? 'text-error' : 'text-on-surface-variant'}">${escapeHtml(st.detalhe || f.observacoes_limitacoes || 'Monitoramento regular')}</p>
          ${st.estado === 'falhando' && f.proxima_acao_recomendada ? `<p class="text-[11px] text-on-surface-variant">O que fazer: ${escapeHtml(f.proxima_acao_recomendada)}</p>` : ''}
          <div class="flex items-center justify-between text-[11px] pt-1 border-t border-surface-container">
            <span class="text-on-surface-variant truncate max-w-[200px]">${escapeHtml(f.temas || '')}</span>
            <a href="${escapeHtml(safeUrl(f.url))}" target="_blank" rel="noopener noreferrer" class="text-primary font-bold hover:underline shrink-0">Visitar ↗</a>
          </div>
        </div>
      `;
    }).join('');
  }
  document.getElementById('fontes-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

async function submitNovaFonte(event) {
  event.preventDefault();
  const payload = {
    nome: document.getElementById('fonte-nome').value.trim(),
    url: document.getElementById('fonte-url').value.trim(),
    tipo: document.getElementById('fonte-tipo').value,
    prioridade: document.getElementById('fonte-prio').value,
    temas: 'Imperatriz;monitoramento',
  };
  try {
    const res = await fetch('/api/fontes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.erro || 'Erro ao cadastrar fonte.');
      return;
    }
    document.getElementById('form-add-fonte').reset();
    await loadFontes();
    await loadPautasAndStats();
    openFontesModal();
  } catch (err) {
    alert('Erro de comunicação ao cadastrar fonte.');
  }
}

// ---------------------------
// Dossiês Investigativos / Pendências
// ---------------------------
async function loadPendencias() {
  try {
    const res = await fetch('/api/pendencias');
    pendenciasData = await res.json();
  } catch (err) {
    console.error('Erro ao carregar pendências:', err);
  }
}

function openPendenciasModal() {
  const container = document.getElementById('pendencias-modal-list');
  if (container) {
    if (!pendenciasData.length) {
      container.innerHTML = '<div class="p-6 text-center text-sm text-on-surface-variant">Nenhuma pendência de apuração registrada.</div>';
    } else {
      container.innerHTML = pendenciasData.map(item => `
        <div class="p-4 rounded-xl bg-surface-container-low border border-surface-container flex flex-col gap-2">
          <div class="flex items-start justify-between gap-2">
            <div>
              <span class="px-2 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed text-[10px] font-bold uppercase">${escapeHtml(item.status_apuracao || 'Pendente')}</span>
              <h4 class="font-headline-sm text-headline-sm text-on-surface mt-1">${escapeHtml(item.titulo_jornalistico || item.id_pauta)}</h4>
            </div>
            <button onclick="closeModal('pendencias-modal'); openModal(${jsArg(item.id_pauta)})" class="px-3 py-1 rounded-full bg-primary text-on-primary text-xs font-bold shrink-0" type="button">Abrir Dossiê</button>
          </div>
          <p class="text-xs text-on-surface"><strong>Questão pendente:</strong> ${escapeHtml(item.questao_pendente)}</p>
          <p class="text-xs text-on-surface-variant"><strong>Documento / Órgão:</strong> ${escapeHtml(item.documento_necessario)} • ${escapeHtml(item.instituicao_ou_pessoa_a_consultar)}</p>
          <p class="text-xs text-primary font-medium"><strong>Próxima ação:</strong> ${escapeHtml(item.proxima_acao)}</p>
        </div>
      `).join('');
    }
  }
  document.getElementById('pendencias-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

// ---------------------------
// Telemetria Honesta ANA (Estação 23800000)
// ---------------------------
async function loadTelemetria() {
  try {
    const res = await fetch('/api/telemetria');
    const t = await res.json();
    const box = document.getElementById('telemetria-box');
    const badge = document.getElementById('telemetria-status-badge');
    const heroBadge = document.getElementById('hero-rio-badge');
    const alertasBox = document.getElementById('telemetria-alertas');

    if (badge) badge.innerText = t.configurada_api_ana ? 'API ANA Ativa' : 'Sem credencial ANA';
    if (heroBadge) heroBadge.innerText = `Rio Tocantins • ANA ${t.estacao_codigo}`;
    if (box) {
      box.innerHTML = `
        <div class="flex items-center justify-between">
          <span class="font-semibold text-on-surface">Status da API:</span>
          <span class="font-bold text-primary">${t.configurada_api_ana ? 'Credencial ativa' : 'Consulta direta via SNIRH'}</span>
        </div>
        <p class="text-[11px] leading-relaxed">${escapeHtml(t.nota_transparencia)}</p>
      `;
    }
    if (alertasBox && Array.isArray(t.alertas_locais) && t.alertas_locais.length) {
      alertasBox.innerHTML = '<span class="font-label-sm text-label-sm text-on-surface-variant uppercase">Alertas climáticos / rio nas pautas:</span>' +
        t.alertas_locais.map(a => `
          <a href="${escapeHtml(safeUrl(a.url_original, '#'))}" target="_blank" rel="noopener noreferrer" class="p-2 rounded-lg bg-error-container/50 hover:bg-error-container text-on-error-container text-[11px] font-semibold line-clamp-2 transition-colors">
            ${escapeHtml(a.data_publicacao || '')} — ${escapeHtml(a.titulo_jornalistico)}
          </a>
        `).join('');
    }
  } catch (err) {
    console.error('Erro ao carregar telemetria:', err);
  }
}

// ---------------------------
// Modal de Dossiê da Pauta
// ---------------------------
function openModal(id) {
  const p = [...pautasData, ...archivedPautasData].find(item => String(item.id_pauta || item.id) === String(id));
  if (!p) return;
  currentOpenPautaId = String(p.id_pauta || p.id || '');
  const btnModalArq = document.getElementById('btn-modal-arquivar-pauta');
  if (btnModalArq) {
    if (p.arquivada) {
      btnModalArq.className = 'px-4 py-2 rounded-full bg-emerald-100 hover:bg-emerald-200 text-emerald-950 font-label-md text-label-md font-semibold transition-colors inline-flex items-center gap-1';
      btnModalArq.innerHTML = '<span class="material-symbols-outlined text-[16px]">unarchive</span><span>Restaurar pauta</span>';
    } else {
      btnModalArq.className = 'px-4 py-2 rounded-full bg-surface-container hover:bg-amber-100 text-on-surface-variant hover:text-amber-950 font-label-md text-label-md font-semibold transition-colors inline-flex items-center gap-1';
      btnModalArq.innerHTML = '<span class="material-symbols-outlined text-[16px]">archive</span><span>Arquivar pauta</span>';
    }
  }

  document.getElementById('modal-title').innerText = p.titulo_jornalistico || '';
  document.getElementById('modal-resumo').innerText = p.resumo_3_linhas || '';
  document.getElementById('modal-fonte').innerText = p.fonte_principal || '';
  document.getElementById('modal-nivel').innerText = p.nivel_verificacao || '';
  document.getElementById('modal-data-pub').innerText = p.data_publicacao || 'Não informada';
  document.getElementById('modal-data-fato').innerText = radarDataFatoTexto(p);
  document.getElementById('modal-locais').innerText = p.bairros_locais_instituicoes || 'Imperatriz, MA';
  document.getElementById('modal-contraditorio').innerText = p.informacoes_pendentes || p.proxima_acao_recomendada || p.status_contraditorio || 'Exige contato formal com o órgão competente.';
  document.getElementById('modal-angulo').innerText = p.angulo_jornalistico || p.pauta_sugerida || 'Pauta prioritária para cobertura local.';

  const coverWrap = document.getElementById('modal-cover-wrap');
  if (coverWrap) {
    if (p.imagem_capa) {
      coverWrap.innerHTML = `<img src="${escapeHtml(safeUrl(p.imagem_capa))}" alt="Imagem de capa" class="w-full h-56 object-cover" onerror="document.getElementById('modal-cover-wrap').classList.add('hidden')"/>`;
      coverWrap.classList.remove('hidden');
    } else {
      coverWrap.innerHTML = '';
      coverWrap.classList.add('hidden');
    }
  }

  let evid = p.evidencias_verificadas || p.evidencias_primarias || 'Documentos em verificação.';
  if (typeof evid === 'string' && evid.startsWith('[')) {
    try {
      const parsed = JSON.parse(evid);
      evid = parsed.join('\n• ');
      if (evid) evid = '• ' + evid;
    } catch (e) {}
  }
  document.getElementById('modal-evidencias').innerText = evid;

  document.getElementById('modal-link-original').href = safeUrl(p.url_original);

  const prioBadge = document.getElementById('modal-badge-prio');
  prioBadge.innerText = p.prioridade;
  if (p.prioridade === 'Emergência') {
    prioBadge.className = 'px-2.5 py-0.5 text-xs font-bold rounded-full bg-error-container text-on-error-container';
  } else if (p.prioridade === 'Alta') {
    prioBadge.className = 'px-2.5 py-0.5 text-xs font-bold rounded-full bg-tertiary-fixed text-on-tertiary-fixed';
  } else {
    prioBadge.className = 'px-2.5 py-0.5 text-xs font-bold rounded-full bg-secondary-container text-on-secondary-container';
  }

  document.getElementById('modal-categoria').innerText = p.categoria || '';
  document.getElementById('modal-score').innerText = `Score: ${p.pontuacao_editorial ?? p.score_relevancia ?? 0}/100`;
  radarPreencherTriagemModal(p, prioBadge);

  document.getElementById('stitch-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

function closeModal(modalId = 'stitch-modal') {
  const m = document.getElementById(modalId);
  if (m) m.classList.add('hidden');
  const anyOpen = ['stitch-modal', 'pncp-modal', 'fontes-modal', 'pendencias-modal', 'pncp-edit-modal'].some(id => {
    const el = document.getElementById(id);
    return el && !el.classList.contains('hidden');
  });
  if (!anyOpen) document.body.style.overflow = '';
}

// ---------------------------
// Varredura Manual ao Vivo (POST /api/executar)
// ---------------------------
const VARREDURA_POLL_MS = 4000;
const VARREDURA_MAX_MS = 15 * 60 * 1000;

function varreduraSleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

// Consulta GET /api/auto-atualizar até a varredura sair de "rodando". Quedas de conexão
// no meio (ex.: proxy) só adiam a próxima consulta; a varredura continua no servidor.
async function waitVarreduraBackground(statusFetch = fetch) {
  const inicio = Date.now();
  while (Date.now() - inicio < VARREDURA_MAX_MS) {
    await varreduraSleep(VARREDURA_POLL_MS);
    try {
      const res = await statusFetch('/api/auto-atualizar', { cache: 'no-store' });
      if (!res.ok) continue;
      const st = await res.json();
      const t = (st.tarefas || {}).varredura || {};
      if (t.situacao === 'rodando' || t.situacao === 'na_fila') continue;
      if (t.situacao === 'nunca_rodou') {
        return { ok: false, erro: 'O servidor reiniciou durante a varredura. Tente de novo.' };
      }
      return { ok: t.ok !== false, erro: t.erro || '', resultado: t.resultado || {} };
    } catch (_) { /* tenta de novo na próxima volta */ }
  }
  return { ok: false, erro: 'A varredura ainda está rodando no servidor; os dados aparecem quando ela terminar.' };
}

async function triggerManualSync() {
  const btn = document.getElementById('btn-sync-manual');
  const icon = document.getElementById('sync-icon-spin');
  if (btn) btn.disabled = true;
  if (icon) icon.classList.add('animate-spin');

  const activeKeywords = getSavedKeywords();
  try {
    const res = await fetch('/api/executar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ consultas_adicionais: activeKeywords, segundo_plano: true }),
    });
    let data = await res.json();
    if (res.status === 202) {
      // A varredura roda em segundo plano no servidor; acompanha pelo status sem segurar a conexão.
      const fim = await waitVarreduraBackground();
      if (!fim.ok) {
        alert(`Aviso na varredura: ${fim.erro || 'Não foi possível completar.'}`);
        return;
      }
      data = fim.resultado || {};
    }
    if (res.ok) {
      alert(`Varredura concluída!\n• Execução: ${data.id_execucao || data.execucao_id || 'N/A'}\n• Pautas novas: ${data.pautas_novas ?? 0}\n• Páginas lidas: ${data.paginas_lidas ?? 0}\n• Fontes verificadas: ${data.fontes_consultadas ?? 0}`);
      await loadAllData();
    } else {
      alert(`Aviso na varredura: ${data.erro || 'Não foi possível completar.'}`);
    }
  } catch (err) {
    alert(`Erro na comunicação com o servidor: ${err.message}`);
  } finally {
    if (btn) btn.disabled = false;
    if (icon) icon.classList.remove('animate-spin');
  }
}

// ---------------------------
// Notificações & Navegação Sidebar
// ---------------------------
// Validade do token do Instagram (GET /api/instagram/token): só data e situação, nunca o token.
// Busca uma vez ao abrir o painel; quando falta pouco, vira o primeiro item do sino.
let tokenInstagram = null;
function carregarTokenInstagram() {
  fetch('/api/instagram/token', { cache: 'no-store' })
    .then(r => (r.ok ? r.json() : null))
    .then(d => { tokenInstagram = d; renderNotifications(); })
    .catch(() => {});
}
function avisoTokenInstagramHtml() {
  const t = tokenInstagram;
  if (!t || !['atencao', 'critico', 'vencido'].includes(t.nivel) || !t.mensagem) return '';
  const rotulo = t.nivel === 'vencido' ? 'Token vencido' : (t.nivel === 'critico' ? 'Token vence já' : 'Token vai vencer');
  return `
      <div class="radar-aviso-token w-full text-left p-2.5 rounded-xl flex flex-col gap-1 ${t.nivel === 'atencao' ? 'bg-surface-container-low' : 'bg-error-container'}" role="status" data-nivel="${escapeHtml(t.nivel)}">
        <div class="flex items-center justify-between text-[10px] font-bold">
          <span class="text-error uppercase">Instagram · ${escapeHtml(rotulo)}</span>
        </div>
        <span class="font-semibold text-on-surface">${escapeHtml(t.mensagem)}</span>
      </div>`;
}
document.addEventListener('DOMContentLoaded', carregarTokenInstagram);

function renderNotifications() {
  const list = document.getElementById('notifications-list');
  const dot = document.getElementById('notif-dot');
  if (!list) return;
  const avisoToken = avisoTokenInstagramHtml();
  // As que acabaram de chegar (as da notificação) vêm primeiro; depois urgentes e recentes.
  const novas = typeof pautasRecemChegadas === 'function' ? pautasRecemChegadas(pautasData) : [];
  const idsNovas = new Set(novas.map(pautaIdDe));
  const urgentOrRecent = [...novas, ...pautasData.filter(p => !idsNovas.has(pautaIdDe(p)) && (p.prioridade === 'Emergência' || parsePautaDate(p).days <= 3))].slice(0, 6);
  if (dot) dot.classList.toggle('hidden', urgentOrRecent.length === 0 && !avisoToken);

  if (!urgentOrRecent.length) {
    list.innerHTML = avisoToken + '<div class="p-3 text-center text-on-surface-variant">Sem alertas urgentes nos últimos 3 dias.</div>';
    return;
  }
  list.innerHTML = avisoToken + urgentOrRecent.map(p => {
    const pid = p.id_pauta || p.id || '';
    const dt = parsePautaDate(p);
    return `
      <button onclick="toggleNotificationsDropdown(false); openModal(${jsArg(pid)})" class="w-full text-left p-2.5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-colors flex flex-col gap-1" type="button">
        <div class="flex items-center justify-between text-[10px] font-bold">
          <span class="text-error uppercase">${escapeHtml(p.prioridade)}</span>
          <span class="text-on-surface-variant">${escapeHtml(dt.label)}</span>
        </div>
        <span class="font-semibold text-on-surface line-clamp-2">${escapeHtml(p.titulo_jornalistico)}</span>
      </button>
    `;
  }).join('');
}

function toggleNotificationsDropdown(forceState) {
  const dd = document.getElementById('notifications-dropdown');
  if (!dd) return;
  if (typeof forceState === 'boolean') {
    dd.classList.toggle('hidden', !forceState);
  } else {
    dd.classList.toggle('hidden');
  }
}

// Fecha o dropdown do sino ao tocar fora dele ou com Esc (antes só pelo "Fechar").
document.addEventListener('click', (e) => {
  const dd = document.getElementById('notifications-dropdown');
  if (!dd || dd.classList.contains('hidden')) return;
  if (e.target.closest('#notifications-dropdown, #btn-notifications')) return;
  dd.classList.add('hidden');
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') toggleNotificationsDropdown(false);
});

function setActiveNavButton(btnEl) {
  if (!btnEl) return;
  document.querySelectorAll('#sidebar-nav .nav-item').forEach(b => {
    b.className = 'nav-item flex items-center justify-between px-3 py-2.5 rounded-xl text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface transition-all text-left';
  });
  btnEl.className = 'nav-item active-nav flex items-center justify-between px-3 py-2.5 rounded-xl transition-all bg-primary-container text-on-primary font-bold shadow-sm text-left';
}

// ---------------------------
// Triagem no dossiê: os três eixos, o que falta confirmar e por quê (src/triagem.py).
// A nota antiga continua visível, discreta, para comparação.
// ---------------------------
function radarDataFatoTexto(p) {
  const t = p.triagem;
  if (t && t.data_fato) {
    return formatarDataCurta(t.data_fato) + (t.data_fato_trecho ? ` (no texto: "${t.data_fato_trecho}")` : '');
  }
  if (t) return 'Não aparece no texto';
  return p.data_acontecimento || p.data_fato || 'Recente';
}

function formatarDataCurta(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
  return m ? `${m[3]}/${m[2]}/${m[1]}` : String(iso || '');
}

function radarPreencherTriagemModal(p, prioBadge) {
  const selos = document.getElementById('modal-triagem-selos');
  const box = document.getElementById('modal-triagem');
  const scoreEl = document.getElementById('modal-score');
  const t = p.triagem;
  if (!selos || !box) return;
  if (!t) {
    selos.innerHTML = '';
    box.hidden = true;
    if (prioBadge) prioBadge.hidden = false;
    return;
  }
  selos.innerHTML = radarSelosTriagem(p, { completo: true });
  if (prioBadge) prioBadge.hidden = true;
  if (scoreEl) {
    scoreEl.className = 'text-xs text-on-surface-variant font-medium';
    scoreEl.innerText = `Nota antiga: ${p.prioridade || ''} ${p.pontuacao_editorial ?? 0}/100`;
  }
  const falta = Array.isArray(t.falta_confirmar) ? t.falta_confirmar : [];
  const motivos = Array.isArray(t.motivos) ? t.motivos : [];
  box.innerHTML = `
    <div>
      <h4>O que falta confirmar</h4>
      ${falta.length
        ? `<ul>${falta.map(f => `<li>${escapeHtml(f)}</li>`).join('')}</ul>`
        : '<p class="rt-ok">Nada pendente pelos critérios automáticos. Confira mesmo assim antes de publicar.</p>'}
    </div>
    <div class="rt-linha">
      <span><strong>Tema:</strong> ${escapeHtml(t.tema_rotulo || '')}</span>
      <span><strong>Fonte:</strong> ${escapeHtml(t.tipo_fonte_rotulo || '')}</span>
      <span><strong>Relevância:</strong> ${escapeHtml(String(t.relevancia ?? ''))}/100</span>
      <span><strong>Urgência:</strong> ${escapeHtml(t.urgencia_rotulo || '')}</span>
    </div>
    ${motivos.length ? `<div class="rt-linha"><span><strong>Por quê:</strong> ${escapeHtml(motivos.join('; '))}</span></div>` : ''}
  `;
  box.hidden = false;
}
