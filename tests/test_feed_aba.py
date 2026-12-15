"""
Testes estáticos da aba "Só o Feed de Pautas" (static/radar_feed.*). Herméticos: só leem arquivos.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from tests.painel_fonte import painel_completo

STATIC = Path(__file__).resolve().parent.parent / "static"


class TestAbaFeed(unittest.TestCase):
    def setUp(self) -> None:
        self.html = painel_completo()
        self.js = (STATIC / "radar_feed.js").read_text(encoding="utf-8")
        self.css = (STATIC / "radar_feed.css").read_text(encoding="utf-8")

    def test_painel_tem_botao_e_carrega_arquivos_depois_do_script_principal(self) -> None:
        self.assertIn('id="nav-btn-feed"', self.html)
        self.assertIn("switchMainView('feed', this)", self.html)
        self.assertIn('href="/static/radar_feed.css', self.html)
        pos = self.html.find('src="/static/radar_feed.js')
        self.assertIn("function switchMainView", self.html)
        self.assertGreater(pos, self.html.find('src="/static/painel/painel_estatisticas.js'))
        self.assertGreater(pos, self.html.find('src="/static/radar_transp_mobile.js'))
        # A troca de aba liga/desliga a classe em todas as abas.
        self.assertIn("document.body.classList.toggle('feed-only', soFeed)", self.html)

    def test_ids_que_o_css_usa_existem_no_painel(self) -> None:
        for alvo in set(re.findall(r"#(sec-[a-z\-]+)", self.css)):
            self.assertIn(f'id="{alvo}"', self.html, alvo)
        self.assertIn('id="pautas-cards-container"', self.html)

    def test_regras_so_valem_com_a_classe_ligada(self) -> None:
        for regra in re.findall(r"([^{}]+)\{", self.css):
            sel = regra.strip()
            if not sel or sel.startswith("@") or sel in ("to",):
                continue
            for parte in sel.split(","):
                parte = parte.strip()
                # Classes .rf-* só existem quando o JS do arquivar rápido as coloca.
                if ".rf-" in parte:
                    continue
                if "#sec-" in parte or parte.startswith("main") or "#pautas-cards" in parte:
                    self.assertIn("body.feed-only", parte, parte)
        self.assertIn("@media (max-width: 768px)", self.css)
        self.assertIn("env(safe-area-inset-bottom", self.css)
        self.assertIn("prefers-reduced-motion", self.css)

    def test_js_nao_inventa_rotas_e_reaproveita_atualizacao(self) -> None:
        self.assertEqual(re.findall(r"'/api/[^']*'", self.js), [])
        self.assertIn("radarAutoAtualizar", self.js)
        self.assertIn("loadPautasAndStats", self.js)
        self.assertIn("(max-width: 768px)", self.js)
        # O Radar abre no Feed: sem ?aba ou com ?aba=feed; ?aba=painel abre o painel completo.
        self.assertIn("aba === 'feed' || (!aba && !outraSecao)", self.js)

    def test_manifest_tem_atalho_do_feed(self) -> None:
        m = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        urls = [s["url"] for s in m.get("shortcuts", [])]
        self.assertIn("/?aba=feed", urls)
        self.assertIn("/?aba=transparencia", urls)


if __name__ == "__main__":
    unittest.main()


class TestArquivarRapido(unittest.TestCase):
    def setUp(self) -> None:
        self.html = painel_completo()
        self.js = (STATIC / "radar_feed.js").read_text(encoding="utf-8")

    def _funcao(self, nome: str) -> str:
        ini = self.html.index(f"function {nome}(")
        fim = self.html.index("\n    }\n", ini)
        return self.html[ini:fim]

    def test_arquivar_e_otimista_com_desfazer(self) -> None:
        corpo = self._funcao("arquivarPautas")
        self.assertIn("moverPautasLocal(ids, true)", corpo)
        self.assertIn("'Desfazer'", corpo)
        self.assertNotIn("loadPautasAndStats", corpo)
        self.assertNotIn("alert(", corpo)
        # Falha no servidor devolve a pauta ao feed.
        self.assertIn("moverPautasLocal(ids, false, movidas)", corpo)
        # Desfazer espera o arquivamento chegar ao servidor antes de restaurar.
        self.assertIn("esperarAntes", self._funcao("restaurarPautas"))

    def test_arquivar_tudo_usa_rota_em_lote_e_pede_confirmacao(self) -> None:
        self.assertIn('id="btn-pautas-arquivar-tudo"', self.html)
        self.assertIn("'/api/pautas/arquivar-lote'", self.html)
        corpo = self._funcao("abrirConfirmacaoArquivarTudo")
        self.assertIn("ultimasPautasVisiveis", corpo)
        self.assertIn('role="dialog"', corpo)
        self.assertNotIn("confirm(", corpo)
        # "Arquivar tudo" leva também o bloco "Chegaram agora", que fica no topo da lista exibida.
        self.assertIn("ultimasPautasVisiveis = [...ultimasNovas, ...filtered];", self.html)

    def test_cartoes_tem_id_e_deslizar_arquiva(self) -> None:
        self.assertIn('<article data-pauta-id="${escapeHtml(pautaId)}"', self.html)
        self.assertIn("ligarDeslizarParaArquivar", self.js)
        self.assertIn("window.arquivarPauta(id)", self.js)
        self.assertIn("a.dataset.arquivada", self.js)


class TestChegaramAgoraESelecao(unittest.TestCase):
    """Pauta avisada pela notificação no topo do feed; selecionar várias e arquivar."""

    def setUp(self) -> None:
        self.html = painel_completo()
        self.js = (STATIC / "radar_feed.js").read_text(encoding="utf-8")
        self.css = (STATIC / "radar_feed.css").read_text(encoding="utf-8")
        self.sw = (STATIC / "sw.js").read_text(encoding="utf-8")

    def test_novas_vem_de_todas_as_ativas_e_nao_repetem(self) -> None:
        self.assertIn("pautasRecemChegadas(pautasData).filter(passa)", self.html)
        self.assertIn("!idsNovas.has(pautaIdDe(p))", self.html)
        self.assertIn("radar_feed_visto_em", self.html)
        self.assertIn("function jaViNovas", self.html)
        self.assertIn("Chegaram agora", self.html)
        self.assertIn(".rf-novas {", self.css)

    def test_link_da_notificacao_destaca_e_limpa_a_url(self) -> None:
        self.assertIn("q.get('novas')", self.html)
        self.assertIn("history.replaceState", self.html)
        self.assertIn("rf-notificada", self.html)
        self.assertIn("rolarParaNotificadas(container)", self.html)
        self.assertIn("article.rf-notificada", self.css)

    def test_feed_nao_espera_estatisticas_nem_cascata(self) -> None:
        ini = self.html.index("async function loadPautasAndStats(")
        corpo = self.html[ini:self.html.index("function togglePautasArquivadasView", ini)]
        self.assertLess(corpo.index("aplicarPautasEStats(pautas, null, arquivadas)"),
                        corpo.index("await Promise.all([pedidoStats, cascataPronta])"))

    def test_sw_guarda_pautas_antes_do_resto(self) -> None:
        self.assertIn("gravarFeedGuardado({ pautas: lista })", self.sw)

    def test_selecionar_varias(self) -> None:
        self.assertIn('id="btn-pautas-selecionar"', self.html)
        self.assertIn("function arquivarSelecionadas", self.html)
        self.assertIn("arquivarPautas(ids,", self.html)
        self.assertIn("radarSelecaoAplicar()", self.html)
        self.assertIn("rf-selecionando", self.js)  # deslizar desligado durante a seleção
        self.assertIn(".rf-sel-barra {", self.css)
