// Fila de apuração e rascunho de matéria (GET/POST /api/apuracao/fila, GET /api/pautas/rascunho).
// A fila é o que a redação escolheu apurar: Na fila -> Em apuração -> Pronta -> Publicada (ou Descartada).
// As pendências automáticas da coleta (uma por pauta nova, quase sempre texto-padrão) só são lidas
// quando alguém pede, no fim do modal: a tabela inteira pesa ~1,8 MB.

const FILA_STATUS = ['Na fila', 'Em apuração', 'Pronta', 'Publicada', 'Descartada'];
const FILA_ATIVOS = ['Na fila', 'Em apuração', 'Pronta'];
const FILA_CLS = {
  'Na fila': 'bg-secondary-container text-on-secondary-container',
  'Em apuração': 'bg-tertiary-fixed text-on-tertiary-fixed',
  'Pronta': 'bg-emerald-100 text-emerald-950',
  'Publicada': 'bg-primary text-on-primary',
  'Descartada': 'bg-surface-container text-on-surface-variant',
};
let filaItens = [];
let filaAba = 'ativos';
let filaAutomaticasAbertas = false;

async function loadFilaApuracao() {
  try {
    const res = await pncpFetch('/api/apuracao/fila');
    const data = await res.json();
    filaItens = Array.isArray(data.itens) ? data.itens : [];
  } catch (err) {
    console.error('Erro ao carregar fila de apuração:', err);
  }
  atualizarContadorFila();
  return filaItens;
}

// Compatibilidade: quem chamava loadPendencias() agora só atualiza a fila (pequena).
async function loadPendencias() { return loadFilaApuracao(); }

function atualizarContadorFila() {
  const ativos = filaItens.filter(i => FILA_ATIVOS.includes(i.status_apuracao)).length;
  const badge = document.getElementById('nav-badge-pendencias');
  if (badge) badge.innerText = String(ativos);
  const sub = document.getElementById('kpi-pendencias-sub');
  if (sub) sub.innerText = ativos === 1 ? '1 pauta em apuração' : `${ativos} pautas em apuração`;
}

function filaStatusDaPauta(id) {
  const item = filaItens.find(i => String(i.id_pauta) === String(id));
  return item ? item.status_apuracao : '';
}

