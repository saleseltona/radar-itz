/*
 * Painel do Radar (painel_pncp.js): Auditoria PNCP: resumo, explorador de contratos e retificação de valores.
 * Script clássico (não módulo): as funções ficam globais porque o HTML as chama em onclick.
 * Os arquivos de static/painel/ carregam em ordem, sem defer, onde antes ficava o <script> embutido.
 */
// ---------------------------
// Auditoria Real PNCP (2024–2026)
// ---------------------------
function setPncpYear(year) {
  currentPncpYear = year;
  document.querySelectorAll('#pncp-year-bar .pncp-year-btn').forEach(btn => {
    if ((btn.dataset.year || '') === year) {
      btn.className = 'pncp-year-btn px-3 py-1 rounded-full bg-primary text-on-primary font-label-sm text-label-sm font-semibold transition-all';
    } else {
      btn.className = 'pncp-year-btn px-3 py-1 rounded-full bg-surface-container text-on-surface-variant hover:bg-surface-container-high font-label-sm text-label-sm font-semibold transition-all';
    }
  });
  loadPncpSummary();
}

function setPncpOrgao(orgao) {
  currentPncpOrgao = orgao;
  loadPncpSummary();
}

async function loadPncpSummary() {
  try {
    const params = new URLSearchParams();
    if (currentPncpYear) params.set('ano', currentPncpYear);
    if (currentPncpOrgao) params.set('orgao', currentPncpOrgao);
    const res = await pncpFetch('/api/pncp/resumo?' + params.toString());
    const data = await res.json();

    // Quando sem filtros de ano/órgão, atualiza KPI 1 geral no Hero
    if (!currentPncpYear && !currentPncpOrgao) {
      const elVal = document.getElementById('kpi-pncp-valor');
      const elQtd = document.getElementById('kpi-pncp-qtd');
      if (elVal) elVal.innerText = formatBRLCompact(data.valor_total_global);
      if (elQtd) elQtd.innerText = `${data.total_contratos} contratos (PMI/CMI/FMS/FME)`;
      const hdrPill = document.getElementById('header-pncp-pill');
      if (hdrPill) hdrPill.innerText = `PNCP: ${data.total_contratos} contratos`;
    }

    const totalBadge = document.getElementById('pncp-chart-total-badge');
    if (totalBadge) totalBadge.innerText = `${data.total_contratos} contratos • ${formatBRLCompact(data.valor_total_global)}`;

    const sub = document.getElementById('pncp-chart-subtitle');
    if (sub) {
      const yrTxt = currentPncpYear ? `Exercício ${currentPncpYear}` : 'Exercícios 2024–2026';
      const orgTxt = currentPncpOrgao || 'PMI, Câmara, Saúde e Educação';
      sub.innerText = `${yrTxt} • ${orgTxt}`;
    }

    const verTodosBtn = document.getElementById('btn-ver-todos-pncp');
    if (verTodosBtn) verTodosBtn.innerText = `Ver todos (${data.total_contratos})`;

    renderPncpChart(data.evolucao_mensal || []);
    renderPncpFornecedores(data.top_fornecedores || []);
    renderPncpUltimosContratos(data.ultimos_contratos || []);
  } catch (err) {
    console.error('Erro ao carregar resumo PNCP:', err);
  }
}

