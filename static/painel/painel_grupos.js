/*
 * Pautas do mesmo fato num card só (src/agrupamento.py manda `grupo_fato` e `grupo_tamanho`).
 * - radarGruposColapsar(lista): deixa uma pauta por grupo (a primeira na ordem exibida) e
 *   guarda nela as outras do grupo (de todas as ativas, não só das filtradas).
 * - radarGrupoHtml(p): bloco "Mesmo fato em mais N matérias" com fonte, título, link e "Separar".
 * - radarGrupoIds(id): ids do grupo inteiro (arquivar o card arquiva o fato todo).
 */
function radarGrupoMembros(grupo) {
  if (!grupo || typeof pautasData === 'undefined') return [];
  return pautasData.filter(p => p.grupo_fato === grupo);
}

function radarGruposColapsar(lista) {
  const vistos = new Set();
  const saida = [];
  for (const p of lista) {
    const g = p.grupo_fato;
    if (!g) { saida.push(p); continue; }
    if (vistos.has(g)) continue;
    vistos.add(g);
    p._outras = radarGrupoMembros(g).filter(o => pautaIdDe(o) !== pautaIdDe(p));
    saida.push(p);
  }
  return saida;
}

function radarGrupoIds(idPauta) {
  const p = (typeof pautasData !== 'undefined' ? pautasData : []).find(x => pautaIdDe(x) === String(idPauta));
  if (!p || !p.grupo_fato) return [String(idPauta)];
  return radarGrupoMembros(p.grupo_fato).map(pautaIdDe);
}

function radarGrupoHtml(p) {
  const outras = (p && !p.arquivada && p._outras) || [];
  if (!outras.length) return '';
  const fontes = [...new Set(outras.map(o => o.fonte_principal).filter(Boolean))];
  const itens = outras.map(o => `
      <li class="rg-item">
        <div class="rg-item-txt">
          <span class="rg-fonte">${escapeHtml(o.fonte_principal || 'Fonte')}</span>
          <a href="${escapeHtml(safeUrl(o.url_original))}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">${escapeHtml(o.titulo_jornalistico || '')}</a>
        </div>
        <button type="button" class="rg-separar" onclick="event.stopPropagation(); radarSepararPauta(${jsArg(pautaIdDe(o))})" title="Não é o mesmo fato: mostrar como pauta própria">Separar</button>
      </li>`).join('');
  return `
    <details class="rg-grupo" onclick="event.stopPropagation()">
      <summary><span class="material-symbols-outlined" aria-hidden="true">stacks</span>Mesmo fato em mais ${outras.length} matéria${outras.length === 1 ? '' : 's'}${fontes.length ? ` <span class="rg-resumo">${escapeHtml(fontes.slice(0, 3).join(', '))}${fontes.length > 3 ? '…' : ''}</span>` : ''}</summary>
      <ul>${itens}</ul>
      <p class="rg-dica">Arquivar este card arquiva as ${outras.length + 1} matérias do fato.</p>
    </details>`;
}

async function radarSepararPauta(idPauta, desfazer) {
  try {
    const res = await pncpFetch('/api/pautas/separar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id_pauta: idPauta, desfazer: !!desfazer }),
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    showPncpToast(desfazer ? 'Pauta devolvida ao grupo.' : 'Pauta separada: agora aparece no feed como pauta própria.');
    await loadPautasAndStats();
  } catch (err) {
    console.error('Separar pauta falhou:', err);
    showPncpToast('Não foi possível separar a pauta. Tente de novo.', true);
  }
}
