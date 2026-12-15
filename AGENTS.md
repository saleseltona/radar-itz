# AGENTS.md

## Visão geral

Python 3, majoritariamente stdlib. Executa coleta, scoring, deduplicação e geração de relatórios editoriais do Radar de Pautas de Imperatriz (MA).

## Comandos

```bash
python main.py
python main.py --delimiter ";"
python main.py --add-source "Nome da Fonte" "Tipo" "https://url-da-fonte.ma.gov.br/" "Alta" "tema1;tema2"
python main.py --status
python main.py --mode scheduled --interval 3600
python app.py
python -m unittest discover -s tests -p "test_*.py" -v
python scripts/supabase_sync.py --check
python scripts/supabase_sync.py --dry-run
python scripts/supabase_sync.py
python scripts/backfill_evidencias.py [--dry-run]
```

`main.py --mode` aceita `manual` (padrão) ou `scheduled`; `--interval` usa 3600s por padrão. `--status` mostra backend, caminho do banco e totais.

## Arquitetura

- `main.py`: CLI e orquestração manual/agendada.
- `src/config.py`: paths, variáveis de ambiente, backend SQLite/Supabase, pesos de scoring e máscara de segredos.
- `src/web_server.py`: rotas HTTP da API e do dashboard.
- `app.py`: servidor web local/Render, porta 8000 por padrão.
- `scripts/supabase_sync.py`: sincronização incremental SQLite → Supabase.
- `supabase/schema.sql`: schema Supabase idempotente.
- `tests/test_radar.py`: suíte `unittest`.
- `fontes.csv`, `data/`, `output/`, `static/`: entrada, estado e saídas.

## Rotas HTTP

GET: `/` (abre no Feed), `/dashboard`, `/manifest.webmanifest`, `/sw.js`, `/apple-touch-icon.png`, `/api/push/chave-publica`, `/api/instagram/token`, `/api/auto-atualizar`, `/api/pautas`, `/api/pautas/arquivadas`, `/api/pautas/busca`, `/api/stats`, `/api/telemetria`, `/api/clipping`, `/api/export/csv`, `/export/pautas.csv`, `/api/fontes`, `/api/pendencias`, `/api/apuracao/fila`, `/api/pautas/rascunho`, `/api/pncp/contratos`, `/api/pncp/resumo`, `/api/pncp/estatisticas`, `/api/pncp/export/csv`, `/api/pncp/retificacoes`, `/api/pncp/ignorados`, `/api/transparencia/resumo`, `/api/transparencia/cruzamento`, `/api/transparencia/dispensas`, `/api/transparencia/export/csv`.

POST: `/api/pautas/separar`, `/api/push/inscrever`, `/api/push/cancelar`, `/api/push/testar`, `/api/auto-atualizar`, `/api/auto-atualizar/abrir` (pública), `/api/executar`, `/api/pncp/sync`, `/api/transparencia/sync`, `/api/pncp/retificar`, `/api/pncp/ignorar`, `/api/pautas/arquivar`, `/api/pautas/arquivar-lote`, `/api/fontes`, `/api/apuracao/fila`.

## Deploy