function renderPncpChart(series) {
  const area = document.getElementById('pncp-chart-area');
  if (!area) return;
  if (!series.length) {
    area.innerHTML = `
      <div class="m-auto text-center text-xs text-on-surface-variant flex flex-col items-center gap-2">
        <span>Nenhum contrato sincronizado nesta seleção.</span>
        <button onclick="triggerPncpSync()" class="px-3 py-1 rounded-full bg-primary text-on-primary font-bold" type="button">Sincronizar PNCP Agora</button>
      </div>
    `;
    return;
  }

  const slice = series.slice(-14);
  const maxVal = Math.max(...slice.map(s => Number(s.valor_global || 0)), 1);

  area.innerHTML = `
    <div class="relative w-full h-44 flex items-end justify-between gap-1.5 px-1 pt-6">
      ${slice.map(s => {
        const pct = Math.max(6, Math.round((Number(s.valor_global || 0) / maxVal) * 100));
        const [yr, mo] = s.mes.split('-');
        const label = mo && yr ? `${mo}/${yr.slice(2)}` : s.mes;
        return `
          <div onclick="openPncpModal(${jsArg(yr || '')}, ${jsArg(currentPncpOrgao)})" class="flex-1 h-full flex flex-col justify-end items-center gap-1 group relative cursor-pointer" title="${escapeHtml(s.mes)}: ${formatBRL(s.valor_global)} (${s.contratos} contratos)">
            <div class="hidden group-hover:block absolute -top-2 bg-inverse-surface text-inverse-on-surface px-2 py-1 rounded text-[10px] font-bold shadow z-20 whitespace-nowrap pointer-events-none">
              ${escapeHtml(label)}: ${formatBRLCompact(s.valor_global)} (${s.contratos})
            </div>
            <div class="w-full flex-1 flex items-end">
              <div class="w-full bg-primary/80 group-hover:bg-primary rounded-t transition-all" style="height: ${pct}%;"></div>
            </div>
            <span class="text-[10px] font-label-sm text-on-surface-variant truncate w-full text-center shrink-0">${escapeHtml(label)}</span>
          </div>
        `;
      }).join('')}
    </div>
  `;
}

function renderPncpFornecedores(list) {
  const container = document.getElementById('pncp-fornecedores-list');
  if (!container) return;
  if (!list.length) {
    container.innerHTML = '<div class="p-4 text-center text-xs text-on-surface-variant">Nenhum fornecedor indexado neste recorte. Clique em "Atualizar PNCP".</div>';
    return;
  }

  container.innerHTML = list.slice(0, 6).map((f, idx) => {
    const filterTerm = f.fornecedor_cnpj || f.fornecedor_nome;
    const vigTxt = f.vigencia_media_pct !== null && f.vigencia_media_pct !== undefined
      ? `Vigência decorrida: ${f.vigencia_media_pct}%`
      : 'Vigência não informada';
    return `
      <div data-fornecedor="${escapeHtml(filterTerm)}" onclick="openPncpModalFornecedor(this.dataset.fornecedor)" class="cursor-pointer bg-surface-container-low p-3 rounded-xl flex flex-col gap-1.5 hover:bg-surface-container transition-all">
        <div class="flex items-start justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-6 h-6 rounded-full ${idx === 0 ? 'bg-primary text-on-primary' : 'bg-surface-container-high text-on-surface'} font-label-sm text-label-sm flex items-center justify-center font-bold shrink-0">${idx + 1}</span>
            <div class="min-w-0">
              <p class="font-label-lg text-label-lg text-on-surface font-semibold truncate">${escapeHtml(f.fornecedor_nome)}</p>
              <p class="font-label-sm text-label-sm text-on-surface-variant">${f.fornecedor_cnpj ? 'Doc: ' + escapeHtml(f.fornecedor_cnpj) + ' • ' : ''}${escapeHtml(f.orgaos || 'Imperatriz')}</p>
            </div>
          </div>
          <span class="font-headline-sm text-headline-sm text-on-surface font-bold shrink-0">${formatBRLCompact(f.total_valor)}</span>
        </div>
        <div class="flex items-center justify-between text-on-surface-variant font-label-sm text-label-sm">
          <span>${f.qtd_contratos} contrato(s) • ${vigTxt}</span>
          <span class="font-bold text-primary">${f.participacao_pct}% do volume</span>
        </div>
        <div class="w-full h-1.5 bg-surface-container-high rounded-full overflow-hidden">
          <div class="h-full bg-primary rounded-full" style="width: ${Math.min(100, Math.max(2, f.participacao_pct || 0))}%;"></div>
        </div>
      </div>
    `;
  }).join('');
}

