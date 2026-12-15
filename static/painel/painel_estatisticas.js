/*
 * Painel do Radar (painel_estatisticas.js): Aba Estatísticas PNCP, termos sob alerta, atalhos e início do painel.
 * Script clássico (não módulo): as funções ficam globais porque o HTML as chama em onclick.
 * Os arquivos de static/painel/ carregam em ordem, sem defer, onde antes ficava o <script> embutido.
 */
// ---------------------------
// Aba Estatísticas PNCP (14 Categorias + Auditoria + Top 20)
// ---------------------------
function switchMainView(viewName, btnEl) {
  const vDash = document.getElementById('view-dashboard');
  const vStats = document.getElementById('view-pncp-stats');
  const vTransp = document.getElementById('view-transparencia');
  if (!vDash || !vStats) return;

  const allViews = [vDash, vStats, vTransp].filter(Boolean);
  // Aba "Só o Feed": mesma view do painel, escondendo tudo que não é o feed (static/radar_feed.css).
  const soFeed = viewName === 'feed';
  document.body.classList.toggle('feed-only', soFeed);
  allViews.forEach(v => {
    v.classList.add('hidden');
    v.classList.remove('flex');
  });

  if (viewName === 'pncp-stats') {
    vStats.classList.remove('hidden');
    vStats.classList.add('flex');
    if (btnEl) setActiveNavButton(btnEl);
    toggleMobileSidebar(false);
    loadPncpEstatisticas();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  } else if (viewName === 'transparencia' && vTransp) {
    vTransp.classList.remove('hidden');
    vTransp.classList.add('flex');
    if (btnEl) setActiveNavButton(btnEl);
    toggleMobileSidebar(false);
    loadTransparenciaView();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  } else {
    vDash.classList.remove('hidden');
    vDash.classList.add('flex');
    if (btnEl) setActiveNavButton(btnEl);
    if (soFeed) {
      toggleMobileSidebar(false);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }
}

function setStatsYear(year) {
  currentStatsYear = year;
  document.querySelectorAll('#stats-year-bar .stats-year-btn').forEach(btn => {
    if ((btn.dataset.year || '') === year) {
      btn.className = 'stats-year-btn px-3 py-1 rounded-full bg-white text-primary font-label-sm text-label-sm font-bold transition-all';
    } else {
      btn.className = 'stats-year-btn px-3 py-1 rounded-full bg-white/15 hover:bg-white/25 text-white font-label-sm text-label-sm font-semibold transition-all';
    }
  });
  loadPncpEstatisticas();
}

function setStatsOrgao(orgao) {
  currentStatsOrgao = orgao;
  loadPncpEstatisticas();
}

async function loadPncpEstatisticas() {
  const params = new URLSearchParams();
  if (currentStatsYear) params.set('ano', currentStatsYear);
  if (currentStatsOrgao) params.set('orgao', currentStatsOrgao);

  const expParams = new URLSearchParams(params);
  expParams.set('ordem', 'maior_valor');
  const expEl = document.getElementById('stats-export-csv');
  if (expEl) expEl.href = '/api/pncp/export/csv?' + expParams.toString();

  try {
    const res = await pncpFetch('/api/pncp/estatisticas?' + params.toString());
    if (!res.ok) return;
    const data = await res.json();
    pncpStatsLoaded = true;

    const r = data.resumo_geral || {};
    const nat = data.natureza_fornecedor || { cpf: {}, cnpj: {} };
    const emg = (data.alertas_auditoria && data.alertas_auditoria.emergenciais_ou_dispensas) || {};
    const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.innerText = v; };

    setTxt('stats-kpi-valor', formatBRLCompact(r.valor_total_global || 0));
    setTxt('stats-kpi-contratos', `${r.total_contratos || 0} contratos (${formatBRL(r.valor_total_global || 0)})`);
    setTxt('stats-kpi-ticket', formatBRLCompact(r.ticket_medio || 0));
    setTxt('stats-kpi-mediana', `Mediana: ${formatBRL(r.valor_mediano || 0)}`);
    setTxt('stats-kpi-fornecedores', String(r.fornecedores_unicos || 0));
    setTxt('stats-kpi-conc', `Top 5: ${r.concentracao_top5_pct || 0}% • Top 10: ${r.concentracao_top10_pct || 0}%`);
    setTxt('stats-kpi-cpf-valor', formatBRLCompact((nat.cpf && nat.cpf.valor_total) || 0));
    setTxt('stats-kpi-cpf-qtd', `${(nat.cpf && nat.cpf.contratos) || 0} contratos (${(nat.cpf && nat.cpf.participacao_pct) || 0}%)`);
    setTxt('stats-kpi-emerg-valor', formatBRLCompact(emg.valor_total || 0));
    setTxt('stats-kpi-emerg-qtd', `${emg.total_contratos || 0} contratos citados`);
    setTxt('stats-kpi-ativos', `${r.contratos_ativos || 0} ativos`);
    const ignTxt = (r.contratos_ignorados || 0) > 0 ? ` • ${r.contratos_ignorados} ignorado(s)` : '';
    setTxt('stats-kpi-retif', `${r.contratos_vencendo_60d || 0} venc. 60d • ${r.contratos_retificados || 0} retificados${ignTxt}`);

    renderStatsCategorias(data.por_categoria || []);
    renderStatsAudit(data.alertas_auditoria || {});
    renderStatsSecretarias(data.por_secretaria || []);
    renderStatsFaixasNaturezaAnual(data.faixas_valor || [], nat, data.comparativo_anual || []);
    renderStatsTopContratos(data.top_maiores_contratos || []);
  } catch (err) {
    console.error('Erro ao carregar estatísticas PNCP:', err);
  }
}

function renderStatsCategorias(list) {
  const grid = document.getElementById('stats-categorias-grid');
  if (!grid) return;
  if (!list.length) {
    grid.innerHTML = '<div class="col-span-2 p-6 text-center text-xs text-on-surface-variant">Sem dados nesta seleção.</div>';
    return;
  }
  const maxVal = Math.max(...list.map(x => Number(x.valor_total || 0)), 1);
  grid.innerHTML = list.map(c => {
    const barPct = Number(c.valor_total || 0) > 0
      ? Math.max(3, Math.round((Number(c.valor_total) / maxVal) * 100))
      : 0;
    const emptyCls = c.contratos === 0 ? 'opacity-60' : '';
    return `
      <div data-cat="${escapeHtml(c.categoria)}" onclick="openPncpModal(currentStatsYear, currentStatsOrgao, '', this.dataset.cat, 'maior_valor')" class="${emptyCls} cursor-pointer bg-surface-container-low hover:bg-surface-container p-3.5 rounded-xl border border-surface-container transition-all flex flex-col gap-2">
        <div class="flex items-center justify-between gap-3">
          <div class="flex items-center gap-2.5 min-w-0">
            <div class="w-9 h-9 rounded-lg bg-primary-fixed text-on-primary-fixed flex items-center justify-center shrink-0">
              <span class="material-symbols-outlined text-[20px]">${escapeHtml(c.icone || 'category')}</span>
            </div>
            <div class="min-w-0">
              <p class="font-label-lg text-label-lg font-bold text-on-surface truncate">${escapeHtml(c.categoria)}</p>
              <p class="text-[11px] text-on-surface-variant">${c.contratos} contrato(s)${c.contratos > 0 ? ' • Ticket: ' + formatBRLCompact(c.ticket_medio) : ''}</p>
            </div>
          </div>
          <div class="text-right shrink-0">
            <p class="font-headline-sm text-headline-sm font-extrabold text-primary">${formatBRL(c.valor_total)}</p>
            <p class="text-[11px] font-bold text-on-surface-variant">${c.participacao_pct}% do total</p>
          </div>
        </div>
        <div class="w-full h-1.5 bg-surface-container-high rounded-full overflow-hidden">
          <div class="h-full bg-primary rounded-full transition-all" style="width: ${barPct}%;"></div>
        </div>
      </div>
    `;
  }).join('');
}

