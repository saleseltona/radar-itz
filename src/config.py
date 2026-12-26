"""
Configurações centrais, consultas obrigatórias, pesos editoriais e proteção de credenciais
do sistema Radar de Pautas de Imperatriz, Maranhão.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
IS_RENDER = bool(os.environ.get("RENDER"))

BUNDLED_DATA_DIR = BASE_DIR / "data"
BUNDLED_OUTPUT_DIR = BASE_DIR / "output"
BUNDLED_FONTES_CSV_PATH = BASE_DIR / "fontes.csv"
VERIFIED_CORPUS_PATH = BUNDLED_DATA_DIR / "coleta_verificada_real.json"

DATA_DIR = BUNDLED_DATA_DIR
OUTPUT_DIR = BUNDLED_OUTPUT_DIR
FONTES_CSV_PATH = BUNDLED_FONTES_CSV_PATH

DB_PATH = DATA_DIR / "radar_imperatriz.db"
LOCK_FILE_PATH = DATA_DIR / "scheduler.lock"


def ensure_runtime_files() -> None:
    """Garante que os diretórios graváveis de dados e saída existam."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def load_dotenv_file(dotenv_path: Path | None = None) -> None:
    """Carrega variáveis de um arquivo .env local sem dependências externas."""
    target = dotenv_path or (BASE_DIR / ".env")
    if not target.exists():
        return
    for raw_line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_dotenv_file()

# Pesos exatos do Sistema de Pontuação (Seção 8 - Total: 100 pontos)
PESOS_PONTUACAO: Dict[str, int] = {
    "impacto_populacao": 25,
    "atualidade_novidade": 20,
    "interesse_publico": 15,
    "qualidade_evidencias": 20,
    "potencial_desenvolvimento": 10,
    "exclusividade_pouco_explorada": 10,
}

# Consultas obrigatórias definidas na Seção 4
CONSULTAS_OBRIGATORIAS: List[str] = [
    "Imperatriz hoje",
    "Imperatriz MA notícias",
    "Imperatriz denúncia",
    "Imperatriz operação policial",
    "Imperatriz acidente",
    "Imperatriz saúde",
    "Imperatriz educação",
    "Imperatriz obras públicas",
    "Imperatriz água e saneamento",
    "Imperatriz energia elétrica",
    "Imperatriz trânsito",
    "Prefeitura de Imperatriz",
    "Câmara Municipal de Imperatriz",
    "Defesa Civil de Imperatriz",
    "Tribunal de Contas Maranhão Imperatriz",
    "Imperatriz licitação",
    "Imperatriz contratos públicos",
    "Imperatriz concurso público",
    "Imperatriz diário oficial",
    "Imperatriz transporte público",
    "Imperatriz hospitais e unidades de saúde",
    "Imperatriz escolas e creches",
    "Imperatriz meio ambiente",
    "Imperatriz alagamento e drenagem",
    "Imperatriz emprego e economia",
    "Imperatriz cultura e eventos",
    "Imperatriz decisões judiciais",
    "Imperatriz dados públicos",
    "Imperatriz obras paralisadas",
    "Imperatriz gastos públicos",
    "Imperatriz reclamação de moradores",
    "Imperatriz interdição e emergência",
]

# Consultas derivadas de temas, órgãos, bairros e contratos locais relevantes
CONSULTAS_DERIVADAS: List[str] = [
    "Imperatriz SINFRA pavimentação contrato TCE-MA",
    "Imperatriz Gaeco MPMA operação desvios",
    "Imperatriz 2ª Vara da Fazenda Pública dano moral coletivo",
    "Imperatriz Denarc Operação Vips prisão",
    "Imperatriz BR-010 acidente Corpo de Bombeiros",
    "Imperatriz Riacho Bacuri Capivara Cacau drenagem aduelas",
    "Imperatriz Novo PAC Saúde UBS Itamar Guará Planalto",
    "Imperatriz Salimp Academia Imperatrizense de Letras 2026",
    "Imperatriz Ratrans transporte coletivo sentença judicial",
    "Imperatriz Pregão Eletrônico SEMUS EJA robótica",
    # O site do IFMA recusa o coletor (HTTP 403); as notícias do campus chegam pela busca.
    "IFMA Campus Imperatriz",
]