function renderPncpUltimosContratos(list) {
  const tbody = document.getElementById('pncp-ultimos-tbody');
  if (!tbody) return;
  if (!list.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="py-4 text-center text-xs text-on-surface-variant">Nenhum contrato localizado no banco local para esta seleção.</td></tr>';
    return;
  }

  list.forEach(c => {
    if (c && c.numero_controle_pncp) pncpContractsCache[c.numero_controle_pncp] = c;
  });

  tbody.innerHTML = list.slice(0, 6).map(c => {
    const retBadge = c.retificado
      ? `<span class="ml-1 inline-block px-1.5 py-0.5 rounded bg-tertiary-fixed text-on-tertiary-fixed text-[9px] font-bold uppercase align-middle" title="${escapeHtml((c.valor_original_pncp ? 'Original PNCP: ' + formatBRL(c.valor_original_pncp) + ' • ' : '') + (c.justificativa_retificacao || 'Valor retificado'))}">Retificado</span>`
      : '';
    return `
    <tr class="hover:bg-surface-container-low/60 transition-colors">
      <td class="py-2.5 pr-2 max-w-[200px]">
        <div class="font-semibold text-on-surface line-clamp-1" title="${escapeHtml(c.objeto)}">${escapeHtml(c.objeto || 'Objeto não detalhado')}</div>
        <div class="text-on-surface-variant text-[11px] truncate">${escapeHtml(c.fornecedor_nome || 'Não informado')} • Nº ${escapeHtml(c.numero_contrato || '-')}</div>
      </td>
      <td class="py-2.5 pr-2">
        <span class="px-2 py-0.5 rounded-full bg-secondary-container text-on-secondary-container font-label-sm text-label-sm font-bold">${escapeHtml(c.orgao_sigla)}</span>
      </td>
      <td class="py-2.5 pr-2 font-bold text-on-surface whitespace-nowrap">${formatBRLCompact(c.valor_global)}${retBadge}</td>
      <td class="py-2.5 text-right whitespace-nowrap">
        <span class="text-[11px] text-on-surface-variant mr-1">${escapeHtml(c.data_publicacao || c.ano_contrato)}</span>
        <a href="${escapeHtml(safeUrl(c.url_pncp, 'https://pncp.gov.br'))}" target="_blank" rel="noopener noreferrer" class="text-primary font-bold hover:underline mr-1" title="Abrir no PNCP">
          <span class="material-symbols-outlined text-[15px] align-middle">open_in_new</span>
        </a>
        <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="openPncpEditModal(this.dataset.ctrl)" class="inline-flex items-center justify-center p-1 rounded-full hover:bg-tertiary-fixed text-on-surface-variant hover:text-on-surface transition-colors align-middle" title="Editar / retificar valor deste contrato">
          <span class="material-symbols-outlined text-[15px]">edit</span>
        </button>
        <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="ignorarPncpContrato(this.dataset.ctrl)" class="inline-flex items-center justify-center p-1 rounded-full hover:bg-error-container text-on-surface-variant hover:text-on-error-container transition-colors align-middle" title="Ignorar contrato duplicado (remove dos totais)">
          <span class="material-symbols-outlined text-[15px]">visibility_off</span>
        </button>
      </td>
    </tr>
  `;
  }).join('');
}

// ---------------------------
// Modal Explorador PNCP
// ---------------------------
function updatePncpModalUnidadeBar() {
  const bar = document.getElementById('pncp-modal-unidade-bar');
  const lbl = document.getElementById('pncp-modal-unidade-lbl');
  if (!bar) return;
  if (currentPncpModalUnidade) {
    if (lbl) lbl.innerText = currentPncpModalUnidade;
    bar.classList.remove('hidden');
    bar.classList.add('flex');
  } else {
    bar.classList.add('hidden');
    bar.classList.remove('flex');
  }
}

function clearPncpModalUnidade() {
  currentPncpModalUnidade = '';
  updatePncpModalUnidadeBar();
  loadPncpModal(1);
}

function updatePncpIgnoradosToggle(totalIgnorados = 0) {
  const btn = document.getElementById('btn-pncp-toggle-ignorados');
  if (!btn) return;
  if (pncpShowOnlyIgnored) {
    btn.className = 'inline-flex items-center gap-1 px-3 py-1 rounded-full bg-amber-100 text-amber-950 border border-amber-300 font-bold transition-colors shrink-0';
    btn.innerHTML = `<span class="material-symbols-outlined text-[14px]">visibility</span><span>Mostrando ignorados (${totalIgnorados}) • Voltar aos ativos</span>`;
  } else {
    btn.className = 'inline-flex items-center gap-1 px-3 py-1 rounded-full bg-surface-container hover:bg-amber-100 text-on-surface-variant hover:text-amber-900 font-bold transition-colors shrink-0';
    btn.innerHTML = `<span class="material-symbols-outlined text-[14px]">visibility_off</span><span>Ignorados (${totalIgnorados})</span>`;
  }
}