- `python app.py` serve `http://localhost:8000`.
- Docker: imagem `python:3.11-slim`, `PORT=8000`, `HOST=0.0.0.0`, `CMD ["python", "app.py"]`; prover `PORT`/`HOST` via ambiente quando necessário.
- Render é o único host em nuvem (serviço `radar-itz-web`, https://radar-itz-web.onrender.com). Não há mais Vercel.
- Render: disco temporário no plano free; sem `SUPABASE_URL`/`SUPABASE_SERVICE_ROLE_KEY` o SQLite se perde a cada reinício (`IS_RENDER` gera aviso no sync PNCP).
- Render: `startCommand: python app.py`, `PORT=10000`, `buildCommand: pip install -r requirements.txt` (só `cryptography`, usada nas notificações push), plano free.

## Configuração

Variáveis de coleta: `RADAR_TIMEOUT_SECONDS=15`, `RADAR_USER_AGENT`, `RADAR_CSV_DELIMITER=","`, `RADAR_SCHEDULE_TIMES="07:00,12:00,18:00"`.

Atualização automática: ao abrir o painel (ou F5), `static/radar_auto.js` chama `POST /api/auto-atualizar` se houver token salvo no navegador (inclui as palavras-chave salvas); sem token (ex.: app instalado no iPhone) chama `POST /api/auto-atualizar/abrir`, rota pública que ignora corpo e token, não aceita parâmetros, só dispara as tarefas vencidas (como o agendador do servidor) e tem limite de 6 chamadas por minuto por IP (429). O servidor (`src/auto_refresh.py`) roda em segundo plano, uma tarefa por vez, só o que venceu: varredura (regera o Clipping Diário), PNCP (até 15 lotes incrementais; pula se outra sessão conduz uma carga há menos de 3 min) e Portal Fiorilli. Intervalos: `RADAR_AUTO_INTERVALO_MINUTOS=30` (varredura e PNCP), `RADAR_AUTO_INTERVALO_FIORILLI_MINUTOS=180`; `RADAR_AUTO_ATUALIZAR=0` desliga. Os botões manuais usam a mesma trava (409 se a automática da mesma tarefa estiver rodando). Estado em memória do processo: reiniciar o serviço zera os intervalos.

App no celular e notificações: o painel é um PWA (`static/manifest.webmanifest`, `static/sw.js`, ícones em `static/icons/`). No iPhone (iOS 16.4+): Safari > Compartilhar > Adicionar à Tela de Início, abrir pelo ícone e tocar no sino (`static/radar_push.js`). `src/web_push.py` faz Web Push (RFC 8291/8292) com `cryptography`; chave em `RADAR_VAPID_PRIVATE_KEY` (base64url, 32 bytes; gerar com `python -m src.web_push`), remetente em `RADAR_VAPID_SUBJECT`. Inscrições na tabela `push_inscricoes` (migration `supabase/migrations/20261127_push_inscricoes.sql`), máx. 50, só endpoints https de serviços de push conhecidos. Um aviso por rodada: varredura com `pautas_novas > 0` e PNCP com contratos inseridos no modo incremental (a carga histórica não avisa). No Render, um agendador no servidor (`RADAR_AGENDADOR_SERVIDOR`, ligado por padrão no Render) dispara as tarefas vencidas a cada 5 min, então a coleta e os avisos acontecem com o app fechado. O link do aviso de pautas é `/?aba=feed&novas=<ids>#pautas` (até 20 ids, `web_push.url_pautas_novas`): o painel mostra no topo do feed o bloco "Chegaram agora" (pautas que chegaram desde a última visita a este aparelho, `localStorage` `radar_feed_visto_em`, no mínimo as das últimas 2 h; `chegou_em` em UTC vem de `/api/pautas?campos=painel`), com as avisadas primeiro e destacadas, em qualquer filtro de cascata/período. "Selecionar" no cabeçalho do feed marca várias pautas e arquiva de uma vez (rota em lote).

Transparência no celular: até 768px a aba "Transparência & Cruzamento" vira um layout de app (`static/radar_transp_mobile.js` + `.css`): barra superior com busca e sino, chips de exercício, navegação inferior (Visão geral, Receitas, Órgãos, Contratos, Pendências), menu "Mais" em bottom sheet no lugar da barra lateral, listas em cartões com "Ver todos" e rolagem incremental, dossiê em tela cheia, puxar para atualizar (chama `radarAutoAtualizar` de `radar_auto.js` e recarrega as mesmas rotas `/api/transparencia/*`) e tema escuro opcional (Mais › Tema). Só liga com a classe `body.mt-on`; acima de 768px nada muda. Offline: o `sw.js` guarda página e `/static/` (rede primeiro) e o CDN; a última resposta da API fica no `localStorage` do aparelho e aparece com "dados de [data/hora]". Atalho do app: `/?aba=transparencia`. O celular mostra na hora o último resumo guardado no aparelho ("Atualizando… dados de") enquanto o servidor responde.

Cache do resumo: `GET /api/transparencia/resumo` fica guardado em memória por `RADAR_RESUMO_CACHE_SEGUNDOS` (padrão 300; `0` desliga), por exercício, com header `X-Radar-Cache: HIT|MISS`. É descartado em `POST /api/pncp/sync`, `/api/transparencia/sync`, `/api/pncp/retificar`, `/api/pncp/ignorar` e quando as tarefas automáticas PNCP ou Fiorilli terminam; uma gravação durante o cálculo impede guardar o resultado. Scripts rodados fora do servidor (ex.: `scripts/fiorilli_sync.py`) só aparecem após o prazo. As linhas do PNCP e do Fiorilli usadas por resumo, `/api/transparencia/cruzamento`, `/dispensas` e `/export/csv` também ficam nesse cache (`DadosTransparencia` em `src/web_server.py`, mesma invalidação), então o banco é lido uma vez por prazo; os exports montam a lista inteira de uma vez (`sem_paginacao=True`). Essas rotas e `/api/pncp/export/csv` aceitam até `MAX_PESADAS_POR_IP` (60) chamadas por minuto por IP (429 com `Retry-After`). `corte` inválido (`nan`, `inf`, negativo) volta a 100000. Respostas JSON saem compactas e com gzip quando o navegador manda `Accept-Encoding: gzip`.

Aba "Só o Feed de Pautas": botão `nav-btn-feed` na barra lateral chama `switchMainView('feed')`, que mostra a mesma view do painel com a classe `body.feed-only` (`static/radar_feed.css`) escondendo hero, capa, PNCP e telemetria; mesmos dados, filtros, arquivamento e dossiê. Até 768px ganha navegação inferior (Feed, Painel, Transparência, Menu) e puxar para atualizar (`static/radar_feed.js`: `radarAutoAtualizar` + `loadPautasAndStats`). Atalho do app: `/?aba=feed`.

Celular nas demais abas: até 768px o Painel, o Feed e as Estatísticas PNCP ganham o mesmo padrão de app da Transparência (`static/radar_mobile.js` + `.css`, classe `body.rm-on`, desligada na Transparência, que usa `body.mt-on`): navegação inferior fixa (Feed, Painel, PNCP, Transparência, Menu; substitui a barra do Feed e o botão de menu do topo), tabelas de contratos (`pncp-ultimos-tbody`, `stats-top-contratos-tbody`, `pncp-modal-tbody`) em cartões, janelas (dossiê, contratos, fontes, edição) como folha de baixo em tela cheia, filtros da lista de contratos em duas colunas e puxar para atualizar no Painel e nas Estatísticas. Só apresentação: mesmos dados e botões. Atalho do app: `/?aba=pncp`.

Arquivar pautas: a lista muda na hora (otimista) e o servidor é avisado em segundo plano; se recusar, a pauta volta com aviso de erro. O aviso tem "Desfazer" por ~5 s (espera o arquivamento terminar antes de restaurar). No celular, deslizar o cartão para a esquerda arquiva. "Arquivar tudo" no cabeçalho do feed arquiva as pautas exibidas com os filtros atuais, após confirmação, via `POST /api/pautas/arquivar-lote` (`{"ids": [...], "restaurar"?: true}`, até 200 por chamada, exige token como as demais rotas POST).

Situação das execuções: `run_radar_cycle` grava `CONCLUIDA`, `PARCIAL` (mais da metade das fontes falhou), `FALHOU` (erro no meio da coleta, com a mensagem mascarada em `resumo_json`; o erro é relançado) ou `SEM_REDE`. Ao subir, o servidor web marca como `INTERROMPIDA_RECUPERADA` as execuções em `EM_ANDAMENTO` iniciadas há mais de 6 h (`IDADE_MINIMA_RECUPERACAO_S` em `src/database.py`; a folga evita marcar uma coleta do PC rodando no mesmo Supabase e cobre o fuso diferente).

Checagem de rede: antes da coleta, `main.py` testa DNS; sem rede a execução termina como `SEM_REDE` com um único erro (`RADAR_SKIP_NETWORK_CHECK=1` desliga).

Instagram: só coleta com `INSTAGRAM_GRAPH_TOKEN` + `INSTAGRAM_BUSINESS_ACCOUNT_ID` (Graph API Business Discovery, `src/instagram_client.py`); funciona apenas para perfis Empresa/Criador. Versão em `INSTAGRAM_GRAPH_API_VERSION` (padrão `v27.0`); tokens `IGAA...` (Login do Instagram) são recusados com mensagem clara, pois o Business Discovery exige token de usuário do Facebook (`EAA...`). Configuração do app Meta em `docs/instagram-graph-api.md`. Validade do token: `src/token_instagram.py` pergunta à Meta (`debug_token`, a cada 6 h) quando o token vence; `INSTAGRAM_TOKEN_EXPIRA_EM=AAAA-MM-DD` serve de reserva e tem preferência. `GET /api/instagram/token` devolve só data e situação (`ok`, `atencao` até 14 dias, `critico` até 3, `vencido`, `desconhecido`); o painel põe o aviso no topo do sino. O agendador do servidor manda um push por dia a partir das 9h (UTC-3) quando faltam 14, 7, 3, 2, 1 ou 0 dias, e todo dia depois de vencido (data do último aviso em `tempdir/radar-aviso-token-instagram.txt`). Sem as duas variáveis, a fonte fica "Aguardando credencial" e não gera erro em `erros_coleta`.

Status real das fontes: `src/status_fontes.py` classifica cada fonte pelos campos gravados na coleta (`ultima_consulta`, `ultima_coleta_sucesso`, `erro_identificado`, `situacao_funcionamento`) em `ok`, `falhando` (erro, sucesso mais antigo que a consulta ou só cópia verificada), `parada` (sem consulta há mais de `RADAR_FONTE_PARADA_HORAS`, padrão 3), `aguardando` (sem credencial) ou `nunca`. `GET /api/fontes` leva `status_real` em cada fonte (as que pedem ação primeiro) e `/api/stats` traz `fontes_status` (contagem). O painel mostra "N com problema", o selo de cada fonte, o último sucesso e o erro.

Mesmo fato em várias pautas: `src/agrupamento.py` (na leitura, sem gravar) dá `grupo_fato` (id da líder, maior nota) e `grupo_tamanho` às pautas ativas de `/api/pautas` que tratam do mesmo fato: datas a até 7 dias e (critério da cascata ou 3+ palavras de conteúdo em comum cobrindo 70% do título menor). Só compara pares com palavra rara, URL ou documento em comum. O painel (`static/painel/painel_grupos.js`) mostra um card por fato com "Mesmo fato em mais N matérias" (fonte, título, link e "Separar"); arquivar o card arquiva o grupo. `POST /api/pautas/separar` (`{id_pauta, desfazer?}`) grava em `id_pauta_relacionada` (próprio id = separada; id de outra = junta manual).

Início e busca: o Radar abre no Feed (`radar_feed.js` `abrirPorLink`: sem `?aba` ou com `?aba=feed`; `?aba=painel` ou âncora de outra seção, como `/#pncp`, não desviam; `start_url` do manifest é `/?aba=feed`). A caixa de busca filtra os cards sem acento e por termo (todos precisam aparecer; "entre aspas" = frase). Com 3+ letras, `static/painel/painel_busca.js` chama `GET /api/pautas/busca?q=&limite=` (`src/busca_pautas.py`: ativas e arquivadas, texto inteiro, título pesa mais, devolve `busca_trecho`) e mostra "Em todo o Radar" com o que não está no feed visível; tocar abre o dossiê.

Fila de apuração: `src/fila_apuracao.py` usa a tabela `pendencias_apuracao` (sem migração). A coleta só cria pendência de pauta nova, com "Pendente de Checagem" (registro automático, fora da fila). A fila são os status "Na fila", "Em apuração", "Pronta", "Publicada" e "Descartada". `POST /api/apuracao/fila` (`{id_pauta, status?, proxima_acao?, instituicao_ou_pessoa_a_consultar?, documento_necessario?}`, status vazio tira da fila) cria a linha se faltar; `GET /api/apuracao/fila` lê só as linhas da fila (filtro no banco) com título/fonte da pauta. `GET /api/pautas/rascunho?id=` monta um rascunho em Markdown sem IA (lide do texto da fonte sem chamada de rede social, o que se sabe, o que falta apurar, quem procurar, fontes; textos-padrão da coleta viram "a definir"). Painel: `static/painel/painel_fila.js` (modal "Fila de apuração" com abas por status e campos editáveis, botões "Pôr na fila de apuração" e "Rascunho de matéria" no dossiê, copiar/baixar .md). `/api/pendencias` (tabela inteira) só é lido quando alguém abre "Ver pendências automáticas".

Evidências: cada item de `pautas.evidencias_verificadas` é gravado também na tabela `evidencias` (`src/evidence_store.py`).

Segurança: `RADAR_ADMIN_TOKEN` protege todas as rotas POST e a reidratação por headers/cookies (header `X-Radar-Token` ou `Authorization: Bearer`). Sem ele, só o acesso local direto pode gravar. `/static/` só serve arquivos dentro de `static/`. Token comparado em tempo constante; 5 palpites errados diferentes por minuto bloqueiam o IP com 429 (no Render o IP é o último `X-Forwarded-For`). POST acima de 256 KB recebe 413. O painel (e `/clipping`) sai com `Content-Security-Policy` (`PAINEL_CSP` em `src/web_server.py`: scripts só do próprio site e do CDN do Tailwind, `connect-src 'self'`, `frame-ancestors 'none'`); todas as respostas levam `X-Frame-Options: DENY` e, no Render, `Strict-Transport-Security`; o JSON não manda mais `Access-Control-Allow-Origin`. Links e capas de pautas só aceitam http(s): `url_http_ou_vazio` (`src/content_extractor.py`) ao gravar e `safeUrl` no navegador; argumentos em `onclick` usam `jsArg`. Supabase: RLS ligado sem policies e sem privilégios para `anon`/`authenticated` (inclusive tabelas futuras); só a chave secreta do servidor acessa.

Opcionais: `GOOGLE_SEARCH_API_KEY`, `GOOGLE_SEARCH_CX`, `SERPAPI_KEY`, `BING_SEARCH_API_KEY`, `INSTAGRAM_GRAPH_TOKEN`, `INSTAGRAM_BUSINESS_ACCOUNT_ID`, `INSTAGRAM_GRAPH_API_VERSION`, `ANA_TELEMETRIA_TOKEN`.

Busca: `src/query_runner.py` executa cada consulta de `CONSULTAS_OBRIGATORIAS` (32), `CONSULTAS_DERIVADAS` e as adicionais do painel no Google News RSS (`when:14d`), com pausa `RADAR_QUERY_DELAY_SECONDS` (padrão 0.5) e orçamento `RADAR_QUERY_BUDGET_SECONDS` (padrão 90). Ordem: obrigatórias, derivadas, termos do painel e, por último, a cascata. Em HTTP 429/503 espera `RADAR_QUERY_PAUSA_LIMITE_SECONDS` (padrão 20, até 2 vezes por rodada) e tenta a mesma consulta de novo; se o limite persistir, interrompe as restantes. A coleta lê `fontes.csv` mais as fontes do banco com `origem = 'painel'` (cadastradas pelo painel; o CSV do Render some a cada deploy). O resultado de cada consulta vai para `output/consultas_status.csv`; falhas e consultas não executadas vão para `erros_coleta` (componente `BuscaGoogleNewsRSS`). As 5 consultas fixas de `DEFAULT_RSS_QUERIES` em `live_news.py` só rodam quando `fetch_recent_news` é chamado direto.

Supabase: defina `SUPABASE_URL` e `SUPABASE_SERVICE_ROLE_KEY`; `RADAR_STORAGE_BACKEND=auto|supabase|sqlite` (`sqlite` força SQLite; `auto` exige URL+chave). O código também reconhece aliases `NEXT_PUBLIC_SUPABASE_URL`, `SUPABASE_SECRET_KEY` e `SUPABASE_KEY`. `SUPABASE_ANON_KEY` é tratado como segredo.

Segurança: `.env`, `mcp_config.json` e `data/scheduler.lock` estão no `.gitignore`. Nunca documentar ou commitar valores de chaves/tokens. `src/config.py` aplica máscara `***REDACTED***` ao expor configurações sensíveis.

## Supabase

1. Aplicar `supabase/schema.sql`.
2. `python scripts/supabase_sync.py --check`
3. `python scripts/supabase_sync.py --dry-run`
4. `python scripts/supabase_sync.py`

O padrão é sincronizar apenas novos registros, preservando correções feitas no Supabase. Opções úteis: `--only-pncp`, `--tables pncp_retificacoes,pncp_contratos`. Tabelas também testadas para Fiorilli: `fiorilli_receitas`, `fiorilli_despesas_orgaos`, `fiorilli_despesas_fornecedores`, `fiorilli_contratos`.

## Scoring e domínio

Pesos: impacto 25, atualidade 20, interesse público 15, qualidade/confiabilidade 20, potencial jornalístico 10, exclusividade 10. Faixas: `80-100` Alta, `55-79` Média, `0-54` Baixa.

A suíte cobre extração de entidades, exclusões editoriais, score total 92 (`Alta`, `Total: 92/100 pts`, `Emergência`), deduplicação, CSV/Markdown, imagem de capa, suporte SQLite/Supabase, `/api/pautas?arquivadas=only`, normalização/agregação PNCP 2024–2026, parser RSS/HTML da prefeitura, `parse_brl_number`, retificações PNCP, classificação PNCP em 14 categorias, parsers e sincronização Fiorilli (`anos=(2025, 2026)`).

## Visual

Sistema "redação" (`static/stitch_dashboard.html`): tokens de cor no `tailwind.config` (papel `#f5f3ee`, tinta `#17181b` em `primary-container`, acento `#c43d10` em `primary`), títulos em Newsreader (serifa) e interface em Geist, cantos menores e fio fino no lugar de sombra. Ajustes globais ficam no bloco `<style id="radar-design">`; Transparência no celular usa as variáveis `--mt-*` de `radar_transp_mobile.css`. Ao mudar CSS/JS em `static/`, suba o `?v=` e o nome do cache em `sw.js`.

- Supabase: `CACHE_TABELAS` em `src/supabase_store.py` guarda por `RADAR_SUPABASE_CACHE_S` (padrão 60 s) as leituras inteiras de `TABELAS_COM_CACHE` (PNCP, pautas, arquivadas, fontes, pendências). Toda gravação pelo cliente (POST/PATCH/DELETE) descarta a tabela antes e depois; só o processo do Render grava. `/api/stats` usa `resumo_execucoes()` (count + última) em vez de baixar `execucoes`.
- Varredura: `src/pautas_ciclo.py` (`PautasDoCiclo`) lê a tabela `pautas` inteira uma vez por ciclo; depois das gravações relê só as pautas alteradas por id (`get_pautas_por_ids`, nos dois bancos) e as marcas de `pautas_arquivadas`. A deduplicação, a cascata (`calcular_cascata(db, pautas)`, que aplica na lista o que grava) e o clipping usam essa lista. Antes eram 3 leituras completas por ciclo (~4,4 MB cada no Supabase).
- Tráfego Supabase: `CacheTabelas.obter` junta leituras iguais simultâneas numa só (single-flight; quem espera nunca recebe erro por esperar: após `ESPERA_LEITURA_COMPARTILHADA_S` lê sozinho, e o cache só guarda se não houve escrita no meio). O cliente pede `Accept-Encoding: gzip` e descompacta (`descompactar_resposta`). `/api/stats` conta pendências com `contar_pendencias()` em vez de baixar a tabela.
- `/api/pautas`: sem parâmetros devolve a lista inteira (compatível). `campos=painel` tira `CAMPOS_FORA_DO_PAINEL`; `limite`/`pagina` devolvem envelope `{items,total,pagina,limite,total_paginas}` (`paginar_lista`, máx. 500). O painel desenha 60 cards por vez com "Mostrar mais" (`limiteCards`).
- Tailwind: o painel usa `static/radar_tailwind.css` compilado e versionado (sem CDN, sem build no Render). Usou classe nova? Gere de novo conforme `tools/tailwind/README.md` e suba o `?v=` do link; `tests/test_tailwind_compilado.py` acusa classes do tema faltando.
- Sem modo sem servidor: retificações, ignorados e arquivamentos só mudam pelos POSTs (banco é a fonte). Cabeçalhos `X-PNCP-Retificacoes`/`X-Pautas-Arquivadas` e cookies `radar_pncp_retif`/`radar_pautas_arq` são ignorados; o painel apaga os antigos (`limparEstadoLegado`). `/api/pncp/retificacoes/sync` e o painel HTML de contingência saíram.
- Coleta segura: páginas de fontes e links de feeds passam por `abrir_url_publica` (`src/url_segura.py`): só http(s), portas 80/443/8080/8443, host que resolve para IP público, e cada redirecionamento é conferido de novo. `POST /api/fontes` recusa URL interna, limita nome (120), tipo (80), temas (240) e aceita prioridade Alta/Média/Baixa. Fonte cujo link falhou e só a cópia do repositório verificado foi lida fica como "Link fora do ar" (`origem=copia_verificada`). Erros em `/api/` saem em JSON. Trava do coletor criada com `O_EXCL` (trava de PID morto é descartada). SQLite em WAL com `busy_timeout`.
- Servidor dividido: `src/web_server.py` fica com o handler (token, limites, CSP, PWA, push, tarefas de fundo e despacho); as rotas estão em `src/rotas/pautas.py`, `pncp.py` e `transparencia.py` (mixins com tabelas `ROTAS_GET`/`ROTAS_POST`), e o que é compartilhado em `src/rotas/comum.py`. Rota nova: método `_get_*`/`_post_*` no mixin do assunto + entrada na tabela. `src.web_server` continua exportando os nomes antigos (testes e scripts).
- Painel: o JavaScript que ficava embutido no HTML está em `static/painel/` (`painel_nucleo.js`, `painel_pncp.js`, `painel_acoes.js`, `painel_estatisticas.js`), scripts clássicos carregados em ordem e sem defer (funções globais, chamadas por onclick). Mudou um deles? Suba o `?v=`. Testes leem HTML + scripts com `tests/painel_fonte.painel_completo()`. Token recusado (401) abre a tela "Entrar no Radar" de `static/radar_auth.js` (sem `window.prompt`).
- Dados e operação: `output/` e `data/*.db` estão no `.gitignore` (fora do repositório). `/clipping` e `/api/clipping` usam `garantir_clipping` (`src/report_generator.py`), que monta o clipping a partir do banco quando o arquivo não existe. No cruzamento, credor sem CPF/CNPJ no Fiorilli (`sem_documento`) nunca recebe alerta de ausência conclusivo; se um único fornecedor com documento tem o mesmo nome, ele vem em `documento_mesmo_nome` para conferência (o vínculo não é feito pelo nome). O resumo traz `sem_documento` (qtd, pago, pago_fora_folha). `render.yaml` espelha o serviço `radar-itz-web`.
- Feed em cascata geográfica: `src/geo_classificador.py` classifica cada pauta em N1 Imperatriz, N2a núcleo da Região Tocantina, N2b demais da região metropolitana, N3 Maranhão, N4 nacional ou `A_CONFIRMAR`, em camadas (município no título; palavra-chave de N1–N3 no título; município no corpo; palavra-chave no texto; fonte). Municípios e níveis em `data/municipios_niveis.csv` (editável; `nome_sozinho_vale=nao` para nomes comuns como Estreito). `src/feed_cascata.py` monta o feed: válidas com nota ≥ `RADAR_FEED_NOTA_MINIMA` (55), mínimo `RADAR_FEED_MINIMO_PAUTAS` (5), passos N1 24 h → N1 72 h → N2a 24 h → ... → N4 72 h (o primeiro entra inteiro; os demais só até o mínimo); N4 exige 2 critérios de `CRITERIOS_N4`, `por_que_importa_para_imperatriz` e nota ≥ `RADAR_N4_NOTA_MINIMA` (80); duplicadas entre níveis ficam com a mais próxima e fato arquivado não volta; emergências no topo; escopo a confirmar no fim, sem contar. `FATOR_PROXIMIDADE` e `BONUS_LIGACAO_LOCAL` (config.py) só ordenam: a nota 0–100 não muda. Rota `GET /api/pautas/cascata` (`?minimo=N`); colunas novas `nivel_geografico`, `municipio`, `motivo_fallback`, `por_que_importa_para_imperatriz` (pautas) e `nivel_geografico_usado`, `janela_horas_usada`, `pautas_validas_feed` (execucoes, também em `historico_execucoes.csv`), migration `supabase/migrations/20261130_feed_cascata_geografica.sql`. Consultas `CONSULTAS_CASCATA` rodam depois das obrigatórias (`RADAR_CONSULTAS_CASCATA=0` desliga). Painel: `static/painel/painel_cascata.js` + `static/radar_cascata.css` (chips por nível com contador, faixa do fallback, selo de escopo; "Todas" volta ao feed antigo com os botões de período).