# Esquema fixo de colunas de pautas_novas.csv baseado na Seção 9
COLUNAS_PAUTAS_CSV: List[str] = [
    "id_pauta",
    "prioridade",
    "pontuacao_editorial",
    "categoria",
    "tema_especifico",
    "titulo_jornalistico",
    "resumo_3_linhas",
    "descricao_detalhada",
    "fonte_principal",
    "url_original",
    "veiculo_instituicao",
    "autor",
    "data_publicacao",
    "data_acontecimento",
    "data_hora_coleta",
    "fontes_complementares",
    "urls_complementares",
    "evidencias_verificadas",
    "angulo_jornalistico",
    "publico_afetado",
    "bairros_locais_instituicoes",
    "formato_sugerido",
    "nivel_verificacao",
    "informacoes_pendentes",
    "proxima_acao_recomendada",
    "situacao_editorial",
    "id_pauta_relacionada",
    "nivel_geografico",
    "municipio",
    "motivo_fallback",
    "por_que_importa_para_imperatriz",
]

COLUNAS_HISTORICO_EXECUCOES: List[str] = [
    "id_execucao",
    "data_horario",
    "fontes_consultadas",
    "fontes_com_falha",
    "paginas_lidas",
    "pautas_novas",
    "pautas_atualizadas",
    "duplicidades_eliminadas",
    "itens_descartados",
    "duracao_segundos",
    "situacao_execucao",
    # Feed em cascata geográfica: nível mais distante usado, janela e pautas válidas no feed
    "nivel_geografico_usado",
    "janela_horas_usada",
    "pautas_validas_feed",
]

COLUNAS_FONTES_STATUS: List[str] = [
    "nome",
    "url",
    "ultima_tentativa",
    "ultima_coleta_bem_sucedida",
    "status",
    "metodo_acesso",
    "erro_identificado",
    "proxima_acao_recomendada",
]

COLUNAS_PENDENCIAS_APURACAO: List[str] = [
    "id_pauta",
    "questao_pendente",
    "documento_necessario",
    "instituicao_ou_pessoa_a_consultar",
    "evidencia_ja_disponivel",
    "proxima_acao",
    "status_apuracao",
]

FORMATO_SUGERIDO_VALIDOS: List[str] = [
    "Matéria jornalística",
    "Reels",
    "Carrossel",
    "Enquete",
    "Serviço público",
    "Linha do tempo",
    "Análise de dados",
    "Denúncia em apuração",
    "Entrevista",
    "Reportagem investigativa",
    "Nota urgente",
]

CATEGORIAS_RELATORIO: List[str] = [
    "Pautas urgentes",
    "Pautas de serviço público",
    "Pautas de denúncia e apuração",
    "Pautas de cultura, economia e cidade",
]

# Órgãos municipais oficiais de Imperatriz (MA) monitorados no PNCP (2024-2026)
PNCP_ORGAOS_IMPERATRIZ: List[Dict[str, str]] = [
    {"cnpj": "06158455000116", "sigla": "PMI", "nome": "Prefeitura Municipal de Imperatriz"},
    {"cnpj": "69555019000109", "sigla": "CMI", "nome": "Câmara Municipal de Imperatriz"},
    {"cnpj": "00939023000166", "sigla": "FMS", "nome": "Fundo Municipal de Saúde de Imperatriz"},
    {"cnpj": "07801241000189", "sigla": "FME", "nome": "Fundo Municipal de Educação de Imperatriz"},
]
PNCP_ANOS_MONITORADOS: List[int] = [2024, 2025, 2026]
ANA_ESTACAO_IMPERATRIZ_CODIGO = "23800000"

# Portal Transparência Fiorilli de Imperatriz (Dados Abertos JSON)
FIORILLI_BASE_URL = os.environ.get(
    "FIORILLI_BASE_URL",
    "http://scpi3.adtrcloud.com.br:8079/transparencia",
).strip().rstrip("/")
FIORILLI_DEFAULT_YEARS: Tuple[int, ...] = (2025, 2026)
FIORILLI_DEFAULT_EMPRESA = os.environ.get("FIORILLI_DEFAULT_EMPRESA", "1").strip() or "1"