function togglePncpIgnoradosView() {
  pncpShowOnlyIgnored = !pncpShowOnlyIgnored;
  loadPncpModal(1);
}

function openPncpModal(ano = '', orgao = '', fornecedorQuery = '', categoria = '', ordem = 'recentes', unidade = '', onlyIgnored = false) {
  const anoSel = document.getElementById('pncp-modal-ano');
  const orgSel = document.getElementById('pncp-modal-orgao');
  const searchIn = document.getElementById('pncp-modal-search');
  const catSel = document.getElementById('pncp-modal-categoria');
  const ordSel = document.getElementById('pncp-modal-ordem');
  if (anoSel) anoSel.value = ano !== undefined && ano !== null ? String(ano) : '';
  if (orgSel) orgSel.value = orgao || '';
  if (searchIn) searchIn.value = fornecedorQuery || '';
  if (catSel) catSel.value = categoria || '';
  if (ordSel) ordSel.value = ordem || 'recentes';
  currentPncpModalUnidade = unidade || '';
  pncpShowOnlyIgnored = Boolean(onlyIgnored);
  updatePncpModalUnidadeBar();
  updatePncpIgnoradosToggle(0);

  document.getElementById('pncp-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
  loadPncpModal(1);
}

function openPncpModalFornecedor(fornecedorText) {
  openPncpModal(currentPncpYear, currentPncpOrgao, fornecedorText, '', 'maior_valor', '');
}

function debouncedLoadPncpModal(page) {
  clearTimeout(pncpModalTimer);
  pncpModalTimer = setTimeout(() => loadPncpModal(page), 250);
}

async function loadPncpModal(page = 1) {
  pncpModalPage = Math.max(1, page);
  const q = (document.getElementById('pncp-modal-search')?.value || '').trim();
  const ano = document.getElementById('pncp-modal-ano')?.value || '';
  const orgao = document.getElementById('pncp-modal-orgao')?.value || '';
  const categoria = document.getElementById('pncp-modal-categoria')?.value || '';
  const ordem = document.getElementById('pncp-modal-ordem')?.value || 'recentes';

  const params = new URLSearchParams({ pagina: String(pncpModalPage), limite: '30', ordem });
  if (q) params.set('q', q);
  if (ano) params.set('ano', ano);
  if (orgao) params.set('orgao', orgao);
  if (categoria) params.set('categoria', categoria);
  if (currentPncpModalUnidade) params.set('unidade', currentPncpModalUnidade);
  if (pncpShowOnlyIgnored) params.set('ignorados', 'only');

  const expLink = document.getElementById('pncp-modal-export-link');
  if (expLink) expLink.href = '/api/pncp/export/csv?' + params.toString();

  const tbody = document.getElementById('pncp-modal-tbody');
  if (tbody) tbody.innerHTML = '<tr><td colspan="6" class="py-8 text-center text-on-surface-variant">Carregando contratos do PNCP...</td></tr>';

  try {
    const res = await pncpFetch('/api/pncp/contratos?' + params.toString());
    const data = await res.json();
    const items = data.items || [];
    updatePncpIgnoradosToggle(data.total_ignorados || 0);

    document.getElementById('pncp-modal-subtitle').innerText = pncpShowOnlyIgnored
      ? `${data.total || 0} contrato(s) ignorado(s) / marcado(s) como duplicado no PNCP`
      : `${data.total || 0} contrato(s) ativo(s) encontrado(s) no PNCP para os filtros atuais`;
    document.getElementById('pncp-modal-page-info').innerText =
      `Página ${data.pagina} de ${data.total_paginas} (${data.total} registros)`;

    const prevBtn = document.getElementById('pncp-prev-btn');
    const nextBtn = document.getElementById('pncp-next-btn');
    if (prevBtn) prevBtn.disabled = data.pagina <= 1;
    if (nextBtn) nextBtn.disabled = data.pagina >= data.total_paginas;

    if (!items.length) {
      tbody.innerHTML = pncpShowOnlyIgnored
        ? '<tr><td colspan="6" class="py-8 text-center text-on-surface-variant">Nenhum contrato ignorado até o momento.</td></tr>'
        : '<tr><td colspan="6" class="py-8 text-center text-on-surface-variant">Nenhum contrato encontrado com esses critérios.</td></tr>';
      return;
    }

    items.forEach(c => {
      if (c && c.numero_controle_pncp) pncpContractsCache[c.numero_controle_pncp] = c;
    });

    tbody.innerHTML = items.map(c => {
      const retInfo = c.retificado
        ? `<div class="mt-0.5 flex flex-col items-end gap-0.5"><span class="px-1.5 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed text-[10px] font-bold" title="${escapeHtml(c.justificativa_retificacao || 'Valor retificado manualmente')}">Retificado</span>${c.valor_original_pncp ? `<span class="text-[10px] text-on-surface-variant line-through font-normal">Orig.: ${formatBRL(c.valor_original_pncp)}</span>` : ''}</div>`
        : '';
      const ignInfo = c.ignorado
        ? `<div class="mt-0.5"><span class="px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] font-bold" title="${escapeHtml(c.motivo_ignorado || 'Contrato duplicado no PNCP')}">Ignorado</span></div>`
        : '';
      const cpfBadge = c.is_cpf ? '<span class="ml-1 px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 text-[9px] font-bold">CPF</span>' : '';
      const actionBtns = c.ignorado
        ? `
            <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="restaurarPncpIgnorado(this.dataset.ctrl)" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-100 hover:bg-emerald-200 text-emerald-950 font-bold transition-colors" title="Remover marcação de ignorado e devolver contrato aos totais">
              <span class="material-symbols-outlined text-[14px]">restore</span>
              <span>Restaurar</span>
            </button>
          `
        : `
            <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="openPncpEditModal(this.dataset.ctrl)" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container hover:bg-tertiary-fixed text-on-surface font-bold transition-colors" title="Corrigir valor deste contrato">
              <span class="material-symbols-outlined text-[14px]">edit</span>
              <span>Editar</span>
            </button>
            <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="ignorarPncpContrato(this.dataset.ctrl)" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container hover:bg-error-container text-on-surface-variant hover:text-on-error-container font-bold transition-colors" title="Ignorar contrato duplicado (remove dos totais)">
              <span class="material-symbols-outlined text-[14px]">visibility_off</span>
              <span>Ignorar</span>
            </button>
          `;
      return `
      <tr class="hover:bg-surface-container-low/60">
        <td class="py-2.5 pr-3 whitespace-nowrap">
          <div class="font-semibold">${escapeHtml(c.data_publicacao || '-')}</div>
          <div class="text-[11px] text-on-surface-variant">Ano ${escapeHtml(c.ano_contrato)}</div>
        </td>
        <td class="py-2.5 pr-3">
          <span class="px-2 py-0.5 rounded-full bg-secondary-container text-on-secondary-container font-bold">${escapeHtml(c.orgao_sigla)}</span>
          <div class="text-[11px] text-on-surface-variant mt-0.5 max-w-[140px] truncate">${escapeHtml(c.unidade_nome || c.orgao_nome)}</div>
        </td>
        <td class="py-2.5 pr-3 max-w-[190px]">
          <div class="font-semibold text-on-surface">${escapeHtml(c.fornecedor_nome || '-')}${cpfBadge}</div>
          <div class="text-[11px] text-on-surface-variant font-mono">${escapeHtml(c.fornecedor_cnpj || '')}</div>
        </td>
        <td class="py-2.5 pr-3 max-w-[320px]">
          <div class="text-on-surface line-clamp-2">${escapeHtml(c.objeto || '-')}</div>
          <div class="flex flex-wrap items-center gap-1 mt-1">
            ${c.categoria_tematica ? `<span class="px-2 py-0.5 rounded-full bg-primary-fixed/60 text-on-primary-fixed text-[10px] font-semibold">${escapeHtml(c.categoria_tematica)}</span>` : ''}
            <span class="text-[11px] text-on-surface-variant">Contrato ${escapeHtml(c.numero_contrato || '-')} ${c.processo ? '• Proc. ' + escapeHtml(c.processo) : ''}</span>
          </div>
        </td>
        <td class="py-2.5 pr-3 text-right font-bold text-on-surface whitespace-nowrap">
          <div>${formatBRL(c.valor_global)}</div>
          ${retInfo}
          ${ignInfo}
        </td>
        <td class="py-2.5 text-right whitespace-nowrap">
          <div class="inline-flex items-center justify-end gap-1.5">
            <a href="${escapeHtml(safeUrl(c.url_pncp, 'https://pncp.gov.br'))}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-primary-fixed text-on-primary-fixed hover:bg-primary hover:text-on-primary font-bold">
              <span>Abrir</span>
              <span class="material-symbols-outlined text-[14px]">open_in_new</span>
            </a>
            ${actionBtns}
          </div>
        </td>
      </tr>
    `;
    }).join('');
  } catch (err) {
    if (tbody) tbody.innerHTML = '<tr><td colspan="6" class="py-8 text-center text-error">Erro ao consultar contratos do PNCP.</td></tr>';
  }
}

// ---------------------------
// Edição / Retificação de Contrato PNCP + Espelhamento localStorage
// ---------------------------

function parseBrlInput(raw) {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'number') return (raw > 0 && isFinite(raw)) ? Math.round(raw * 100) / 100 : null;
  let s = String(raw).trim().replace(/[^\d,.\-]/g, '');
  if (!s || s === '-' || s === '.' || s === ',') return null;
  if (s.includes(',') && s.includes('.')) {
    s = s.lastIndexOf(',') > s.lastIndexOf('.')
      ? s.replace(/\./g, '').replace(',', '.')
      : s.replace(/,/g, '');
  } else if (s.includes(',')) {
    s = s.replace(',', '.');
  } else if ((s.match(/\./g) || []).length > 1) {
    s = s.replace(/\./g, '');
  }
  const n = Number(s);
  if (!isFinite(n) || n <= 0) return null;
  return Math.round(n * 100) / 100;
}

