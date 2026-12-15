"""
Triagem editorial em três eixos independentes: relevância, urgência e verificação.

Uma pauta importante não é necessariamente urgente nem confirmada. Por isso cada eixo é
calculado à parte, a partir dos campos já gravados da pauta (título, resumo, fonte, data,
nível geográfico). Nada aqui grava no banco nem altera a nota antiga (`pontuacao_editorial`,
`prioridade`, `nivel_verificacao`): a triagem é calculada na leitura, para que a urgência
acompanhe o relógio (uma pauta "de hoje" deixa de ser "de hoje" amanhã).

Regras de segurança editorial:
- Página ou grupo local (Instagram não oficial) é sempre PISTA. Em morte, crime, acidente,
  saúde ou acusação, a pauta diz o que falta confirmar e com quem.
- Uma pista nunca é "crítica": no máximo "hoje", com o motivo explicado.
- A data do fato só aparece quando está escrita no texto; não é copiada da publicação.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

from src.geo_classificador import campos_geo_da_pauta, normalizar

# Imperatriz (MA) fica em UTC-3 o ano todo; o servidor do Render roda em UTC.
FUSO_IMPERATRIZ = timezone(timedelta(hours=-3))

VERSAO_TRIAGEM = 1

# ---------------------------------------------------------------- tipos de fonte
DOMINIOS_OFICIAIS = (
    "imperatriz.ma.gov.br",
    "ma.gov.br",
    "gov.br",
    "mp.br",
    "jus.br",
    "tc.br",
    "leg.br",
    "ufma.br",
    "uemasul.edu.br",
    "ifma.edu.br",
)

# Perfis oficiais no Instagram (fontes.csv). Os demais perfis são páginas ou grupos locais.
INSTAGRAM_OFICIAIS = (
    "prefeituradeimperatriz",
    "camaraimperatrizma",
    "pmmaoficial",
    "bombeiros.cbmma193",
    "sspmaranhao",
    "bprv_pmma",
    "policiacivilma",
    "defesacivilimperatriz",
)

TIPO_OFICIAL = "oficial"
TIPO_VEICULO = "veiculo"
TIPO_PAGINA_LOCAL = "pagina_local"

ROTULOS_TIPO_FONTE = {
    TIPO_OFICIAL: "Fonte oficial",
    TIPO_VEICULO: "Veículo ou site",
    TIPO_PAGINA_LOCAL: "Página ou grupo local",
}

# ---------------------------------------------------------------- rótulos dos eixos
URGENCIA_CRITICA = "critica"
URGENCIA_HOJE = "hoje"
URGENCIA_SEMANA = "semana"
URGENCIA_SEM_PRAZO = "sem_prazo"
ROTULOS_URGENCIA = {
    URGENCIA_CRITICA: "Crítica",
    URGENCIA_HOJE: "Para hoje",
    URGENCIA_SEMANA: "Esta semana",
    URGENCIA_SEM_PRAZO: "Sem prazo",
}

VERIF_PISTA = "pista"
VERIF_VEICULO = "veiculo"
VERIF_OFICIAL = "oficial"
VERIF_CONFIRMADA = "confirmada"
ROTULOS_VERIFICACAO = {
    VERIF_PISTA: "Pista: falta confirmar",
    VERIF_VEICULO: "Publicada por veículo",
    VERIF_OFICIAL: "Fonte oficial",
    VERIF_CONFIRMADA: "Confirmada com documento",
}

FAIXA_ALTA = 78
FAIXA_MEDIA = 50

TEMAS_ROTULOS = {
    "politica": "Política",
    "saude": "Saúde",
    "educacao": "Educação",
    "seguranca": "Segurança",
    "servicos": "Serviços",
    "clima": "Clima e meio ambiente",
    "justica": "Justiça e controle",
    "economia": "Economia",
    "cultura": "Cultura",
    "cidade": "Cidade",
}

# Ordem = desempate (o primeiro ganha). Termos sem acento e em minúsculas.
TEMAS_TERMOS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("justica", ("mpma", "ministerio publico", "tce", "tribunal de contas", "tribunal de justica", "tjma",
                 "justica", "juiz", "juiza", "condena~", "improbidade", "auditoria", "gaeco", "defensoria",
                 "liminar", "acao civil", "processo judicial", "juri")),
    ("saude", ("saude", "hospital", "upa", "ubs", "vacina", "vacinacao", "dengue", "chikungunya", "medico",
               "sus", "semus", "leito", "surto", "epidemia", "internad~", "maternidade", "samu")),
    ("seguranca", ("policia", "policial", "preso", "presa", "prisao", "homicidio~", "assassin~", "roubo",
                   "furto", "trafico", "arma", "crime", "delegacia", "suspeito", "tiroteio", "assalto",
                   "baleado", "esfaquead~", "latrocinio~", "estupro", "violencia", "feminicidio~", "foragido",
                   "acidente", "colisao", "atropel~", "capot~")),
    ("politica", ("camara", "vereador", "vereadora", "prefeito", "prefeita", "deputado", "deputada",
                  "eleicao", "eleitoral", "governador", "senador", "partido", "projeto de lei",
                  "sessao", "assembleia", "secretario municipal", "mandato", "cassacao")),
    ("educacao", ("escola", "educacao", "aluno", "alunos", "professor", "professora", "matricula", "ufma",
                  "ifma", "uemasul", "enem", "creche", "semed", "ensino", "universidade", "estudante")),
    ("clima", ("chuva", "alagamento", "enchente", "rio tocantins", "temporal", "queimada", "seca",
               "inmet", "defesa civil", "cemaden", "deslizamento", "calor extremo", "vendaval")),
    ("servicos", ("agua", "caema", "energia", "equatorial", "transito", "onibus", "transporte", "obra",
                  "obras", "asfalto", "buraco", "coleta de lixo", "lixo", "iluminacao", "bueiro", "concurso",
                  "seletivo", "inscric~", "beneficio", "cras", "pavimentacao", "saneamento", "esgoto",
                  "semaforo", "radar de velocidade", "pardal")),
    ("economia", ("emprego", "vagas", "comercio", "industria", "empresa", "economia", "investimento",
                  "aeroporto", "preco", "precos", "inflacao", "agronegocio", "exportacao", "renda")),
    ("cultura", ("cultura", "cultural", "show", "festival", "literatura", "salimp", "teatro", "cinema",
                 "musica", "artista", "expoimp", "turismo", "exposicao", "academia imperatrizense")),
)

PESO_TEMA = {
    "justica": 22, "saude": 22, "politica": 20, "educacao": 20, "servicos": 20, "clima": 20,
    "seguranca": 18, "economia": 16, "cultura": 14, "cidade": 10,
}

PESO_LOCAL = {"N1": 35, "N2a": 28, "N2b": 24, "N3": 10, "N4": 6, "A_CONFIRMAR": 4, "": 4}
PESO_FONTE = {TIPO_OFICIAL: 15, TIPO_VEICULO: 12, TIPO_PAGINA_LOCAL: 5}

# Temas sensíveis: vindos de página local, viram pista com o que falta confirmar e com quem.
SENSIVEIS: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (
    ("morte", ("morte", "morre~", "morto", "morta", "obito", "falec~", "corpo encontrado",
               "sem vida", "homicidio~", "assassin~", "latrocinio~", "feminicidio~"),
     "Confirmar a morte e a identificação com Polícia Civil, IML ou hospital."),
    ("crime", ("preso", "presa", "prisao", "roubo", "furto", "trafico", "assalto", "tiroteio", "baleado",
               "esfaquead~", "estupro", "suspeito", "crime", "foragido", "apreens~", "arma de fogo"),
     "Confirmar com Polícia Civil, PM ou SSP (boletim, nota oficial ou delegado)."),
    ("acidente", ("acidente", "colisao", "atropel~", "capot~", "batida", "engavetamento", "tombou"),
     "Confirmar com PRF, BPRv, Bombeiros ou SAMU (vítimas, local e horário)."),
    ("saude", ("surto", "internad~", "intoxica~", "contaminad~", "epidemia", "sem atendimento",
               "falta de medico", "falta de remedio", "uti lotada"),
     "Confirmar com a Secretaria de Saúde, o hospital ou a vigilância sanitária."),
    ("acusacao", ("denuncia", "acusad~", "acusa", "fraude", "desvio", "golpe", "improbidade", "abuso",
                  "assedio", "irregularidade", "superfaturamento", "propina"),
     "Ouvir os acusados e buscar documento formal (processo, denúncia, auditoria)."),
)

CRITICOS = (
    "morte", "morre~", "morto", "morta", "obito", "desabamento", "desabou", "enchente",
    "incendio", "temporal", "interditad~", "interdicao", "sem agua", "falta de agua",
    "sem energia", "falta de energia", "apagao", "surto", "evacua~", "desabrigad~", "desalojad~",
    "rompimento", "deslizamento", "vendaval", "rio tocantins sobe", "cota de alerta", "destruicao",
    "estragos", "inundad~", "desmoron~", "chuva forte",
)
OCORRENCIAS = (
    "acidente", "operacao", "bloqueio", "prisao", "preso", "chuva", "interdi~", "incendio", "resgate",
    "assalto", "tiroteio", "homicidio~", "colisao", "atropel~", "suspend~", "liminar",
)
PRAZOS = (
    "inscric~", "prazo", "matricula", "vacina", "concurso", "seletivo", "edital", "audiencia publica",
    "sessao", "licitacao", "ultimo dia", "encerra~", "termina", "votacao", "cadastro",
)
TRIVIAIS = (
    "cachorro", "cachorra", "cadela", "gato", "gatinho", "gatinha", "pet", "doa-se", "doacao de filhote",
    "endoidou", "oque acontece", "o que acontece quando", "meme", "viralizou", "viral", "sorteio",
    "parabens", "aniversario", "bom dia", "boa noite", "watch party", "disney", "netflix",
    "novela", "reality", "bbb", "horoscopo", "receita de", "gshow",
)
# "Imperatriz" que não é a cidade (escola de samba, série, nome de rua em outra cidade).
IMPERATRIZ_QUE_NAO_E_A_CIDADE = (
    "imperatriz leopoldinense", "imperatriz leopoldina", "a imperatriz se casou", "serie a imperatriz",
    "a imperatriz e baseada", "musa da imperatriz", "rua da imperatriz", "rua imperatriz", "avenida imperatriz",
    "escola de samba imperatriz", "presidente da imperatriz", "carnavalesco da imperatriz",
)

MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
    "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}
_RE_DATA_NUM = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?!\d)")
_RE_DATA_EXTENSO = re.compile(
    r"(?<!\d)(\d{1,2})(?:o|º)? de (" + "|".join(MESES) + r")(?: de (\d{4}))?"
)
DIAS_SEMANA = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
# "desta quinta-feira" / "na última sexta" sem o número do dia: resolvido pela data de publicação.
_RE_DIA_SEMANA_SEM_NUMERO = re.compile(
    r"\b(nesta|desta|neste|deste|nessa|dessa|nesse|desse|na ultima|no ultimo)\s+"
    r"(segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-feira)?(?!\s*\(\d)"
)
_RE_DIA_SEMANA = re.compile(
    r"\b(?:nest[ea]|n[ao]|ultim[oa]|nesse|nessa|neste|nesta)?\s*"
    r"(segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-feira)?\s*\((\d{1,2})(?:o|º)?\)"
)


# ======================================================================= utilidades
def _tem(texto: str, termos: Iterable[str]) -> List[str]:
    """Termos encontrados no texto já normalizado. Termo terminado em "~" é radical."""
    achados = []
    for t in termos:
        if t.endswith("~"):  # radical: aceita qualquer continuação (atropel~ = atropelado, atropelamento)
            padrao = r"(?<![\w])" + re.escape(t[:-1])
        else:  # palavra ou expressão inteira, com plural simples
            padrao = r"(?<![\w])" + re.escape(t) + r"s?(?![\w])"
        if re.search(padrao, texto):
            achados.append(t.rstrip("~"))
    return achados


def _data_de(texto: Any) -> Optional[date]:
    s = str(texto or "").strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def hoje_imperatriz() -> date:
    return datetime.now(FUSO_IMPERATRIZ).date()


def host_da_url(url: str) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def _instagram_handle(pauta: Dict[str, Any]) -> str:
    """Perfil do Instagram citado no veículo/fonte (ex.: 'https://www.instagram.com/asmoimp/')."""
    for campo in ("veiculo_instituicao", "fonte_principal", "url_original"):
        m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", str(pauta.get(campo) or ""))
        if m and m.group(1).lower() not in ("p", "reel", "reels", "stories", "tv"):
            return m.group(1).lower().rstrip(".")
        m = re.match(r"\s*@([A-Za-z0-9_.]+)", str(pauta.get(campo) or ""))
        if m:
            return m.group(1).lower().rstrip(".")
    return ""


def tipo_da_fonte(pauta: Dict[str, Any]) -> str:
    """oficial | veiculo | pagina_local."""
    textos = " ".join(str(pauta.get(c) or "") for c in ("veiculo_instituicao", "fonte_principal", "url_original"))
    eh_instagram = "instagram.com" in textos.lower() or bool(re.match(r"\s*@", str(pauta.get("fonte_principal") or "")))
    if eh_instagram:
        handle = _instagram_handle(pauta)
        return TIPO_OFICIAL if handle in INSTAGRAM_OFICIAIS else TIPO_PAGINA_LOCAL
    hosts = {host_da_url(str(pauta.get("url_original") or ""))}
    m = re.search(r"\((https?://[^)\s]+)\)", str(pauta.get("veiculo_instituicao") or ""))
    if m:
        hosts.add(host_da_url(m.group(1)))
    m = re.search(r"\(([a-z0-9.-]+\.[a-z]{2,})\)", str(pauta.get("veiculo_instituicao") or "").lower())
    if m:
        hosts.add(m.group(1))
    for h in hosts:
        if h and any(h == d or h.endswith("." + d) for d in DOMINIOS_OFICIAIS):
            return TIPO_OFICIAL
    return TIPO_VEICULO


def tema_editorial(texto_norm: str) -> Tuple[str, List[str]]:
    melhor, termos_melhor = "cidade", []
    for tema, termos in TEMAS_TERMOS:
        achados = _tem(texto_norm, termos)
        if len(achados) > len(termos_melhor):
            melhor, termos_melhor = tema, achados
    return melhor, termos_melhor


def extrair_data_fato(texto: str, publicacao: Optional[date]) -> Tuple[str, str]:
    """Data do fato escrita no texto (ISO) e o trecho de onde saiu. Vazio quando não há.

    Aceita "dd/mm[/aaaa]", "2 de dezembro [de 2026]" e "nesta terça-feira (2)". Sem data de
    publicação, só aceita datas com ano. Fora de um ano antes a seis meses depois da publicação,
    a data é ignorada (provavelmente outro assunto).
    """
    norm = normalizar(texto)
    candidatos: List[Tuple[int, date, str]] = []
    ref = publicacao

    def _valida(ano: int, mes: int, dia: int) -> Optional[date]:
        try:
            d = date(ano, mes, dia)
        except ValueError:
            return None
        if ref and not (ref - timedelta(days=365) <= d <= ref + timedelta(days=183)):
            return None
        return d

    for m in _RE_DATA_NUM.finditer(norm):
        dia, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
        if not (1 <= mes <= 12):
            continue
        if ano:
            a = int(ano) + (2000 if len(ano) == 2 else 0)
        elif ref:
            a = ref.year if mes <= ref.month + 6 else ref.year - 1
        else:
            continue
        d = _valida(a, mes, dia)
        if d:
            candidatos.append((m.start(), d, m.group(0)))
    for m in _RE_DATA_EXTENSO.finditer(norm):
        dia, mes, ano = int(m.group(1)), MESES[m.group(2)], m.group(3)
        if ano:
            a = int(ano)
        elif ref:
            a = ref.year if mes <= ref.month + 6 else ref.year - 1
        else:
            continue
        d = _valida(a, mes, dia)
        if d:
            candidatos.append((m.start(), d, m.group(0)))
    if ref:
        for m in _RE_DIA_SEMANA.finditer(norm):
            dia = int(m.group(2))
            ano, mes = ref.year, ref.month
            if dia > ref.day + 1:  # "nesta sexta (28)" publicado em 2/12 = 28/11
                mes -= 1
                if mes == 0:
                    ano, mes = ano - 1, 12
            d = _valida(ano, mes, dia)
            if d:
                candidatos.append((m.start(), d, m.group(0).strip()))
        for m in _RE_DIA_SEMANA_SEM_NUMERO.finditer(norm):
            alvo = DIAS_SEMANA[m.group(2)]
            atras = (ref.weekday() - alvo) % 7
            if m.group(1).startswith(("na ultima", "no ultimo")) and atras == 0:
                atras = 7
            candidatos.append((m.start(), ref - timedelta(days=atras), m.group(0).strip()))
    if not candidatos:
        return "", ""
    candidatos.sort(key=lambda c: c[0])
    _, d, trecho = candidatos[0]
    return d.isoformat(), trecho


# ======================================================================= triagem
def classificar(pauta: Dict[str, Any], hoje: Optional[date] = None) -> Dict[str, Any]:
    """Triagem da pauta em três eixos. Não altera `pauta`."""
    hoje = hoje or hoje_imperatriz()
    titulo = str(pauta.get("titulo_jornalistico") or pauta.get("titulo") or "")
    resumo = str(pauta.get("resumo_3_linhas") or "")
    descricao = str(pauta.get("descricao_detalhada") or pauta.get("conteudo_integral") or "")
    texto_norm = normalizar(f"{titulo} {resumo} {descricao[:1500]}")
    titulo_norm = normalizar(titulo)

    geo = campos_geo_da_pauta(pauta)
    nivel = geo.get("nivel_geografico") or ""
    motivos: List[str] = []
    falso = _tem(texto_norm, IMPERATRIZ_QUE_NAO_E_A_CIDADE)
    if falso and nivel == "N1":
        resto = texto_norm
        for termo in falso:
            resto = resto.replace(termo, " ")
        if "imperatriz" not in resto and "maranhao" not in resto:
            nivel = "A_CONFIRMAR"
            motivos.append(f'"{falso[0]}" não é a cidade')
    local = nivel in ("N1", "N2a", "N2b")

    tipo_fonte = tipo_da_fonte(pauta)
    tema, termos_tema = tema_editorial(texto_norm)
    sensiveis = [(nome, msg) for nome, termos, msg in SENSIVEIS if _tem(texto_norm, termos)]
    triviais = _tem(f"{titulo_norm} {normalizar(resumo)} ", TRIVIAIS)

    pub = _data_de(pauta.get("data_publicacao")) or _data_de(pauta.get("data_hora_coleta"))
    idade = (hoje - pub).days if pub else None

    # ---------------- relevância (0 a 100): local, tema, fonte, atualidade e substância
    rel = PESO_LOCAL.get(nivel, 4)
    rel += PESO_TEMA.get(tema, 10)
    rel += PESO_FONTE[tipo_fonte]
    if idade is not None:
        rel += 15 if idade <= 1 else 10 if idade <= 3 else 6 if idade <= 7 else 2 if idade <= 30 else 0
    if str(pauta.get("identificadores_documentos") or "").strip():
        rel += 5
        motivos.append("cita documento")
    if "r$" in texto_norm:
        rel += 3
    if len(resumo) >= 140:
        rel += 2
    if triviais:
        rel -= 30
        motivos.append("assunto de pouco interesse público (" + ", ".join(triviais[:2]) + ")")
    if tema == "seguranca" and nivel in ("N3", "N4"):
        rel -= 8
        motivos.append("ocorrência fora da região")
    rel = max(0, min(100, rel))
    faixa = "Alta" if rel >= FAIXA_ALTA else "Média" if rel >= FAIXA_MEDIA else "Baixa"
    if not local:
        motivos.append("fora de Imperatriz e região" if nivel in ("N3", "N4") else "local não confirmado")

    # ---------------- verificação
    if str(pauta.get("nivel_verificacao") or "").strip() == "Confirmado":
        verificacao = VERIF_CONFIRMADA
    elif tipo_fonte == TIPO_OFICIAL:
        verificacao = VERIF_OFICIAL
    elif tipo_fonte == TIPO_VEICULO:
        verificacao = VERIF_VEICULO
    else:
        verificacao = VERIF_PISTA

    falta: List[str] = []
    if verificacao == VERIF_PISTA:
        if sensiveis:
            falta.extend(msg for _, msg in sensiveis)
        falta.append("Confirmar com fonte oficial ou veículo jornalístico antes de publicar.")
    elif verificacao in (VERIF_VEICULO, VERIF_OFICIAL):
        for nome, msg in sensiveis:
            if nome == "acusacao":
                falta.append(msg)
            elif verificacao == VERIF_VEICULO and nome in ("morte", "crime", "acidente", "saude"):
                falta.append(msg.replace("Confirmar", "Checar", 1))

    data_fato, trecho_data = extrair_data_fato(f"{titulo}. {resumo} {descricao[:1500]}", pub)
    if not data_fato:
        falta.append("A data do fato não aparece no texto.")
    if nivel in ("A_CONFIRMAR", ""):
        falta.append("Local do fato não confirmado.")

    # ---------------- urgência (depende do relógio)
    # Crítico só quando o fato grave está no título (o texto pode citar "alagamento" só como prevenção).
    criticos = _tem(titulo_norm, CRITICOS)
    ocorrencias = _tem(texto_norm, OCORRENCIAS)
    prazos = _tem(texto_norm, PRAZOS)
    ref_idade = idade
    if data_fato:
        d_fato = _data_de(data_fato)
        if d_fato and d_fato <= hoje:
            ref_idade = min(ref_idade, (hoje - d_fato).days) if ref_idade is not None else (hoje - d_fato).days
    recente = ref_idade is not None and ref_idade <= 1

    if triviais:
        urgencia = URGENCIA_SEM_PRAZO
    elif recente and local and criticos:
        if verificacao == VERIF_PISTA:
            urgencia = URGENCIA_HOJE
            motivos.append("seria crítica, mas só há pista de página local")
        else:
            urgencia = URGENCIA_CRITICA
            motivos.append("fato grave e recente em Imperatriz ou região (" + ", ".join(criticos[:2]) + ")")
    elif recente and local and (ocorrencias or _tem(texto_norm, CRITICOS)):
        urgencia = URGENCIA_HOJE
    elif ref_idade is not None and ref_idade <= 7 and (prazos or (ref_idade <= 3 and local and tema in ("seguranca", "clima", "saude", "justica"))):
        urgencia = URGENCIA_SEMANA
    elif recente and local:
        urgencia = URGENCIA_SEMANA
    else:
        urgencia = URGENCIA_SEM_PRAZO

    # Prazo futuro escrito no texto (ex.: inscrições até 10 de dezembro) também conta.
    if urgencia == URGENCIA_SEM_PRAZO and data_fato and prazos and not triviais:
        d_fato = _data_de(data_fato)
        if d_fato and 0 <= (d_fato - hoje).days <= 7:
            urgencia = URGENCIA_SEMANA
            motivos.append("prazo nos próximos dias")

    return {
        "versao": VERSAO_TRIAGEM,
        "relevancia": rel,
        "relevancia_faixa": faixa,
        "urgencia": urgencia,
        "urgencia_rotulo": ROTULOS_URGENCIA[urgencia],
        "verificacao": verificacao,
        "verificacao_rotulo": ROTULOS_VERIFICACAO[verificacao],
        "tipo_fonte": tipo_fonte,
        "tipo_fonte_rotulo": ROTULOS_TIPO_FONTE[tipo_fonte],
        "tema": tema,
        "tema_rotulo": TEMAS_ROTULOS[tema],
        "data_fato": data_fato,
        "data_fato_trecho": trecho_data,
        "falta_confirmar": list(dict.fromkeys(falta)),
        "motivos": motivos,
    }


def ordenar_por_relevancia(pautas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Mais relevantes primeiro; empate pela publicação mais recente."""
    ordem_urg = {URGENCIA_CRITICA: 0, URGENCIA_HOJE: 1, URGENCIA_SEMANA: 2, URGENCIA_SEM_PRAZO: 3}
    return sorted(
        pautas,
        key=lambda p: (
            -int((p.get("triagem") or {}).get("relevancia") or 0),
            ordem_urg.get((p.get("triagem") or {}).get("urgencia"), 9),
            "".join(chr(0x10FFFF - ord(c)) for c in str(p.get("data_publicacao") or "")[:19]),
        ),
    )