SENSITIVE_ENV_VARS = (
    "GOOGLE_SEARCH_API_KEY",
    "GOOGLE_SEARCH_CX",
    "SERPAPI_KEY",
    "BING_SEARCH_API_KEY",
    "INSTAGRAM_GRAPH_TOKEN",
    "MONID_API_KEY",
    "ANA_TELEMETRIA_TOKEN",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_KEY",
    "SUPABASE_ANON_KEY",
    "RADAR_ADMIN_TOKEN",
    "VAPID_PRIVATE_KEY",
    "RADAR_VAPID_PRIVATE_KEY",
)


def get_supabase_config() -> Tuple[str, str]:
    """Retorna (url, service_role_key) do Supabase a partir das variáveis de ambiente."""
    url = (
        os.environ.get("SUPABASE_URL")
        or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
        or ""
    ).strip().rstrip("/")
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_SECRET_KEY")
        or os.environ.get("SUPABASE_KEY")
        or ""
    ).strip()
    return url, key


def is_supabase_configured() -> bool:
    """Indica se o backend Supabase deve ser utilizado nesta execução."""
    forced = os.environ.get("RADAR_STORAGE_BACKEND", "auto").strip().lower()
    if forced == "sqlite":
        return False
    url, key = get_supabase_config()
    return bool(url and key)


def mask_secrets(text: str) -> str:
    """Remove ou mascara qualquer chave de API ou token presente em textos/logs."""
    if not text:
        return ""
    sanitized = str(text)
    for env_key in SENSITIVE_ENV_VARS:
        secret_val = os.environ.get(env_key, "").strip()
        if secret_val and len(secret_val) >= 4:
            sanitized = sanitized.replace(secret_val, "***REDACTED***")
    # Mascara padrões de tokens em URLs (key=..., access_token=..., api_key=...)
    sanitized = re.sub(
        r"((?:api_?key|access_?token|key|token)=)([^&\s\"']+)",
        r"\1***REDACTED***",
        sanitized,
        flags=re.IGNORECASE,
    )
    return sanitized


def get_configured_integrations() -> Dict[str, bool]:
    """Informa quais integrações externas via chave de ambiente estão configuradas."""
    return {
        "google_custom_search": bool(
            os.environ.get("GOOGLE_SEARCH_API_KEY") and os.environ.get("GOOGLE_SEARCH_CX")
        ),
        "serpapi": bool(os.environ.get("SERPAPI_KEY")),
        "bing_search": bool(os.environ.get("BING_SEARCH_API_KEY")),
        "instagram_graph_api": bool(os.environ.get("INSTAGRAM_GRAPH_TOKEN")),
        "ana_telemetria": bool(os.environ.get("ANA_TELEMETRIA_TOKEN")),
        "supabase": is_supabase_configured(),
    }


# =============================================================================
# Feed em cascata geográfica (src/geo_classificador.py e src/feed_cascata.py)
# =============================================================================
# A pontuação editorial de 0 a 100 (PESOS_PONTUACAO) não muda. O fator de proximidade e o
# bônus de ligação local só servem para ORDENAR as pautas dentro do feed em cascata.

def _env_int(nome: str, padrao: int) -> int:
    try:
        return int(os.environ.get(nome, "").strip() or padrao)
    except ValueError:
        return padrao


MUNICIPIOS_NIVEIS_CSV_PATH = BUNDLED_DATA_DIR / "municipios_niveis.csv"

# Ordem da cascata: do mais próximo ao mais distante.
NIVEIS_GEOGRAFICOS: Tuple[str, ...] = ("N1", "N2a", "N2b", "N3", "N4")
NIVEL_A_CONFIRMAR = "A_CONFIRMAR"

ROTULOS_NIVEL: Dict[str, str] = {
    "N1": "Imperatriz",
    "N2a": "Núcleo da Região Tocantina",
    "N2b": "Região metropolitana",
    "N3": "Maranhão",
    "N4": "Nacional",
    NIVEL_A_CONFIRMAR: "Escopo a confirmar",
}

# Mínimo de pautas válidas que o feed tenta mostrar por janela de tempo.
FEED_MINIMO_PAUTAS = max(1, _env_int("RADAR_FEED_MINIMO_PAUTAS", 5))
# Nota editorial (0-100) a partir da qual a pauta conta como válida.
FEED_NOTA_MINIMA = _env_int("RADAR_FEED_NOTA_MINIMA", 55)
# Janelas, em horas: primeiro 24 h; só depois de ampliar para 72 h a cascata desce de nível.
FEED_JANELAS_HORAS: Tuple[int, ...] = (24, 72)

