"""
Ponto de Entrada Principal do Radar de Pautas de Imperatriz, Maranhão.
Coordena coleta, auditoria de fontes, verificação de evidências, classificação editorial,
deduplicação com memória histórica e exportação dos relatórios obrigatórios.
"""
from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from src import regras_notificacao
from src.config import (
    BASE_DIR,
    DB_PATH,
    FONTES_CSV_PATH,
    OUTPUT_DIR,
    get_configured_integrations,
    is_supabase_configured,
    mask_secrets,
)
from src.content_extractor import ContentExtractor, url_http_ou_vazio
from src.database import RadarDatabase, get_database
from src.deduplicator import Deduplicator
from src.editorial_classifier import EditorialClassifier
from src.error_monitor import ErrorMonitor
from src.evidence_store import persist_evidencias
from src.evidence_verifier import EvidenceVerifier
from src.exporter import CSVExporter
from src.feed_cascata import atualizar_motivos_fallback, montar_feed
from src.pautas_ciclo import PautasDoCiclo
from src.geo_classificador import CAMPO_POR_QUE_IMPORTA, classificar as classificar_geo
from src.page_collector import PageCollector
from src.report_generator import ReportGenerator
from src.scheduler import RadarScheduler
from src.search_engine import SearchEngine
from src.source_manager import SourceManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("radar_imperatriz.main")


CONNECTIVITY_PROBE_HOSTS = ("imperatriz.ma.gov.br", "www.google.com", "g1.globo.com")


def has_network(hosts: tuple = CONNECTIVITY_PROBE_HOSTS) -> bool:
    """Retorna True se ao menos um host conhecido resolve no DNS (há internet nesta máquina)."""
    if os.environ.get("RADAR_SKIP_NETWORK_CHECK", "").strip() == "1":
        return True
    for host in hosts:
        try:
            socket.getaddrinfo(host, 443)
            return True
        except OSError:
            continue
    return False


