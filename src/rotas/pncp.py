"""Rotas do PNCP: contratos, resumo, estatísticas, CSV, retificações e ignorados.

Métodos do RadarAPIHandler (src/web_server.py), que confere token, limite e banco antes de chamar.
"""
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List

from src.pncp_analytics import PNCP_CATEGORIAS_ORDEM
from src.rotas.comum import (
    parse_brl_number,
)

ROTAS_GET = {
    "/api/pncp/contratos": "_get_pncp_contratos",
    "/api/pncp/resumo": "_get_pncp_resumo",
    "/api/pncp/estatisticas": "_get_pncp_estatisticas",
    "/api/pncp/export/csv": "_get_pncp_export_csv",
    "/api/pncp/retificacoes": "_get_pncp_retificacoes",
    "/api/pncp/ignorados": "_get_pncp_ignorados",
}

ROTAS_POST = {
    "/api/pncp/retificar": "_post_pncp_retificar",
    "/api/pncp/ignorar": "_post_pncp_ignorar",
    "/api/pncp/tema": "_post_pncp_tema",
}


class RotasPncp:
    def _get_pncp_contratos(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        """PNCP (Contratos 2024-2026)"""
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str.isdigit() else None
        orgao_val = query.get("orgao", [""])[0].strip() or None
        forn_val = query.get("fornecedor", [""])[0].strip() or None
        q_val = query.get("q", [""])[0].strip() or None
        cat_val = query.get("categoria", [""])[0].strip() or None
        uni_val = query.get("unidade", [""])[0].strip() or None
        ordem_val = query.get("ordem", ["recentes"])[0].strip() or "recentes"
        ign_mode = query.get("ignorados", ["hide"])[0].strip().lower()
        try:
            pagina_val = int(query.get("pagina", ["1"])[0])
        except ValueError:
            pagina_val = 1
        try:
            limite_val = int(query.get("limite", ["50"])[0])
        except ValueError:
            limite_val = 50
        result = db.query_pncp_contratos(
            ano=ano_val,
            orgao=orgao_val,
            fornecedor=forn_val,
            q=q_val,
            categoria=cat_val,
            unidade=uni_val,
            ordem=ordem_val,
            pagina=pagina_val,
            limite=limite_val,
            incluir_ignorados=(ign_mode == "all"),
            somente_ignorados=(ign_mode == "only"),
        )
        self.send_json_response(result)

    def _get_pncp_resumo(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str.isdigit() else None
        orgao_val = query.get("orgao", [""])[0].strip() or None
        resumo = db.get_pncp_resumo(ano=ano_val, orgao=orgao_val)
        self.send_json_response(resumo)

    def _get_pncp_estatisticas(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str.isdigit() else None
        orgao_val = query.get("orgao", [""])[0].strip() or None
        estatisticas = db.get_pncp_estatisticas(ano=ano_val, orgao=orgao_val)
        self.send_json_response(estatisticas)

    def _get_pncp_export_csv(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        ano_str = query.get("ano", [""])[0].strip()
        ano_val = int(ano_str) if ano_str.isdigit() else None
        orgao_val = query.get("orgao", [""])[0].strip() or None
        forn_val = query.get("fornecedor", [""])[0].strip() or None
        q_val = query.get("q", [""])[0].strip() or None
        cat_val = query.get("categoria", [""])[0].strip() or None
        uni_val = query.get("unidade", [""])[0].strip() or None
        ordem_val = query.get("ordem", ["recentes"])[0].strip() or "recentes"
        ign_mode = query.get("ignorados", ["hide"])[0].strip().lower()

        if not self._dentro_do_limite_pesado():
            return
        all_rows: List[Dict[str, Any]] = []
        pg = 1
        while True:
            page_res = db.query_pncp_contratos(
                ano=ano_val,
                orgao=orgao_val,
                fornecedor=forn_val,
                q=q_val,
                categoria=cat_val,
                unidade=uni_val,
                ordem=ordem_val,
                pagina=pg,
                limite=200,
                incluir_ignorados=(ign_mode == "all"),
                somente_ignorados=(ign_mode == "only"),
            )
            all_rows.extend(page_res["items"])
            if pg >= page_res["total_paginas"]:
                break
            pg += 1

        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        cols = [
            "numero_controle_pncp",
            "ano_contrato",
            "orgao_sigla",
            "orgao_nome",
            "unidade_nome",
            "categoria_tematica",
            "numero_contrato",
            "processo",
            "tipo_contrato",
            "fornecedor_cnpj",
            "fornecedor_nome",
            "objeto",
            "valor_inicial",
            "valor_global",
            "data_assinatura",
            "data_publicacao",
            "data_vigencia_inicio",
            "data_vigencia_fim",
            "retificado",
            "valor_original_pncp",
            "justificativa_retificacao",
            "url_pncp",
        ]
        writer.writerow(cols)
        for row in all_rows:
            writer.writerow([row.get(c, "") for c in cols])

        data = buf.getvalue().encode("utf-8-sig")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="pncp_contratos_imperatriz.csv"')
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _get_pncp_retificacoes(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        self.send_json_response(db.get_all_pncp_retificacoes())

    def _get_pncp_ignorados(self, db: Any, query: Dict[str, List[str]], path: str) -> None:
        self.send_json_response(db.get_all_pncp_ignorados())

    def _post_pncp_retificar(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Retificar ou restaurar valor de um contrato do PNCP"""
        ctrl = str(body.get("numero_controle_pncp") or "").strip()
        if not ctrl:
            self.send_json_response(
                {"erro": "Informe numero_controle_pncp do contrato."},
                status=400,
            )
            return

        if bool(body.get("restaurar")):
            restored = db.restaurar_pncp_contrato(ctrl)
            if not restored:
                self.send_json_response(
                    {"erro": "Nenhuma retificação localizada para este contrato."},
                    status=404,
                )
                return
            self.send_json_response({"ok": True, "restaurado": True, "contrato": restored})
            return

        valor = parse_brl_number(body.get("valor_corrigido"))
        if valor is None:
            self.send_json_response(
                {"erro": "Informe um valor monetário válido maior que zero (ex.: 1.682.632,75)."},
                status=400,
            )
            return

        justificativa = str(body.get("justificativa") or "").strip()
        updated = db.retificar_pncp_contrato(ctrl, valor, justificativa)
        if not updated:
            self.send_json_response(
                {"erro": "Contrato PNCP não encontrado no banco local."},
                status=404,
            )
            return
        self.send_json_response({"ok": True, "contrato": updated})

    def _post_pncp_tema(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Corrigir o tema de um contrato; categoria vazia volta ao tema automático"""
        ctrl = str(body.get("numero_controle_pncp") or "").strip()
        categoria = str(body.get("categoria") or "").strip()
        if not ctrl:
            self.send_json_response({"erro": "Informe numero_controle_pncp do contrato."}, status=400)
            return
        if categoria and categoria not in PNCP_CATEGORIAS_ORDEM:
            self.send_json_response({"erro": "Tema inválido.", "validos": PNCP_CATEGORIAS_ORDEM}, status=400)
            return
        contrato = db.definir_tema_pncp(ctrl, categoria)
        if not contrato:
            self.send_json_response({"erro": "Contrato PNCP não encontrado no banco."}, status=404)
            return
        self.send_json_response({"ok": True, "contrato": contrato})

    def _post_pncp_ignorar(self, db: Any, body: Dict[str, Any], path: str) -> None:
        """Ignorar ou restaurar contrato duplicado do PNCP"""
        ctrl = str(body.get("numero_controle_pncp") or "").strip()
        if not ctrl:
            self.send_json_response(
                {"erro": "Informe numero_controle_pncp do contrato."},
                status=400,
            )
            return

        if bool(body.get("restaurar")):
            restored = db.restaurar_pncp_ignorado(ctrl)
            if not restored:
                self.send_json_response(
                    {"erro": "Contrato PNCP não encontrado."},
                    status=404,
                )
                return
            self.send_json_response({"ok": True, "restaurado": True, "contrato": restored})
            return

        motivo = str(body.get("motivo") or "Contrato duplicado no PNCP").strip()
        updated = db.ignorar_pncp_contrato(ctrl, motivo)
        if not updated:
            self.send_json_response(
                {"erro": "Contrato PNCP não encontrado no banco."},
                status=404,
            )
            return
        self.send_json_response({"ok": True, "ignorado": True, "contrato": updated})