# Peso de cada nível na ordenação (nota × fator + bônus, limitado a 100).
FATOR_PROXIMIDADE: Dict[str, float] = {
    "N1": 1.00,
    "N2a": 0.90,
    "N2b": 0.80,
    "N3": 0.65,
    "N4": 0.50,
    NIVEL_A_CONFIRMAR: 0.60,
}

# Pontos somados na ordenação quando uma pauta de fora de Imperatriz tem ligação concreta com a cidade.
BONUS_LIGACAO_LOCAL = _env_int("RADAR_BONUS_LIGACAO_LOCAL", 8)
TERMOS_LIGACAO_LOCAL: Tuple[str, ...] = (
    "imperatriz",
    "regiao tocantina",
    "sudoeste maranhense",
    "br-010",
    "br 010",
    "belem-brasilia",
    "rio tocantins",
    "ferrovia norte-sul",
    "ferrovia norte sul",
    "estrada de ferro carajas",
    "uemasul",
    "ufma imperatriz",
    "ifma imperatriz",
    "hospital regional de imperatriz",
    "socorrao",
    "aeroporto de imperatriz",
    "usina de estreito",
    "uhe estreito",
)

# Expressões que contêm o nome de um município mas não falam dele (removidas antes de classificar).
TERMOS_FALSO_POSITIVO_GEO: Tuple[str, ...] = (
    "imperatriz leopoldinense",
    "imperatriz leopoldina",
    "jornal imperatriz",
    "imperatriz online",
    "imperatriz noticias",
    "portal imperatriz",
    "rua imperatriz",
    "avenida imperatriz",
    "duque de caxias",
    "caxias do sul",
)

# Camada 2: palavras-chave por nível quando o texto não cita município da lista.
PALAVRAS_CHAVE_NIVEL: Dict[str, Tuple[str, ...]] = {
    "N1": (
        "prefeitura de imperatriz",
        "camara municipal de imperatriz",
        "socorrao",
        "riacho bacuri",
        "riacho capivara",
        "beira-rio",
        "nova imperatriz",
        "parque alvorada",
        "parque anhanguera",
        "vila lobao",
        "itamar guara",
        "salimp",
        "expoimp",
        "uemasul",
        "bacuri",
        "vilinha",
        "calcadao",
    ),
    "N2a": ("regiao tocantina", "sudoeste maranhense", "regiao metropolitana do sudoeste"),
    "N3": (
        "maranhao",
        "maranhense",
        "governo do estado",
        "governo do maranhao",
        "assembleia legislativa",
        "alema",
        "tjma",
        "mpma",
        "tce-ma",
        "tce ma",
        "detran-ma",
        "caema",
        "equatorial maranhao",
        "seduc-ma",
        "sedes-ma",
        "pmma",
        "ssp-ma",
    ),
    "N4": (
        "governo federal",
        "governo lula",
        "planalto",
        "congresso nacional",
        "camara dos deputados",
        "senado federal",
        "stf",
        "supremo tribunal federal",
        "stj",
        "ministerio da",
        "ministerio do",
        "anvisa",
        "inss",
        "caixa economica federal",
        "banco central",
        "diario oficial da uniao",
        "todo o pais",
        "em todo o brasil",
        "nacional",
    ),
}

# Camada 3: domínio ou nome da fonte → nível. "confiavel" = a fonte só publica sobre esse lugar.
FONTES_NIVEL: Tuple[Dict[str, Any], ...] = (
    {"dominio": "imperatriz.ma.gov.br", "nivel": "N1", "municipio": "Imperatriz", "confiavel": True},
    {"dominio": "camaraimperatriz.ma.gov.br", "nivel": "N1", "municipio": "Imperatriz", "confiavel": True},
    {"nome": "prefeitura de imperatriz", "nivel": "N1", "municipio": "Imperatriz", "confiavel": True},
    {"nome": "camara municipal de imperatriz", "nivel": "N1", "municipio": "Imperatriz", "confiavel": True},
    {"dominio": "ma.gov.br", "nivel": "N3", "municipio": "Maranhão", "confiavel": True},
    {"dominio": "gov.br", "nivel": "N4", "municipio": "Brasil", "confiavel": False},
    # Veículos de Imperatriz também cobrem estado e país: indicam N1, mas sem certeza.
    {"nome": "imirante", "nivel": "N1", "municipio": "Imperatriz", "confiavel": False},
    {"nome": "o progresso", "nivel": "N1", "municipio": "Imperatriz", "confiavel": False},
    {"nome": "imperatriz", "nivel": "N1", "municipio": "Imperatriz", "confiavel": False},
)

