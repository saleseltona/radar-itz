"""
Fila de apuração e rascunho de matéria.

A coleta cria uma linha em `pendencias_apuracao` para quase toda pauta nova, sempre com
`status_apuracao = "Pendente de Checagem"` e textos-padrão: isso não é uma fila, é um registro
automático. A fila é o que a redação escolhe apurar. Ela usa a mesma tabela (sem migração):

- "Pendente de Checagem" (ou vazio): registro automático, fora da fila;
- "Na fila" -> "Em apuração" -> "Pronta" -> "Publicada", ou "Descartada".

Na fila dá para editar o próximo passo (`proxima_acao`), quem procurar
(`instituicao_ou_pessoa_a_consultar`) e o documento a pedir (`documento_necessario`). A coleta só
grava pendência de pauta nova, então não sobrescreve o que a redação escreveu.

O rascunho de matéria é montado sem IA, só com o que o Radar já sabe da pauta: título, lide a
partir do resumo, o que se sabe (evidências), o que falta apurar, quem procurar, fontes e links.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

STATUS_AUTOMATICO = "Pendente de Checagem"
STATUS_FILA = ("Na fila", "Em apuração", "Pronta", "Publicada", "Descartada")
STATUS_ATIVOS = ("Na fila", "Em apuração", "Pronta")
CAMPOS_EDITAVEIS = ("proxima_acao", "instituicao_ou_pessoa_a_consultar", "documento_necessario")
LIMITE_CAMPO = 500

# Textos que a coleta põe quando não sabe nada específico: no rascunho viram "a definir".
_PADROES = {
    "Verificação de desdobramentos operacionais e manifestação das partes",
    "Certidões oficiais e relatórios de medição",
    "Secretarias municipais e assessorias",
    "Solicitar esclarecimentos formais via assessoria de comunicação",
}


def status_valido(status: str) -> Optional[str]:
    """Normaliza o status pedido: um dos da fila, "" para tirar da fila, ou None se inválido."""
    s = str(status or "").strip()
    if s.lower() in ("", "remover", "sair", STATUS_AUTOMATICO.lower()):
        return STATUS_AUTOMATICO
    for v in STATUS_FILA:
        if s.lower() == v.lower():
            return v
    return None


def campos_editados(body: Dict[str, Any]) -> Dict[str, str]:
    return {c: str(body.get(c) or "").strip()[:LIMITE_CAMPO] for c in CAMPOS_EDITAVEIS if c in body}


def na_fila(pendencia: Dict[str, Any]) -> bool:
    return str(pendencia.get("status_apuracao") or "") in STATUS_FILA


def resumo(itens: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    cont = {s: 0 for s in STATUS_FILA}
    for i in itens:
        s = str(i.get("status_apuracao") or "")
        if s in cont:
            cont[s] += 1
    return cont


def _limpo(valor: Any) -> str:
    t = str(valor or "").strip()
    return "" if t in _PADROES else t


def _lista(texto: Any, sep: str = ";") -> List[str]:
    return [x.strip() for x in str(texto or "").split(sep) if x.strip()]


def _evidencias(texto: Any) -> List[str]:
    partes = [x.strip(" -•") for x in str(texto or "").replace("\n", " | ").split("|")]
    vistos: List[str] = []
    for p in partes:
        p = p.replace("[Atualização/Segunda Fonte]:", "").replace("[Registro de publicação]:", "").strip()
        if p and p not in vistos:
            vistos.append(p)
    return vistos[:8]


def _sem_promo(linha: str) -> bool:
    baixa = linha.lower()
    return not (("siga" in baixa and "@" in baixa) or "fique ligado" in baixa or baixa.startswith("e você,")
                or baixa.startswith("reprodução:"))


def _lide(pauta: Dict[str, Any], titulo: str) -> str:
    """Até dois parágrafos do texto da fonte, sem repetir o título e sem chamada de rede social."""
    base = str(pauta.get("descricao_detalhada") or "") or str(pauta.get("resumo_3_linhas") or "")
    paragrafos = [x.strip() for x in base.replace("\r", "").split("\n") if x.strip()]
    tit = titulo.rstrip(". ").strip().lower()
    saida: List[str] = []
    for par in paragrafos:
        if par.rstrip(". ").strip().lower() == tit or not _sem_promo(par):
            continue
        if tit and par.lower().startswith(tit):
            par = par[len(tit):].lstrip(" .").strip()
            if not par:
                continue
        saida.append(par)
        if len(saida) == 2:
            break
    texto = "\n\n".join(saida)
    return texto if len(texto) <= 900 else texto[:900].rsplit(" ", 1)[0] + "..."


def montar_rascunho(
    pauta: Dict[str, Any],
    pendencia: Optional[Dict[str, Any]] = None,
    relacionadas: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """Rascunho em texto simples (Markdown leve), pronto para copiar para o editor."""
    pend = pendencia or {}
    titulo = str(pauta.get("titulo_jornalistico") or "Sem título").strip()
    resumo_txt = str(pauta.get("resumo_3_linhas") or "").strip()
    local = str(pauta.get("bairros_locais_instituicoes") or pauta.get("municipio") or "Imperatriz (MA)").strip()
    data = str(pauta.get("data_acontecimento") or pauta.get("data_publicacao") or "").strip()

    linhas: List[str] = [f"# {titulo}", ""]
    linha_fina = str(pauta.get("angulo_jornalistico") or "").strip()
    if linha_fina and not linha_fina.startswith("Apuração local sobre"):
        linhas += [f"_{linha_fina}_", ""]
    lide = _lide(pauta, titulo) or resumo_txt
    if lide:
        linhas += [lide, ""]

    linhas += ["## O que se sabe"]
    ev = _evidencias(pauta.get("evidencias_verificadas"))
    linhas += [f"- {e}" for e in ev] or ["- (sem evidência registrada)"]
    if data:
        linhas.append(f"- Data do fato/publicação: {data}")
    linhas.append(f"- Local: {local}")
    porque = str(pauta.get("por_que_importa_para_imperatriz") or "").strip()
    if porque:
        linhas.append(f"- Por que importa para Imperatriz: {porque}")
    linhas.append(f"- Verificação: {pauta.get('nivel_verificacao') or 'a confirmar'}")
    linhas.append("")

    linhas += ["## O que falta apurar"]
    falta = _limpo(pend.get("questao_pendente")) or _limpo(pauta.get("informacoes_pendentes"))
    linhas.append(f"- {falta or 'a definir'}")
    doc = _limpo(pend.get("documento_necessario"))
    linhas.append(f"- Documento a pedir: {doc or 'a definir'}")
    quem = _limpo(pend.get("instituicao_ou_pessoa_a_consultar"))
    if quem and quem == str(pauta.get("veiculo_instituicao") or "").strip():
        quem = ""  # a coleta põe o próprio veículo que publicou: não é quem procurar
    linhas.append(f"- Quem procurar (inclusive o contraditório): {quem or 'a definir'}")
    passo = _limpo(pend.get("proxima_acao")) or _limpo(pauta.get("proxima_acao_recomendada"))
    linhas.append(f"- Próximo passo: {passo or 'a definir'}")
    linhas.append("")

    linhas += ["## Fontes"]
    principal = str(pauta.get("fonte_principal") or "").strip()
    url = str(pauta.get("url_original") or "").strip()
    linhas.append(f"- {principal or 'Fonte principal'}: {url}" if url else f"- {principal or 'Fonte principal'}")
    comp_nomes = _lista(pauta.get("fontes_complementares"))
    comp_urls = _lista(pauta.get("urls_complementares"))
    for i, u in enumerate(comp_urls):
        nome = comp_nomes[i] if i < len(comp_nomes) else "Fonte complementar"
        linhas.append(f"- {nome}: {u}")
    for r in relacionadas or []:
        linhas.append(f"- {r.get('fonte_principal') or 'Mesmo fato'}: {r.get('url_original') or ''} ({r.get('titulo_jornalistico') or ''})")
    docs = _lista(pauta.get("identificadores_documentos"))
    if docs:
        linhas.append(f"- Documentos citados: {'; '.join(docs)}")
    linhas += ["", "---", f"Rascunho gerado pelo Radar a partir da pauta {pauta.get('id_pauta') or ''}. Confirme tudo antes de publicar."]
    return {"titulo": titulo, "texto": "\n".join(linhas).strip() + "\n"}