function renderStatsAudit(alertas) {
  const outBox = document.getElementById('stats-outliers-list');
  const outliers = alertas.possiveis_erros_outliers || [];
  if (outBox) {
    outBox.innerHTML = outliers.length
      ? outliers.map(c => {
          if (c && c.numero_controle_pncp) pncpContractsCache[c.numero_controle_pncp] = c;
          return `
            <div class="p-3 rounded-xl bg-error-container/30 border border-error/20 flex flex-col gap-1.5 text-xs">
              <div class="flex items-start justify-between gap-2">
                <span class="font-bold text-on-surface line-clamp-1">${escapeHtml(c.fornecedor_nome || '-')} ${c.is_cpf ? '<span class="px-1 py-0.5 rounded bg-amber-100 text-amber-900 text-[9px] font-bold">CPF</span>' : ''}</span>
                <span class="font-extrabold text-error shrink-0">${formatBRL(c.valor_global)}</span>
              </div>
              <p class="text-[11px] text-on-error-container font-medium">${escapeHtml(c.motivo_alerta || '')}</p>
              <p class="text-[11px] text-on-surface-variant line-clamp-1">${escapeHtml(c.objeto || '')}</p>
              <div class="flex items-center justify-end gap-2 pt-1">
                <a href="${escapeHtml(safeUrl(c.url_pncp, 'https://pncp.gov.br'))}" target="_blank" rel="noopener noreferrer" class="text-[11px] font-bold text-primary hover:underline">Abrir PNCP ↗</a>
                <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="openPncpEditModal(this.dataset.ctrl)" class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-surface-container-lowest hover:bg-tertiary-fixed text-on-surface font-bold text-[11px] shadow-sm">
                  <span class="material-symbols-outlined text-[13px]">edit</span> Editar
                </button>
              </div>
            </div>
          `;
        }).join('')
      : '<div class="p-4 text-center text-xs text-on-surface-variant">Nenhum valor atípico detectado nesta seleção.</div>';
  }

  const emgObj = alertas.emergenciais_ou_dispensas || {};
  const emgItems = emgObj.items || [];
  const emgBadge = document.getElementById('stats-emerg-badge');
  if (emgBadge) emgBadge.innerText = `${emgObj.total_contratos || 0} contratos`;

  const emgBox = document.getElementById('stats-emerg-list');
  if (emgBox) {
    emgBox.innerHTML = emgItems.length
      ? emgItems.map(c => {
          if (c && c.numero_controle_pncp) pncpContractsCache[c.numero_controle_pncp] = c;
          return `
            <div class="p-2.5 rounded-xl bg-surface-container-low flex flex-col gap-1 text-xs">
              <div class="flex items-start justify-between gap-2">
                <span class="font-semibold text-on-surface line-clamp-1">${escapeHtml(c.fornecedor_nome || '-')}</span>
                <span class="font-bold text-on-surface shrink-0">${formatBRLCompact(c.valor_global)}</span>
              </div>
              <p class="text-[11px] text-on-surface-variant line-clamp-2">${escapeHtml(c.objeto || '')}</p>
              <div class="flex items-center justify-between text-[10px]">
                <span class="text-on-surface-variant">${escapeHtml(c.orgao_sigla)} • ${escapeHtml(c.data_publicacao || c.ano_contrato)}</span>
                <div class="flex items-center gap-2">
                  <a href="${escapeHtml(safeUrl(c.url_pncp, '#'))}" target="_blank" rel="noopener noreferrer" class="text-primary font-bold hover:underline">PNCP ↗</a>
                  <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="openPncpEditModal(this.dataset.ctrl)" class="font-bold text-on-surface hover:text-primary">Editar</button>
                </div>
              </div>
            </div>
          `;
        }).join('')
      : '<div class="p-3 text-center text-xs text-on-surface-variant">Sem emergenciais/dispensas citados no objeto.</div>';
  }

  const dupBox = document.getElementById('stats-dup-list');
  const dups = alertas.possiveis_duplicidades || [];
  if (dupBox) {
    dupBox.innerHTML = dups.length
      ? dups.map(d => `
          <button type="button" data-forn="${escapeHtml(d.fornecedor_cnpj || d.fornecedor_nome)}" onclick="openPncpModal(currentStatsYear, currentStatsOrgao, this.dataset.forn, '', 'maior_valor')" class="w-full text-left p-2 rounded-lg bg-amber-50 hover:bg-amber-100 text-[11px] flex items-center justify-between gap-2 transition-colors">
            <span class="truncate font-semibold text-amber-950">${d.qtd}x • ${escapeHtml(d.fornecedor_nome)} (${d.ano_contrato})</span>
            <span class="font-bold text-amber-900 shrink-0">${formatBRL(d.valor_global)}</span>
          </button>
        `).join('')
      : '<p class="text-[11px] text-on-surface-variant">Nenhuma repetição idêntica >= R$ 100 mil no mesmo ano.</p>';
  }

  const vencObj = alertas.vencendo_em_60d || {};
  const vencItems = vencObj.items || [];
  const vencBadge = document.getElementById('stats-vencendo-badge');
  if (vencBadge) vencBadge.innerText = `${vencObj.total_contratos || 0} contratos`;

  const vencBox = document.getElementById('stats-vencendo-list');
  if (vencBox) {
    vencBox.innerHTML = vencItems.length
      ? vencItems.map(c => {
          const prazoTxt = c.dias_restantes === 0 ? 'Vence hoje' : `Faltam ${c.dias_restantes}d`;
          return `
            <div class="p-2.5 rounded-xl bg-surface-container-low flex flex-col gap-1 text-xs">
              <div class="flex items-center justify-between gap-2">
                <span class="px-2 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed text-[10px] font-bold">${prazoTxt} • ${escapeHtml(c.data_vigencia_fim)}</span>
                <span class="font-bold text-on-surface">${formatBRLCompact(c.valor_global)}</span>
              </div>
              <p class="font-semibold text-on-surface truncate">${escapeHtml(c.fornecedor_nome || '-')}</p>
              <div class="flex items-center justify-between text-[11px] text-on-surface-variant">
                <span class="truncate max-w-[180px]">${escapeHtml(c.objeto || '')}</span>
                <a href="${escapeHtml(safeUrl(c.url_pncp, '#'))}" target="_blank" rel="noopener noreferrer" class="text-primary font-bold hover:underline shrink-0">PNCP ↗</a>
              </div>
            </div>
          `;
        }).join('')
      : '<div class="p-4 text-center text-xs text-on-surface-variant">Nenhum contrato vencendo nos próximos 60 dias.</div>';
  }
}

function renderStatsSecretarias(list) {
  const box = document.getElementById('stats-secretarias-list');
  if (!box) return;
  if (!list.length) {
    box.innerHTML = '<div class="p-4 text-center text-xs text-on-surface-variant">Sem dados.</div>';
    return;
  }
  const maxVal = Math.max(...list.map(s => Number(s.valor_total || 0)), 1);
  box.innerHTML = list.map((s, idx) => {
    const bar = Math.max(3, Math.round((Number(s.valor_total || 0) / maxVal) * 100));
    return `
      <button type="button" data-uni="${escapeHtml(s.unidade_nome)}" onclick="openPncpModal(currentStatsYear, currentStatsOrgao, '', '', 'maior_valor', this.dataset.uni)" class="w-full text-left p-2.5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-colors flex flex-col gap-1.5">
        <div class="flex items-center justify-between gap-2 text-xs">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-5 h-5 rounded-full bg-surface-container-high text-on-surface font-bold text-[10px] flex items-center justify-center shrink-0">${idx + 1}</span>
            <span class="font-semibold text-on-surface truncate">${escapeHtml(s.unidade_nome)}</span>
          </div>
          <div class="text-right shrink-0">
            <span class="font-bold text-primary">${formatBRL(s.valor_total)}</span>
            <span class="text-[11px] text-on-surface-variant ml-1">(${s.contratos})</span>
          </div>
        </div>
        <div class="w-full h-1 bg-surface-container-high rounded-full overflow-hidden">
          <div class="h-full bg-primary/80 rounded-full" style="width: ${bar}%;"></div>
        </div>
      </button>
    `;
  }).join('');
}