# N4 (nacional): só entra com pelo menos este número de critérios objetivos
# e com o campo "por_que_importa_para_imperatriz" preenchido.
N4_MINIMO_CRITERIOS = 2
N4_NOTA_MINIMA = _env_int("RADAR_N4_NOTA_MINIMA", 80)
# Cada critério: termos (texto normalizado, sem acento) e, quando ele mesmo explica a ligação
# com Imperatriz, a frase usada em "por_que_importa_para_imperatriz".
CRITERIOS_N4: Dict[str, Dict[str, Any]] = {
    "cita_imperatriz_ou_regiao": {
        "rotulo": "Cita Imperatriz ou a Região Tocantina",
        "termos": ("imperatriz", "regiao tocantina", "sudoeste maranhense"),
        "explica": "O texto cita Imperatriz ou a Região Tocantina diretamente.",
    },
    "infraestrutura_regional": {
        "rotulo": "Afeta infraestrutura que passa pela região",
        "termos": (
            "br-010", "br 010", "belem-brasilia", "br-226", "br-222", "ferrovia norte-sul",
            "ferrovia norte sul", "estrada de ferro carajas", "rio tocantins", "hidrovia do tocantins",
            "usina de estreito", "uhe estreito",
        ),
        "explica": "Afeta rodovia, ferrovia, rio ou usina que passa pela região de Imperatriz.",
    },
    "recursos_para_municipios": {
        "rotulo": "Mexe em repasses ou programas executados pelas prefeituras",
        "termos": (
            "fpm", "fundo de participacao dos municipios", "fundeb", "repasse aos municipios",
            "repasses aos municipios", "piso salarial", "piso da enfermagem", "piso do magisterio",
            "atencao basica", "farmacia popular", "bolsa familia", "merenda escolar", "pnae",
            "transporte escolar", "todos os municipios",
        ),
        "explica": "Mexe em verba ou programa federal executado pela Prefeitura de Imperatriz.",
    },
    "norma_federal_em_vigor": {
        "rotulo": "Norma federal publicada ou sancionada",
        "termos": (
            "sanciona", "sancionada", "sancionado", "sancionou", "medida provisoria", "decreto", "portaria", "diario oficial da uniao",
            "entra em vigor", "passa a valer", "resolucao do conselho",
        ),
        "explica": "",
    },
    "alerta_nacional": {
        "rotulo": "Alerta nacional de saúde, segurança ou consumo",
        "termos": (
            "alerta", "recall", "surto", "epidemia", "emergencia em saude publica", "anvisa suspende",
            "anvisa proibe", "defesa civil nacional", "golpe", "vazamento de dados",
        ),
        "explica": "",
    },
    "fonte_oficial_federal": {
        "rotulo": "Fonte oficial federal",
        "termos": (),
        "explica": "",
    },
    "servico_com_prazo": {
        "rotulo": "Serviço ou prazo que vale para o cidadão",
        "termos": (
            "prazo", "inscricoes", "inscricao", "enem", "imposto de renda", "cnh", "vacinacao",
            "calendario de pagamento", "saque", "cadastro unico", "cadunico",
        ),
        "explica": "",
    },
}

# Consultas extras para alimentar os níveis 2 a 4 (rodam depois das obrigatórias, dentro do mesmo
# orçamento de tempo; se o tempo acabar, ficam registradas como não executadas).
CONSULTAS_CASCATA: List[str] = [
    "Açailândia OR \"João Lisboa\" OR Davinópolis",
    "\"Governador Edison Lobão\" OR \"Senador La Rocque\" OR Buritirana",
    "\"Região Tocantina\"",
    "\"Porto Franco\" OR \"Estreito MA\" OR \"Amarante do Maranhão\" OR Cidelândia",
    "\"Governo do Maranhão\"",
    "Maranhão Assembleia Legislativa OR TJMA OR MPMA",
    "BR-010 Maranhão OR \"Rio Tocantins\" OR \"Ferrovia Norte-Sul\"",
    "governo federal repasse municípios FPM OR Fundeb",
]