async function openPendenciasModal() {
  renderFilaApuracao();
  document.getElementById('pendencias-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
  await loadFilaApuracao();
  renderFilaApuracao();
}

function filaMudarAba(aba) {
  filaAba = aba;
  renderFilaApuracao();
}

function renderFilaApuracao() {
  const container = document.getElementById('pendencias-modal-list');
  if (!container) return;
  const contagem = {};
  FILA_STATUS.forEach(s => { contagem[s] = 0; });
  filaItens.forEach(i => { if (i.status_apuracao in contagem) contagem[i.status_apuracao] += 1; });
  const ativos = FILA_ATIVOS.reduce((n, s) => n + contagem[s], 0);
  const abas = [['ativos', `Em andamento (${ativos})`], ...FILA_STATUS.map(s => [s, `${s} (${contagem[s]})`])];
  const lista = filaAba === 'ativos'
    ? filaItens.filter(i => FILA_ATIVOS.includes(i.status_apuracao))
    : filaItens.filter(i => i.status_apuracao === filaAba);

  const abasHtml = `<div class="flex flex-wrap gap-2">${abas.map(([k, rot]) => `
    <button onclick="filaMudarAba(${jsArg(k)})" type="button"
      class="px-3 py-1.5 rounded-full text-xs font-bold ${k === filaAba ? 'bg-primary text-on-primary' : 'bg-surface-container text-on-surface-variant hover:bg-surface-container-high'}">${escapeHtml(rot)}</button>`).join('')}</div>`;

  const vazio = filaAba === 'ativos'
    ? 'Nenhuma pauta na fila. Abra uma pauta e toque em “Pôr na fila de apuração”.'
    : 'Nada com este status.';
  const cartoes = lista.length ? lista.map(filaCartaoHtml).join('') :
    `<div class="p-6 text-center text-sm text-on-surface-variant">${escapeHtml(vazio)}</div>`;

  const auto = `<div class="pt-2 border-t border-surface-container">
      <button onclick="filaMostrarAutomaticas()" type="button" class="text-xs font-bold text-primary hover:underline">
        ${filaAutomaticasAbertas ? 'Esconder' : 'Ver'} pendências automáticas da coleta
      </button>
      <div id="fila-automaticas" class="${filaAutomaticasAbertas ? '' : 'hidden'} mt-2 flex flex-col gap-2"></div>
    </div>`;
  container.innerHTML = abasHtml + cartoes + auto;
  if (filaAutomaticasAbertas) renderPendenciasAutomaticas();
}

function filaCampo(item, campo, rotulo) {
  const id = `fila-${campo}-${String(item.id_pauta).replace(/[^a-zA-Z0-9_-]/g, '')}`;
  return `<label class="flex flex-col gap-1 text-[11px] font-bold text-on-surface-variant" for="${escapeHtml(id)}">${escapeHtml(rotulo)}
      <input id="${escapeHtml(id)}" data-campo="${escapeHtml(campo)}" value="${escapeHtml(item[campo] || '')}"
        class="px-3 py-2 rounded-lg bg-surface-container-lowest border border-outline-variant/40 text-xs font-normal text-on-surface"/>
    </label>`;
}

function filaCartaoHtml(item) {
  const st = item.status_apuracao || '';
  const idSeguro = String(item.id_pauta).replace(/[^a-zA-Z0-9_-]/g, '');
  const opcoes = FILA_STATUS.map(s => `<option value="${escapeHtml(s)}" ${s === st ? 'selected' : ''}>${escapeHtml(s)}</option>`).join('');
  return `
    <div id="fila-item-${escapeHtml(idSeguro)}" class="p-4 rounded-xl bg-surface-container-low border border-surface-container flex flex-col gap-2">
      <div class="flex items-start justify-between gap-2 flex-wrap">
        <div class="min-w-0">
          <span class="px-2 py-0.5 rounded-full ${FILA_CLS[st] || 'bg-surface-container'} text-[10px] font-bold uppercase">${escapeHtml(st)}</span>
          <span class="text-[11px] text-on-surface-variant ml-1">${escapeHtml(item.fonte_principal || '')}${item.data_publicacao ? ' • ' + escapeHtml(String(item.data_publicacao).slice(0, 10)) : ''}</span>
          <h4 class="font-headline-sm text-headline-sm text-on-surface mt-1">${escapeHtml(item.titulo_jornalistico || item.id_pauta)}</h4>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <button onclick="abrirRascunhoMateria(${jsArg(item.id_pauta)})" class="px-3 py-1.5 rounded-full bg-surface-container hover:bg-surface-container-high text-xs font-bold" type="button">Rascunho</button>
          <button onclick="filaAbrirPauta(${jsArg(item.id_pauta)})" class="px-3 py-1.5 rounded-full bg-primary text-on-primary text-xs font-bold" type="button">Abrir pauta</button>
        </div>
      </div>
      <p class="text-xs text-on-surface"><strong>O que falta:</strong> ${escapeHtml(item.questao_pendente || 'a definir')}</p>
      <div class="grid grid-cols-1 md:grid-cols-3 gap-2">
        ${filaCampo(item, 'proxima_acao', 'Próximo passo')}
        ${filaCampo(item, 'instituicao_ou_pessoa_a_consultar', 'Quem procurar')}
        ${filaCampo(item, 'documento_necessario', 'Documento a pedir')}
      </div>
      <div class="flex items-center gap-2 flex-wrap">
        <label class="text-[11px] font-bold text-on-surface-variant" for="fila-status-${escapeHtml(idSeguro)}">Status</label>
        <select id="fila-status-${escapeHtml(idSeguro)}" class="px-3 py-1.5 rounded-lg bg-surface-container-lowest border border-outline-variant/40 text-xs">${opcoes}</select>
        <button onclick="filaSalvar(${jsArg(item.id_pauta)})" class="px-4 py-1.5 rounded-full bg-primary text-on-primary text-xs font-bold" type="button">Salvar</button>
        <button onclick="filaRemover(${jsArg(item.id_pauta)})" class="px-3 py-1.5 rounded-full text-xs font-bold text-on-surface-variant hover:bg-surface-container" type="button">Tirar da fila</button>
      </div>
    </div>`;
}

async function enviarFila(corpo) {
  const res = await pncpFetch('/api/apuracao/fila', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(corpo),
  });
  let data = {};
  try { data = await res.json(); } catch (e) {}
  if (!res.ok) throw new Error(data.erro || `HTTP ${res.status}`);
  return data;
}

async function filaSalvar(id) {
  const idSeguro = String(id).replace(/[^a-zA-Z0-9_-]/g, '');
  const box = document.getElementById(`fila-item-${idSeguro}`);
  if (!box) return;
  const corpo = { id_pauta: id, status: box.querySelector('select').value };
  box.querySelectorAll('input[data-campo]').forEach(el => { corpo[el.dataset.campo] = el.value; });
  try {
    await enviarFila(corpo);
    showPncpToast('Fila de apuração atualizada.');
    await loadFilaApuracao();
    renderFilaApuracao();
  } catch (err) {
    showPncpToast(`Não foi possível salvar: ${err.message}`, true);
  }
}

async function filaRemover(id) {
  try {
    await enviarFila({ id_pauta: id, status: '' });
    showPncpToast('Pauta saiu da fila.', false, 'Desfazer', () => filaPorNaFila(id));
    await loadFilaApuracao();
    renderFilaApuracao();
  } catch (err) {
    showPncpToast(`Não foi possível tirar da fila: ${err.message}`, true);
  }
}

async function filaPorNaFila(id) {
  try {
    await enviarFila({ id_pauta: id, status: 'Na fila' });
    await loadFilaApuracao();
    atualizarBotaoFilaDoModal(id);
    if (!document.getElementById('pendencias-modal').classList.contains('hidden')) renderFilaApuracao();
    showPncpToast('Pauta na fila de apuração.', false, 'Ver fila', () => { closeModal('stitch-modal'); openPendenciasModal(); });
  } catch (err) {
    showPncpToast(`Não foi possível pôr na fila: ${err.message}`, true);
  }
}