def run_radar_cycle(
    modo: str = "manual",
    delimiter: str = ",",
    consultas_adicionais: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Executa um ciclo completo de inteligência editorial jornalística."""
    start_time = time.time()
    id_execucao = f"EXEC-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    logger.info("=================================================================")
    logger.info("Iniciando Ciclo do Radar de Pautas de Imperatriz: %s", id_execucao)
    logger.info("Modo: %s | Delimitador CSV: '%s'", modo, delimiter)
    logger.info("=================================================================")

    db = get_database(DB_PATH)
    error_monitor = ErrorMonitor(db)
    source_manager = SourceManager(db, FONTES_CSV_PATH)
    page_collector = PageCollector(db, error_monitor)
    search_engine = SearchEngine(db, source_manager, page_collector, error_monitor)
    deduplicator = Deduplicator(db)
    exporter = CSVExporter(db, OUTPUT_DIR)
    report_gen = ReportGenerator(db, OUTPUT_DIR)

    # 1. Registra início da execução
    db.start_execution(id_execucao, modo=modo)
    try:
        return _executar_ciclo(
            id_execucao=id_execucao,
            start_time=start_time,
            delimiter=delimiter,
            consultas_adicionais=consultas_adicionais,
            db=db,
            error_monitor=error_monitor,
            source_manager=source_manager,
            search_engine=search_engine,
            deduplicator=deduplicator,
            exporter=exporter,
            report_gen=report_gen,
        )
    except Exception as exc:
        registrar_falha_execucao(db, id_execucao, start_time, exc)
        raise


def exportar_tabelas_csv() -> bool:
    """CSV de histórico e pendências: sempre no SQLite local; no Supabase só se pedido."""
    raw = os.environ.get("RADAR_EXPORTAR_TABELAS_CSV", "").strip().lower()
    if raw in ("1", "true", "sim", "on"):
        return True
    if raw in ("0", "false", "nao", "não", "off"):
        return False
    return not is_supabase_configured()


def calcular_cascata(db: Any, pautas: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Monta o feed em cascata e grava nível, município e motivo do fallback nas pautas.

    Recebe também as arquivadas: elas não voltam ao feed, mas barram duplicatas do mesmo fato.
    `pautas` é a lista do ciclo (já com as arquivadas); sem ela, lê do banco.
    Uma falha aqui não derruba a coleta (o feed é recalculado pela API ao abrir o painel).
    """
    try:
        if pautas is None:
            pautas = db.get_all_pautas(incluir_arquivadas=True)
        feed = montar_feed(pautas)
        atualizar_motivos_fallback(db, pautas, feed)
        logger.info(
            "Feed em cascata: %d válidas (mínimo %d), nível usado %s em %s h%s.",
            feed["pautas_validas"],
            feed["minimo"],
            feed["nivel_usado"] or "nenhum",
            feed["janela_usada_horas"],
            " (fallback)" if feed["fallback_ativo"] else "",
        )
        return feed
    except Exception as exc:  # noqa: BLE001
        logger.warning("Feed em cascata não calculado: %s", mask_secrets(str(exc)))
        return {}


def contar_fontes_com_falha(fontes_do_ciclo: List[Dict[str, Any]], fontes_db: List[Dict[str, Any]]) -> int:
    """Fontes deste ciclo com erro/bloqueio. Linhas antigas do banco que não estão mais no ciclo
    (endereços trocados no fontes.csv) não contam."""
    urls = {str(f.get("url") or "").lower() for f in fontes_do_ciclo}
    return sum(
        1 for f in fontes_db
        if str(f.get("url") or "").lower() in urls
        and ("bloqueio" in str(f.get("situacao_funcionamento") or "").lower() or f.get("erro_identificado"))
    )


def situacao_da_execucao(fontes_consultadas: int, fontes_com_falha: int) -> str:
    """CONCLUIDA no caso normal; PARCIAL quando mais da metade das fontes falhou."""
    if fontes_consultadas > 0 and fontes_com_falha * 2 > fontes_consultadas:
        return "PARCIAL"
    return "CONCLUIDA"


def registrar_falha_execucao(db: Any, id_execucao: str, start_time: float, exc: BaseException) -> None:
    """Fecha a execução como FALHOU para ela não ficar presa em EM_ANDAMENTO no histórico."""
    msg = mask_secrets(f"{type(exc).__name__}: {exc}")[:500]
    logger.error("Execução %s falhou: %s", id_execucao, msg)
    try:
        db.finish_execution(
            id_execucao=id_execucao,
            fontes_consultadas=0,
            fontes_com_falha=0,
            paginas_lidas=0,
            pautas_novas=0,
            pautas_atualizadas=0,
            duplicidades_eliminadas=0,
            itens_descartados=0,
            duracao_segundos=time.time() - start_time,
            situacao_execucao="FALHOU",
            resumo={"erro": msg},
        )
    except Exception as exc_registro:  # noqa: BLE001 - não esconder o erro original
        logger.error(
            "Não foi possível registrar a falha da execução %s: %s",
            id_execucao,
            mask_secrets(str(exc_registro)),
        )


def _executar_ciclo(
    id_execucao: str,
    start_time: float,
    delimiter: str,
    consultas_adicionais: Optional[List[str]],
    db: Any,
    error_monitor: ErrorMonitor,
    source_manager: SourceManager,
    search_engine: SearchEngine,
    deduplicator: Deduplicator,
    exporter: CSVExporter,
    report_gen: ReportGenerator,
) -> Dict[str, Any]:
    """Coleta, processamento e exportação de um ciclo já registrado como EM_ANDAMENTO."""

    # 1.1 Sem DNS/internet, todas as fontes falhariam com o mesmo erro: encerra a execução
    # com um único registro em vez de marcar cada fonte como quebrada.
    if not has_network():
        msg = (
            "Sem conexão com a internet (DNS não resolveu nenhum host de teste: "
            + ", ".join(CONNECTIVITY_PROBE_HOSTS)
            + "). Coleta não realizada; fontes não foram marcadas como falhas."
        )
        logger.error(msg)
        error_monitor.record_error(id_execucao, "VerificadorConectividade", "dns://", msg)
        duracao = time.time() - start_time
        db.finish_execution(
            id_execucao=id_execucao,
            fontes_consultadas=0,
            fontes_com_falha=0,
            paginas_lidas=0,
            pautas_novas=0,
            pautas_atualizadas=0,
            duplicidades_eliminadas=0,
            itens_descartados=0,
            duracao_segundos=duracao,
            situacao_execucao="SEM_REDE",
            resumo={"erro": msg},
        )
        return {
            "id_execucao": id_execucao,
            "situacao_execucao": "SEM_REDE",
            "erro": msg,
            "duracao_segundos": duracao,
            "fontes_consultadas": 0,
            "paginas_lidas": 0,
            "pautas_novas": 0,
            "pautas_atualizadas": 0,
            "duplicidades_eliminadas": 0,
            "itens_descartados": 0,
            "arquivos_gerados": {},
        }

    # 2. Carrega fontes e executa pesquisa
    fontes_carregadas = source_manager.load_sources()
    search_results = search_engine.execute_queries(id_execucao, consultas_adicionais)
    itens_coletados = search_results.get("itens_coletados", [])

    logger.info(
        "Varredura concluída. %d fontes cadastradas, %d páginas candidatas recolhidas.",
        len(fontes_carregadas),
        len(itens_coletados),
    )

    # 3. Pautas já persistidas: a tabela inteira é lida uma vez por ciclo (tráfego do Supabase)
    pautas_ciclo = PautasDoCiclo(db)
    existing_pautas = pautas_ciclo.lista

    pautas_novas_salvas: List[Dict[str, Any]] = []
    pautas_atualizadas_contador = 0
    duplicidades_eliminadas_contador = 0
    itens_descartados_contador = 0

    # 4. Processamento individual de cada descoberta
    for raw_item in itens_coletados:
        # Links e capas vêm de sites de terceiros: só http(s) entra no banco e no painel.
        raw_item["url"] = url_http_ou_vazio(raw_item.get("url"))
        if raw_item.get("imagem_capa"):
            raw_item["imagem_capa"] = url_http_ou_vazio(raw_item.get("imagem_capa"))
        url = raw_item.get("url", "")
        titulo = raw_item.get("titulo", "Sem título")

        # A. Critérios de Exclusão Editorial (Seção 7)
        deve_descartar, motivo_descarte = EditorialClassifier.evaluate_exclusion(raw_item)
        if deve_descartar:
            itens_descartados_contador += 1
            db.log_discarded_item(id_execucao, url, titulo, motivo_descarte)
            logger.info("Item descartado editorialmente (%s): %s", url, motivo_descarte)
            continue

        # B. Extração de Entidades e Higienização (Seção 6 e 14)
        texto = raw_item.get("conteudo_integral", "")
        sanitized = ContentExtractor.sanitize_text(texto)
        docs = ContentExtractor.extract_document_identifiers(sanitized)
        locais = ContentExtractor.extract_locations(sanitized)
        valores = ContentExtractor.extract_monetary_values(sanitized)

        # Atualiza o item com as informações extraídas
        raw_item["documentos_citados"] = sorted(
            list(set(raw_item.get("documentos_citados", []) + docs))
        )
        if locais and not raw_item.get("bairros_locais_instituicoes"):
            raw_item["bairros_locais_instituicoes"] = "; ".join(locais)

        # C. Verificação de Evidências e Aplicação das Regras de Segurança (Seção 6, 9 e 14)
        verif_data = EvidenceVerifier.verify_and_classify(raw_item)
        nivel_verificacao = verif_data["nivel_verificacao"]
        evidencias_texto = verif_data["evidencias_verificadas"]
        detalhes_denuncia = verif_data["detalhes_denuncia"]
        pendencias_confirmacao = verif_data.get("pendencias_confirmacao", "")
        if pendencias_confirmacao:
            pend_atual = (raw_item.get("informacoes_pendentes") or "").strip()
            if pendencias_confirmacao not in pend_atual:
                raw_item["informacoes_pendentes"] = f"{pend_atual} {pendencias_confirmacao}".strip()

        # D. Cálculo da Pontuação Editorial (Seção 8)
        pontuacao, prioridade, justificativa, emergencia = EditorialClassifier.calculate_score(raw_item)

        # D2. Classificação geográfica (feed em cascata). Não altera a pontuação acima.
        geo = classificar_geo(raw_item)

        # E. Deduplicação e Memória Histórica (Seção 11)
        tipo_resultado, match_pauta, payload = deduplicator.process_discovery(
            raw_item, id_execucao, existing_pautas
        )

        if tipo_resultado == "DUPLICATA_CONSOLIDADA" and match_pauta and payload:
            duplicidades_eliminadas_contador += 1
            pautas_atualizadas_contador += 1
            if raw_item.get("imagem_capa") and not match_pauta.get("imagem_capa"):
                payload["imagem_capa"] = raw_item["imagem_capa"]
            pautas_ciclo.marcar_alteradas([match_pauta["id_pauta"]])
            db.update_existing_pauta(
                id_pauta=match_pauta["id_pauta"],
                updates=payload,
                id_execucao=id_execucao,
                tipo_mudanca="CONSOLIDACAO_FONTES",
                descricao_mudanca=f"Incorporada nova fonte ({raw_item.get('fonte_nome')}) e evidências adicionais.",
            )
            persist_evidencias(
                db,
                match_pauta["id_pauta"],
                payload.get("evidencias_verificadas", ""),
                match_pauta.get("url_original", url),
            )
            logger.info("Pauta %s consolidada com nova fonte.", match_pauta["id_pauta"])

        elif tipo_resultado == "DUPLICATA_IGNORADA":
            duplicidades_eliminadas_contador += 1
            if raw_item.get("imagem_capa") and match_pauta and not match_pauta.get("imagem_capa"):
                pautas_ciclo.marcar_alteradas([match_pauta["id_pauta"]])
                db.update_pauta_imagem_capa(match_pauta["id_pauta"], raw_item["imagem_capa"])
                match_pauta["imagem_capa"] = raw_item["imagem_capa"]
            logger.info("Duplicata já indexada ignorada sem alterações: %s", url)

        else:
            # Pauta Nova (Inédita)
            used_ids = {p.get("id_pauta", "") for p in existing_pautas}
            seq_num = len(existing_pautas) + len(pautas_novas_salvas) + 1
            ym = datetime.now().strftime("%Y%m")
            id_pauta = f"PAUTA-IMP-{ym}-{seq_num:04d}"
            while id_pauta in used_ids:
                seq_num += 1
                id_pauta = f"PAUTA-IMP-{ym}-{seq_num:04d}"

            # Resumo em até três linhas
            resumo_linhas = raw_item.get("resumo_3_linhas")
            if not resumo_linhas:
                # Constrói resumo objetivo a partir dos fatos confirmados
                fatos_lista = raw_item.get("fatos_confirmados", [])
                if fatos_lista:
                    resumo_linhas = " ".join(fatos_lista[:2])
                else:
                    resumo_linhas = sanitized[:250] + "..."

            pauta_dict = {
                "id_pauta": id_pauta,
                "prioridade": prioridade,
                "pontuacao_editorial": pontuacao,
                "justificativa_pontuacao": justificativa,
                "emergencia_sinalizada": emergencia,
                "categoria": raw_item.get("categoria_sugerida", "Pautas de serviço público"),
                "tema_especifico": raw_item.get("tema_especifico", "Geral"),
                "titulo_jornalistico": titulo,
                "titulo_normalizado": Deduplicator.normalize_title(titulo),
                "resumo_3_linhas": resumo_linhas,
                "descricao_detalhada": raw_item.get("conteudo_integral", ""),
                "fonte_principal": raw_item.get("fonte_nome", "Busca Web Aberta"),
                "url_original": url,
                "veiculo_instituicao": raw_item.get("veiculo_instituicao", raw_item.get("fonte_nome", "")),
                "autor": raw_item.get("autor", "Redação / Assessoria"),
                "data_publicacao": raw_item.get("data_publicacao", ""),
                "data_acontecimento": raw_item.get("data_acontecimento", raw_item.get("data_publicacao", "")),
                "data_hora_coleta": datetime.now().isoformat(timespec="seconds"),
                "fontes_complementares": "",
                "urls_complementares": "",
                "evidencias_verificadas": evidencias_texto,
                "angulo_jornalistico": raw_item.get("angulo_jornalistico", "Impacto direto na população de Imperatriz."),
                "publico_afetado": raw_item.get("publico_afetado", "Moradores de Imperatriz (MA)"),
                "bairros_locais_instituicoes": raw_item.get("bairros_locais_instituicoes", "Imperatriz (MA)"),
                "formato_sugerido": raw_item.get("formato_sugerido", "Matéria jornalística"),
                "nivel_verificacao": nivel_verificacao,
                "informacoes_pendentes": raw_item.get("informacoes_pendentes", ""),
                "proxima_acao_recomendada": raw_item.get("proxima_acao_recomendada", ""),
                "situacao_editorial": "Pauta Inédita / Sugerida para Pauta",
                "id_pauta_relacionada": raw_item.get("id_pauta_relacionada", ""),
                "identificadores_documentos": "; ".join(raw_item.get("documentos_citados", [])),
                "detalhes_denuncia": detalhes_denuncia,
                "motivo_selecao": (
                    f"Relevância editorial: pontuação {pontuacao}/100 (impacto, atualidade e interesse público). "
                    f"Nível de verificação: {nivel_verificacao}."
                ),
                "imagem_capa": raw_item.get("imagem_capa", ""),
                "nivel_geografico": geo["nivel_geografico"],
                "municipio": geo["municipio"],
                "motivo_fallback": "",
                CAMPO_POR_QUE_IMPORTA: geo.get(CAMPO_POR_QUE_IMPORTA, ""),
            }
            if geo["nivel_geografico"] != "N1" and pauta_dict["bairros_locais_instituicoes"] == "Imperatriz (MA)":
                pauta_dict["bairros_locais_instituicoes"] = geo["municipio"] or "Local a confirmar"

            pautas_ciclo.marcar_alteradas([id_pauta])
            db.insert_pauta(pauta_dict, id_execucao)
            persist_evidencias(db, id_pauta, evidencias_texto, url)
            pautas_novas_salvas.append(pauta_dict)
            existing_pautas.append(pauta_dict)

            # Se houver pendências de apuração ou for categoria de denúncia, alimenta pendencias_apuracao
            if raw_item.get("informacoes_pendentes") or nivel_verificacao in ("Parcialmente confirmado", "Exige apuração"):
                db.upsert_pendencia(
                    id_pauta=id_pauta,
                    questao_pendente=raw_item.get("informacoes_pendentes") or "Verificação de desdobramentos operacionais e manifestação das partes",
                    documento_necessario="; ".join(raw_item.get("documentos_citados", [])) or "Certidões oficiais e relatórios de medição",
                    instituicao_ou_pessoa=raw_item.get("veiculo_instituicao") or "Secretarias municipais e assessorias",
                    evidencia_disponivel=evidencias_texto,
                    proxima_acao=raw_item.get("proxima_acao_recomendada") or "Solicitar esclarecimentos formais via assessoria de comunicação",
                    status_apuracao="Pendente de Checagem",
                )

    duracao = time.time() - start_time

    # 5. Total de fontes com falha de consulta (só as que entraram neste ciclo)
    fontes_com_falha_contador = contar_fontes_com_falha(fontes_carregadas, db.get_all_fontes())

    # 5b. Feed em cascata geográfica: grava nível/motivo do fallback e resume a rodada.
    cascata = calcular_cascata(db, pautas_ciclo.atualizar())

    # 6. Finaliza registro da execução (PARCIAL se mais da metade das fontes falhou)
    situacao = situacao_da_execucao(len(fontes_carregadas), fontes_com_falha_contador)
    # A cascata só grava colunas geográficas, já aplicadas na lista; nova releitura é só por id.
    todas_pautas_consolidadas = pautas_ciclo.atualizar()
    db.finish_execution(
        id_execucao=id_execucao,
        fontes_consultadas=len(fontes_carregadas),
        fontes_com_falha=fontes_com_falha_contador,
        paginas_lidas=len(itens_coletados),
        pautas_novas=len(pautas_novas_salvas),
        pautas_atualizadas=pautas_atualizadas_contador,
        duplicidades_eliminadas=duplicidades_eliminadas_contador,
        itens_descartados=itens_descartados_contador,
        duracao_segundos=duracao,
        situacao_execucao=situacao,
        resumo={
            "novas": len(pautas_novas_salvas),
            "atualizadas": pautas_atualizadas_contador,
            "descartadas": itens_descartados_contador,
            "cascata": {
                "nivel_usado": cascata.get("nivel_usado", ""),
                "janela_usada_horas": cascata.get("janela_usada_horas", 0),
                "pautas_validas": cascata.get("pautas_validas", 0),
                "minimo": cascata.get("minimo", 0),
                "fallback_ativo": cascata.get("fallback_ativo", False),
                "contagem_por_nivel": cascata.get("contagem_por_nivel", {}),
            },
        },
        cascata=cascata,
    )

    # 7. Geração dos Arquivos de Saída Obrigatórios (Seção 12)
    path_pautas_csv = exporter.export_pautas_novas(pautas_novas_salvas, delimiter=delimiter)
    # Histórico e pendências em CSV leem tabelas inteiras e ninguém serve esses arquivos no
    # servidor (Render + Supabase): lá só saem se RADAR_EXPORTAR_TABELAS_CSV=1.
    exportar_tabelas = exportar_tabelas_csv()
    path_exec_csv = exporter.export_historico_execucoes(delimiter=delimiter) if exportar_tabelas else ""
    path_fontes_csv = exporter.export_fontes_status(delimiter=delimiter)
    path_pendencias_csv = (
        exporter.export_pendencias_apuracao(delimiter=delimiter) if exportar_tabelas else ""
    )
    path_consultas_csv = exporter.export_consultas_status(
        search_results.get("relatorio_consultas", []), delimiter=delimiter
    )

    # 8. Geração do Relatório Markdown (output/clipping_do_dia.md)
    limitacoes_str = (
        "Monitoramento de perfis do Instagram exige credencial institucional na Meta Graph API "
        "(plataforma impõe login wall contra requisições web abertas sem autenticação). "
        "A checagem automática classifica relevância e registra publicações; não substitui a consulta ao "
        "documento primário nem o contraditório, exigidos para marcar uma pauta como \"Confirmado\". "
        + search_results.get("cobertura_consultas", "")
    ).strip()
    metricas_relatorio = {
        "janela_pesquisa": "Últimas 24h a 48h (Prioridade) / 7 a 30 dias (Acompanhamento e Histórico)",
        "fontes_consultadas": len(fontes_carregadas),
        "paginas_lidas": len(itens_coletados),
        "pautas_encontradas": len(todas_pautas_consolidadas),
        "pautas_novas": len(pautas_novas_salvas),
        "pautas_atualizadas": pautas_atualizadas_contador,
        "itens_descartados": itens_descartados_contador,
    }
    path_clipping_md = report_gen.generate_clipping(
        id_execucao=id_execucao,
        metricas=metricas_relatorio,
        pautas_selecionadas=todas_pautas_consolidadas,
        limitacoes_acesso=limitacoes_str,
    )

    logger.info("=================================================================")
    logger.info("Execução %s terminou (%s) em %.2f segundos.", id_execucao, situacao, duracao)
    logger.info("- Pautas novas identificadas: %d", len(pautas_novas_salvas))
    logger.info("- Pautas atualizadas: %d", pautas_atualizadas_contador)
    logger.info("- Duplicidades eliminadas: %d", duplicidades_eliminadas_contador)
    logger.info("- Itens descartados: %d", itens_descartados_contador)
    logger.info("- Arquivos gerados em: %s", OUTPUT_DIR)
    logger.info("=================================================================")

    return {
        "id_execucao": id_execucao,
        "situacao_execucao": situacao,
        "duracao_segundos": duracao,
        "fontes_consultadas": len(fontes_carregadas),
        "paginas_lidas": len(itens_coletados),
        "pautas_novas": len(pautas_novas_salvas),
        # Para a notificação push: as mais bem pontuadas primeiro.
        "pautas_novas_titulos": [
            p.get("titulo_jornalistico", "")
            for p in sorted(pautas_novas_salvas, key=lambda p: -float(p.get("pontuacao_editorial") or 0))[:3]
        ],
        # Ids de todas as pautas novas (mais bem pontuadas primeiro): o link da notificação leva
        # o app a mostrá-las no topo do feed, destacadas.
        "pautas_novas_ids": [
            str(p.get("id_pauta") or "")
            for p in sorted(pautas_novas_salvas, key=lambda p: -float(p.get("pontuacao_editorial") or 0))
            if p.get("id_pauta")
        ],
        # Só estas viram push na hora (src/regras_notificacao.py); as demais vão para o resumo das 7h.
        "pautas_novas_criticas": regras_notificacao.criticas(pautas_novas_salvas),
        "pautas_atualizadas": pautas_atualizadas_contador,
        "duplicidades_eliminadas": duplicidades_eliminadas_contador,
        "itens_descartados": itens_descartados_contador,
        "arquivos_gerados": {
            "pautas_novas_csv": str(path_pautas_csv),
            "clipping_do_dia_md": str(path_clipping_md),
            "historico_execucoes_csv": str(path_exec_csv),
            "fontes_status_csv": str(path_fontes_csv),
            "pendencias_apuracao_csv": str(path_pendencias_csv),
            "consultas_status_csv": str(path_consultas_csv),
        },
        "consultas_previstas": search_results.get("total_consultas_previstas", 0),
        "consultas_executadas": search_results.get("total_consultas_executadas", 0),
        "cobertura_consultas": search_results.get("cobertura_consultas", ""),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Radar de Pautas de Imperatriz (MA) - Central de Inteligência Editorial"
    )
    parser.add_argument(
        "--mode",
        choices=["manual", "scheduled"],
        default="manual",
        help="Modo de execução: 'manual' (sob demanda) ou 'scheduled' (agendado periódico)",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=3600,
        help="Intervalo em segundos para execução no modo agendado (padrão: 3600s = 1 hora)",
    )
    parser.add_argument(
        "--delimiter",
        default=",",
        help="Delimitador dos arquivos CSV (padrão: ',' ou ';' para planilhas brasileiras)",
    )
    parser.add_argument(
        "--add-source",
        nargs=5,
        metavar=("NOME", "TIPO", "URL", "PRIORIDADE", "TEMAS"),
        help="Cadastra nova fonte sem modificar código: Nome Tipo URL Prioridade Temas",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Exibe o status do banco de dados e das fontes cadastradas",
    )

    args = parser.parse_args()

    db = get_database(DB_PATH)
    source_mgr = SourceManager(db, FONTES_CSV_PATH)

    if args.add_source:
        nome, tipo, url, prioridade, temas = args.add_source
        source_mgr.register_new_source(
            nome=nome,
            tipo=tipo,
            url=url,
            prioridade=prioridade,
            temas=temas,
            persist_csv=True,
        )
        print(f"Fonte '{nome}' cadastrada com sucesso!")
        return

    if args.status:
        fontes = db.get_all_fontes()
        pautas = db.get_all_pautas()
        execucoes = db.get_all_execucoes()
        backend_name = getattr(db, "backend_name", "sqlite")
        print("--- STATUS DO RADAR DE IMPERATRIZ ---")
        print(f"Backend de Dados: {backend_name}")
        print(f"Banco de Dados: {getattr(db, 'db_path', None) or 'Supabase PostgreSQL'}")
        print(f"Total de Fontes Cadastradas: {len(fontes)}")
        print(f"Total de Pautas Armazenadas: {len(pautas)}")
        print(f"Total de Execuções Registradas: {len(execucoes)}")
        return

    scheduler = RadarScheduler(db, run_radar_cycle)

    if args.mode == "manual":
        scheduler.run_manual(delimiter=args.delimiter)
    elif args.mode == "scheduled":
        scheduler.run_scheduled_loop(interval_seconds=args.interval, delimiter=args.delimiter)


if __name__ == "__main__":
    main()
