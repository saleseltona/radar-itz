"""Rotas de pautas, fontes, clipping, estatísticas e telemetria.

Métodos do RadarAPIHandler (src/web_server.py), que confere token, limite e banco antes de chamar.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.url_segura import motivo_url_nao_publica
from src.config import ANA_ESTACAO_IMPERATRIZ_CODIGO, FONTES_CSV_PATH, OUTPUT_DIR
from src import fila_apuracao
from src.feed_cascata import montar_feed
from src.geo_classificador import campos_geo_da_pauta, rotulo_escopo
from src.report_generator import garantir_clipping
from src.source_manager import SourceManager
from src import agrupamento
from src import status_fontes
from src import busca_pautas
from src.triagem import classificar as classificar_triagem, hoje_imperatriz, ordenar_por_relevancia

from src.rotas.comum import (
    CAMPOS_FORA_DO_PAINEL,
    PRIORIDADES_FONTE,
    _texto_curto,
    paginar_lista,
)

ROTAS_GET = {
    "/api/pautas": "_get_pautas",
    "/api/pautas/arquivadas": "_get_pautas_arquivadas",
    "/api/pautas/busca": "_get_pautas_busca",
    "/api/pautas/cascata": "_get_pautas_cascata",
    "/api/stats": "_get_stats",
    "/api/clipping": "_get_clipping",
    "/api/export/csv": "_get_export_csv",
    "/export/pautas.csv": "_get_export_csv",
    "/api/fontes": "_get_fontes",
    "/api/pendencias": "_get_pendencias",
    "/api/telemetria": "_get_telemetria",
    "/api/apuracao/fila": "_get_apuracao_fila",
    "/api/pautas/rascunho": "_get_pauta_rascunho",
}

ROTAS_POST = {
    "/api/pautas/arquivar": "_post_pautas_arquivar",
    "/api/pautas/arquivar-lote": "_post_pautas_arquivar_lote",
    "/api/pautas/separar": "_post_pautas_separar",
    "/api/fontes": "_post_fontes",
    "/api/apuracao/fila": "_post_apuracao_fila",
}


def chegou_em_utc(valor: Any) -> str:
    """`data_hora_coleta` (gravada com datetime.now() do servidor, sem fuso) em ISO UTC com "Z"."""
    texto = str(valor or "").strip()
    if not texto:
        return ""
    try:
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return ""
    # Sem fuso = hora local do servidor (no Render, UTC); astimezone() resolve os dois casos.
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RotasPautas:
    def _get_pautas(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Listar pautas (suporta ?sort=recentes|score|relevancia, ?dias=N, ?arquivadas=hide|only|all)"""
        sort_mode = query.get("sort", ["recentes"])[0]
        dias_str = query.get("dias", ["0"])[0]
        arq_mode = query.get("arquivadas", ["hide"])[0].strip().lower()
        por_relevancia = sort_mode == "relevancia"
        pautas = db.get_all_pautas(
            order_by="recentes" if por_relevancia else sort_mode,
            incluir_arquivadas=(arq_mode == "all"),
            somente_arquivadas=(arq_mode == "only"),
        )
        try:
            dias = int(dias_str)
        except ValueError:
            dias = 0
        if dias > 0:
            today = datetime.now().date()
            filtradas = []
            for p in pautas:
                dt_str = (p.get("data_publicacao") or p.get("data_hora_coleta") or "")[:10]
                try:
                    d = datetime.strptime(dt_str, "%Y-%m-%d").date()
                    if (today - d).days <= dias:
                        filtradas.append(p)
                except ValueError:
                    pass
            pautas = filtradas
        # As arquivadas são milhares e não precisam de grupo: só a página pedida é classificada.
        limite_str = query.get("limite", [""])[0].strip()
        envelope = None
        if limite_str and arq_mode == "only" and not por_relevancia:
            envelope = paginar_lista(pautas, query.get("pagina", ["1"])[0], limite_str)
            pautas = envelope["items"]
        # Triagem em três eixos (relevância, urgência, verificação), calculada na leitura: não grava
        # nada e não muda a nota antiga. Ver src/triagem.py.
        hoje = hoje_imperatriz()
        pautas = [dict(p, triagem=classificar_triagem(p, hoje)) for p in pautas]
        # Mesmo fato em várias pautas ativas: o painel junta num card só (src/agrupamento.py).
        if arq_mode == "hide":
            agrupamento.aplicar(pautas)
        if por_relevancia:
            pautas = ordenar_por_relevancia(pautas)
        if query.get("campos", [""])[0].strip().lower() == "painel":
            pautas = [{k: v for k, v in p.items() if k not in CAMPOS_FORA_DO_PAINEL} for p in pautas]
            # Selo de escopo: pautas antigas, gravadas antes da cascata, são classificadas na hora.
            for p in pautas:
                if not p.get("nivel_geografico"):
                    geo = campos_geo_da_pauta(p)
                    p["nivel_geografico"] = geo["nivel_geografico"]
                    p["municipio"] = geo.get("municipio", "")
                p["escopo"] = rotulo_escopo(p["nivel_geografico"], p.get("municipio", ""))
                # Quando a pauta chegou ao Radar (1ª coleta), com fuso: o painel põe as que chegaram
                # nas últimas horas no topo do feed, que é o que a notificação avisou.
                p["chegou_em"] = chegou_em_utc(p.get("data_hora_coleta"))
        if envelope is not None:
            self.send_json_response(dict(envelope, items=pautas))
            return
        if limite_str:
            self.send_json_response(paginar_lista(pautas, query.get("pagina", ["1"])[0], limite_str))
            return
        self.send_json_response(pautas)

    def _get_pautas_busca(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Busca em todas as pautas, ativas e arquivadas (src/busca_pautas.py). `?q=` e `?limite=`."""
        q = query.get("q", [""])[0].strip()
        try:
            limite = int(query.get("limite", [str(busca_pautas.LIMITE_PADRAO)])[0])
        except ValueError:
            limite = busca_pautas.LIMITE_PADRAO
        if len(q) < 2:
            self.send_json_response({"q": q, "termos": [], "total": 0, "itens": []})
            return
        res = busca_pautas.buscar(db.get_all_pautas(incluir_arquivadas=True), q, limite)
        hoje = hoje_imperatriz()
        res["itens"] = [
            dict({k: v for k, v in p.items() if k not in CAMPOS_FORA_DO_PAINEL}, triagem=classificar_triagem(p, hoje))
            for p in res["itens"]
        ]
        self.send_json_response(res)

    def _get_pautas_cascata(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Feed em cascata geográfica: ids na ordem do feed, nível, motivo do fallback e contadores.

        Lê também as arquivadas só para barrar duplicatas do mesmo fato; nenhuma volta ao feed.
        `?minimo=N` (1 a 50) muda o mínimo só nesta consulta.
        """
        minimo = None
        bruto = query.get("minimo", [""])[0].strip()
        if bruto:
            try:
                minimo = max(1, min(50, int(bruto)))
            except ValueError:
                minimo = None
        pautas = db.get_all_pautas(incluir_arquivadas=True)
        self.send_json_response(montar_feed(pautas, minimo=minimo))

    def _get_pautas_arquivadas(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        self.send_json_response(db.get_all_pautas_arquivadas())

    def _get_stats(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Estatísticas consolidadas"""
        pautas = db.get_all_pautas(incluir_arquivadas=False)
        pautas_arquivadas = db.get_all_pautas_arquivadas()
        total_execucoes, ultima_execucao = db.resumo_execucoes()
        fontes = db.get_all_fontes()
        # Só a quantidade: contada no banco, sem baixar a tabela de pendências inteira.
        contar = getattr(db, "contar_pendencias", None)
        total_pendencias = int(contar()) if callable(contar) else len(db.get_all_pendencias())
        pncp_resumo = db.get_pncp_resumo()
        today = datetime.now().date()
        pautas_48h = 0
        pautas_7d = 0
        for p in pautas:
            dt_str = (p.get("data_publicacao") or p.get("data_hora_coleta") or "")[:10]
            try:
                age = (today - datetime.strptime(dt_str, "%Y-%m-%d").date()).days
                if age <= 2:
                    pautas_48h += 1
                if age <= 7:
                    pautas_7d += 1
            except ValueError:
                pass
        stats = {
            "total_pautas": len(pautas),
            "pautas_arquivadas": len(pautas_arquivadas),
            "emergencias": sum(
                1
                for p in pautas
                if p.get("prioridade") == "Emergência" or p.get("emergencia_sinalizada")
            ),
            "em_apuracao": sum(1 for p in pautas if p.get("nivel_verificacao") != "Confirmado"),
            "total_execucoes": total_execucoes,
            "ultima_execucao": ultima_execucao,
            "total_fontes": len(fontes),
            "fontes_status": status_fontes.resumo(status_fontes.com_status(fontes)),
            "total_pendencias": total_pendencias,
            "pautas_48h": pautas_48h,
            "pautas_7d": pautas_7d,
            "total_contratos_pncp": pncp_resumo.get("total_contratos", 0),
            "valor_total_pncp": pncp_resumo.get("valor_total_global", 0.0),
            "por_ano_pncp": pncp_resumo.get("por_ano", {}),
            "storage_backend": getattr(db, "backend_name", "sqlite"),
        }
        self.send_json_response(stats)

    def _get_clipping(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        clipping_file = garantir_clipping(db, OUTPUT_DIR)
        if clipping_file is not None:
            raw = clipping_file.read_text(encoding="utf-8").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_error(404, "Clipping não encontrado")

    def _get_export_csv(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Exportar CSV"""
        csv_file = OUTPUT_DIR / "pautas_novas.csv"
        if not csv_file.exists():
            pautas = db.get_all_pautas()
            from src.exporter import CSVExporter

            CSVExporter(db).export_pautas_novas(pautas)

        data = csv_file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="pautas_imperatriz.csv"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _get_fontes(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Fontes cadastradas"""
        # Cada fonte leva `status_real` (estado, rótulo e detalhe) e as que falham vêm primeiro.
        fontes = status_fontes.com_status(db.get_all_fontes())
        self.send_json_response(fontes)

    def _get_pendencias(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Dossiês / Pendências de apuração"""
        pendencias = db.get_pendencias_detalhadas()
        self.send_json_response(pendencias)

    def _get_telemetria(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Telemetria honesta do Rio Tocantins (Estação ANA 23800000)"""
        ana_token = os.environ.get("ANA_TELEMETRIA_TOKEN", "").strip()
        pautas = db.get_all_pautas(order_by="recentes", incluir_arquivadas=False)
        alertas_rio = []
        for p in pautas:
            txt = f"{p.get('titulo_jornalistico', '')} {p.get('resumo_3_linhas', '')} {p.get('bairros_locais_instituicoes', '')}".lower()
            if any(k in txt for k in ("rio tocantins", "defesa civil", "alagamento", "inmet", "chuva", "enchente")):
                alertas_rio.append(
                    {
                        "id_pauta": p.get("id_pauta", ""),
                        "titulo_jornalistico": p.get("titulo_jornalistico", ""),
                        "data_publicacao": p.get("data_publicacao", ""),
                        "url_original": p.get("url_original", ""),
                    }
                )
            if len(alertas_rio) >= 3:
                break

        self.send_json_response(
            {
                "estacao_codigo": ANA_ESTACAO_IMPERATRIZ_CODIGO,
                "estacao_nome": "Estação Fluviométrica Imperatriz (Rio Tocantins)",
                "configurada_api_ana": bool(ana_token),
                "status": (
                    "Credencial ANA detectada — consulte portal oficial para validação de série telemétrica."
                    if ana_token
                    else "Aguardando credencial ANA (ANA_TELEMETRIA_TOKEN)"
                ),
                "nivel_atual": None,
                "nota_transparencia": (
                    "A API automática do HidroWeb/ANA exige cadastro prévio via telemetria@ana.gov.br. "
                    "Nenhum nível fictício é exibido sem leitura oficial autenticada."
                ),
                "url_oficial": "https://www.snirh.gov.br/hidrotelemetria/gerarGrafico.aspx",
                "url_defesa_civil": "https://imperatriz.ma.gov.br/defesa-civil",
                "alertas_locais": alertas_rio,
            }
        )

    def _get_apuracao_fila(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Fila de apuração: só o que a redação escolheu apurar (não as pendências automáticas)."""
        itens = db.listar_fila_apuracao(fila_apuracao.STATUS_FILA)
        self.send_json_response({"itens": itens, "contagem": fila_apuracao.resumo(itens)})

    def _get_pauta_rascunho(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Rascunho de matéria (sem IA) a partir da pauta, da pendência e das pautas do mesmo fato."""
        id_pauta = str(query.get("id", [""])[0] or "").strip()
        if not id_pauta:
            self.send_json_response({"erro": "Informe ?id= da pauta."}, status=400)
            return
        achadas = db.get_pautas_por_ids([id_pauta])
        if not achadas:
            self.send_json_response({"erro": "Pauta não encontrada."}, status=404)
            return
        pauta = achadas[0]
        relacionadas: List[Dict[str, Any]] = []
        rel = str(pauta.get("id_pauta_relacionada") or "").strip()
        if rel and rel != id_pauta:
            relacionadas = db.get_pautas_por_ids([rel])
        rascunho = fila_apuracao.montar_rascunho(pauta, db.get_pendencia(id_pauta), relacionadas)
        self.send_json_response({"ok": True, "id_pauta": id_pauta, **rascunho})

    def _post_apuracao_fila(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Põe/tira uma pauta da fila de apuração e muda status/próximo passo/quem procurar/documento."""
        id_pauta = str(body.get("id_pauta") or "").strip()
        if not id_pauta:
            self.send_json_response({"erro": "Informe id_pauta."}, status=400)
            return
        status = fila_apuracao.status_valido(body.get("status", "Na fila"))
        if status is None:
            self.send_json_response(
                {"erro": "Status inválido.", "validos": list(fila_apuracao.STATUS_FILA)}, status=400
            )
            return
        achadas = db.get_pautas_por_ids([id_pauta])
        if not achadas:
            self.send_json_response({"erro": "Pauta não encontrada."}, status=404)
            return
        pauta = achadas[0]
        padrao = {
            "questao_pendente": str(pauta.get("informacoes_pendentes") or ""),
            "proxima_acao": str(pauta.get("proxima_acao_recomendada") or ""),
            "instituicao_ou_pessoa_a_consultar": "",
            "evidencia_ja_disponivel": str(pauta.get("evidencias_verificadas") or "")[:1000],
            "documento_necessario": "",
        }
        db.definir_status_apuracao(id_pauta, status, fila_apuracao.campos_editados(body), padrao)
        self.send_json_response({"ok": True, "id_pauta": id_pauta, "pendencia": db.get_pendencia(id_pauta)})

    def _post_pautas_arquivar(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Arquivar ou restaurar pauta no feed e na capa do dia"""
        id_pauta = str(body.get("id_pauta") or "").strip()
        if not id_pauta:
            self.send_json_response(
                {"erro": "Informe id_pauta da pauta."},
                status=400,
            )
            return

        if bool(body.get("restaurar")):
            restored = db.restaurar_pauta_arquivada(id_pauta)
            if not restored:
                self.send_json_response(
                    {"erro": "Pauta não encontrada."},
                    status=404,
                )
                return
            self.send_json_response({"ok": True, "restaurado": True, "pauta": restored})
            return

        motivo = str(body.get("motivo") or "Arquivada pela redação").strip()
        updated = db.arquivar_pauta(id_pauta, motivo)
        if not updated:
            self.send_json_response(
                {"erro": "Pauta não encontrada no banco."},
                status=404,
            )
            return
        self.send_json_response({"ok": True, "arquivada": True, "pauta": updated})

    def _post_pautas_arquivar_lote(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Arquivar ou restaurar várias pautas de uma vez ("Arquivar tudo" do feed)"""
        ids = body.get("ids")
        if not isinstance(ids, list) or not any(str(i or "").strip() for i in ids):
            self.send_json_response({"erro": "Informe ids (lista de id_pauta)."}, status=400)
            return
        if len(ids) > 200:
            self.send_json_response({"erro": "No máximo 200 pautas por vez."}, status=400)
            return
        if bool(body.get("restaurar")):
            feitas = db.restaurar_pautas_lote(ids)
            self.send_json_response({"ok": True, "restauradas": feitas, "total": len(feitas)})
            return
        motivo = str(body.get("motivo") or "Arquivada pela redação").strip()
        feitas = db.arquivar_pautas_lote(ids, motivo)
        self.send_json_response({"ok": True, "arquivadas": feitas, "total": len(feitas)})

    def _post_pautas_separar(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Tirar uma pauta do grupo do mesmo fato (ou devolver, com "desfazer": true).

        Grava em `id_pauta_relacionada`: o próprio id = separada; vazio = agrupamento automático.
        """
        pid = str(body.get("id_pauta") or "").strip()[:80]
        if not pid:
            self.send_json_response({"erro": "Informe id_pauta."}, status=400)
            return
        valor = "" if bool(body.get("desfazer")) else pid
        if not db.definir_pauta_relacionada(pid, valor):
            self.send_json_response({"erro": "Pauta não encontrada."}, status=404)
            return
        self.send_json_response({"ok": True, "id_pauta": pid, "separada": bool(valor)})

    def _post_fontes(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Cadastrar nova fonte pela UI sem modificar código"""
        nome = _texto_curto(body.get("nome"), 120)
        tipo = _texto_curto(body.get("tipo"), 80) or "Portal Web"
        url = str(body.get("url") or "").strip()
        prioridade = _texto_curto(body.get("prioridade"), 20) or "Média"
        temas = _texto_curto(body.get("temas"), 240) or "Imperatriz;notícias"

        if not nome or len(url) > 500 or not SourceManager.validate_url(url):
            self.send_json_response(
                {"erro": "Informe nome válido e URL completa com http:// ou https://."},
                status=400,
            )
            return
        if prioridade not in PRIORIDADES_FONTE:
            self.send_json_response(
                {"erro": "Prioridade deve ser " + ", ".join(PRIORIDADES_FONTE) + "."}, status=400
            )
            return
        motivo_url = motivo_url_nao_publica(url)
        if motivo_url:
            self.send_json_response({"erro": f"URL recusada: {motivo_url}."}, status=400)
            return

        sm = SourceManager(db, FONTES_CSV_PATH)
        ok = sm.register_new_source(
            nome=nome,
            tipo=tipo,
            url=url,
            prioridade=prioridade,
            temas=temas,
            persist_csv=True,
        )
        if not ok:
            self.send_json_response(
                {"erro": "Não foi possível cadastrar a fonte informada."},
                status=400,
            )
            return
        self.send_json_response(
            {
                "ok": True,
                "fonte": {
                    "nome": nome,
                    "tipo": tipo,
                    "url": url,
                    "prioridade": prioridade,
                    "temas": temas,
                },
            },
            status=201,
        )