// Restos do antigo modo sem servidor (estado no navegador, enviado por cabeçalho/cookie).
// Hoje tudo fica no banco; isto só limpa o que ficou guardado em aparelhos antigos.
function limparEstadoLegado() {
  ['radar_pautas_arq', 'radar_pncp_retif'].forEach(nome => {
    if (document.cookie.indexOf(nome + '=') >= 0) document.cookie = nome + '=; path=/; max-age=0; SameSite=Lax';
  });
  try {
    localStorage.removeItem('radar_itz_pncp_retificacoes');
    localStorage.removeItem('radar_itz_pautas_arquivadas');
  } catch (e) {}
}

function pncpFetch(url, options = {}) {
  return fetch(url, Object.assign({}, options, { cache: 'no-store' }));
}

function showPncpToast(message, isError = false, undoLabel = '', undoCallback = null) {
  let toast = document.getElementById('pncp-toast-notice');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'pncp-toast-notice';
    document.body.appendChild(toast);
  }
  toast.className = 'fixed bottom-5 right-5 z-[90] px-4 py-2.5 rounded-xl shadow-lg text-xs font-bold transition-opacity duration-200 flex items-center gap-3 ' +
    (undoCallback ? 'pointer-events-auto ' : 'pointer-events-none ') +
    (isError ? 'bg-error text-on-error' : 'bg-slate-900 text-white border border-slate-700');
  toast.innerHTML = '';
  const span = document.createElement('span');
  span.innerText = message;
  toast.appendChild(span);
  if (undoCallback && undoLabel) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'px-2.5 py-1 rounded-full bg-amber-300 text-slate-950 font-extrabold hover:bg-amber-200 transition-colors cursor-pointer';
    btn.innerText = undoLabel;
    btn.onclick = () => {
      toast.style.opacity = '0';
      undoCallback();
    };
    toast.appendChild(btn);
  }
  toast.style.opacity = '1';
  clearTimeout(toast._hideTimer);
  toast._hideTimer = setTimeout(() => {
    toast.style.opacity = '0';
  }, undoCallback ? 5200 : 3200);
}
