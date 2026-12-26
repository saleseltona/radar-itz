/*
 * Pulso: painel principal do Radar (endereço /). O painel antigo continua em /dashboard.
 *
 * Gravações (lida, descartar, em apuração, editar contrato, fontes, atualizar) usam as rotas POST do
 * servidor; radar_auth.js põe a senha salva e abre a janela "Entrar no Radar" quando falta.
 *
 * Tráfego: a lista de pautas é baixada de uma vez (campos=painel), guardada por 5 min e filtrada aqui; os
 * contratos, o cruzamento e as arquivadas vêm por página. /api/pendencias (tabela inteira) não é usada:
 * as pendências saem das pautas já carregadas.
 */
(function () {
  'use strict';

  var PAINEL_ANTIGO = '/dashboard?aba=painel';
  var POR_VEZ = 20;
  var VISTO_KEY = 'pulso_visto_em';
  var TEMA_KEY = 'pulso_tema';
  var FILTRO_PADRAO = { periodo: '2', lugar: '', categoria: '', ordem: 'recentes' };

  var view = document.getElementById('view');
  var detalhe = document.getElementById('detail-dialog');
  var filtroDialog = document.getElementById('filter-dialog');
  var campoBusca = document.getElementById('global-search');
  var estado = {
    filtros: Object.assign({}, FILTRO_PADRAO),
    limite: POR_VEZ,
    conhecidas: {},  // pautas já recebidas, por id (abre o dossiê sem outra chamada)
    contratos: {},
    fila: {},        // pautas em apuração, por id
    saiu: {},        // marcadas agora como lidas ou descartadas: somem sem baixar a lista de novo
    novas: [],       // ids do link da notificação: vão para o topo de Matérias
    ano: '2026',
    tela: 0          // sobe a cada troca de tela; resposta atrasada de outra tela é descartada
  };

  // ------------------------------------------------------------------ utilitários
  function esc(v) {
    return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function urlSegura(u) {
    try {
      var p = new URL(String(u || ''));
      return p.protocol === 'http:' || p.protocol === 'https:' ? p.href : '';
    } catch (e) { return ''; }
  }
  function linkExterno(u, texto, classe) {
    var ok = urlSegura(u);
    return ok ? '<a class="' + (classe || 'text-link') + '" href="' + esc(ok) + '" target="_blank" rel="noopener noreferrer">' + esc(texto) + '</a>' : '';
  }
  function norm(t) {
    return String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  }
  function plural(n, um, varios) { return Number(n).toLocaleString('pt-BR') + ' ' + (Number(n) === 1 ? um : varios); }
  function dinheiro(v) {
    if (v === null || v === undefined || v === '' || !isFinite(Number(v))) { return 'Não informado'; }
    return Number(v).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
  }
  function dinheiroCurto(v) {
    if (v === null || v === undefined || !isFinite(Number(v))) { return 'Sem dado'; }
    var n = Number(v), a = Math.abs(n);
    var f = function (x) { return x.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 2 }); };
    if (a >= 1e9) { return 'R$ ' + f(n / 1e9) + ' bi'; }
    if (a >= 1e6) { return 'R$ ' + f(n / 1e6) + ' mi'; }
    return dinheiro(n);
  }
  function pct(v) { return v === null || v === undefined ? 'sem dado' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + '%'; }

  // "2026-12-25" é um dia, sem hora: new Date() leria como UTC e mostraria o dia anterior aqui.
  function dia(v) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v || ''));
    return m ? m[3] + '/' + m[2] + '/' + m[1] : String(v || '');
  }
  // Data e hora gravadas sem fuso são do relógio do servidor (UTC no Render).
  function instante(v) {
    var t = String(v || '');
    if (!t) { return null; }
    var d = new Date(/(Z|[+-]\d\d:?\d\d)$/.test(t) ? t : t + 'Z');
    return isNaN(d) ? null : d;
  }
  function diaHora(v) {
    var d = instante(v);
    return d ? d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }).replace(',', ' às') : 'sem registro';
  }
  function hojeLocal() { var d = new Date(); return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()); }
  function idadeDias(v) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v || ''));
    return m ? Math.round((hojeLocal() - Date.UTC(+m[1], +m[2] - 1, +m[3])) / 864e5) : null;
  }
  function quando(p) {
    var n = idadeDias(p.data_publicacao || p.data_hora_coleta);
    if (n === null) { return 'Data não informada'; }
    return n <= 0 ? 'Hoje' : n === 1 ? 'Ontem' : dia(p.data_publicacao || p.data_hora_coleta);
  }
  function guardar(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* sem armazenamento */ } }
  function lido(k) { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } }

  // ------------------------------------------------------------------ dados
  var emCurso = {};
  // Mesma rota pedida de novo em até 5 min (trocar de tela e voltar): uma chamada só. Erro não fica
  // guardado, e "Tentar de novo" ou F5 buscam outra vez. As rotinas do servidor rodam a cada 30 min.
  function buscar(url, tipo) {
    var g = emCurso[url];
    if (g && Date.now() - g.em < 300000) { return g.p; }
    var p = fetch(url, { headers: { Accept: tipo === 'texto' ? 'text/markdown' : 'application/json' } }).then(function (r) {
      if (!r.ok) { var e = new Error('HTTP ' + r.status); e.status = r.status; throw e; }
      return tipo === 'texto' ? r.text() : r.json();
    });
    emCurso[url] = { em: Date.now(), p: p };
    p.catch(function () { delete emCurso[url]; });
    return p;
  }
  function lembrar(lista) { lista.forEach(function (p) { estado.conhecidas[p.id_pauta] = p; }); return lista; }
  function esquecer(padrao) { Object.keys(emCurso).forEach(function (u) { if (padrao.test(u)) { delete emCurso[u]; } }); }
  function ficam(itens) { return itens.filter(function (p) { return !estado.saiu[p.id_pauta]; }); }
  var baixada = null;
  function pautas() {
    return buscar('/api/pautas?sort=recentes&campos=painel&limite=500').then(function (d) {
      if (baixada !== d) { baixada = d; guardarFeed({ pautas: ficam(d.items || []) }); }
      return ficam(lembrar(d.items || []));
    });
  }
  function cascata() { return buscar('/api/pautas/cascata').then(function (d) { guardarFeed({ cascata: d }); return d; }); }
  function estatisticas() { return buscar('/api/stats').then(function (d) { guardarFeed({ stats: d }); return d; }); }
  function fila() {
    return buscar('/api/apuracao/fila').then(function (d) {
      estado.fila = {};
      (d.itens || []).forEach(function (i) { estado.fila[i.id_pauta] = i; });
      return d.itens || [];
    });
  }

  // Último feed guardado no aparelho (mesma chave e formato de sw.js e painel_guardado.js): aparece na
  // hora ao abrir, enquanto o servidor responde, e fica na tela se não houver internet.
  var FEED_CACHE = 'radar-feed-v1', FEED_CHAVE = '/__radar/feed-guardado', guardando = Promise.resolve();
  function guardado() {
    if (!window.caches) { return Promise.resolve(null); }
    return caches.open(FEED_CACHE).then(function (c) { return c.match(FEED_CHAVE); }).then(function (r) { return r ? r.json() : null; })
      .then(function (d) { if (!d || !Array.isArray(d.pautas)) { return null; } d.pautas = ficam(lembrar(d.pautas)); return d; }).catch(function () { return null; });
  }
  function guardarFeed(parte) {
    if (!window.caches) { return; }
    guardando = guardando.then(function () {
      return caches.open(FEED_CACHE).then(function (c) {
        return c.match(FEED_CHAVE).then(function (r) { return r ? r.json() : {}; }).then(function (base) {
          var d = Object.assign({}, base, parte, { salvo_em: new Date().toISOString() });
          return c.put(FEED_CHAVE, new Response(JSON.stringify(d), { headers: { 'Content-Type': 'application/json; charset=utf-8' } }));
        });
      });
    }).catch(function () { /* sem espaço no aparelho: segue sem a cópia */ });
  }

  // ------------------------------------------------------------------ gravações
  function gravar(rota, corpo) {
    return fetch(rota, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (r.ok) { return j; }
        var e = new Error(r.status === 401 ? 'Nada foi gravado: falta a senha do Radar.' : r.status === 429 ? 'Muitas tentativas seguidas. Espere um minuto.' : j.erro || 'O servidor não gravou (código ' + r.status + ').');
        e.status = r.status;
        throw e;
      });
    });
  }
  var avisoEl = null, avisoFim = null;
  function avisar(texto, desfazer, rotulo) {
    if (avisoEl) { avisoEl.remove(); }
    clearTimeout(avisoFim);
    avisoEl = document.createElement('div');
    avisoEl.className = 'toast show';
    avisoEl.setAttribute('role', 'status');
    avisoEl.appendChild(document.createElement('span')).textContent = texto;
    if (desfazer) {
      var b = document.createElement('button');
      b.type = 'button'; b.textContent = rotulo || 'Desfazer';
      b.addEventListener('click', function () { avisoEl.remove(); desfazer(); });
      avisoEl.appendChild(b);
    }
    // Um diálogo aberto cobre a página inteira: o aviso precisa ficar dentro dele.
    ((!fechando && document.querySelector('dialog[open]')) || document.body).appendChild(avisoEl);
    avisoFim = setTimeout(function () { avisoEl.remove(); }, desfazer ? 9000 : 5000);
  }
  function falhou(e) { avisar(e && e.status ? e.message : 'Sem conexão: nada foi gravado.'); }
  function ocupar(botao, promessa) {
    if (botao) { botao.disabled = true; }
    return promessa.catch(falhou).then(function () { if (botao) { botao.disabled = false; } });
  }

  function idsDoFato(id) {
    var p = estado.conhecidas[id], g = p && !p.arquivada && p.grupo_fato;
    if (!g) { return [id]; }
    var ids = Object.keys(estado.conhecidas).filter(function (k) { var o = estado.conhecidas[k]; return o.grupo_fato === g && !o.arquivada && !estado.saiu[k]; });
    return ids.length ? ids : [id];
  }
  function aposMudarPautas() {
    esquecer(/^\/api\/(stats|clipping|pautas\/(cascata|busca)|pautas\?.*arquivadas=only)/);
    pautas().then(function (t) { guardarFeed({ pautas: t }); marcarSino(t); }).catch(function () { /* sem rede */ });
    var conta = document.getElementById('m-conta');
    if (conta) { desenharMaterias(); }
  }
  // De 200 em 200, o máximo que o servidor aceita. Devolve os ids que mudaram.
  function emLotes(ids, corpo) {
    var feitos = [];
    function proximo(i) {
      if (i >= ids.length) { return Promise.resolve(feitos); }
      var parte = ids.slice(i, i + 200);
      return gravar('/api/pautas/arquivar-lote', Object.assign({ ids: parte }, corpo)).then(function () { feitos = feitos.concat(parte); return proximo(i + 200); })
        .catch(function (e) { if (!feitos.length) { throw e; } avisar('Só ' + feitos.length + ' de ' + ids.length + ' foram gravadas. ' + e.message); return feitos; });
    }
    return proximo(0);
  }
  function tirarDaLista(ids, motivo) {
    return emLotes(ids, { motivo: motivo }).then(function (feitos) {
      feitos.forEach(function (id) {
        estado.saiu[id] = true;
        document.querySelectorAll('[data-cartao="' + CSS.escape(id) + '"]').forEach(function (c) { c.remove(); });
      });
      fecharDetalhe();
      aposMudarPautas();
      if (feitos.length < ids.length) { return; }
      var nome = motivo === 'Lida' ? ['marcada como lida', 'marcadas como lidas'] : ['descartada', 'descartadas'];
      avisar(plural(feitos.length, 'matéria ' + nome[0], 'matérias ' + nome[1]) + '.', function () { devolver(feitos); });
    });
  }
  function devolver(ids) {
    return emLotes(ids, { restaurar: true }).then(function (feitos) {
      feitos.forEach(function (id) { delete estado.saiu[id]; if (estado.conhecidas[id]) { estado.conhecidas[id].arquivada = false; } });
      esquecer(/^\/api\/pautas\?/);
      aposMudarPautas();
      fecharDetalhe();
      if (!document.getElementById('m-conta')) { navegar(); }
      avisar(plural(feitos.length, 'matéria voltou', 'matérias voltaram') + ' para a lista.');
    }).catch(falhou);
  }

  function naFila(id) { var i = estado.fila[id]; return i && i.status_apuracao !== 'Descartada' ? i : null; }
  function mudarFila(id, status, campos) {
    return gravar('/api/apuracao/fila', Object.assign({ id_pauta: id, status: status }, campos || {})).then(function () {
      esquecer(/^\/api\/apuracao/);
      return fila().catch(function () { /* o próximo acesso à lista busca de novo */ });
    }).then(pintarFila);
  }
  function pintarFila() {
    document.querySelectorAll('[data-acao="apurar"]').forEach(function (b) {
      var i = naFila(b.dataset.id);
      b.textContent = !i ? 'Apurar' : '✓ ' + (/^(Na fila|Em apuração)$/.test(i.status_apuracao) ? 'Apurando' : i.status_apuracao);
      b.classList.toggle('on', !!i);
      b.setAttribute('aria-pressed', i ? 'true' : 'false');
    });
    var n = Object.keys(estado.fila).filter(function (k) { return ATIVOS.indexOf(estado.fila[k].status_apuracao) >= 0; }).length;
    document.querySelectorAll('[data-conta-fila]').forEach(function (e) { e.textContent = n ? '\u00a0(' + n + ')' : ''; });
  }

  // ------------------------------------------------------------------ peças
  function selo(t, c) { return t ? '<span class="tag ' + (c || '') + '">' + esc(t) + '</span>' : ''; }
  function urgente(p) { var u = (p.triagem || {}).urgencia; return u === 'critica' || u === 'hoje'; }
  function seloVerificacao(p) {
    var t = p.triagem || {};
    return selo(t.verificacao_rotulo, t.verificacao === 'pista' ? 'attention' : /oficial|confirmada/.test(t.verificacao || '') ? 'confirmed' : '');
  }
  function resumoUtil(p) {
    var r = String(p.resumo_3_linhas || '').trim(), nt = norm(p.titulo_jornalistico), nr = norm(r);
    // Boa parte dos resumos é o título de novo, com o nome do veículo no fim.
    if (!nr || nt.indexOf(nr) === 0 || (nr.indexOf(nt) === 0 && nr.length - nt.length < 60)) { return ''; }
    return r;
  }
  function botoesTriagem(p) {
    var id = ' data-id="' + esc(p.id_pauta) + '"';
    return '<div class="triage" role="group" aria-label="O que fazer com esta matéria"><button type="button" class="small-action" data-acao="apurar"' + id + '>Apurar</button>' +
      (p.arquivada ? '<button type="button" class="small-action" data-acao="devolver"' + id + '>Voltar para a lista</button>' :
        '<button type="button" class="small-action" data-acao="lida"' + id + '>Lida</button><button type="button" class="small-action" data-acao="descartar"' + id + '>Descartar</button>') + '</div>';
  }
  function cartaoPauta(p, op) {
    op = op || {};
    var t = p.triagem || {}, resumo = op.trecho || resumoUtil(p), grupo = op.grupo || [];
    return '<article class="story-card" data-cartao="' + esc(p.id_pauta) + '"><div class="story-main"><div class="story-meta">' +
      (urgente(p) ? selo(t.urgencia_rotulo, 'urgent') : t.relevancia_faixa === 'Alta' ? selo('Relevância alta', 'high') : '') +
      seloVerificacao(p) + (p.arquivada ? selo(motivoSaida(p)) : '') +
      '<span class="section-count">' + esc(quando(p)) + '</span></div>' +
      '<h3 class="story-title"><button type="button" data-pauta="' + esc(p.id_pauta) + '">' + esc(p.titulo_jornalistico || 'Pauta sem título') + '</button></h3>' +
      (resumo ? '<p class="story-summary">' + esc(resumo) + '</p>' : '') +
      '<div class="story-source">' + esc(p.fonte_principal || 'Fonte não informada') + (p.escopo ? ' · ' + esc(p.escopo) : '') + '</div>' +
      (op.motivo ? '<p class="section-note">' + esc(op.motivo) + '</p>' : '') +
      (grupo.length ? '<details class="group"><summary>Mesmo fato em mais ' + plural(grupo.length, 'matéria', 'matérias') + '</summary><ul>' +
        grupo.map(function (g) { return '<li>' + esc(g.fonte_principal) + ': ' + esc(g.titulo_jornalistico) + ' ' + linkExterno(g.url_original, 'Abrir ↗') + '</li>'; }).join('') + '</ul></details>' : '') +
      '</div><div class="story-actions"><button type="button" class="small-action primary" data-pauta="' + esc(p.id_pauta) + '">Dossiê</button>' +
      linkExterno(p.url_original, 'Fonte ↗', 'small-action') + '</div>' + botoesTriagem(p) + '</article>';
  }
  function motivoSaida(p) { return /^(Lida|Descartada)$/.test(p.motivo_arquivamento || '') ? p.motivo_arquivamento : 'Arquivada'; }
  function cartaoContrato(c) {
    estado.contratos[c.numero_controle_pncp] = c;
    return '<article class="story-card contract-card" data-cartao-contrato="' + esc(c.numero_controle_pncp) + '"><div class="story-main"><div class="story-meta">' +
      selo(c.orgao_sigla) + selo(c.categoria_tematica) + (c.ignorado ? selo('Fora das contas', 'attention') : '') + (c.tema_corrigido ? selo('Tema corrigido', 'attention') : '') + (c.retificado ? selo('Valor corrigido', 'attention') : '') +
      '<span class="section-count">Publicado em ' + esc(dia(c.data_publicacao || c.data_assinatura) || 'data não informada') + '</span></div>' +
      '<h3 class="story-title"><button type="button" data-contrato="' + esc(c.numero_controle_pncp) + '">' + esc(c.fornecedor_nome || 'Fornecedor não informado') + '</button></h3>' +
      '<p class="story-summary">' + esc(c.objeto) + '</p><div class="story-source">' + esc(c.unidade_nome || c.orgao_nome) +
      (c.numero_contrato ? ' · Contrato ' + esc(c.numero_contrato) : '') + (c.motivo_alerta ? '<br>' + esc(c.motivo_alerta) : '') + '</div></div>' +
      '<div><div class="contract-value">' + esc(dinheiro(c.valor_global)) + '</div><div class="contract-actions">' + linkExterno(c.url_pncp, 'Abrir no PNCP ↗') + '<button type="button" class="small-action" data-acao="editar-contrato" data-id="' + esc(c.numero_controle_pncp) + '">Editar</button></div></div></article>';
  }
  function lista(itens) { return '<div class="story-list">' + itens.join('') + '</div>'; }
  function cabecalho(sobre, titulo, sub, acoes) {
    return '<div class="page-heading"><div><div class="eyebrow">' + esc(sobre) + '</div><h1>' + esc(titulo) + '</h1><p class="subline">' + esc(sub) + '</p></div>' +
      (acoes ? '<div class="heading-actions">' + acoes + '</div>' : '') + '</div>';
  }
  function esqueleto() { return '<div class="story-list" role="status" aria-label="Carregando"><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div></div>'; }
  function vazio(t, d) { return '<div class="empty-state"><strong>' + esc(t) + '</strong><span>' + esc(d) + '</span></div>'; }
  function erroBox(e) {
    var d = !navigator.onLine ? 'O aparelho está sem internet.' : e && e.status === 429 ? 'Muitas consultas seguidas. Espere um minuto.' : 'O servidor não respondeu como esperado' + (e && e.status ? ' (código ' + e.status + ').' : '.');
    return '<div class="error-state" role="alert"><strong>Não foi possível carregar</strong><span>' + esc(d) + '</span><p><button type="button" class="button secondary" data-acao="recarregar">Tentar de novo</button></p></div>';
  }
  function numero(rotulo, valor, nota, exato) {
    return '<div class="kpi"><span>' + esc(rotulo) + '</span><strong' + (exato ? ' title="' + esc(exato) + '"' : '') + '>' + esc(valor) + '</strong><small>' + esc(nota || '') + '</small></div>';
  }
  function barras(itens) {
    return '<ul class="bars">' + itens.map(function (i) {
      return '<li><div class="row"><span>' + esc(i.nome) + '</span><strong title="' + esc(dinheiro(i.valor)) + '">' + esc(dinheiroCurto(i.valor)) + '</strong></div>' +
        '<div class="bar"><i style="width:' + Math.max(0, Math.min(100, Number(i.pct) || 0)) + '%"></i></div><small>' + esc(i.nota) + '</small></li>';
    }).join('') + '</ul>';
  }
  function bloco(titulo, html, nota) { return '<section class="block"><h2>' + esc(titulo) + '</h2>' + (nota ? '<p class="section-note" style="margin-bottom:11px">' + esc(nota) + '</p>' : '') + html + '</section>'; }
  function opcoes(pares, atual) {
    return pares.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (String(o[0]) === String(atual) ? ' selected' : '') + '>' + esc(o[1]) + '</option>'; }).join('');
  }
  // Preenche `alvo` com a resposta, só se a pessoa ainda está na mesma tela. `reserva` são os dados
  // guardados no aparelho: aparecem enquanto o servidor não responde e ficam se ele não responder.
  function preencher(alvo, promessa, desenhar, reserva) {
    var tela = estado.tela, pronto = false, provisorio = null;
    function por(html) { alvo.innerHTML = html; pintarFila(); }
    if (reserva) {
      reserva.then(function (d) { if (d && !pronto && tela === estado.tela) { provisorio = d; por(desenhar(d)); } });
    }
    return promessa.then(function (d) {
      pronto = true;
      if (tela === estado.tela) { por(desenhar(d)); }
    }).catch(function (e) {
      pronto = true;
      if (!(e && e.status) && navigator.onLine) { console.error(e); }
      // Sem internet o erro chega antes da cópia guardada: espera por ela.
      return Promise.resolve(reserva).then(function (d) { return d || provisorio; }).then(function (d) { falhar(e, d); });
    });
    function falhar(e, d) {
      if (tela !== estado.tela) { return; }
      if (d && !provisorio) { por(desenhar(d)); }
      if (d) { alvo.insertAdjacentHTML('afterbegin', '<p class="notice">Sem resposta do servidor. Mostrando o que ficou guardado neste aparelho.</p>'); }
      else { por(erroBox(e)); }
    }
  }

  // ------------------------------------------------------------------ Hoje
  function marcoVisita() {
    var v = instante(lido(VISTO_KEY));
    return v ? { em: v, texto: 'desde ' + diaHora(v.toISOString()) } : { em: new Date(Date.now() - 864e5), texto: 'nas últimas 24 horas' };
  }
  function telaHoje() {
    view.innerHTML = cabecalho('Radar local', 'Hoje', 'O que chegou e o que merece sua atenção agora.') +
      '<div id="h-chegou"><div class="skeleton"></div></div><div class="home-sections" style="margin-top:27px">' +
      '<section><div class="section-title"><h2>Prioridade agora</h2><a class="text-link" href="#materias">Ver todas →</a></div><div id="h-prioridade">' + esqueleto() + '</div></section>' +
      '<section><div class="section-title"><h2>Contratos mais recentes</h2><a class="text-link" href="#contratos">Ver contratos →</a></div><div id="h-contratos">' + esqueleto() + '</div></section>' +
      '<section><div class="section-title"><h2>Fontes</h2><a class="text-link" href="#fontes">Ver fontes →</a></div><div id="h-fontes"><div class="skeleton"></div></div></section></div>';
    var base = pautas(), stats = estatisticas(), reserva = guardado();
    var sem = function (campo) { return reserva.then(function (g) { return g && g[campo] ? [g.pautas, g[campo]] : null; }); };
    preencher(document.getElementById('h-chegou'), Promise.all([base, stats.catch(function () { return {}; })]), function (r) {
      var marco = marcoVisita();
      var n = r[0].filter(function (p) { var d = instante(p.chegou_em); return d && d > marco.em; }).length;
      return '<div class="arrival-banner" style="margin-bottom:0"><div><strong>' + (n ? plural(n, 'pauta chegou', 'pautas chegaram') : 'Nenhuma pauta nova') + '</strong><span>' + esc(marco.texto) +
        (r[1].ultima_execucao ? ' · última varredura ' + esc(diaHora(r[1].ultima_execucao)) : '') + '</span></div>' +
        (n ? '<div class="arrival-count"><button type="button" class="button" data-acao="ja-vi">Já vi</button></div>' : '') + '</div>';
    }, sem('stats'));
    preencher(document.getElementById('h-prioridade'), Promise.all([base, cascata()]), function (r) {
      var porId = {}; r[0].forEach(function (p) { porId[p.id_pauta] = p; });
      var itens = (r[1].itens || []).filter(function (i) { return porId[i.id_pauta]; }).slice(0, 5);
      if (!itens.length) { return vazio('Nenhuma pauta prioritária agora', 'Nas últimas 72 horas nada passou da nota mínima. Veja todas em Matérias.'); }
      return lista(itens.map(function (i) { return cartaoPauta(porId[i.id_pauta], { motivo: i.motivo_fallback || i.por_que_importa_para_imperatriz }); }));
    }, sem('cascata'));
    preencher(document.getElementById('h-contratos'), buscar('/api/pncp/contratos?limite=3'), function (d) {
      return d.items.length ? lista(d.items.map(cartaoContrato)) + '<p class="section-note">' + plural(d.total, 'contrato', 'contratos') + ' na base do PNCP.</p>' : vazio('Nenhum contrato na base', 'Os contratos aparecem após a sincronização com o PNCP.');
    });
    preencher(document.getElementById('h-fontes'), stats, function (s) {
      var f = s.fontes_status || {}, ruins = (f.falhando || 0) + (f.parada || 0);
      return '<a class="more-card" style="display:block;color:inherit;min-height:0" href="#fontes"><strong>' + (ruins ? plural(ruins, 'fonte precisa', 'fontes precisam') + ' de atenção' : 'Fontes em dia') +
        '</strong><span>' + (f.ok || 0) + ' de ' + (f.total || 0) + ' funcionando' + (f.aguardando ? ', ' + f.aguardando + ' aguardando credencial' : '') + '.</span></a>';
    });
  }

  // ------------------------------------------------------------------ Matérias
  function passaFiltro(p) {
    var f = estado.filtros, dias = Number(f.periodo), n = p.nivel_geografico || 'A_CONFIRMAR', cat = norm(p.categoria);
    if (dias) { var i = idadeDias(p.data_publicacao || p.data_hora_coleta); if (i === null || i > dias) { return false; } }
    if (f.lugar && !(f.lugar === 'N2' ? /^N2/.test(n) : n === f.lugar)) { return false; }
    if (f.categoria === 'urgente') { return urgente(p); }
    if (f.categoria === 'denuncia') { return cat.indexOf('denuncia') >= 0; }
    if (f.categoria === 'servico') { return cat.indexOf('servico') >= 0; }
    if (f.categoria === 'cidade') { return cat.indexOf('cultura') >= 0; }
    return true;
  }
  function agrupar(itens) {
    var grupos = [], idx = {};
    itens.forEach(function (p) {
      var g = p.grupo_fato;
      if (g && idx[g]) { idx[g].grupo.push(p); return; }
      var novo = { p: p, grupo: [] };
      if (g) { idx[g] = novo; }
      grupos.push(novo);
    });
    return grupos;
  }
  function textoFiltro() {
    var form = document.getElementById('filter-form'), f = estado.filtros;
    return ['periodo', 'lugar', 'categoria'].filter(function (k) { return k === 'periodo' || f[k]; }).map(function (k) {
      return form.elements[k].querySelector('option[value="' + f[k] + '"]').textContent;
    }).join(' · ');
  }
  function abasMaterias(atual) {
    return '<nav class="tabs" aria-label="Matérias">' + [['materias', 'Para ver'], ['apuracao', 'Em apuração'], ['arquivadas', 'Lidas e descartadas']].map(function (a) {
      return '<a href="#' + a[0] + '"' + (a[0] === atual ? ' class="active" aria-current="page"' : '') + '>' + a[1] + (a[0] === 'apuracao' ? '<span data-conta-fila></span>' : '') + '</a>';
    }).join('') + '</nav>';
  }
  function telaMaterias() {
    view.innerHTML = cabecalho('Pautas e notícias', 'Matérias', 'Marque o que já leu, descarte o que não interessa e separe o que vamos apurar.', '<button type="button" class="button secondary" data-acao="filtrar">Filtrar</button>') + abasMaterias('materias') +
      '<div class="toolbar"><span class="toolbar-note" style="margin-left:0" id="m-conta" role="status">Carregando pautas…</span><button type="button" class="link-button" id="m-todas" data-acao="todas-lidas" hidden>Marcar todas como lidas</button></div><div id="m-lista">' + esqueleto() + '</div>';
    desenharMaterias();
  }
  function desenharMaterias() {
    preencher(document.getElementById('m-lista'), pautas(), function (todas) {
      var chegou = agrupar(todas.filter(function (p) { return estado.novas.indexOf(p.id_pauta) >= 0; }));
      var noTopo = {};
      chegou.forEach(function (g) { [g.p].concat(g.grupo).forEach(function (p) { noTopo[p.id_pauta] = true; }); });
      var topo = chegou.length ? '<div class="section-title"><h2>Chegaram agora</h2></div>' + lista(chegou.map(function (g) { return cartaoPauta(g.p, { grupo: g.grupo }); })) + '<div class="section-divider"></div>' : '';
      var itens = todas.filter(function (p) { return !noTopo[p.id_pauta] && passaFiltro(p); });
      naTela = Object.keys(noTopo).concat(itens.map(function (p) { return p.id_pauta; }));
      armarTodas(false);
      if (estado.filtros.ordem === 'relevancia') {
        itens = itens.slice().sort(function (a, b) { return ((b.triagem || {}).relevancia || 0) - ((a.triagem || {}).relevancia || 0); });
      }
      var grupos = agrupar(itens);
      document.getElementById('m-conta').textContent = plural(itens.length, 'pauta', 'pautas') + (grupos.length < itens.length ? ' em ' + plural(grupos.length, 'fato', 'fatos') : '') + ' · ' + textoFiltro();
      if (!grupos.length) { return topo || vazio('Tudo visto por aqui', 'Nada novo nesse filtro. Quando chegar matéria, ela aparece aqui.'); }
      return topo + lista(grupos.slice(0, estado.limite).map(function (g) { return cartaoPauta(g.p, { grupo: g.grupo }); })) +
        (grupos.length > estado.limite ? '<div class="more-row"><button type="button" class="button" data-acao="mais-materias">Mostrar mais ' + Math.min(POR_VEZ, grupos.length - estado.limite) + '</button></div>' : '');
    }, guardado().then(function (g) { return g && g.pautas; }));
  }
  // "Marcar todas" pede um segundo toque no mesmo botão, já com a quantidade.
  var naTela = [], armado = null;
  function armarTodas(sim) {
    var b = document.getElementById('m-todas');
    clearTimeout(armado);
    if (!b) { return; }
    b.hidden = !naTela.length;
    b.dataset.armado = sim ? '1' : '';
    b.textContent = sim ? 'Confirmar: marcar ' + plural(naTela.length, 'matéria', 'matérias') : 'Marcar todas como lidas';
    if (sim) { armado = setTimeout(function () { armarTodas(false); }, 6000); }
  }

  // ------------------------------------------------------------------ Em apuração, lidas e descartadas
  var ATIVOS = ['Na fila', 'Em apuração', 'Pronta'];
  var CAMPOS_FILA = [['proxima_acao', 'Próximo passo'], ['instituicao_ou_pessoa_a_consultar', 'Quem procurar'], ['documento_necessario', 'Documento a pedir']];
  function cartaoFila(i) {
    var id = esc(i.id_pauta), conhecida = estado.conhecidas[i.id_pauta];
    return '<article class="story-card fila-card"><div class="story-main"><div class="story-meta">' + selo(i.nivel_verificacao) + '<span class="section-count">' + esc(quando(i)) + '</span></div>' +
      '<h3 class="story-title">' + (conhecida ? '<button type="button" data-pauta="' + id + '">' + esc(i.titulo_jornalistico) + '</button>' : esc(i.titulo_jornalistico)) + '</h3><div class="story-source">' + esc(i.fonte_principal) + '</div></div>' +
      '<div class="story-actions">' + linkExterno(i.url_original, 'Fonte ↗', 'small-action') + '<button type="button" class="small-action" data-acao="rascunho" data-id="' + id + '">Rascunho</button></div>' +
      '<form class="fila-form" data-fila="' + id + '"><label>Situação<select name="status">' + opcoes([['Na fila', 'Na fila'], ['Em apuração', 'Em apuração'], ['Pronta', 'Pronta para publicar'], ['Publicada', 'Publicada'], ['', 'Tirar da lista']], i.status_apuracao) + '</select></label>' +
      '<details><summary>Anotações da apuração</summary>' + CAMPOS_FILA.map(function (c) { return '<label>' + c[1] + '<textarea name="' + c[0] + '" rows="2" maxlength="500">' + esc(i[c[0]]) + '</textarea></label>'; }).join('') +
      '<button class="button primary">Salvar anotações</button></details></form></article>';
  }
  function telaApuracao() {
    view.innerHTML = cabecalho('Pautas e notícias', 'Em apuração', 'O que a redação escolheu apurar.') + abasMaterias('apuracao') + '<div id="u-lista">' + esqueleto() + '</div>';
    desenharFila();
  }
  function desenharFila() {
    preencher(document.getElementById('u-lista'), Promise.all([fila(), pautas().catch(function () { return []; })]), function (r) {
      var vivos = r[0].filter(function (i) { return ATIVOS.indexOf(i.status_apuracao) >= 0; }), fim = r[0].filter(function (i) { return i.status_apuracao === 'Publicada'; });
      return (vivos.length ? lista(vivos.map(cartaoFila)) : vazio('Nada em apuração', 'Toque em “Apurar” numa matéria para ela entrar aqui.')) +
        (fim.length ? '<details class="group" style="margin-top:18px"><summary>' + plural(fim.length, 'publicada', 'publicadas') + '</summary>' + lista(fim.map(cartaoFila)) + '</details>' : '');
    });
  }
  function telaArquivadas() {
    view.innerHTML = cabecalho('Pautas e notícias', 'Lidas e descartadas', 'Nada é apagado: dá para voltar qualquer uma para a lista.') + abasMaterias('arquivadas') + '<div id="v-lista"></div>';
    paginada(document.getElementById('v-lista'), '/api/pautas', { arquivadas: 'only', campos: 'painel', sort: 'recentes' }, function (p) {
      p.arquivada = true;
      lembrar([p]);
      return cartaoPauta(p);
    }, function (d) { return '<p class="section-note" role="status" style="margin-bottom:12px">' + plural(d.total, 'matéria', 'matérias') + ', das mais recentes para as mais antigas.</p>'; }, 'Nenhuma matéria lida ou descartada');
  }

  // ------------------------------------------------------------------ Busca (servidor: ativas e arquivadas)
  function telaBusca(q) {
    if (campoBusca.value.trim() !== q) { campoBusca.value = q; }
    view.innerHTML = cabecalho('Em todo o Radar', 'Busca', q ? 'Resultados para “' + q + '”, inclusive nas arquivadas.' : 'Digite pelo menos 3 letras.') + '<div id="b-lista"></div>';
    if (q.length < 3) { return; }
    var alvo = document.getElementById('b-lista');
    alvo.innerHTML = esqueleto();
    preencher(alvo, buscar('/api/pautas/busca?limite=30&q=' + encodeURIComponent(q)), function (d) {
      var itens = lembrar(d.itens || []);
      var contratos = '<div class="more-row"><a class="button" href="#contratos/' + encodeURIComponent(q) + '">Buscar nos contratos</a></div>';
      if (!itens.length) { return vazio('Nada encontrado nas pautas', 'Todas as palavras precisam aparecer. Tente menos palavras.') + contratos; }
      return '<p class="section-note" style="margin-bottom:12px">' + plural(d.total, 'pauta encontrada', 'pautas encontradas') + (d.total > itens.length ? ', mostrando ' + itens.length : '') + '.</p>' +
        lista(itens.map(function (p) { return cartaoPauta(p); })) + contratos;
    });
  }

  // ------------------------------------------------------------------ listas paginadas no servidor
  function paginada(alvo, rota, params, desenharItem, topo, vazioTxt) {
    var tela = estado.tela, pedido = alvo._pedido = (alvo._pedido || 0) + 1;
    var atual = function () { return tela === estado.tela && pedido === alvo._pedido; };
    function url(pg) {
      var q = new URLSearchParams();
      Object.keys(params).forEach(function (k) { if (params[k]) { q.set(k, params[k]); } });
      q.set('limite', '30'); q.set('pagina', pg);
      return rota + '?' + q;
    }
    function pagina(pg) {
      return buscar(url(pg)).then(function (d) {
        if (!atual()) { return; }
        if (pg === 1) {
          alvo.innerHTML = (topo ? topo(d) : '') + (d.items.length ? '<div class="story-list" data-itens></div><div class="more-row" data-mais></div>' : vazio(vazioTxt, 'Mude a busca ou os filtros.'));
          if (!d.items.length) { return; }
        }
        alvo.querySelector('[data-itens]').insertAdjacentHTML('beforeend', d.items.map(desenharItem).join(''));
        pintarFila();
        var mais = alvo.querySelector('[data-mais]');
        mais.innerHTML = '';
        if (pg < d.total_paginas) {
          var b = document.createElement('button');
          b.type = 'button'; b.className = 'button'; b.textContent = 'Mostrar mais';
          b.addEventListener('click', function () {
            b.disabled = true; b.textContent = 'Carregando…';
            pagina(pg + 1).catch(function () { b.disabled = false; b.textContent = 'Não carregou. Tentar de novo'; });
          });
          mais.appendChild(b);
        }
      });
    }
    alvo.innerHTML = esqueleto();
    pagina(1).catch(function (e) { if (atual()) { alvo.innerHTML = erroBox(e); } });
  }
  function ligarFiltros(form, aoMudar) {
    var espera;
    form.addEventListener('submit', function (e) { e.preventDefault(); aoMudar(); });
    form.addEventListener('change', aoMudar);
    form.addEventListener('input', function (e) {
      if (e.target.type === 'search') { clearTimeout(espera); espera = setTimeout(aoMudar, 450); }
    });
    var antes = null;
    function se() {
      var v = Object.fromEntries(new FormData(form)), t = JSON.stringify(v);
      if (t !== antes) { antes = t; return v; }
      return null;
    }
    return se;
  }

  // ------------------------------------------------------------------ Contratos
  function abas(atual) {
    return '<nav class="tabs" aria-label="Contratos e contas">' + [['contratos', 'Contratos'], ['estatisticas', 'Estatísticas'], ['transparencia', 'Receitas e despesas'], ['pagamentos', 'Contrato × pagamento'], ['dispensas', 'Dispensas']].map(function (a) {
      return '<a href="#' + a[0] + '"' + (a[0] === atual ? ' class="active" aria-current="page"' : '') + '>' + a[1] + '</a>';
    }).join('') + '</nav>';
  }
  var ORGAOS = [['', 'Todos os órgãos'], ['PMI', 'Prefeitura'], ['CMI', 'Câmara'], ['FMS', 'Fundo de Saúde'], ['FME', 'Fundo de Educação']];
  var TEMAS = ['Alimentação', 'Obras e engenharia', 'Educação e merenda', 'Imóveis alugados e comprados', 'Advocacia e assessoria jurídica', 'Saúde e remédios', 'Limpeza e lixo', 'Veículos e transporte', 'Combustível', 'Tecnologia e sistemas', 'Shows e eventos', 'Publicidade, TV e rádio', 'Vigilância e segurança', 'Consultoria e treinamento', 'Outros serviços e fornecimentos'];
  function telaContratos(q) {
    view.innerHTML = cabecalho('PNCP · contratos públicos', 'Contratos', 'Publicados no Portal Nacional de Contratações Públicas.') + abas('contratos') +
      '<form class="toolbar" id="c-form"><input class="search-inline" type="search" name="q" value="' + esc(q) + '" aria-label="Buscar contratos" placeholder="Fornecedor, objeto ou processo">' +
      '<select name="ano" aria-label="Ano">' + opcoes([['', 'Todos os anos'], ['2026', '2026'], ['2025', '2025'], ['2024', '2024']]) + '</select>' +
      '<select name="orgao" aria-label="Órgão">' + opcoes(ORGAOS) + '</select>' +
      '<select name="categoria" aria-label="Tema">' + opcoes([['', 'Todos os temas']].concat(TEMAS.map(function (t) { return [t, t]; }))) + '</select>' +
      '<select name="ordem" aria-label="Ordem">' + opcoes([['recentes', 'Mais recentes'], ['maior_valor', 'Maior valor'], ['menor_valor', 'Menor valor']]) + '</select>' +
      '<select name="ignorados" aria-label="Situação">' + opcoes([['', 'Dentro das contas'], ['only', 'Duplicados, fora das contas']]) + '</select></form><div id="c-lista"></div>';
    var ler = ligarFiltros(document.getElementById('c-form'), carregar);
    function carregar() {
      var f = ler();
      if (!f) { return; }
      paginada(document.getElementById('c-lista'), '/api/pncp/contratos', f, cartaoContrato, function (d) {
        return '<p class="section-note" role="status" style="margin-bottom:12px">' + plural(d.total, 'contrato', 'contratos') + '. <a href="/api/pncp/export/csv?' + esc(new URLSearchParams(f)) + '">Baixar planilha</a></p>';
      }, 'Nenhum contrato encontrado');
    }
    carregar();
  }
  function telaEstatisticas() {
    view.innerHTML = cabecalho('PNCP · contratos públicos', 'Estatísticas', 'Temas, secretarias e contratos que pedem conferência.') + abas('estatisticas') +
      '<form class="toolbar" id="e-form"><select name="ano" aria-label="Ano">' + opcoes([['', '2024 a 2026'], ['2026', '2026'], ['2025', '2025'], ['2024', '2024']]) + '</select><select name="orgao" aria-label="Órgão">' + opcoes(ORGAOS) + '</select></form><div id="e-corpo"></div>';
    var alvo = document.getElementById('e-corpo'), ler = ligarFiltros(document.getElementById('e-form'), carregar);
    function carregar() {
      var f = ler();
      if (!f) { return; }
      alvo.innerHTML = esqueleto();
      var texto = JSON.stringify(f);
      preencher(alvo, buscar('/api/pncp/estatisticas?' + new URLSearchParams(f)), function (d) {
        // Resposta de um filtro antigo que chegou depois: mantém o que já está na tela.
        if (texto !== JSON.stringify(Object.fromEntries(new FormData(document.getElementById('e-form'))))) { return alvo.innerHTML; }
        var g = d.resumo_geral || {}, al = d.alertas_auditoria || {}, em = al.emergenciais_ou_dispensas || {}, ve = al.vencendo_em_60d || {}, at = al.possiveis_erros_outliers || [], rep = al.possiveis_duplicidades || [];
        if (!g.total_contratos) { return vazio('Nenhum contrato nesse recorte', 'Mude o ano ou o órgão.'); }
        return '<div class="kpis">' + numero('Total contratado', dinheiroCurto(g.valor_total_global), plural(g.total_contratos, 'contrato', 'contratos'), dinheiro(g.valor_total_global)) +
          numero('Valor do meio', dinheiroCurto(g.valor_mediano), 'metade dos contratos custa menos', dinheiro(g.valor_mediano)) +
          numero('Fornecedores', Number(g.fornecedores_unicos).toLocaleString('pt-BR'), 'os 5 maiores somam ' + pct(g.concentracao_top5_pct)) +
          numero('Vencem em 60 dias', Number(g.contratos_vencendo_60d).toLocaleString('pt-BR'), dinheiroCurto(ve.valor_total), dinheiro(ve.valor_total)) + '</div>' +
          bloco('Por tema', barras((d.por_categoria || []).filter(function (c) { return c.contratos; }).map(function (c) { return { nome: c.categoria, valor: c.valor_total, pct: c.participacao_pct, nota: plural(c.contratos, 'contrato', 'contratos') + ' · ' + pct(c.participacao_pct) + ' do valor' }; }))) +
          bloco('Secretarias que mais contratam', barras((d.por_secretaria || []).slice(0, 10).map(function (s) { return { nome: s.unidade_nome || s.orgao_sigla, valor: s.valor_total, pct: s.participacao_pct, nota: plural(s.contratos, 'contrato', 'contratos') + ' · ' + pct(s.participacao_pct) + ' do valor' }; }))) +
          bloco('Valores para conferir', at.length ? lista(at.map(cartaoContrato)) : vazio('Nenhum valor fora do padrão', 'Nada passou dos limites de conferência nesse recorte.'), 'Pessoa física acima de R$ 500 mil ou qualquer contrato acima de R$ 25 milhões. Pode ser erro de digitação no PNCP.') +
          (rep.length ? bloco('Valores repetidos', '<ul class="bars">' + rep.map(function (r) { return '<li><div class="row"><span>' + esc(r.fornecedor_nome) + '</span><strong>' + esc(dinheiro(r.valor_global)) + '</strong></div><small>' + esc(r.qtd) + ' contratos com o mesmo valor em ' + esc(r.ano_contrato) + '</small></li>'; }).join('') + '</ul>', 'Mesmo fornecedor e mesmo valor no ano. Pode ser duplicidade de cadastro ou contratos distintos.') : '') +
          bloco('Emergenciais e dispensas', (em.items || []).length ? lista(em.items.map(cartaoContrato)) : vazio('Nenhum nesse recorte', 'O texto do contrato não cita emergência nem dispensa.'), plural(em.total_contratos || 0, 'contrato', 'contratos') + ', ' + dinheiro(em.valor_total || 0) + '.') +
          bloco('Maiores contratos', lista((d.top_maiores_contratos || []).slice(0, 10).map(cartaoContrato)));
      });
    }
    carregar();
  }

  // ------------------------------------------------------------------ Transparência
  var ANOS_TR = [['2026', '2026 (em curso)'], ['2025', '2025'], ['', '2025 e 2026']];
  function avisoCobertura(c) {
    if (!c) { return ''; }
    return '<p class="notice">' + (c.conclusiva ? 'Não localizado não significa irregular: pode faltar publicação, estar em outro processo ou em outro ano.' : 'Consulta inconclusiva: ' + esc(c.motivo || 'a base do PNCP não está completa') + '. Não dá para afirmar que falta contrato.') + '</p>';
  }
  function telaTransparencia() {
    view.innerHTML = cabecalho('Portal da transparência × PNCP', 'Receitas e despesas', 'Quanto entrou, quanto foi pago e o que pede conferência.') + abas('transparencia') +
      '<form class="toolbar" id="t-form"><select name="ano" aria-label="Ano">' + opcoes(ANOS_TR, estado.ano) + '</select></form><div id="t-corpo"></div>';
    var alvo = document.getElementById('t-corpo'), form = document.getElementById('t-form'), ler = ligarFiltros(form, carregar);
    function carregar() {
      var f = ler();
      if (!f) { return; }
      estado.ano = f.ano;
      alvo.innerHTML = '<p class="section-note" style="margin-bottom:12px">O primeiro carregamento pode levar alguns segundos.</p>' + esqueleto();
      preencher(alvo, buscar('/api/transparencia/resumo' + (f.ano ? '?ano=' + f.ano : '')), function (d) {
        if (form.elements.ano.value !== f.ano) { return alvo.innerHTML; }
        var r = d.receitas || {}, p = d.despesas || {}, c = d.contratos_comparativo || {}, di = d.dispensas_resumo || {}, pt = (d.pontos_apuracao || {}).items || [];
        return '<div class="kpis">' + numero('Receita líquida', dinheiroCurto(r.arrecadado_liquido), pct(r.pct_realizado) + ' do previsto', dinheiro(r.arrecadado_liquido)) +
          numero('Despesa paga', dinheiroCurto(p.pago), pct(p.pct_execucao_pago) + ' do orçamento', dinheiro(p.pago)) +
          numero('Contratado no PNCP', dinheiroCurto(c.pncp_valor_total), 'portal da cidade: ' + dinheiroCurto(c.fiorilli_valor_total), dinheiro(c.pncp_valor_total)) +
          numero('Contratação direta', dinheiroCurto(di.diretas_valor), plural(di.diretas_qtd || 0, 'dispensa ou inexigibilidade', 'dispensas e inexigibilidades'), dinheiro(di.diretas_valor)) + '</div>' +
          avisoCobertura((d.pncp_meta || {}).cobertura_avaliada) +
          bloco('Pontos de apuração', pt.length ? '<ul class="bars">' + pt.map(function (i) {
            return '<li><div class="row"><span>' + esc(i.descricao) + '</span><strong>' + (i.qtd === undefined || i.qtd === null ? '' : esc(plural(i.qtd, 'caso', 'casos'))) + '</strong></div><small>' + esc([i.conclusivo === false ? 'Inconclusivo' : 'Para conferir', i.limitacao, i.fonte].filter(Boolean).join(' · ')) + '</small></li>';
          }).join('') + '</ul><a class="text-link" href="#pagamentos">Ver fornecedor por fornecedor →</a>' : vazio('Nenhum ponto nesse recorte', 'Mude o ano para comparar.')) +
          bloco('Pago por órgão', barras((p.por_orgao || []).filter(function (o) { return o.dotacao_atualizada || o.pago; }).slice(0, 15).map(function (o) { return { nome: o.orgao_nome, valor: o.pago, pct: o.pct_pago_dotacao, nota: pct(o.pct_pago_dotacao) + ' de ' + dinheiroCurto(o.dotacao_atualizada) + ' autorizados · reservado (empenhado) ' + dinheiroCurto(o.empenhado) }; }))) +
          bloco('De onde veio a receita', barras((r.composicao || []).map(function (o) { return { nome: o.nome, valor: o.arrecadado_total, pct: Math.abs(o.participacao_pct || 0), nota: 'previsto ' + dinheiroCurto(o.previsao_atualizada) }; }))) +
          bloco('Ano a ano', '<ul class="bars">' + (d.comparativo_anual || []).map(function (a) { return '<li><div class="row"><strong>' + esc(a.ano) + '</strong></div><dl class="facts"><div><dt>Receita</dt><dd>' + esc(dinheiroCurto(a.receita_arrecadada)) + '</dd></div><div><dt>Pago</dt><dd>' + esc(dinheiroCurto(a.despesa_paga)) + '</dd></div><div><dt>PNCP</dt><dd>' + esc(dinheiroCurto(a.pncp_valor)) + '</dd></div></dl></li>'; }).join('') + '</ul>', (d.comparabilidade || {}).motivo) +
          '<p class="muted">Portal da transparência atualizado em ' + esc(diaHora((d.meta || {}).ultima_atualizacao)) + '. PNCP em ' + esc(diaHora((d.pncp_meta || {}).ultima_atualizacao)) + '.</p>';
      });
    }
    carregar();
  }
  var SINAIS = [['TODOS', 'Todos os sinais'], ['ALERTAS', 'Só o que pede conferência'], ['PAGO_ACIMA_PNCP', 'Pago acima do PNCP'], ['PAGO_SEM_PNCP', 'Pago, contrato não localizado'], ['DIVERGENCIA_VALOR', 'Divergência de valor'], ['CONCILIADO', 'Conciliados'], ['FOLHA_OU_REPASSE_PUBLICO', 'Folha e repasses'], ['PAGO_CONTRATO_ANTERIOR', 'Contrato de ano anterior']];
  function telaPagamentos() {
    view.innerHTML = cabecalho('Portal da transparência × PNCP', 'Contrato × pagamento', 'O que cada fornecedor contratou e o que recebeu.') + abas('pagamentos') +
      '<form class="toolbar" id="p-form"><input class="search-inline" type="search" name="q" aria-label="Buscar fornecedor" placeholder="Fornecedor ou documento"><select name="ano" aria-label="Ano">' + opcoes(ANOS_TR, estado.ano) + '</select><select name="alerta" aria-label="Sinal">' + opcoes(SINAIS, 'ALERTAS') + '</select>' +
      '<select name="ordem" aria-label="Ordem">' + opcoes([['pago_desc', 'Maior valor pago'], ['pncp_desc', 'Maior contrato'], ['divergencia_desc', 'Maior diferença']]) + '</select></form><div id="p-lista"></div>';
    var ler = ligarFiltros(document.getElementById('p-form'), carregar);
    function carregar() {
      var f = ler();
      if (!f) { return; }
      estado.ano = f.ano;
      paginada(document.getElementById('p-lista'), '/api/transparencia/cruzamento', f, function (i) {
        var bom = i.alerta_codigo === 'CONCILIADO', neutro = /FOLHA|SEM_ALERTA|SEM_PAGAMENTO/.test(i.alerta_codigo);
        return '<article class="story-card" style="grid-template-columns:1fr"><div class="story-main"><div class="story-meta">' + selo(i.alerta_label, bom ? 'confirmed' : neutro ? '' : 'attention') + (i.alerta_conclusivo === false ? selo('Inconclusivo') : '') + '</div>' +
          '<h3 class="story-title">' + esc(i.fornecedor_nome) + '</h3><dl class="facts"><div><dt>Contratado no PNCP</dt><dd>' + esc(dinheiro(i.pncp_valor)) + '</dd></div><div><dt>Contratos no portal</dt><dd>' + esc(dinheiro(i.fiorilli_valor)) + '</dd></div><div><dt>Pago</dt><dd>' + esc(dinheiro(i.pago)) + '</dd></div></dl>' +
          '<p class="section-note" style="margin-top:9px">' + esc([i.classificacao_vinculo_label, i.alerta_observacao].filter(Boolean).join(' · ')) + '</p></div></article>';
      }, function (d) { return avisoCobertura(d.cobertura_pncp) + '<p class="section-note" role="status" style="margin-bottom:12px">' + plural(d.total, 'fornecedor', 'fornecedores') + '.</p>'; }, 'Nenhum fornecedor nesse filtro');
    }
    carregar();
  }
  function telaDispensas() {
    view.innerHTML = cabecalho('Portal da transparência × PNCP', 'Dispensas', 'Dispensas e inexigibilidades, com a situação no PNCP.') + abas('dispensas') +
      '<form class="toolbar" id="d-form"><input class="search-inline" type="search" name="q" aria-label="Buscar" placeholder="Fornecedor ou objeto"><select name="ano" aria-label="Ano">' + opcoes(ANOS_TR, estado.ano) + '</select><select name="status_pncp" aria-label="Situação no PNCP">' +
      opcoes([['', 'Todas as situações'], ['AUSENTE_PNCP', 'Não localizado no PNCP'], ['FORNECEDOR_NO_PNCP', 'Fornecedor em outro processo'], ['CONCILIADO', 'Conciliado']]) + '</select></form><div id="d-lista"></div>';
    var ler = ligarFiltros(document.getElementById('d-form'), carregar);
    function carregar() {
      var f = ler();
      if (!f) { return; }
      estado.ano = f.ano;
      paginada(document.getElementById('d-lista'), '/api/transparencia/dispensas', f, function (i) {
        return '<article class="story-card contract-card"><div class="story-main"><div class="story-meta">' + selo(i.tipo_contratacao) + selo(i.status_pncp_label, i.status_pncp === 'CONCILIADO' ? 'confirmed' : 'attention') + '<span class="section-count">' + esc(dia(i.data_assinatura)) + '</span></div>' +
          '<h3 class="story-title">' + esc(i.fornecedor_nome) + '</h3><p class="story-summary">' + esc(i.objeto) + '</p><div class="story-source">' + esc(i.secretaria_gestora || i.entidade) + '<br>' + esc(i.motivo_pncp) + '</div></div><div><div class="contract-value">' + esc(dinheiro(i.valor_efetivo)) + '</div>' + linkExterno(i.pncp_match_url, 'Abrir no PNCP ↗') + '</div></article>';
      }, function (d) {
        return avisoCobertura(d.cobertura_pncp) + '<p class="section-note" role="status" style="margin-bottom:12px">' + plural(d.total, 'contratação', 'contratações') + ', ' + esc(dinheiro(d.valor_filtrado)) + '.' + (d.remanescentes_omitidos_qtd ? ' ' + plural(d.remanescentes_omitidos_qtd, 'contrato de ano anterior ficou', 'contratos de anos anteriores ficaram') + ' de fora.' : '') + '</p>';
      }, 'Nenhuma contratação nesse filtro');
    }
    carregar();
  }

  // ------------------------------------------------------------------ Mais
  function telaMais() {
    var cartoes = [['atualizar', 'Atualizar dados', 'Buscar agora matérias, contratos e contas da prefeitura.'], ['pendencias', 'Pendências de apuração', 'O que ainda falta confirmar em cada pauta.'], ['alertas', 'Alertas', 'Pautas críticas ou para hoje, dos últimos 3 dias.'], ['clipping', 'Clipping diário', 'As pautas do dia em texto, para leitura.'], ['fontes', 'Fontes monitoradas', 'O que está funcionando e o que falhou.'],
      ['estatisticas', 'Estatísticas do PNCP', 'Temas, secretarias e valores para conferir.'], ['transparencia', 'Transparência', 'Receitas, despesas, pagamentos e dispensas.'], ['rio', 'Rio Tocantins', 'Situação da medição e pautas de chuva.']];
    view.innerHTML = cabecalho('Ferramentas', 'Mais', 'Fontes, apuração e recursos de apoio.') + '<div class="more-grid">' + cartoes.map(function (c) {
      return '<a class="more-card" style="color:inherit" href="#' + c[0] + '"><strong>' + c[1] + '</strong><span>' + c[2] + '</span></a>';
    }).join('') + '<button type="button" class="more-card" data-acao="avisos"><strong>Avisos no celular</strong><span id="avisos-estado">Receber notificação quando chegar matéria ou contrato.</span></button><button type="button" class="more-card" data-acao="tema"><strong>Trocar tema</strong><span>Alternar entre claro e escuro.</span></button></div>' +
      '<div class="section-divider"></div><p class="preview-note"><a href="/api/export/csv">Baixar as matérias em planilha</a> · <a href="' + PAINEL_ANTIGO + '">Abrir o painel antigo</a></p>';
    rotuloAvisos();
  }
  // radar_push.js cuida da permissão e da inscrição; aqui fica só o botão.
  function rotuloAvisos() {
    var e = document.getElementById('avisos-estado');
    if (e && window.radarPush && window.radarPush.estado()) { e.textContent = window.radarPush.estado() + '.'; }
  }
  var ROTULO_TAREFA = { rodando: 'Atualizando agora', na_fila: 'Na fila', erro: 'Falhou' };
  function telaAtualizar() {
    view.innerHTML = cabecalho('Coleta', 'Atualizar dados', 'O Radar já atualiza sozinho. Use o botão quando não quiser esperar.', '<button type="button" class="button primary" data-acao="atualizar-tudo">Atualizar agora</button>') + '<div id="z-corpo">' + esqueleto() + '</div>';
    desenharTarefas();
  }
  function desenharTarefas() {
    var alvo = document.getElementById('z-corpo'), tela = estado.tela;
    if (!alvo) { return; }
    esquecer(/^\/api\/auto-atualizar/);
    preencher(alvo, buscar('/api/auto-atualizar'), function (d) {
      var t = d.tarefas || {};
      if (d.em_andamento) { setTimeout(function () { if (tela === estado.tela) { desenharTarefas(); } }, 8000); }
      return lista(Object.keys(t).map(function (k) {
        var i = t[k], ruim = i.ultima_conclusao && i.ok === false;
        return '<article class="story-card"><div class="story-main"><div class="story-meta">' + selo(ROTULO_TAREFA[i.situacao] || (ruim ? 'Falhou' : i.ultima_conclusao ? 'Em dia' : 'Aguardando'), i.situacao === 'rodando' || i.situacao === 'na_fila' ? 'attention' : ruim || i.situacao === 'erro' ? 'urgent' : i.ultima_conclusao ? 'confirmed' : '') + '</div><h3 class="story-title">' + esc(i.rotulo || k) + '</h3><p class="story-summary">' +
          (i.ultima_conclusao ? 'Última vez: ' + esc(diaHora(i.ultima_conclusao)) + '.' : 'Ainda não rodou desde que o servidor ligou.') + (ruim && i.erro ? ' ' + esc(i.erro) : '') + '</p></div></article>';
      }));
    });
  }
  function telaFontes() {
    view.innerHTML = cabecalho('Coleta', 'Fontes monitoradas', 'As que pedem atenção vêm primeiro.') +
      '<details class="group" id="f-nova"><summary>Cadastrar uma fonte</summary><form id="fonte-form" class="stack-form"><label>Nome<input name="nome" maxlength="120" required></label><label>Endereço (link)<input name="url" type="url" maxlength="500" placeholder="https://" required></label>' +
      '<label>Prioridade<select name="prioridade">' + opcoes([['Alta', 'Alta'], ['Média', 'Média'], ['Baixa', 'Baixa']], 'Média') + '</select></label><button class="button primary">Cadastrar</button></form></details><div id="f-lista">' + esqueleto() + '</div>';
    preencher(document.getElementById('f-lista'), buscar('/api/fontes'), function (fontes) {
      return fontes.length ? lista(fontes.map(function (f) {
        var s = f.status_real || {};
        return '<article class="story-card"><div class="story-main"><div class="story-meta">' + selo(s.rotulo, s.estado === 'ok' ? 'confirmed' : s.estado === 'falhando' ? 'urgent' : 'attention') + selo(f.tipo) + '</div><h3 class="story-title">' + esc(f.nome) + '</h3>' +
          '<p class="story-summary">' + esc(s.detalhe) + '</p>' + (s.estado !== 'ok' && f.proxima_acao_recomendada ? '<div class="story-source">O que fazer: ' + esc(f.proxima_acao_recomendada) + '</div>' : '') + '</div><div class="story-actions">' + linkExterno(f.url, 'Abrir ↗', 'small-action') + '</div></article>';
      })) : vazio('Nenhuma fonte cadastrada', 'Use “Cadastrar uma fonte” acima.');
    });
  }
  function telaPendencias() {
    view.innerHTML = cabecalho('Apuração', 'Pendências', 'O que falta confirmar nas pautas ativas dos últimos 7 dias.') + '<div id="q-lista">' + esqueleto() + '</div>';
    preencher(document.getElementById('q-lista'), pautas(), function (todas) {
      var itens = todas.filter(function (p) { var i = idadeDias(p.data_publicacao || p.data_hora_coleta); return i !== null && i <= 7 && ((p.triagem || {}).falta_confirmar || []).length; })
        .sort(function (a, b) { return b.triagem.relevancia - a.triagem.relevancia; });
      if (!itens.length) { return vazio('Nenhuma pendência', 'As pautas ativas dos últimos 7 dias não têm pendência registrada.'); }
      return '<p class="section-note" style="margin-bottom:12px">' + plural(itens.length, 'pauta', 'pautas') + (itens.length > 30 ? '. Mostrando as 30 mais relevantes.' : ', das mais relevantes para as menos.') + '</p>' + lista(itens.slice(0, 30).map(function (p) {
        return '<article class="story-card" data-cartao="' + esc(p.id_pauta) + '"><div class="story-main"><div class="story-meta">' + seloVerificacao(p) + '<span class="section-count">' + esc(quando(p)) + '</span></div><h3 class="story-title"><button type="button" data-pauta="' + esc(p.id_pauta) + '">' + esc(p.titulo_jornalistico) + '</button></h3><ul style="margin:0;padding-left:18px">' +
          p.triagem.falta_confirmar.map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('') + '</ul></div><div class="story-actions"><button type="button" class="small-action primary" data-pauta="' + esc(p.id_pauta) + '">Dossiê</button></div>' + botoesTriagem(p) + '</article>';
      }));
    });
  }
  function emAlerta(p) { var i = idadeDias(p.data_publicacao || p.data_hora_coleta); return urgente(p) && i !== null && i <= 3; }
  function telaAlertas() {
    view.innerHTML = cabecalho('Atenção', 'Alertas', 'Pautas críticas ou para hoje, dos últimos 3 dias.') + '<div id="a-lista">' + esqueleto() + '</div>';
    preencher(document.getElementById('a-lista'), pautas(), function (todas) {
      var itens = todas.filter(emAlerta);
      return itens.length ? lista(agrupar(itens).map(function (g) { return cartaoPauta(g.p, { grupo: g.grupo }); })) : vazio('Nenhum alerta agora', 'Nada crítico ou para hoje nos últimos 3 dias.');
    });
  }
  function telaRio() {
    view.innerHTML = cabecalho('Defesa civil', 'Rio Tocantins', 'Medição oficial e pautas de chuva.') + '<div id="r-corpo">' + esqueleto() + '</div>';
    preencher(document.getElementById('r-corpo'), buscar('/api/telemetria'), function (d) {
      return '<p class="notice">' + esc(d.status) + '<br>' + esc(d.nota_transparencia) + '</p><div class="button-row">' + linkExterno(d.url_oficial, 'Medição oficial (SNIRH) ↗', 'button') + ' ' + linkExterno(d.url_defesa_civil, 'Defesa Civil ↗', 'button') + '</div>' +
        bloco('Pautas de chuva e rio', (d.alertas_locais || []).length ? '<ul class="bars">' + d.alertas_locais.map(function (a) { return '<li><div>' + esc(a.titulo_jornalistico) + '</div><small>' + esc(dia(a.data_publicacao)) + '</small> ' + linkExterno(a.url_original, 'Abrir ↗') + '</li>'; }).join('') + '</ul>' : vazio('Nenhuma pauta sobre o assunto', 'Quando houver, aparece aqui.'));
    });
  }

  // Markdown do clipping: só o que o relatório usa. Tudo é escapado antes de virar HTML.
  function linhaMd(t) {
    return esc(t).replace(/\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/(^|\s)_(.+?)_(?=\s|$)/g, '$1<em>$2</em>');
  }
  function clippingHtml(md) {
    var html = '', aberto = false;
    function fechar() { if (aberto) { html += '</div></details>'; aberto = false; } }
    md.split(/\r?\n/).forEach(function (l) {
      var t = l.trim();
      if (!t || /^-{3,}$/.test(t) || /^# /.test(t)) { return; }
      if (/^## /.test(t)) { fechar(); html += '<h2>' + linhaMd(t.slice(3)) + '</h2>'; return; }
      if (/^### /.test(t)) { fechar(); html += '<details><summary>' + linhaMd(t.slice(4)) + '</summary><div>'; aberto = true; return; }
      html += '<p>' + linhaMd(t.replace(/^>\s*/, '').replace(/^(-|\d+\.)\s+/, '')) + '</p>';
    });
    fechar();
    return html;
  }
  function telaClipping() {
    view.innerHTML = cabecalho('Leitura', 'Clipping diário', 'Toque numa pauta para abrir os detalhes.') + '<div id="k-corpo" class="clip">' + esqueleto() + '</div>';
    preencher(document.getElementById('k-corpo'), buscar('/api/clipping', 'texto'), clippingHtml);
  }

  // ------------------------------------------------------------------ dossiês
  function parte(t, corpo) { return corpo ? '<div class="detail-block"><h3>' + esc(t) + '</h3>' + corpo + '</div>' : ''; }
  function paragrafo(t) { return t ? '<p>' + esc(t) + '</p>' : ''; }
  function abrirDetalhe(html) {
    document.getElementById('detail-content').innerHTML = html;
    if (!detalhe.open) {
      detalhe.showModal();
      // O botão voltar do celular fecha o dossiê em vez de sair da tela.
      history.pushState({ detalhe: true }, '');
    }
    detalhe.scrollTop = 0;
  }
  var fechando = false;  // history.back() só fecha no próximo evento
  function fecharDetalhe() { if (detalhe.open && !fechando) { fechando = true; history.back(); } }
  function dossiePauta(p) {
    var t = p.triagem || {}, foto = urlSegura(p.imagem_capa), falta = t.falta_confirmar || [];
    abrirDetalhe('<div class="eyebrow">' + esc(t.tema_rotulo || p.categoria || 'Pauta') + '</div><h1>' + esc(p.titulo_jornalistico) + '</h1><div class="story-meta">' +
      selo(t.urgencia_rotulo, urgente(p) ? 'urgent' : '') + seloVerificacao(p) + (t.relevancia_faixa ? selo('Relevância ' + t.relevancia_faixa.toLowerCase() + ', ' + t.relevancia, t.relevancia_faixa === 'Alta' ? 'high' : '') : '') + (p.arquivada ? selo(motivoSaida(p)) : '') + '</div>' + botoesTriagem(p) +
      '<p>' + linkExterno(p.url_original, 'Abrir matéria original ↗', 'button primary') + '</p>' +
      (foto ? '<img class="detail-photo" src="' + esc(foto) + '" alt="" referrerpolicy="no-referrer">' : '') +
      parte('Resumo', paragrafo(resumoUtil(p))) +
      parte('O que falta confirmar', (falta.length ? '<ul>' + falta.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>' : '') + paragrafo(p.informacoes_pendentes)) +
      parte('Próxima ação', paragrafo(p.proxima_acao_recomendada)) +
      parte('Fonte e local', paragrafo([p.fonte_principal, p.escopo || p.municipio, p.bairros_locais_instituicoes].filter(function (x, i, a) { return x && a.indexOf(x) === i; }).join(' · '))) +
      parte('Datas', paragrafo('Publicação: ' + (dia(p.data_publicacao) || 'não informada') + '. Fato: ' + (dia(t.data_fato) || 'não aparece no texto') + '.')) +
      parte('Evidências', paragrafo(p.evidencias_verificadas)) + parte('Ângulo sugerido', paragrafo(p.angulo_jornalistico)) + parte('Por que importa para Imperatriz', paragrafo(p.por_que_importa_para_imperatriz)) +
      '<div class="detail-block"><button type="button" class="button" data-acao="rascunho" data-id="' + esc(p.id_pauta) + '">Rascunho de matéria</button></div>');
    pintarFila();
    var img = detalhe.querySelector('.detail-photo');
    if (img) { img.addEventListener('error', function () { img.remove(); }); }
  }
  function telaRascunho(id) {
    return buscar('/api/pautas/rascunho?id=' + encodeURIComponent(id)).then(function (d) {
      abrirDetalhe('<div class="eyebrow">Rascunho de matéria</div><h1>' + esc(d.titulo) + '</h1><p class="notice">Montado só com o que o Radar já tem. Confira tudo antes de publicar.</p>' +
        '<textarea id="rascunho-texto" class="draft" aria-label="Texto do rascunho">' + esc(d.texto) + '</textarea><p><button type="button" class="button primary" data-acao="copiar-rascunho">Copiar texto</button></p>');
    });
  }
  function editarContrato(c) {
    var id = esc(c.numero_controle_pncp), auto = c.tema_automatico || c.categoria_tematica;
    abrirDetalhe('<div class="eyebrow">Editar contrato</div><h1>' + esc(c.fornecedor_nome) + '</h1><p class="story-summary">' + esc(c.objeto) + '</p>' +
      '<form id="contrato-form" class="stack-form" data-id="' + id + '"><label>Tema<select name="categoria">' + opcoes([['', 'Automático: ' + auto]].concat(TEMAS.map(function (t) { return [t, t]; })), c.tema_corrigido ? c.categoria_tematica : '') + '</select></label>' +
      '<label>Valor em reais<input name="valor" inputmode="decimal" autocomplete="off" value="' + esc(valorCampo(c)) + '"></label>' +
      '<label>Motivo da correção do valor<input name="justificativa" maxlength="500" value="' + esc(c.justificativa_retificacao) + '" placeholder="Ex.: conferido no contrato assinado"></label>' +
      '<button class="button primary">Salvar</button></form>' +
      (c.retificado ? '<div class="detail-block"><p>No PNCP consta ' + esc(dinheiro(c.valor_original_pncp)) + '.</p><p><button type="button" class="button" data-acao="valor-original" data-id="' + id + '">Voltar ao valor do PNCP</button></p></div>' : '') +
      '<div class="detail-block"><h3>Contrato duplicado?</h3><p>' + (c.ignorado ? 'Este contrato está fora das listas e das somas.' : 'Ele sai das listas e das somas, mas não é apagado.') + '</p><p><button type="button" class="button" data-acao="' + (c.ignorado ? 'contrato-volta' : 'contrato-duplicado') + '" data-id="' + id + '">' + (c.ignorado ? 'Devolver às contas' : 'É duplicado, tirar das contas') + '</button></p></div>');
  }
  function valorCampo(c) { return Number(c.valor_global || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  // O servidor devolve o contrato já corrigido: troca nos cartões e descarta somas e listas antigas.
  function contratoMudou(c) {
    estado.contratos[c.numero_controle_pncp] = c;
    esquecer(/^\/api\/(pncp|transparencia)/);
    document.querySelectorAll('[data-cartao-contrato="' + CSS.escape(c.numero_controle_pncp) + '"]').forEach(function (e) { e.outerHTML = cartaoContrato(c); });
    return c;
  }
  function salvarContrato(form) {
    var c = estado.contratos[form.dataset.id], v = Object.fromEntries(new FormData(form)), passo = Promise.resolve(), mudou = false, ctrl = c.numero_controle_pncp;
    if (v.categoria !== (c.tema_corrigido ? c.categoria_tematica : '')) {
      mudou = true;
      passo = passo.then(function () { return gravar('/api/pncp/tema', { numero_controle_pncp: ctrl, categoria: v.categoria }); }).then(function (r) { contratoMudou(r.contrato); });
    }
    if (v.valor.trim() !== valorCampo(c) || (c.retificado && v.justificativa.trim() !== c.justificativa_retificacao)) {
      mudou = true;
      passo = passo.then(function () { return gravar('/api/pncp/retificar', { numero_controle_pncp: ctrl, valor_corrigido: v.valor, justificativa: v.justificativa }); }).then(function (r) { contratoMudou(r.contrato); });
    }
    if (!mudou) { avisar('Nada mudou neste contrato.'); return Promise.resolve(); }
    return passo.then(function () { dossieContrato(estado.contratos[ctrl]); avisar('Contrato corrigido.'); });
  }
  function duplicado(id, volta) {
    return gravar('/api/pncp/ignorar', volta ? { numero_controle_pncp: id, restaurar: true } : { numero_controle_pncp: id }).then(function (r) {
      contratoMudou(r.contrato);
      fecharDetalhe();
      avisar(volta ? 'O contrato voltou para as contas.' : 'Contrato fora das contas.', volta ? null : function () { duplicado(id, true).catch(falhou); });
    });
  }
  function dossieContrato(c) {
    abrirDetalhe('<div class="eyebrow">' + esc(c.categoria_tematica || 'Contrato') + '</div><h1>' + esc(c.fornecedor_nome) + '</h1><p class="contract-value">' + esc(dinheiro(c.valor_global)) + '</p>' +
      (c.retificado ? '<p class="notice">Valor corrigido pela redação. No PNCP consta ' + esc(dinheiro(c.valor_original_pncp)) + '. ' + esc(c.justificativa_retificacao) + '</p>' : '') +
      '<div class="button-row">' + linkExterno(c.url_pncp, 'Abrir no PNCP ↗', 'button primary') + '<button type="button" class="button" data-acao="editar-contrato" data-id="' + esc(c.numero_controle_pncp) + '">Editar contrato</button></div>' + parte('Objeto', paragrafo(c.objeto)) + parte('Órgão', paragrafo([c.orgao_nome, c.unidade_nome].filter(Boolean).join(' · '))) +
      parte('Identificação', paragrafo('Documento do fornecedor: ' + (c.fornecedor_cnpj || 'não informado') + '\nContrato: ' + (c.numero_contrato || 'não informado') + '\nProcesso: ' + (c.processo || 'não informado') + '\nControle PNCP: ' + c.numero_controle_pncp)) +
      parte('Datas', paragrafo('Assinatura: ' + (dia(c.data_assinatura) || 'não informada') + '\nPublicação: ' + (dia(c.data_publicacao) || 'não informada') + '\nVigência: ' + (dia(c.data_vigencia_inicio) || '?') + ' a ' + (dia(c.data_vigencia_fim) || '?'))));
  }

  // ------------------------------------------------------------------ navegação
  // tela: [desenhar, item do menu que fica aceso]
  var TELAS = {
    hoje: [telaHoje, 'hoje'], materias: [telaMaterias, 'materias'], busca: [telaBusca, 'materias'], apuracao: [telaApuracao, 'materias'], arquivadas: [telaArquivadas, 'materias'], contratos: [telaContratos, 'contratos'], estatisticas: [telaEstatisticas, 'contratos'],
    transparencia: [telaTransparencia, 'contratos'], pagamentos: [telaPagamentos, 'contratos'], dispensas: [telaDispensas, 'contratos'], mais: [telaMais, 'mais'], fontes: [telaFontes, 'mais'],
    pendencias: [telaPendencias, 'mais'], alertas: [telaAlertas, 'mais'], clipping: [telaClipping, 'mais'], rio: [telaRio, 'mais'], atualizar: [telaAtualizar, 'mais']
  };
  // Âncoras dos links antigos e das notificações.
  var APELIDOS = { pautas: 'materias', pncp: 'contratos' };
  function navegar() {
    var partes = location.hash.slice(1).split('/');
    partes[0] = APELIDOS[partes[0]] || partes[0];
    var nome = Object.prototype.hasOwnProperty.call(TELAS, partes[0]) ? partes[0] : 'hoje', arg = '';
    try { arg = decodeURIComponent(partes.slice(1).join('/')); } catch (e) { arg = ''; }
    estado.tela++;
    if (nome !== 'busca') { campoBusca.value = ''; }
    document.querySelectorAll('[data-nav]').forEach(function (a) {
      var on = a.dataset.nav === TELAS[nome][1];
      a.classList.toggle('active', on);
      if (on) { a.setAttribute('aria-current', 'page'); } else { a.removeAttribute('aria-current'); }
    });
    TELAS[nome][0](arg);
    pintarFila();
    var abaAtiva = view.querySelector('.tabs .active');
    if (abaAtiva) { abaAtiva.parentNode.scrollLeft = abaAtiva.offsetLeft - abaAtiva.parentNode.offsetLeft - 16; }
    window.scrollTo(0, 0);
    if (document.activeElement !== campoBusca) { view.focus({ preventScroll: true }); }
  }
  function aplicarTema(t) {
    document.documentElement.dataset.theme = t;
    document.querySelector('meta[name="theme-color"]').content = t === 'dark' ? '#111714' : '#126b62';
  }

  var ACOES = {
    tema: function () { var t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; aplicarTema(t); guardar(TEMA_KEY, t); },
    recarregar: navegar,
    'ja-vi': function () { guardar(VISTO_KEY, new Date().toISOString()); telaHoje(); },
    'mais-materias': function () { estado.limite += POR_VEZ; desenharMaterias(); },
    'fechar-detalhe': fecharDetalhe,
    lida: function (b) { ocupar(b, tirarDaLista(idsDoFato(b.dataset.id), 'Lida')); },
    descartar: function (b) { ocupar(b, tirarDaLista(idsDoFato(b.dataset.id), 'Descartada')); },
    devolver: function (b) { ocupar(b, devolver([b.dataset.id])); },
    'todas-lidas': function (b) {
      if (!b.dataset.armado) { armarTodas(true); return; }
      ocupar(b, tirarDaLista(naTela.slice(), 'Lida'));
    },
    apurar: function (b) {
      var id = b.dataset.id, antes = naFila(id);
      ocupar(b, mudarFila(id, antes ? '' : 'Em apuração').then(function () {
        if (antes) { avisar('Saiu da lista Em apuração.', function () { mudarFila(id, antes.status_apuracao).catch(falhou); }); }
        else { avisar('Entrou na lista Em apuração.', function () { if (detalhe.open) { detalhe.close(); } location.hash = '#apuracao'; }, 'Ver lista'); }
      }));
    },
    rascunho: function (b) { ocupar(b, telaRascunho(b.dataset.id)); },
    'copiar-rascunho': function () {
      var t = document.getElementById('rascunho-texto');
      navigator.clipboard.writeText(t.value).then(function () { avisar('Texto copiado.'); }).catch(function () { t.select(); avisar('Texto selecionado: use Copiar do aparelho.'); });
    },
    'editar-contrato': function (b) { editarContrato(estado.contratos[b.dataset.id]); },
    'valor-original': function (b) {
      ocupar(b, gravar('/api/pncp/retificar', { numero_controle_pncp: b.dataset.id, restaurar: true }).then(function (r) { dossieContrato(contratoMudou(r.contrato)); avisar('Voltou ao valor do PNCP.'); }));
    },
    'contrato-duplicado': function (b) { ocupar(b, duplicado(b.dataset.id, false)); },
    'contrato-volta': function (b) { ocupar(b, duplicado(b.dataset.id, true)); },
    'atualizar-tudo': function (b) {
      ocupar(b, gravar('/api/auto-atualizar', { forcar: true, consultas_adicionais: window.getSavedKeywords() }).then(function (d) {
        avisar(d.desabilitada ? 'A atualização está desligada no servidor.' : 'Atualização começou. Leva alguns minutos e você pode sair desta tela.');
        desenharTarefas();
        if (window.radarAutoAtualizar) { window.radarAutoAtualizar(); }
      }));
    },
    avisos: function () { if (window.radarPush) { window.radarPush.abrir(); } },
    filtrar: function () {
      var form = document.getElementById('filter-form');
      Object.keys(estado.filtros).forEach(function (k) { form.elements[k].value = estado.filtros[k]; });
      filtroDialog.returnValue = '';
      filtroDialog.showModal();
    }
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-acao],[data-pauta],[data-contrato]');
    if (!b) { return; }
    if (b.dataset.acao) { ACOES[b.dataset.acao](b); return; }
    if (b.dataset.pauta && estado.conhecidas[b.dataset.pauta]) { dossiePauta(estado.conhecidas[b.dataset.pauta]); return; }
    if (b.dataset.contrato && estado.contratos[b.dataset.contrato]) { dossieContrato(estado.contratos[b.dataset.contrato]); }
  });
  document.addEventListener('submit', function (e) {
    var f = e.target, botao = f.querySelector('button:not([type])');
    if (f.dataset.fila) {
      e.preventDefault();
      var v = Object.fromEntries(new FormData(f)), status = v.status;
      delete v.status;
      ocupar(botao, mudarFila(f.dataset.fila, status, v).then(function () { avisar('Anotações salvas.'); }));
    } else if (f.id === 'contrato-form') {
      e.preventDefault();
      ocupar(botao, salvarContrato(f));
    } else if (f.id === 'fonte-form') {
      e.preventDefault();
      ocupar(botao, gravar('/api/fontes', Object.fromEntries(new FormData(f))).then(function () {
        esquecer(/^\/api\/(fontes|stats)/);
        telaFontes();
        avisar('Fonte cadastrada. Entra na próxima coleta.');
      }));
    }
  });
  document.addEventListener('change', function (e) {
    var f = e.target.name === 'status' && e.target.closest('[data-fila]');
    if (!f) { return; }
    var id = f.dataset.fila, antes = (estado.fila[id] || {}).status_apuracao, novo = e.target.value;
    e.target.disabled = true;
    mudarFila(id, novo).then(function () {
      desenharFila();
      avisar(novo ? 'Situação: ' + novo + '.' : 'Saiu da lista Em apuração.', function () { mudarFila(id, antes).then(desenharFila).catch(falhou); });
    }).catch(function (erro) { e.target.disabled = false; e.target.value = antes; falhou(erro); });
  });
  filtroDialog.addEventListener('close', function () {
    var form = document.getElementById('filter-form');
    if (filtroDialog.returnValue === 'limpar') { estado.filtros = Object.assign({}, FILTRO_PADRAO); }
    else if (filtroDialog.returnValue === 'aplicar') { estado.filtros = Object.fromEntries(new FormData(form)); }
    else { return; }
    estado.limite = POR_VEZ;
    if (document.getElementById('m-lista')) { desenharMaterias(); }
  });
  detalhe.addEventListener('cancel', function (e) { e.preventDefault(); fecharDetalhe(); });
  detalhe.addEventListener('click', function (e) { if (e.target === detalhe) { fecharDetalhe(); } });
  window.addEventListener('popstate', function () { fechando = false; if (detalhe.open) { detalhe.close(); } });
  window.addEventListener('hashchange', navegar);

  var esperaBusca;
  campoBusca.addEventListener('input', function () {
    clearTimeout(esperaBusca);
    esperaBusca = setTimeout(function () {
      var q = campoBusca.value.trim(), nabusca = location.hash.indexOf('#busca') === 0;
      if (q.length < 3 && !nabusca) { return; }
      var alvo = '#busca/' + encodeURIComponent(q);
      if (nabusca) { history.replaceState(null, '', alvo); navegar(); } else { location.hash = alvo; }
    }, 450);
  });
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); campoBusca.focus(); }
  });

  aplicarTema(lido(TEMA_KEY) || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
  // radar_auto.js pede a atualização ao abrir e chama estas funções quando chega dado novo.
  function chegouDado() {
    esquecer(/^\/api\//);
    estado.saiu = {};
    // Só redesenha se ninguém está lendo, digitando ou com algo aberto.
    if (window.scrollY < 40 && !document.querySelector('dialog[open]') && !/^(INPUT|SELECT|TEXTAREA)$/.test((document.activeElement || {}).tagName || '') && /^#?(hoje|materias|alertas)?$/.test(location.hash)) { navegar(); }
    pautas().then(marcarSino).catch(function () { /* a tela já mostra o erro */ });
  }
  window.loadAllData = chegouDado;
  window.loadPncpSummary = function () { esquecer(/^\/api\/(pncp|transparencia|stats)/); };
  window.loadTransparenciaView = window.loadPncpSummary;
  window.getSavedKeywords = function () {
    try { var k = JSON.parse(lido('radar_itz_keywords') || '[]'); return Array.isArray(k) ? k : []; } catch (e) { return []; }
  };
  document.addEventListener('radar-push-estado', rotuloAvisos);
  function marcarSino(t) { document.getElementById('notify-dot').hidden = !t.some(emAlerta); }

  // Links antigos (?aba=...) e das notificações (?novas=ID1,ID2#pautas): vira a tela certa e sai da barra.
  (function () {
    var q = new URLSearchParams(location.search), aba = q.get('aba');
    estado.novas = (q.get('novas') || '').split(',').filter(function (id) { return /^[A-Za-z0-9_-]{1,64}$/.test(id); }).slice(0, 50);
    var tela = estado.novas.length ? 'materias' : location.hash.slice(1) || { pncp: 'contratos', transparencia: 'transparencia' }[aba] || 'hoje';
    if (location.search || estado.novas.length) { history.replaceState(null, '', location.pathname + '#' + tela); }
  })();
  navegar();
  fila().then(pintarFila).catch(function () { /* a lista em apuração mostra o erro quando aberta */ });
  pautas().then(marcarSino).catch(function () { /* a tela já mostra o erro */ });
})();