function renderStatsFaixasNaturezaAnual(faixas, nat, anual) {
  const faixasBox = document.getElementById('stats-faixas-list');
  if (faixasBox) {
    faixasBox.innerHTML = faixas.map(f => `
      <div class="p-2.5 rounded-xl bg-surface-container-low flex items-center justify-between gap-2 text-xs">
        <div>
          <p class="font-semibold text-on-surface">${escapeHtml(f.faixa)}</p>
          <p class="text-[11px] text-on-surface-variant">${f.contratos} contrato(s) • ${f.participacao_pct}%</p>
        </div>
        <span class="font-bold text-primary">${formatBRL(f.valor_total)}</span>
      </div>
    `).join('');
  }

  const natBox = document.getElementById('stats-natureza-box');
  if (natBox) {
    const cpf = nat.cpf || { contratos: 0, valor_total: 0, participacao_pct: 0 };
    const cnpj = nat.cnpj || { contratos: 0, valor_total: 0, participacao_pct: 0 };
    natBox.innerHTML = `
      <div class="p-3 rounded-xl bg-surface-container-low">
        <span class="text-[10px] font-bold uppercase text-on-surface-variant">Empresas (CNPJ)</span>
        <p class="font-bold text-sm text-on-surface mt-0.5">${formatBRLCompact(cnpj.valor_total)}</p>
        <p class="text-[11px] text-on-surface-variant">${cnpj.contratos} contratos (${cnpj.participacao_pct}%)</p>
      </div>
      <div class="p-3 rounded-xl bg-surface-container-low">
        <span class="text-[10px] font-bold uppercase text-on-surface-variant">Pessoas Físicas (CPF)</span>
        <p class="font-bold text-sm text-on-surface mt-0.5">${formatBRLCompact(cpf.valor_total)}</p>
        <p class="text-[11px] text-on-surface-variant">${cpf.contratos} contratos (${cpf.participacao_pct}%)</p>
      </div>
    `;
  }

  const anualBox = document.getElementById('stats-anual-list');
  if (anualBox) {
    anualBox.innerHTML = anual.map(a => `
      <div class="flex items-center justify-between text-xs py-1">
        <span class="font-bold text-on-surface">Exercício ${a.ano} <span class="font-normal text-on-surface-variant">(${a.contratos} contratos • médio ${formatBRLCompact(a.ticket_medio)})</span></span>
        <span class="font-bold text-primary">${formatBRL(a.valor_total)}</span>
      </div>
    `).join('');
  }
}