function filaAbrirPauta(id) {
  const conhecida = [...pautasData, ...archivedPautasData].some(p => String(p.id_pauta || p.id) === String(id));
  if (!conhecida) {
    showPncpToast('Esta pauta não está carregada no feed; abra o rascunho para ver o resumo.', true);
    return;
  }
  closeModal('pendencias-modal');
  openModal(id);
}

// Botão "Pôr na fila" do dossiê da pauta (mostra o status quando já está na fila).
function atualizarBotaoFilaDoModal(id) {
  const btn = document.getElementById('btn-modal-fila-pauta');
  if (!btn) return;
  const st = filaStatusDaPauta(id);
  btn.dataset.status = st;
  btn.innerHTML = st
    ? `<span class="material-symbols-outlined text-[16px]">fact_check</span><span>${escapeHtml(st)}</span>`
    : '<span class="material-symbols-outlined text-[16px]">playlist_add</span><span>Pôr na fila de apuração</span>';
}

function filaBotaoDoModal() {
  if (!currentOpenPautaId) return;
  if (filaStatusDaPauta(currentOpenPautaId)) {
    closeModal('stitch-modal');
    openPendenciasModal();
    return;
  }
  filaPorNaFila(currentOpenPautaId);
}

function rascunhoDoModal() {
  if (currentOpenPautaId) abrirRascunhoMateria(currentOpenPautaId);
}

async function abrirRascunhoMateria(id) {
  const caixa = document.getElementById('rascunho-modal');
  const texto = document.getElementById('rascunho-texto');
  if (!caixa || !texto) return;
  texto.value = 'Montando rascunho...';
  caixa.dataset.titulo = '';
  caixa.classList.remove('hidden');
  try {
    const res = await pncpFetch('/api/pautas/rascunho?id=' + encodeURIComponent(id));
    const data = await res.json();
    if (!res.ok) throw new Error(data.erro || `HTTP ${res.status}`);
    texto.value = data.texto || '';
    caixa.dataset.titulo = data.titulo || 'rascunho';
  } catch (err) {
    texto.value = `Não foi possível montar o rascunho: ${err.message}`;
  }
}

function fecharRascunho() {
  const caixa = document.getElementById('rascunho-modal');
  if (caixa) caixa.classList.add('hidden');
}

async function copiarRascunho() {
  const texto = document.getElementById('rascunho-texto');
  if (!texto) return;
  try {
    await navigator.clipboard.writeText(texto.value);
  } catch (e) {
    texto.select();
    document.execCommand('copy');
  }
  showPncpToast('Rascunho copiado.');
}

function baixarRascunho() {
  const caixa = document.getElementById('rascunho-modal');
  const texto = document.getElementById('rascunho-texto');
  if (!caixa || !texto) return;
  const nome = (radarSemAcentoFila(caixa.dataset.titulo || 'rascunho').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'rascunho') + '.md';
  const blob = new Blob([texto.value], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = nome;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

function radarSemAcentoFila(t) {
  return String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '');
}

// Pendências automáticas da coleta: só sob demanda.
async function filaMostrarAutomaticas() {
  filaAutomaticasAbertas = !filaAutomaticasAbertas;
  const box = document.getElementById('fila-automaticas');
  if (!box) return;
  if (!filaAutomaticasAbertas) { renderFilaApuracao(); return; }
  if (!pendenciasData.length) {
    box.classList.remove('hidden');
    box.innerHTML = '<div class="text-xs text-on-surface-variant">Carregando...</div>';
    try {
      const res = await pncpFetch('/api/pendencias');
      pendenciasData = await res.json();
    } catch (err) {
      box.innerHTML = '<div class="text-xs text-error">Não foi possível carregar.</div>';
      return;
    }
  }
  renderFilaApuracao();
}

function renderPendenciasAutomaticas() {
  const box = document.getElementById('fila-automaticas');
  if (!box) return;
  const naFila = new Set(filaItens.map(i => String(i.id_pauta)));
  const resto = (pendenciasData || []).filter(i => !naFila.has(String(i.id_pauta))).slice(0, 60);
  box.innerHTML = resto.length ? resto.map(item => `
    <div class="p-3 rounded-lg bg-surface-container-lowest border border-surface-container flex items-start justify-between gap-2">
      <div class="min-w-0">
        <p class="text-xs font-bold text-on-surface">${escapeHtml(item.titulo_jornalistico || item.id_pauta)}</p>
        <p class="text-[11px] text-on-surface-variant">${escapeHtml(item.questao_pendente || '')}</p>
      </div>
      <button onclick="filaPorNaFila(${jsArg(item.id_pauta)})" class="px-3 py-1 rounded-full bg-surface-container hover:bg-surface-container-high text-[11px] font-bold shrink-0" type="button">Pôr na fila</button>
    </div>`).join('') : '<div class="text-xs text-on-surface-variant">Nenhuma pendência automática fora da fila.</div>';
}
