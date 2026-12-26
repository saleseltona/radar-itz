"""
Mecanismo de Pesquisa do Radar de Pautas de Imperatriz (Seções 4 e 5).
Combina consultas obrigatórias, verificação de fontes cadastradas, APIs externas
configuráveis e monitoramento auditado de perfis públicos do Instagram.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Set

from src.config import (
    CONSULTAS_CASCATA,
    CONSULTAS_DERIVADAS,
    CONSULTAS_OBRIGATORIAS,
    VERIFIED_CORPUS_PATH,
    get_configured_integrations,
    mask_secrets,
)
from src.database import RadarDatabase
from src.error_monitor import ErrorMonitor
from src import monid_instagram
from src.instagram_client import GRAPH_API_VERSION, GRAPH_BASE_URL, InstagramGraphError, fetch_recent_media, username_from_url
from src.geo_classificador import manter_item_da_cascata
from src.live_news import LiveNewsFetcher
from src.page_collector import ORIGEM_COPIA_VERIFICADA, PageCollector
from src.query_runner import (
    STATUS_ERRO,
    STATUS_LIMITE,
    STATUS_SEM_TEMPO,
    QueryRunner,
    resumo_cobertura,
)
from src.source_manager import SourceManager

logger = logging.getLogger("radar_imperatriz.search")


def consultas_cascata_ligadas() -> List[str]:
    """Consultas regionais/estaduais/nacionais (RADAR_CONSULTAS_CASCATA=0 desliga)."""
    if os.environ.get("RADAR_CONSULTAS_CASCATA", "1").strip() == "0":
        return []
    return list(CONSULTAS_CASCATA)


def parse_consulta_rss(xml: str, consulta: str) -> List[Dict[str, Any]]:
    """Consultas de Imperatriz mantêm o filtro estrito; as da cascata passam pelo classificador
    geográfico, que guarda N1 a N3 e N4 aprovado e descarta escopo incerto e N4 reprovado."""
    em_cascata = consulta in set(CONSULTAS_CASCATA)
    itens = LiveNewsFetcher.parse_rss_xml(
        xml,
        default_source_name="Imprensa Regional",
        consulta_origem=f"Consulta: {consulta}",
        require_imperatriz_filter=not em_cascata,
    )
    if not em_cascata:
        return itens
    mantidos: List[Dict[str, Any]] = []
    for item in itens:
        manter, geo, motivo = manter_item_da_cascata(item)
        if not manter:
            logger.info("Consulta regional: item fora da cascata (%s): %s", motivo, item.get("titulo", ""))
            continue
        if geo["nivel_geografico"] != "N1":
            item["publico_afetado"] = f"Moradores de {geo['municipio'] or 'fora de Imperatriz'} e leitores de Imperatriz"
            item["angulo_jornalistico"] = (
                f"Fato de {geo['municipio'] or 'fora de Imperatriz'}: verificar o efeito em Imperatriz antes de publicar."
            )
            item["proxima_acao_recomendada"] = (
                f"Acessar matéria original em {item.get('fonte_nome', 'fonte')} e checar se há ligação com Imperatriz."
            )
        if geo.get("por_que_importa_para_imperatriz"):
            item["por_que_importa_para_imperatriz"] = geo["por_que_importa_para_imperatriz"]
        mantidos.append(item)
    return mantidos


class SearchEngine:
    """Executa a pesquisa jornalística abrangente sobre Imperatriz, MA."""

    def __init__(
        self,
        db: RadarDatabase,
        source_manager: SourceManager,
        page_collector: PageCollector,
        error_monitor: ErrorMonitor,
    ) -> None:
        self.db = db
        self.source_manager = source_manager
        self.collector = page_collector
        self.error_monitor = error_monitor

    def run_instagram_checks(
        self, id_execucao: str, fontes_instagram: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Monitoramento do Instagram conforme Seção 5:
        - Não contorna autenticação ou CAPTCHA.
        - Registra a tentativa, o motivo conhecido do bloqueio e a ação recomendada.
        - Não declara sucesso se não conseguir acessar as publicações.
        """
        if monid_instagram.chave():
            return self._instagram_pelo_monid(id_execucao, fontes_instagram)
        graph_token = os.environ.get("INSTAGRAM_GRAPH_TOKEN", "").strip()
        business_id = os.environ.get("INSTAGRAM_BUSINESS_ACCOUNT_ID", "").strip()
        resultados: List[Dict[str, Any]] = []
        # Erro de app/token/limite da conta: os demais perfis falhariam igual. Para de chamar a API,
        # marca cada perfil com o mesmo motivo e grava um único erro do ciclo em erros_coleta.
        erro_geral: Optional[str] = None
        nao_consultados = 0

        for fonte in fontes_instagram:
            url = fonte.get("url", "")
            nome = fonte.get("nome", "Instagram Perfil")

            if erro_geral is not None:
                nao_consultados += 1
                self.source_manager.update_source_status(
                    url=url,
                    status="Falha na Graph API",
                    sucesso=False,
                    erro=erro_geral,
                    proxima_acao="Resolver o bloqueio do app/token na Meta; o perfil não foi consultado neste ciclo",
                    metodo=f"Meta Graph API {GRAPH_API_VERSION}",
                )
                continue

            if not graph_token or not business_id:
                # Falta de configuração não é falha de coleta: fica registrada só na situação da fonte,
                # sem gerar um erro novo em erros_coleta a cada execução.
                faltando = "INSTAGRAM_GRAPH_TOKEN e INSTAGRAM_BUSINESS_ACCOUNT_ID" if not graph_token else "INSTAGRAM_BUSINESS_ACCOUNT_ID"
                motivo = (
                    "Plataforma Meta exige autenticação e login wall para leitura de publicações; "
                    f"coleta desativada até configurar {faltando}."
                )
                self.source_manager.update_source_status(
                    url=url,
                    status="Aguardando credencial (Meta Graph API)",
                    sucesso=False,
                    erro=motivo,
                    proxima_acao=f"Cadastrar {faltando} no .env para acesso institucional autorizado",
                    metodo="Instagram Graph API (não configurada)",
                    observacoes="Impossível extrair legendas de forma automatizada sem API oficial ou credencial autorizada.",
                )
                continue

            try:
                midias = fetch_recent_media(username_from_url(url), business_id, graph_token)
            except InstagramGraphError as e:
                msg = mask_secrets(str(e))
                if getattr(e, "afeta_todos", False):
                    erro_geral = msg
                self.source_manager.update_source_status(
                    url=url,
                    status="Falha na Graph API",
                    sucesso=False,
                    erro=msg,
                    proxima_acao="Conferir validade do token e se o perfil é conta Empresa/Criador",
                    metodo=f"Meta Graph API {GRAPH_API_VERSION}",
                )
                self.error_monitor.record_error(
                    id_execucao=id_execucao,
                    componente="MonitorInstagram",
                    alvo_url=url,
                    mensagem=f"{nome}: {msg}",
                )
                continue

            resultados += self._itens_do_instagram(midias, nome, url, "Instagram Graph API")
            self.source_manager.update_source_status(
                url=url,
                status="Ativa (API Oficial)",
                sucesso=True,
                proxima_acao="Manter token atualizado periodicamente",
                metodo=f"Meta Graph API {GRAPH_API_VERSION}",
            )

        if nao_consultados:
            self.error_monitor.record_error(
                id_execucao=id_execucao,
                componente="MonitorInstagram",
                alvo_url=GRAPH_BASE_URL,
                mensagem=(
                    f"{nao_consultados} perfil(is) do Instagram não consultado(s) neste ciclo pelo mesmo motivo: "
                    f"{erro_geral}"
                ),
            )

        return resultados

    @staticmethod
    def _itens_do_instagram(
        midias: List[Dict[str, Any]], nome: str, url: str, origem: str
    ) -> List[Dict[str, Any]]:
        itens: List[Dict[str, Any]] = []
        for m in midias:
            permalink = m.get("permalink", "")
            legenda = (m.get("caption") or "").strip()
            if not permalink or not legenda:
                continue
            itens.append(
                LiveNewsFetcher._build_news_item(
                    url=permalink,
                    titulo=legenda.splitlines()[0][:140],
                    desc=legenda,
                    data_pub=LiveNewsFetcher._parse_pub_date(m.get("timestamp", "")),
                    source_name=nome,
                    source_url=url,
                    consulta_origem=origem,
                    imagem_capa=m.get("thumbnail_url") or m.get("media_url") or "",
                )
            )
        return itens

    def _instagram_pelo_monid(
        self, id_execucao: str, fontes_instagram: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Lê os perfis pelo Monid (MONID_API_KEY), só os que já passaram do intervalo."""
        total = len(fontes_instagram)
        na_hora = [
            f for f in fontes_instagram
            if monid_instagram.esta_na_hora(self.db.get_fonte_by_url(f.get("url", "")), total)
        ]
        if not na_hora:
            return []
        por_perfil = monid_instagram.ler_perfis(
            [username_from_url(f["url"]) for f in na_hora], monid_instagram.chave()
        )
        resultados: List[Dict[str, Any]] = []
        erro_geral_gravado = False
        for fonte in na_hora:
            url, nome = fonte["url"], fonte.get("nome", "Instagram Perfil")
            lido = por_perfil[username_from_url(url)]
            if isinstance(lido, monid_instagram.MonidError):
                msg = mask_secrets(str(lido))
                self.source_manager.update_source_status(
                    url=url,
                    status="Falha na leitura pública",
                    sucesso=False,
                    erro=msg,
                    proxima_acao="O Radar tenta de novo na próxima leitura",
                    metodo=monid_instagram.METODO,
                )
                # Chave, saldo ou limite derrubam todos do mesmo jeito: um erro só por ciclo.
                if not (lido.afeta_todos and erro_geral_gravado):
                    self.error_monitor.record_error(
                        id_execucao=id_execucao,
                        componente="MonitorInstagram",
                        alvo_url=url,
                        mensagem=f"{nome}: {msg}",
                    )
                erro_geral_gravado = erro_geral_gravado or lido.afeta_todos
                continue
            resultados += self._itens_do_instagram(lido, nome, url, "Instagram (leitura pública)")
            self.source_manager.update_source_status(
                url=url,
                status="Ativa (leitura pública)",
                sucesso=True,
                proxima_acao="Nenhuma",
                metodo=monid_instagram.METODO,
                observacoes="Leitura não oficial de publicações públicas pelo Monid; pode parar de funcionar.",
            )
        return resultados

    def run_search_queries(
        self,
        id_execucao: str,
        consultas: List[str],
        live_fetcher: LiveNewsFetcher,
        runner: Optional[QueryRunner] = None,
    ) -> Dict[str, Any]:
        """Roda cada consulta no Google News RSS e registra falhas em erros_coleta."""
        if runner is None:
            runner = QueryRunner(
                http_get=lambda url: live_fetcher._http_get_text(url, max_bytes=2_500_000),
                parse_rss=parse_consulta_rss,
            )
        resultado = runner.run(consultas)

        for r in resultado["relatorio"]:
            if r["status"] == STATUS_ERRO or (r["status"] == STATUS_LIMITE and r.get("erro")):
                self.error_monitor.record_error(
                    id_execucao=id_execucao,
                    componente="BuscaGoogleNewsRSS",
                    alvo_url=r["url"],
                    mensagem=f"Consulta '{r['consulta']}' não concluída: {r['erro']}",
                )

        pendentes = [
            r["consulta"]
            for r in resultado["relatorio"]
            if r["status"] in (STATUS_LIMITE, STATUS_SEM_TEMPO) and not r.get("erro")
        ]
        if pendentes:
            motivo = (
                "limite de requisições do Google News"
                if any(r["status"] == STATUS_LIMITE for r in resultado["relatorio"])
                else f"orçamento de tempo de {runner.budget_seconds:.0f}s esgotado"
            )
            self.error_monitor.record_error(
                id_execucao=id_execucao,
                componente="BuscaGoogleNewsRSS",
                alvo_url="https://news.google.com/rss/search",
                mensagem=f"{len(pendentes)} consultas não executadas ({motivo}): " + "; ".join(pendentes),
            )

        logger.info(resumo_cobertura(resultado))
        return resultado

    def execute_queries(
        self, id_execucao: str, consultas_adicionais: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Executa as 32 consultas obrigatórias da Seção 4 mais consultas derivadas e adicionais,
        cada uma como busca real no Google News RSS (ver `src/query_runner.py`), além do
        G1 MA RSS, do portal da Prefeitura e das fontes cadastradas.
        """
        # Ordem: obrigatórias, derivadas (investigações de Imperatriz) e termos do painel; a cascata
        # (níveis 2 a 4, só usada no fallback) vai por último. Antes a cascata vinha no meio e as
        # derivadas ficavam sem tempo em todo ciclo.
        todas_consultas = list(CONSULTAS_OBRIGATORIAS) + list(CONSULTAS_DERIVADAS)
        if consultas_adicionais:
            for extra in consultas_adicionais:
                termo = str(extra or "").strip()
                if not termo:
                    continue
                # Termo livre do painel ganha o município para não buscar fora de Imperatriz
                if "imperatriz" not in termo.lower():
                    termo = f"{termo} Imperatriz"
                todas_consultas.append(termo)
        todas_consultas += consultas_cascata_ligadas()

        logger.info(
            "Iniciando varredura de %d consultas de pesquisa em Imperatriz (MA)...",
            len(todas_consultas),
        )

        integrations = get_configured_integrations()

        # Carrega todas as fontes cadastradas
        fontes_cadastradas = self.source_manager.load_sources()
        fontes_instagram = [f for f in fontes_cadastradas if "instagram.com" in f.get("url", "").lower()]
        fontes_web = [f for f in fontes_cadastradas if "instagram.com" not in f.get("url", "").lower()]

        # 1. Checagem das fontes Instagram (publicações entram como candidatas quando a API responde)
        candidatos_por_url: Dict[str, Dict[str, Any]] = {}
        for item in self.run_instagram_checks(id_execucao, fontes_instagram):
            candidatos_por_url[item["url"].lower()] = item

        # 2. Varredura de notícias recentes ao vivo (Google News RSS + G1 Maranhão RSS)
        try:
            live_fetcher = LiveNewsFetcher(timeout=8, max_cover_fetches=10)
            live_res = live_fetcher.fetch_recent_news(
                max_items=30, incluir_google_news=False
            )
            for item in live_res.get("itens", []):
                u = item.get("url")
                if u:
                    candidatos_por_url[u.lower()] = item
            for err_msg in live_res.get("erros", []):
                logger.info("Aviso na coleta RSS ao vivo (%s)", mask_secrets(err_msg))
        except Exception as e:
            logger.warning("Coleta RSS ao vivo indisponível neste ciclo: %s", mask_secrets(str(e)))

        # 2b. Execução real de cada consulta (obrigatórias, derivadas e adicionais) no Google News RSS
        busca = self.run_search_queries(id_execucao, todas_consultas, LiveNewsFetcher(timeout=8))
        for item in busca["itens"]:
            u = item.get("url")
            if u and u.lower() not in candidatos_por_url:
                candidatos_por_url[u.lower()] = item

        # 3. Carrega repositório de páginas públicas reais verificadas (base histórica complementar)
        if VERIFIED_CORPUS_PATH.exists():
            try:
                corpus_data = json.loads(VERIFIED_CORPUS_PATH.read_text(encoding="utf-8"))
                for p in corpus_data.get("paginas", []):
                    u = p.get("url")
                    if u and u.lower() not in candidatos_por_url:
                        candidatos_por_url[u.lower()] = p
            except Exception as e:
                self.error_monitor.record_error(
                    id_execucao, "SearchEngine", str(VERIFIED_CORPUS_PATH), "Falha ao carregar corpus verificado", e
                )

        # 4. Consulta às páginas web das fontes cadastradas
        for f in fontes_web:
            url_fonte = f.get("url", "")
            nome_fonte = f.get("nome", "Fonte Web")

            sucesso, msg_status, dados = self.collector.fetch_page(
                url=url_fonte,
                id_execucao=id_execucao,
                fonte_nome=nome_fonte,
            )

            copia = dados.get("origem") == ORIGEM_COPIA_VERIFICADA
            if sucesso and dados.get("imagem_capa") and url_fonte.lower() in candidatos_por_url:
                if not candidatos_por_url[url_fonte.lower()].get("imagem_capa"):
                    candidatos_por_url[url_fonte.lower()]["imagem_capa"] = dados["imagem_capa"]
            if sucesso and copia:
                # O link direto falhou; só a cópia do repositório verificado foi lida.
                self.source_manager.update_source_status(
                    url=url_fonte,
                    status="Link fora do ar (usando cópia verificada)",
                    sucesso=False,
                    erro=msg_status,
                    proxima_acao="Conferir se o endereço da fonte mudou",
                    metodo="Repositório verificado",
                )
            elif sucesso:
                self.source_manager.update_source_status(
                    url=url_fonte,
                    status="Ativa e acessível",
                    sucesso=True,
                    proxima_acao="Monitoramento regular mantido",
                    metodo="HTTP Direto",
                )
            else:
                self.source_manager.update_source_status(
                    url=url_fonte,
                    status="Acesso limitado / Bloqueio",
                    sucesso=False,
                    erro=msg_status,
                    proxima_acao="Verificar conectividade ou chave de API externa",
                    metodo="HTTP Direto",
                )

        return {
            "total_consultas_previstas": busca["total_previstas"],
            "total_consultas_executadas": busca["total_executadas"],
            "consultas": todas_consultas,
            "relatorio_consultas": busca["relatorio"],
            "cobertura_consultas": resumo_cobertura(busca),
            "integracoes_ativas": integrations,
            "itens_coletados": list(candidatos_por_url.values()),
        }