function renderStatsTopContratos(list) {
  const tbody = document.getElementById('stats-top-contratos-tbody');
  if (!tbody) return;
  if (!list.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="py-6 text-center text-xs text-on-surface-variant">Nenhum contrato nesta seleção.</td></tr>';
    return;
  }

  list.forEach(c => {
    if (c && c.numero_controle_pncp) pncpContractsCache[c.numero_controle_pncp] = c;
  });

  tbody.innerHTML = list.map((c, idx) => {
    const cpfBadge = c.is_cpf ? '<span class="ml-1 px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 text-[9px] font-bold">CPF</span>' : '';
    const retBadge = c.retificado
      ? `<div class="mt-0.5"><span class="px-1.5 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed text-[10px] font-bold">Retificado</span></div>`
      : '';
    return `
      <tr class="hover:bg-surface-container-low/60">
        <td class="py-2.5 pr-2 font-bold text-on-surface-variant">${idx + 1}</td>
        <td class="py-2.5 pr-3 max-w-[190px]">
          <div class="font-semibold text-on-surface">${escapeHtml(c.fornecedor_nome || '-')}${cpfBadge}</div>
          <div class="text-[11px] text-on-surface-variant font-mono">${escapeHtml(c.fornecedor_cnpj || '')}</div>
        </td>
        <td class="py-2.5 pr-3">
          <span class="inline-block px-2 py-0.5 rounded-full bg-primary-fixed text-on-primary-fixed text-[10px] font-bold">${escapeHtml(c.categoria_tematica || '')}</span>
          <div class="text-[11px] text-on-surface-variant mt-0.5 max-w-[170px] truncate">${escapeHtml(c.orgao_sigla)} • ${escapeHtml(c.unidade_nome || c.orgao_nome)}</div>
        </td>
        <td class="py-2.5 pr-3 max-w-[300px]">
          <div class="text-on-surface line-clamp-2">${escapeHtml(c.objeto || '-')}</div>
          <div class="text-[11px] text-on-surface-variant mt-0.5">Contrato ${escapeHtml(c.numero_contrato || '-')} • Ano ${escapeHtml(c.ano_contrato)}</div>
        </td>
        <td class="py-2.5 pr-3 text-right font-extrabold text-on-surface whitespace-nowrap">
          <div>${formatBRL(c.valor_global)}</div>
          ${retBadge}
        </td>
        <td class="py-2.5 text-right whitespace-nowrap">
          <div class="inline-flex items-center justify-end gap-1.5">
            <a href="${escapeHtml(safeUrl(c.url_pncp, 'https://pncp.gov.br'))}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-primary-fixed text-on-primary-fixed hover:bg-primary hover:text-on-primary font-bold">
              <span>Abrir</span>
              <span class="material-symbols-outlined text-[14px]">open_in_new</span>
            </a>
            <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="openPncpEditModal(this.dataset.ctrl)" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container hover:bg-tertiary-fixed text-on-surface font-bold transition-colors">
              <span class="material-symbols-outlined text-[14px]">edit</span>
              <span>Editar</span>
            </button>
            <button type="button" data-ctrl="${escapeHtml(c.numero_controle_pncp || '')}" onclick="ignorarPncpContrato(this.dataset.ctrl)" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container hover:bg-error-container text-on-surface-variant hover:text-on-error-container font-bold transition-colors" title="Ignorar contrato duplicado (remove dos totais)">
              <span class="material-symbols-outlined text-[14px]">visibility_off</span>
              <span>Ignorar</span>
            </button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

// ====================================================
// Aba Transparência & Cruzamento PNCP × Fiorilli
// ====================================================
function updateTranspExportLink() {
  const el = document.getElementById('tr-export-csv');
  if (!el) return;
  const p = new URLSearchParams();
  if (currentTranspYear) p.set('ano', currentTranspYear);
  if (currentTranspSubtab === 'dispensas') {
    p.set('visao', 'dispensas');
    const q = (document.getElementById('tr-disp-search')?.value || '').trim();
    const tp = document.getElementById('tr-disp-tipo')?.value || '';
    const st = document.getElementById('tr-disp-status')?.value || '';
    const ent = document.getElementById('tr-disp-entidade')?.value || '';
    if (q) p.set('q', q);
    if (tp) p.set('tipo', tp);
    if (st) p.set('status_pncp', st);
    if (currentTranspDispCat) p.set('categoria', currentTranspDispCat);
    if (ent) p.set('entidade', ent);
    if (document.getElementById('tr-disp-remanescentes')?.checked) p.set('remanescentes', '1');
  } else {
    p.set('visao', 'cruzamento');
    p.set('alerta', currentTranspAlerta || 'TODOS');
    p.set('ordem', document.getElementById('tr-cruz-ordem')?.value || 'pago_desc');
    const q = (document.getElementById('tr-cruz-search')?.value || '').trim();
    if (q) p.set('q', q);
  }
  el.href = '/api/transparencia/export/csv?' + p.toString();
}

function setTranspYear(year) {
  currentTranspYear = year;
  document.querySelectorAll('#tr-year-bar .tr-year-btn').forEach(btn => {
    if ((btn.dataset.year || '') === year) {
      btn.className = 'tr-year-btn px-3 py-1 rounded-full bg-white text-primary font-label-sm text-label-sm font-bold transition-all';
    } else {
      btn.className = 'tr-year-btn px-3 py-1 rounded-full bg-white/15 hover:bg-white/25 text-white font-label-sm text-label-sm font-semibold transition-all';
    }
  });
  loadTransparenciaView();
}

function setTranspSubtab(tab) {
  currentTranspSubtab = tab;
  document.querySelectorAll('#tr-subtab-bar .tr-subtab-btn').forEach(btn => {
    if (btn.dataset.tab === tab) {
      btn.className = 'tr-subtab-btn px-3.5 py-1.5 rounded-full bg-white text-primary font-label-sm text-label-sm font-bold transition-all';
    } else {
      btn.className = 'tr-subtab-btn px-3.5 py-1.5 rounded-full bg-white/15 hover:bg-white/25 text-white font-label-sm text-label-sm font-semibold transition-all';
    }
  });
  ['receitas', 'cruzamento', 'dispensas'].forEach(k => {
    const panel = document.getElementById(`tr-panel-${k}`);
    if (!panel) return;
    panel.classList.toggle('hidden', k !== tab);
    panel.classList.toggle('flex', k === tab);
  });
  updateTranspExportLink();
  if (tab === 'cruzamento') loadTranspCruzamento(1);
  if (tab === 'dispensas') loadTranspDispensas(1);
}

async function loadTransparenciaView() {
  updateTranspExportLink();
  await loadTranspResumo();
  if (currentTranspSubtab === 'cruzamento') {
    await loadTranspCruzamento(currentTranspCruzPage);
  } else if (currentTranspSubtab === 'dispensas') {
    await loadTranspDispensas(currentTranspDispPage);
  }
}

async function loadTranspResumo() {
  const params = new URLSearchParams();
  if (currentTranspYear) params.set('ano', currentTranspYear);
  try {
    const res = await pncpFetch('/api/transparencia/resumo?' + params.toString());
    if (!res.ok) return;
    const d = await res.json();
    transparenciaLoaded = true;

    const meta = d.meta || {};
    const emptyBanner = document.getElementById('tr-empty-banner');
    if (emptyBanner) emptyBanner.classList.toggle('hidden', Boolean(meta.sincronizado));

    const syncPill = document.getElementById('tr-last-sync');
    if (syncPill) {
      syncPill.innerText = meta.ultima_atualizacao
        ? `Fiorilli atualizado: ${dataFonteTransp(meta.ultima_atualizacao).replace('dados de ', '')}`
        : 'Portal Fiorilli ainda não sincronizado';
    }

    const rec = d.receitas || {};
    const desp = d.despesas || {};
    const cmp = d.contratos_comparativo || {};
    const disp = d.dispensas_resumo || {};
    const aus = (disp.por_status_pncp && disp.por_status_pncp.AUSENTE_PNCP) || { qtd: 0, valor: 0 };

    const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.innerText = v; };
    setTxt('tr-kpi-receita', formatBRLCompact(rec.arrecadado_liquido || 0));
    setTxt(
      'tr-kpi-receita-sub',
      `Prevista: ${formatBRLCompact(rec.previsao_atualizada_liquida || 0)} • ${rec.pct_realizado || 0}% realizada`
    );
    setTxt('tr-kpi-pago', formatBRLCompact(desp.pago || 0));
    setTxt(
      'tr-kpi-pago-sub',
      `${cmp.pct_pago_sobre_receita || 0}% da receita • Emp. ${formatBRLCompact(desp.empenhado || 0)}`
    );
    setTxt('tr-kpi-contratos', `${formatBRLCompact(cmp.pncp_valor_total || 0)} vs ${formatBRLCompact(cmp.fiorilli_valor_total || 0)}`);
    const remTxt = cmp.fiorilli_remanescentes_qtd ? ` (+${cmp.fiorilli_remanescentes_qtd} remanescentes ant.)` : '';
    setTxt(
      'tr-kpi-contratos-sub',
      `PNCP: ${cmp.pncp_qtd || 0} contratos • Fiorilli (ano): ${cmp.fiorilli_qtd || 0} contratos${remTxt}`
    );
    setTxt('tr-kpi-dispensas', formatBRLCompact(disp.diretas_valor || 0));
    setTxt(
      'tr-kpi-dispensas-sub',
      `${disp.diretas_qtd || 0} diretas • ${aus.qtd || 0} não localizadas no PNCP (${formatBRLCompact(aus.valor || 0)})${disp.consulta_conclusiva === false ? ' • consulta inconclusiva' : ''}`
    );
    setTxt('tr-receita-realizacao-pill', `${rec.pct_realizado || 0}% da previsão`);
    setTxt('tr-orgaos-count-pill', `${(desp.por_orgao || []).length} órgãos`);

    renderTranspFases(d.fases);
    renderTranspReceitas(rec, d.comparativo_anual || []);
    renderTranspOrgaos(desp.por_orgao || []);
    populateTranspEntidades(d.entidades_disponiveis || []);
  } catch (err) {
    console.error('Erro ao carregar resumo Transparência:', err);
  }
}

function dataFonteTransp(iso) {
  if (!iso) return 'sem data de atualização';
  const d = new Date(String(iso).replace(' ', 'T'));
  if (isNaN(d.getTime())) return `dados de ${String(iso).replace('T', ' ').slice(0, 16)}`;
  return 'dados de ' + d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

// Do contrato ao pagamento: cada fase separada, com fonte e data (src/transparencia_fases.py).
function renderTranspFases(f) {
  const box = document.getElementById('tr-fases');
  if (!box) return;
  if (!f) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');
  const c = f.contratado || {};
  const pncp = c.pncp || {};
  const fio = c.fiorilli || {};
  const val = v => (v === null || v === undefined) ? 'sem dados' : formatBRL(v);
  const fonteLinha = (fonte, em) => `<div class="text-[11px] text-on-surface-variant">Fonte: ${escapeHtml(fonte || '')} • ${escapeHtml(dataFonteTransp(em))}</div>`;
  const fases = (f.execucao || []).map(x => {
    const pctV = x.pct_dotacao === null || x.pct_dotacao === undefined ? null : Math.max(0, Math.min(100, x.pct_dotacao));
    const destaque = x.fase === 'pago' ? 'text-primary' : 'text-on-surface';
    return `
      <div class="p-3 rounded-lg bg-surface-container-low border border-surface-container flex flex-col gap-1">
        <span class="font-label-sm text-label-sm uppercase text-on-surface-variant">${escapeHtml(x.rotulo)}</span>
        <span class="font-bold ${destaque}" style="font-size:18px">${escapeHtml(val(x.valor))}</span>
        ${pctV !== null ? `<div style="height:6px;border-radius:999px;background:rgba(23,24,27,.08);overflow:hidden"><i style="display:block;height:100%;width:${pctV}%;background:${x.fase === 'pago' ? '#c43d10' : '#17181b'}"></i></div>
        <span class="text-[11px] text-on-surface-variant">${x.fase === 'dotacao' ? 'base' : String(x.pct_dotacao).replace('.', ',') + '% da dotação'}</span>` : ''}
        <span class="text-[11px] text-on-surface-variant">${escapeHtml(x.explicacao || '')}</span>
      </div>`;
  }).join('');
  const parados = (f.parados || []).map(p => `<span class="px-2 py-1 rounded-full bg-surface-container text-[11px] font-semibold">${escapeHtml(p.rotulo)}: ${escapeHtml(formatBRL(p.valor))}</span>`).join(' ');
  box.innerHTML = `
    <div class="flex items-start justify-between gap-2 flex-wrap">
      <div>
        <h2 class="font-headline-sm text-headline-sm text-on-surface">Do contrato ao pagamento</h2>
        <p class="text-xs text-on-surface-variant">${escapeHtml(f.periodo || '')}. Contratado, empenhado, liquidado e pago são números diferentes: não some nem compare um com o outro sem ler a fonte.</p>
      </div>
    </div>
    <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
      <div class="p-3 rounded-lg border border-surface-container flex flex-col gap-1">
        <span class="font-label-sm text-label-sm uppercase text-on-surface-variant">Contratado no PNCP</span>
        <span class="font-bold text-on-surface" style="font-size:18px">${escapeHtml(val(pncp.valor))} <span class="text-[11px] font-normal text-on-surface-variant">${pncp.qtd || 0} contratos</span></span>
        ${fonteLinha(pncp.fonte, pncp.atualizado_em)}
      </div>
      <div class="p-3 rounded-lg border border-surface-container flex flex-col gap-1">
        <span class="font-label-sm text-label-sm uppercase text-on-surface-variant">Contratado no Fiorilli</span>
        <span class="font-bold text-on-surface" style="font-size:18px">${escapeHtml(val(fio.valor))} <span class="text-[11px] font-normal text-on-surface-variant">${fio.qtd || 0} contratos</span></span>
        ${fonteLinha(fio.fonte, fio.atualizado_em)}
      </div>
    </div>
    <p class="text-[11px] text-on-surface-variant">${escapeHtml(c.explicacao || '')}</p>
    <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">${fases}</div>
    ${fonteLinha(f.execucao_fonte, f.execucao_atualizado_em)}
    ${parados ? `<div class="flex flex-wrap gap-2">${parados}</div>` : ''}
    ${f.aviso ? `<p class="text-[11px] text-on-surface-variant">${escapeHtml(f.aviso)}</p>` : ''}`;
}

function renderTranspReceitas(rec, comparativo) {
  const compBox = document.getElementById('tr-receitas-composicao');
  if (compBox) {
    const list = rec.composicao || [];
    const maxVal = Math.max(...list.map(x => Math.abs(Number(x.arrecadado_total || 0))), 1);
    compBox.innerHTML = list.length
      ? list.map(item => {
          const val = Number(item.arrecadado_total || 0);
          const isNeg = val < 0;
          const barPct = Math.max(3, Math.round((Math.abs(val) / maxVal) * 100));
          const barColor = isNeg ? 'bg-error' : 'bg-emerald-600';
          const valCls = isNeg ? 'text-error' : 'text-emerald-800';
          return `
            <div class="p-2.5 rounded-xl bg-surface-container-low flex flex-col gap-1.5 text-xs">
              <div class="flex items-center justify-between gap-2">
                <span class="font-semibold text-on-surface">${escapeHtml(item.nome)}</span>
                <div class="text-right shrink-0">
                  <span class="font-extrabold ${valCls}">${formatBRL(val)}</span>
                  <span class="text-[11px] text-on-surface-variant ml-1">(${item.participacao_pct}%)</span>
                </div>
              </div>
              <div class="w-full h-1.5 bg-surface-container-high rounded-full overflow-hidden">
                <div class="h-full ${barColor} rounded-full" style="width: ${barPct}%;"></div>
              </div>
              <div class="flex items-center justify-between text-[11px] text-on-surface-variant">
                <span>Previsto: ${formatBRLCompact(item.previsao_atualizada || 0)}</span>
                <span>Execução: ${item.realizacao_pct || 0}%</span>
              </div>
            </div>
          `;
        }).join('')
      : '<div class="p-4 text-center text-xs text-on-surface-variant">Sem dados de receita sincronizados.</div>';
  }

  const origBox = document.getElementById('tr-receitas-origens');
  if (origBox) {
    origBox.innerHTML = `
      <div class="p-3 rounded-xl bg-surface-container-low">
        <span class="text-[10px] font-bold uppercase text-on-surface-variant">Transferências da União</span>
        <p class="font-extrabold text-sm text-primary mt-0.5">${formatBRLCompact(rec.transferencias_uniao_arrecadado || 0)}</p>
        <p class="text-[11px] text-on-surface-variant">Previsto: ${formatBRLCompact(rec.transferencias_uniao_previsto || 0)}</p>
      </div>
      <div class="p-3 rounded-xl bg-surface-container-low">
        <span class="text-[10px] font-bold uppercase text-on-surface-variant">Transferências do Estado (MA)</span>
        <p class="font-extrabold text-sm text-emerald-700 mt-0.5">${formatBRLCompact(rec.transferencias_estado_arrecadado || 0)}</p>
        <p class="text-[11px] text-on-surface-variant">Previsto: ${formatBRLCompact(rec.transferencias_estado_previsto || 0)}</p>
      </div>
    `;
  }

  const cmpBox = document.getElementById('tr-comparativo-anual');
  if (cmpBox) {
    cmpBox.innerHTML = comparativo.map(a => `
      <div class="p-2.5 rounded-xl bg-surface-container-low flex flex-col gap-1">
        <div class="flex items-center justify-between">
          <span class="font-bold text-on-surface">Exercício ${a.ano}</span>
          <span class="font-bold text-emerald-700">Receita: ${formatBRLCompact(a.receita_arrecadada)}</span>
        </div>
        <div class="flex flex-wrap items-center justify-between text-[11px] text-on-surface-variant gap-1">
          <span>Pago: <strong class="text-on-surface">${formatBRLCompact(a.despesa_paga)}</strong></span>
          <span>PNCP: <strong class="text-primary">${formatBRLCompact(a.pncp_valor)}</strong> (${a.pncp_contratos})</span>
          <span>Fiorilli: <strong>${formatBRLCompact(a.fiorilli_valor)}</strong> (${a.fiorilli_contratos})</span>
        </div>
      </div>
    `).join('');
  }
}

function renderTranspOrgaos(orgaos) {
  const tbody = document.getElementById('tr-orgaos-tbody');
  if (!tbody) return;
  if (!orgaos.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="py-5 text-center text-xs text-on-surface-variant">Nenhum dado de despesa por órgão sincronizado.</td></tr>';
    return;
  }
  tbody.innerHTML = orgaos.map((o, idx) => `
    <tr class="hover:bg-surface-container-low/60">
      <td class="py-2 pr-2 font-bold text-on-surface-variant">${idx + 1}</td>
      <td class="py-2 pr-3 font-semibold text-on-surface">${escapeHtml(o.orgao_nome)} <span class="text-[10px] font-mono text-on-surface-variant">${escapeHtml(o.codigo)}</span></td>
      <td class="py-2 pr-3 text-right whitespace-nowrap text-on-surface-variant">${formatBRL(o.dotacao_atualizada)}</td>
      <td class="py-2 pr-3 text-right whitespace-nowrap">${formatBRL(o.empenhado)}</td>
      <td class="py-2 pr-3 text-right whitespace-nowrap">${formatBRL(o.liquidado)}</td>
      <td class="py-2 pr-3 text-right whitespace-nowrap font-bold text-primary">${formatBRL(o.pago)}</td>
      <td class="py-2 text-right whitespace-nowrap font-bold">${o.pct_pago_dotacao || 0}%</td>
    </tr>
  `).join('');
}

function populateTranspEntidades(entidades) {
  const sel = document.getElementById('tr-disp-entidade');
  if (!sel) return;
  const cur = sel.value;
  sel.innerHTML = '<option value="">Todas entidades</option>' +
    entidades.map(e => `<option value="${escapeHtml(e)}">${escapeHtml(e)}</option>`).join('');
  if (cur && entidades.includes(cur)) sel.value = cur;
}

function setTranspAlerta(alerta) {
  currentTranspAlerta = alerta;
  loadTranspCruzamento(1);
}

function debouncedLoadTranspCruzamento(page) {
  clearTimeout(transpCruzTimer);
  transpCruzTimer = setTimeout(() => loadTranspCruzamento(page), 260);
}

async function loadTranspCruzamento(page = 1) {
  currentTranspCruzPage = Math.max(1, page);
  updateTranspExportLink();
  const params = new URLSearchParams();
  if (currentTranspYear) params.set('ano', currentTranspYear);
  params.set('alerta', currentTranspAlerta || 'TODOS');
  const ordem = document.getElementById('tr-cruz-ordem')?.value || 'pago_desc';
  params.set('ordem', ordem);
  const q = (document.getElementById('tr-cruz-search')?.value || '').trim();
  if (q) params.set('q', q);
  params.set('pagina', String(currentTranspCruzPage));
  params.set('limite', '40');

  try {
    const res = await pncpFetch('/api/transparencia/cruzamento?' + params.toString());
    if (!res.ok) return;
    const data = await res.json();
    renderTranspAlertChips(data.resumo_alertas || {});
    renderTranspCruzTabela(data);
  } catch (err) {
    console.error('Erro ao carregar cruzamento fornecedores:', err);
  }
}

function renderTranspAlertChips(resumo) {
  const box = document.getElementById('tr-alerta-chips');
  if (!box) return;
  const sumQtd = Object.values(resumo).reduce((acc, v) => acc + Number(v.qtd || 0), 0);
  const alertsCount = ['PAGO_ACIMA_PNCP', 'PAGO_SEM_PNCP', 'DIVERGENCIA_VALOR', 'FIORILLI_SEM_PNCP']
    .reduce((acc, k) => acc + Number((resumo[k] && resumo[k].qtd) || 0), 0);

  const defs = [
    { k: 'TODOS', lbl: `Todos (${sumQtd})` },
    { k: 'ALERTAS', lbl: `Somente Alertas (${alertsCount})` },
    { k: 'PAGO_ACIMA_PNCP', lbl: `Pago > PNCP (${(resumo.PAGO_ACIMA_PNCP && resumo.PAGO_ACIMA_PNCP.qtd) || 0})` },
    { k: 'PAGO_SEM_PNCP', lbl: `Pago >= R$100k sem contrato localizado no PNCP (${(resumo.PAGO_SEM_PNCP && resumo.PAGO_SEM_PNCP.qtd) || 0})` },
    { k: 'DIVERGENCIA_VALOR', lbl: `Divergência Valor (${(resumo.DIVERGENCIA_VALOR && resumo.DIVERGENCIA_VALOR.qtd) || 0})` },
    { k: 'CONCILIADO', lbl: `Conciliados (${(resumo.CONCILIADO && resumo.CONCILIADO.qtd) || 0})` },
    { k: 'FOLHA_OU_REPASSE_PUBLICO', lbl: `Folha / Repasses (${(resumo.FOLHA_OU_REPASSE_PUBLICO && resumo.FOLHA_OU_REPASSE_PUBLICO.qtd) || 0})` },
    { k: 'PAGO_CONTRATO_ANTERIOR', lbl: `Contrato de ano anterior (${(resumo.PAGO_CONTRATO_ANTERIOR && resumo.PAGO_CONTRATO_ANTERIOR.qtd) || 0})` },
  ];
  box.innerHTML = defs.map(d => {
    const active = (currentTranspAlerta || 'TODOS') === d.k;
    const cls = active
      ? 'bg-primary text-on-primary font-bold'
      : 'bg-surface-container hover:bg-primary-fixed text-on-surface font-semibold';
    return `<button onclick="setTranspAlerta('${d.k}')" class="px-3 py-1 rounded-full ${cls} transition-colors" type="button">${escapeHtml(d.lbl)}</button>`;
  }).join('');
}

function renderTranspCruzTabela(data) {
  const tbody = document.getElementById('tr-cruz-tbody');
  if (!tbody) return;
  const items = data.items || [];
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="py-6 text-center text-xs text-on-surface-variant">Nenhum fornecedor localizado para este filtro.</td></tr>';
  } else {
    const badgeStyle = {
      PAGO_ACIMA_PNCP: 'bg-error-container text-on-error-container',
      PAGO_SEM_PNCP: 'bg-amber-100 text-amber-950',
      DIVERGENCIA_VALOR: 'bg-tertiary-fixed text-on-tertiary-fixed',
      FIORILLI_SEM_PNCP: 'bg-amber-100 text-amber-900',
      FOLHA_OU_REPASSE_PUBLICO: 'bg-slate-200 text-slate-800',
      CONTRATO_SEM_PAGAMENTO: 'bg-secondary-container text-on-secondary-container',
      CONCILIADO: 'bg-emerald-100 text-emerald-900',
      PAGO_CONTRATO_ANTERIOR: 'bg-slate-100 text-slate-800',
      SEM_ALERTA: 'bg-surface-container text-on-surface-variant',
    };
    tbody.innerHTML = items.map(r => {
      const bCls = badgeStyle[r.alerta_codigo] || 'bg-surface-container text-on-surface-variant';
      const diff = Number(r.diferenca_pago_pncp || 0);
      const diffCls = diff > 1000 ? 'text-error font-bold' : (diff < 0 ? 'text-emerald-800' : 'text-on-surface-variant');
      const searchKey = r.fornecedor_doc || r.fornecedor_nome || '';
      const btnPncp = r.pncp_contratos_qtd > 0
        ? `<button type="button" data-q="${escapeHtml(searchKey)}" onclick="openPncpModal(currentTranspYear, '', this.dataset.q, '', 'maior_valor')" class="px-2.5 py-1 rounded-full bg-primary-fixed hover:bg-primary text-on-primary-fixed hover:text-on-primary text-[11px] font-bold transition-colors">Ver (${r.pncp_contratos_qtd})</button>`
        : '<span class="text-[11px] text-on-surface-variant">-</span>';
      return `
        <tr class="hover:bg-surface-container-low/60">
          <td class="py-2.5 pr-3 max-w-[230px]">
            <div class="font-semibold text-on-surface">${escapeHtml(r.fornecedor_nome)}</div>
            <div class="text-[11px] text-on-surface-variant font-mono">${escapeHtml(r.fornecedor_doc || 'Sem CPF/CNPJ')} • ${escapeHtml(r.tipo_pessoa)}${r.cidade ? ' • ' + escapeHtml(r.cidade) : ''}</div>
          </td>
          <td class="py-2.5 pr-3">
            <span class="inline-block px-2 py-0.5 rounded-full ${bCls} text-[10px] font-bold">${escapeHtml(r.alerta_label)}</span>${r.alerta_observacao ? `<div class="text-[10px] text-on-surface-variant mt-0.5 line-clamp-2">${escapeHtml(r.alerta_observacao)}</div>` : ''}
          </td>
          <td class="py-2.5 pr-3 text-right whitespace-nowrap">
            <div class="font-bold text-on-surface">${formatBRL(r.pncp_valor)}</div>
            <div class="text-[11px] text-on-surface-variant">${r.pncp_contratos_qtd} contrato(s)</div>
          </td>
          <td class="py-2.5 pr-3 text-right whitespace-nowrap">
            <div class="font-semibold text-on-surface">${formatBRL(r.fiorilli_valor)}</div>
            <div class="text-[11px] text-on-surface-variant">${r.fiorilli_contratos_qtd} ct • ${r.fiorilli_dispensas_qtd} dir.</div>
            ${r.fiorilli_remanescentes_qtd > 0 ? `<div class="text-[10px] text-primary font-semibold">+${r.fiorilli_remanescentes_qtd} ct. ant. (${formatBRLCompact(r.fiorilli_remanescentes_valor)})</div>` : ''}
          </td>
          <td class="py-2.5 pr-3 text-right whitespace-nowrap text-on-surface-variant">
            <div>Emp: ${formatBRLCompact(r.empenhado)}</div>
            <div class="text-[11px]">Liq: ${formatBRLCompact(r.liquidado)}</div>
          </td>
          <td class="py-2.5 pr-3 text-right whitespace-nowrap font-extrabold text-primary">${formatBRL(r.pago)}</td>
          <td class="py-2.5 pr-3 text-right whitespace-nowrap ${diffCls}">
            <div>${diff >= 0 ? '+' : ''}${formatBRL(diff)}</div>
            <div class="text-[10px]">${r.pct_pago_sobre_pncp !== null ? r.pct_pago_sobre_pncp + '% PNCP' : ''}</div>
          </td>
          <td class="py-2.5 text-right whitespace-nowrap">${btnPncp}</td>
        </tr>
      `;
    }).join('');
  }

  const info = document.getElementById('tr-cruz-page-info');
  if (info) info.innerText = `Página ${data.pagina} de ${data.total_paginas} (${data.total} fornecedores)`;
  const prev = document.getElementById('tr-cruz-prev');
  const next = document.getElementById('tr-cruz-next');
  if (prev) prev.disabled = data.pagina <= 1;
  if (next) next.disabled = data.pagina >= data.total_paginas;
}

function setTranspDispCat(cat) {
  currentTranspDispCat = cat;
  loadTranspDispensas(1);
}

function debouncedLoadTranspDispensas(page) {
  clearTimeout(transpDispTimer);
  transpDispTimer = setTimeout(() => loadTranspDispensas(page), 260);
}

async function loadTranspDispensas(page = 1) {
  currentTranspDispPage = Math.max(1, page);
  updateTranspExportLink();
  const params = new URLSearchParams();
  if (currentTranspYear) params.set('ano', currentTranspYear);
  const tp = document.getElementById('tr-disp-tipo')?.value || '';
  const st = document.getElementById('tr-disp-status')?.value || '';
  const ent = document.getElementById('tr-disp-entidade')?.value || '';
  const q = (document.getElementById('tr-disp-search')?.value || '').trim();
  if (tp) params.set('tipo', tp);
  if (st) params.set('status_pncp', st);
  if (currentTranspDispCat) params.set('categoria', currentTranspDispCat);
  if (ent) params.set('entidade', ent);
  if (q) params.set('q', q);
  if (document.getElementById('tr-disp-remanescentes')?.checked) params.set('remanescentes', '1');
  params.set('pagina', String(currentTranspDispPage));
  params.set('limite', '40');

  try {
    const res = await pncpFetch('/api/transparencia/dispensas?' + params.toString());
    if (!res.ok) return;
    const data = await res.json();
    renderTranspDispResumo(data.por_status || {}, data.por_categoria || []);
    renderTranspDispTabela(data);
  } catch (err) {
    console.error('Erro ao carregar auditoria de dispensas:', err);
  }
}

function renderTranspDispResumo(porStatus, porCat) {
  const stBox = document.getElementById('tr-disp-status-cards');
  if (stBox) {
    const specs = [
      { k: 'AUSENTE_PNCP', lbl: 'Não localizados no PNCP', cls: 'bg-error-container/60 text-on-error-container' },
      { k: 'FORNECEDOR_NO_PNCP', lbl: 'Fornecedor no PNCP (outro processo)', cls: 'bg-amber-100 text-amber-950' },
      { k: 'CONCILIADO', lbl: 'Conciliadas no PNCP', cls: 'bg-emerald-100 text-emerald-900' },
    ];
    stBox.innerHTML = specs.map(s => {
      const item = porStatus[s.k] || { qtd: 0, valor: 0 };
      return `
        <button type="button" onclick="document.getElementById('tr-disp-status').value='${s.k}'; loadTranspDispensas(1);" class="w-full text-left p-2.5 rounded-xl bg-surface-container-low hover:bg-surface-container flex items-center justify-between gap-2 transition-colors">
          <span class="px-2 py-0.5 rounded-full ${s.cls} text-[10px] font-bold">${s.lbl}</span>
          <div class="text-right">
            <span class="font-extrabold text-on-surface">${formatBRL(item.valor)}</span>
            <span class="text-[11px] text-on-surface-variant ml-1">(${item.qtd})</span>
          </div>
        </button>
      `;
    }).join('');
  }

  const catBox = document.getElementById('tr-disp-categorias-grid');
  if (catBox) {
    catBox.innerHTML = porCat.length
      ? porCat.map(c => {
          const active = currentTranspDispCat === c.categoria;
          const cls = active ? 'border-primary bg-primary-fixed/40' : 'border-surface-container bg-surface-container-low';
          return `
            <button type="button" data-cat="${escapeHtml(c.categoria)}" onclick="setTranspDispCat(this.dataset.cat)" class="text-left p-2.5 rounded-xl border ${cls} hover:border-primary/60 transition-colors text-xs flex flex-col gap-0.5">
              <div class="flex items-center justify-between gap-1">
                <span class="font-bold text-on-surface truncate">${escapeHtml(c.categoria)}</span>
                <span class="font-extrabold text-primary shrink-0">${formatBRLCompact(c.valor_total)}</span>
              </div>
              <span class="text-[10px] text-on-surface-variant">${c.qtd} contratos • ${c.ausentes_qtd} ausentes no PNCP</span>
            </button>
          `;
        }).join('')
      : '<div class="col-span-2 p-4 text-center text-xs text-on-surface-variant">Nenhuma dispensa/inexigibilidade carregada.</div>';
  }
}

function renderTranspDispTabela(data) {
  const lbl = document.getElementById('tr-disp-total-lbl');
  const remNote = !data.incluir_remanescentes && data.remanescentes_omitidos_qtd > 0
    ? ` • ${data.remanescentes_omitidos_qtd} de anos ant. ocultas`
    : '';
  if (lbl) lbl.innerText = `${data.total} contratação(ões) direta(s) • Total filtrado: ${formatBRL(data.valor_filtrado || 0)}${remNote}`;
  const tbody = document.getElementById('tr-disp-tbody');
  if (!tbody) return;
  const items = data.items || [];
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="py-6 text-center text-xs text-on-surface-variant">Nenhuma dispensa/inexigibilidade encontrada para este filtro.</td></tr>';
  } else {
    const stStyle = {
      AUSENTE_PNCP: 'bg-error-container text-on-error-container',
      FORNECEDOR_NO_PNCP: 'bg-amber-100 text-amber-950',
      CONCILIADO: 'bg-emerald-100 text-emerald-900',
    };
    tbody.innerHTML = items.map(r => {
      const cls = stStyle[r.status_pncp] || 'bg-surface-container text-on-surface-variant';
      const tipoCls = r.tipo_contratacao === 'Inexigibilidade' ? 'bg-tertiary-fixed text-on-tertiary-fixed' : 'bg-secondary-container text-on-secondary-container';
      const btn = r.pncp_match_url
        ? `<a href="${escapeHtml(safeUrl(r.pncp_match_url))}" target="_blank" rel="noopener noreferrer" class="px-2.5 py-1 rounded-full bg-primary-fixed hover:bg-primary text-on-primary-fixed hover:text-on-primary text-[11px] font-bold">PNCP ↗</a>`
        : `<button type="button" data-q="${escapeHtml(r.fornecedor_doc || r.fornecedor_nome)}" onclick="openPncpModal(currentTranspYear, '', this.dataset.q, '', 'maior_valor')" class="px-2.5 py-1 rounded-full bg-surface-container hover:bg-primary-fixed text-on-surface text-[11px] font-bold">Buscar</button>`;
      return `
        <tr class="hover:bg-surface-container-low/60">
          <td class="py-2.5 pr-3 max-w-[175px]">
            <span class="inline-block px-2 py-0.5 rounded-full ${tipoCls} text-[10px] font-bold">${escapeHtml(r.tipo_contratacao)}</span>
            <div class="text-[11px] text-on-surface-variant mt-0.5 truncate" title="${escapeHtml(r.entidade)}">${escapeHtml(r.entidade || r.secretaria_gestora)}</div>
          </td>
          <td class="py-2.5 pr-3 max-w-[200px]">
            <div class="font-semibold text-on-surface">${escapeHtml(r.fornecedor_nome || '-')}</div>
            <div class="text-[11px] text-on-surface-variant font-mono">${escapeHtml(r.fornecedor_doc || 'Sem doc')}</div>
          </td>
          <td class="py-2.5 pr-3 max-w-[280px]">
            <div class="text-on-surface line-clamp-2" title="${escapeHtml(r.objeto)}">${escapeHtml(r.objeto || '-')}</div>
            <div class="text-[11px] text-on-surface-variant mt-0.5">${escapeHtml(r.categoria_tematica)} • Proc. ${escapeHtml(r.processo_adm || r.codigo || '-')}</div>
          </td>
          <td class="py-2.5 pr-3 text-right whitespace-nowrap">
            <div class="font-extrabold text-on-surface">${formatBRL(r.valor_efetivo)}</div>
            <div class="text-[10px] text-on-surface-variant">${r.valor_aditado > 0 ? '+Aditivo ' + formatBRLCompact(r.valor_aditado) : (r.ano || '')}</div>
          </td>
          <td class="py-2.5 pr-3 max-w-[180px]">
            <span class="inline-block px-2 py-0.5 rounded-full ${cls} text-[10px] font-bold">${escapeHtml(r.status_pncp_label)}</span>
            <div class="text-[10px] text-on-surface-variant mt-0.5 line-clamp-2">${escapeHtml(r.motivo_pncp)}</div>
          </td>
          <td class="py-2.5 text-right whitespace-nowrap">${btn}</td>
        </tr>
      `;
    }).join('');
  }

  const info = document.getElementById('tr-disp-page-info');
  if (info) info.innerText = `Página ${data.pagina} de ${data.total_paginas} (${data.total} registros)`;
  const prev = document.getElementById('tr-disp-prev');
  const next = document.getElementById('tr-disp-next');
  if (prev) prev.disabled = data.pagina <= 1;
  if (next) next.disabled = data.pagina >= data.total_paginas;
}

async function triggerTransparenciaSync() {
  const btn = document.getElementById('btn-tr-sync');
  const icon = document.getElementById('tr-sync-spin');
  if (btn) btn.disabled = true;
  if (icon) icon.classList.add('animate-spin');
  try {
    const anos = currentTranspYear ? [Number(currentTranspYear)] : [2025, 2026];
    const res = await pncpFetch('/api/transparencia/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ anos }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.erro || 'Não foi possível sincronizar com o Portal Fiorilli neste ambiente.');
      return;
    }
    await loadTransparenciaView();
    showPncpToast(`Portal Fiorilli sincronizado (${data.total_registros || 0} registros em ${data.duracao_segundos || 0}s)!`);
  } catch (err) {
    alert(`Erro ao conectar com a API de sincronização: ${err.message}`);
  } finally {
    if (btn) btn.disabled = false;
    if (icon) icon.classList.remove('animate-spin');
  }
}

function navigateSection(elementId, btnEl) {
  switchMainView('dashboard', btnEl);
  toggleMobileSidebar(false);
  scrollToElement(elementId);
}

function navigateModal(kind, btnEl) {
  setActiveNavButton(btnEl);
  toggleMobileSidebar(false);
  if (kind === 'pncp') openPncpModal(currentPncpYear, currentPncpOrgao);
  if (kind === 'fontes') openFontesModal();
  if (kind === 'pendencias') openPendenciasModal();
}

function scrollToElement(elementId) {
  const el = document.getElementById(elementId);
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function toggleMobileSidebar(open) {
  const sidebar = document.getElementById('app-sidebar');
  const backdrop = document.getElementById('sidebar-backdrop');
  if (!sidebar || !backdrop) return;
  if (open) {
    sidebar.classList.remove('-translate-x-full');
    backdrop.classList.remove('hidden');
  } else {
    sidebar.classList.add('-translate-x-full');
    backdrop.classList.add('hidden');
  }
}

// ---------------------------
// Termos Sob Alerta (localStorage)
// ---------------------------
function getSavedKeywords() {
  try {
    const raw = localStorage.getItem('radar_itz_keywords');
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) return arr;
    }
  } catch (e) {}
  return [...DEFAULT_KEYWORDS];
}

function saveKeywords(arr) {
  try {
    localStorage.setItem('radar_itz_keywords', JSON.stringify(arr));
  } catch (e) {}
}

function renderKeywords() {
  const container = document.getElementById('keyword-container');
  const countLbl = document.getElementById('kw-count-label');
  const kws = getSavedKeywords();
  if (countLbl) countLbl.innerText = `${kws.length} ativo${kws.length === 1 ? '' : 's'}`;
  if (!container) return;

  container.innerHTML = kws.map(kw => `
    <span class="keyword-tag inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container hover:bg-primary-fixed text-on-surface font-label-sm text-label-sm transition-colors">
      <button type="button" data-kw="${escapeHtml(kw)}" onclick="applyKeywordSearch(this.dataset.kw)" class="hover:text-primary font-semibold" title="Filtrar pautas por este termo">${escapeHtml(kw)}</button>
      <button type="button" data-kw="${escapeHtml(kw)}" onclick="removeKeyword(this.dataset.kw)" class="text-on-surface-variant hover:text-error" aria-label="Remover termo">
        <span class="material-symbols-outlined text-[14px]">close</span>
      </button>
    </span>
  `).join('');
}

function applyKeywordSearch(kw) {
  const input = document.getElementById('stitch-search-input');
  if (input) {
    input.value = kw;
    filterPautas();
    scrollToElement('sec-capa-e-feed');
  }
}

function removeKeyword(kw) {
  const next = getSavedKeywords().filter(item => item !== kw);
  saveKeywords(next);
  renderKeywords();
}

function addKeyword() {
  const kwInput = document.getElementById('input-keyword');
  if (!kwInput) return;
  const val = kwInput.value.trim().toLowerCase();
  if (!val) return;
  const kws = getSavedKeywords();
  if (!kws.includes(val)) {
    kws.push(val);
    saveKeywords(kws);
  }
  kwInput.value = '';
  renderKeywords();
}

// Atalhos globais de teclado (ESC fecha modais, Ctrl+K foca busca)
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const editModal = document.getElementById('pncp-edit-modal');
    if (editModal && !editModal.classList.contains('hidden')) {
      closeModal('pncp-edit-modal');
      return;
    }
    fecharConfirmacaoArquivarTudo();
    ['stitch-modal', 'pncp-modal', 'fontes-modal', 'pendencias-modal'].forEach(closeModal);
    toggleNotificationsDropdown(false);
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    const search = document.getElementById('stitch-search-input');
    if (search) { search.focus(); search.select(); }
  }
});

document.addEventListener('DOMContentLoaded', () => {
  const kwInput = document.getElementById('input-keyword');
  const kwAddBtn = document.getElementById('btn-add-keyword');
  if (kwAddBtn && kwInput) {
    kwAddBtn.addEventListener('click', addKeyword);
    kwInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        addKeyword();
      }
    });
  }
  loadAllData();
});
