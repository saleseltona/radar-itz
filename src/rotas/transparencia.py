"""Rotas da Transparência (Fiorilli × PNCP): resumo, cruzamento, dispensas e CSV.

Métodos do RadarAPIHandler (src/web_server.py), que confere token, limite e banco antes de chamar.
"""
from __future__ import annotations

import csv
import io
import math
from typing import Any, Dict, List, Optional

from src.transparencia_fases import montar_fases, utc_iso
from src.transparencia_cross import (
    build_auditoria_dispensas,
    build_cruzamento_fornecedores,
    build_transparencia_resumo,
)

from src.rotas.comum import (
    CACHE_RESUMO,
    DadosTransparencia,
    _resumo_cache_ttl,
)

ROTAS_GET = {
    "/api/transparencia/resumo": "_get_transparencia_resumo",
    "/api/transparencia/cruzamento": "_get_transparencia_cruzamento",
    "/api/transparencia/dispensas": "_get_transparencia_dispensas",
    "/api/transparencia/export/csv": "_get_transparencia_export_csv",
}

ROTAS_POST = {
}


class RotasTransparencia:
    def _get_transparencia_resumo(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """Transparência Fiorilli × PNCP (2025–2026)"""
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str in ("2025", "2026") else None
        chave = (ano_val, getattr(db, "backend_name", "sqlite"))
        resumo, do_cache = CACHE_RESUMO.obter(
            chave, lambda: self._montar_transparencia_resumo(db, ano_val), _resumo_cache_ttl()
        )
        self.send_json_response(resumo, extra_headers={"X-Radar-Cache": "HIT" if do_cache else "MISS"})

    def _get_transparencia_cruzamento(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str in ("2025", "2026") else None
        alerta_val = query.get("alerta", ["TODOS"])[0].strip() or "TODOS"
        q_val = query.get("q", [""])[0].strip() or None
        ordem_val = query.get("ordem", ["pago_desc"])[0].strip() or "pago_desc"
        try:
            pagina_val = int(query.get("pagina", ["1"])[0])
        except ValueError:
            pagina_val = 1
        try:
            limite_val = int(query.get("limite", ["50"])[0])
        except ValueError:
            limite_val = 50
        try:
            corte_val = float(query.get("corte", ["100000"])[0])
        except ValueError:
            corte_val = 100000.0

        if not math.isfinite(corte_val) or corte_val < 0:
            corte_val = 100000.0
        if not self._dentro_do_limite_pesado():
            return
        dados = DadosTransparencia(db)
        # Todos os anos: o filtro por exercício é feito no cruzamento, que precisa dos anteriores
        pncp_rows = dados.pncp_cruzamento()
        forn_rows = dados.fornecedores(ano_val)
        con_rows = dados.contratos(ano_val)
        res = build_cruzamento_fornecedores(
            pncp_rows=pncp_rows,
            desp_forn_rows=forn_rows,
            fiorilli_contratos_rows=con_rows,
            ano=ano_val,
            alerta=alerta_val,
            q=q_val,
            ordem=ordem_val,
            pagina=pagina_val,
            limite=limite_val,
            corte_sem_pncp=corte_val,
            pncp_cobertura=dados.cobertura(),
        )
        self.send_json_response(res)

    def _get_transparencia_dispensas(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str in ("2025", "2026") else None
        tipo_val = query.get("tipo", [""])[0].strip() or None
        status_val = query.get("status_pncp", [""])[0].strip() or None
        cat_val = query.get("categoria", [""])[0].strip() or None
        ent_val = query.get("entidade", [""])[0].strip() or None
        q_val = query.get("q", [""])[0].strip() or None
        inc_rem = query.get("remanescentes", ["0"])[0].strip().lower() in ("1", "true", "sim")
        try:
            pagina_val = int(query.get("pagina", ["1"])[0])
        except ValueError:
            pagina_val = 1
        try:
            limite_val = int(query.get("limite", ["50"])[0])
        except ValueError:
            limite_val = 50

        if not self._dentro_do_limite_pesado():
            return
        dados = DadosTransparencia(db)
        pncp_rows = dados.pncp_exercicio(ano_val)
        con_rows = dados.contratos(ano_val, somente_diretas=True)
        res = build_auditoria_dispensas(
            pncp_rows=pncp_rows,
            fiorilli_contratos_rows=con_rows,
            ano=ano_val,
            tipo=tipo_val,
            status_pncp=status_val,
            categoria=cat_val,
            entidade=ent_val,
            q=q_val,
            pagina=pagina_val,
            limite=limite_val,
            incluir_remanescentes=inc_rem,
            pncp_cobertura=dados.cobertura(),
        )
        self.send_json_response(res)

    def _get_transparencia_export_csv(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        visao = query.get("visao", ["cruzamento"])[0].strip().lower()
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str in ("2025", "2026") else None
        q_val = query.get("q", [""])[0].strip() or None
        if not self._dentro_do_limite_pesado():
            return
        dados = DadosTransparencia(db)
        cobertura_csv = dados.cobertura()

        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")

        if visao == "dispensas":
            tipo_val = query.get("tipo", [""])[0].strip() or None
            status_val = query.get("status_pncp", [""])[0].strip() or None
            cat_val = query.get("categoria", [""])[0].strip() or None
            ent_val = query.get("entidade", [""])[0].strip() or None
            inc_rem = query.get("remanescentes", ["0"])[0].strip().lower() in ("1", "true", "sim")
            pncp_rows = dados.pncp_exercicio(ano_val)
            con_rows = dados.contratos(ano_val, somente_diretas=True)
            all_disp = build_auditoria_dispensas(
                    pncp_rows=pncp_rows,
                    fiorilli_contratos_rows=con_rows,
                    ano=ano_val,
                    tipo=tipo_val,
                    status_pncp=status_val,
                    categoria=cat_val,
                    entidade=ent_val,
                    q=q_val,
                    incluir_remanescentes=inc_rem,
                    pncp_cobertura=cobertura_csv,
                    sem_paginacao=True,
                )["items"]
            cols = [
                "ano",
                "entidade",
                "secretaria_gestora",
                "tipo_contratacao",
                "fund_legal",
                "modalidade",
                "codigo",
                "processo_adm",
                "fornecedor_doc",
                "fornecedor_nome",
                "categoria_tematica",
                "objeto",
                "valor_contrato",
                "valor_aditado",
                "valor_efetivo",
                "empenhado",
                "liquidado",
                "status_pncp",
                "pncp_match_controle",
                "pncp_match_valor",
                "motivo_pncp",
            ]
            writer.writerow(cols)
            for row in all_disp:
                writer.writerow([row.get(c, "") for c in cols])
            filename = "dispensas_transparencia_imperatriz.csv"
        else:
            alerta_val = query.get("alerta", ["TODOS"])[0].strip() or "TODOS"
            ordem_val = query.get("ordem", ["pago_desc"])[0].strip() or "pago_desc"
            all_cross = build_cruzamento_fornecedores(
                pncp_rows=dados.pncp_cruzamento(),
                desp_forn_rows=dados.fornecedores(ano_val),
                fiorilli_contratos_rows=dados.contratos(ano_val),
                ano=ano_val,
                alerta=alerta_val,
                q=q_val,
                ordem=ordem_val,
                pncp_cobertura=cobertura_csv,
                sem_paginacao=True,
            )["items"]
            cols = [
                "fornecedor_doc",
                "tipo_pessoa",
                "fornecedor_nome",
                "cidade",
                "alerta_codigo",
                "alerta_label",
                "alerta_conclusivo",
                "alerta_observacao",
                "pncp_contratos_qtd",
                "pncp_valor",
                "pncp_anteriores_qtd",
                "pncp_anteriores_valor",
                "fiorilli_contratos_qtd",
                "fiorilli_valor",
                "fiorilli_dispensas_qtd",
                "fiorilli_dispensas_valor",
                "empenhado",
                "liquidado",
                "pago",
                "diferenca_pago_pncp",
                "pct_pago_sobre_pncp",
            ]
            writer.writerow(cols)
            for row in all_cross:
                writer.writerow([row.get(c, "") for c in cols])
            filename = "cruzamento_pncp_transparencia_imperatriz.csv"

        data = buf.getvalue().encode("utf-8-sig")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _montar_transparencia_resumo(self, db: Any, ano_val: Optional[int]) -> Dict[str, Any]:
        # Carrega 2025+2026 (e anos anteriores, para contratos ainda vigentes) lado a lado
        dados = DadosTransparencia(db)
        resumo = build_transparencia_resumo(
            pncp_rows=dados.pncp_cruzamento(),
            receitas_rows=dados.receitas(),
            desp_orgaos_rows=dados.orgaos(),
            desp_forn_rows=dados.fornecedores(None),
            fiorilli_contratos_rows=dados.contratos(None),
            ano=ano_val,
            meta=dados.meta(),
            pncp_cobertura=dados.cobertura(),
        )
        resumo["fases"] = montar_fases(resumo)
        # Datas gravadas sem fuso (hora do servidor, UTC no Render) saem com "Z" para o navegador
        # mostrar no horário local; antes o painel mostrava 19:06 para uma coleta das 16:06.
        for chave in ("meta", "pncp_meta"):
            bloco = resumo.get(chave)
            if isinstance(bloco, dict) and bloco.get("ultima_atualizacao"):
                resumo[chave] = dict(bloco, ultima_atualizacao=utc_iso(bloco["ultima_atualizacao"]))
        return resumo
