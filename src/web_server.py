"""
Servidor Web e API RESTful nativa (sem dependências externas) para o Radar de Pautas de Imperatriz.
Disponibiliza um Dashboard Jornalístico interativo com busca, filtros por categoria,
visualização de evidências, disparo de novos ciclos de varredura e download de relatórios.
"""
from __future__ import annotations

import gzip
import hmac
import json
import logging
import mimetypes
import os
import threading
import urllib.parse
from html import escape as html_escape
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple

from main import run_radar_cycle
from src import memoria, token_instagram, web_push
from src.auto_refresh import (
    AutoAtualizador,
    TarefaOcupada,
    agendador_servidor_habilitado,
    auto_atualizacao_habilitada,
    iniciar_agendador,
)
from src.config import (
    DB_PATH,
    FIORILLI_DEFAULT_YEARS,
    IS_RENDER,
    OUTPUT_DIR,
    ensure_runtime_files,
    is_supabase_configured,
    mask_secrets,
)
from src.ciclo_isolado import FalhaVarreduraIsolada, executar_em_processo, processo_separado_habilitado
from src.database import RadarDatabase, get_database
from src.feed_cascata import montar_feed
from src.fiorilli_client import FiorilliClient
from src.pncp_client import PncpClient
from src.report_generator import garantir_clipping
from src.supabase_store import CACHE_TABELAS
from src.pncp_sync import CursorInvalido, SyncEmAndamento, executar_lote
from src.rotas.comum import (
    ADMIN_TOKEN_ENV,
    LIMITE_ABRIR,
    LIMITE_PESADAS,
    LIMITE_TENTATIVAS_TOKEN,
    MAX_CORPO_POST,
    PAINEL_CSP,
    PWA_ARQUIVOS,
    ROTAS_QUE_MUDAM_TRANSPARENCIA,
    TAREFAS_QUE_MUDAM_TRANSPARENCIA,
    _LOOPBACK_ADDRESSES,
    _LOOPBACK_HOSTNAMES,
    _PROXY_HEADERS,
    get_dashboard_html,
    invalidar_cache_transparencia,
    resolve_static_file,
)
from src.rotas.pautas import ROTAS_GET as _GET_PAUTAS, ROTAS_POST as _POST_PAUTAS, RotasPautas
from src.rotas.pncp import ROTAS_GET as _GET_PNCP, ROTAS_POST as _POST_PNCP, RotasPncp
from src.rotas.transparencia import ROTAS_GET as _GET_TRANSP, ROTAS_POST as _POST_TRANSP, RotasTransparencia

logger = logging.getLogger("radar_imperatriz.web")

# Nomes que outros módulos e os testes importam de src.web_server (antes definidos aqui).
from src.rotas.comum import (  # noqa: E402,F401
    CACHE_RESUMO,
    CAMPOS_FORA_DO_PAINEL,
    LIMITE_MAXIMO_PAGINA,
    MAX_PESADAS_POR_IP,
    STATIC_DIR,
    CacheResumoTransparencia,
    DadosTransparencia,
    LimiteChamadas,
    LimiteTentativas,
    paginar_lista,
    parse_brl_number,
    pncp_cobertura_registrada,
)

ROTAS_GET = {**_GET_PAUTAS, **_GET_PNCP, **_GET_TRANSP}
ROTAS_POST = {**_POST_PAUTAS, **_POST_PNCP, **_POST_TRANSP}


class RadarAPIHandler(RotasPautas, RotasPncp, RotasTransparencia, BaseHTTPRequestHandler):
    """Manipulador HTTP REST e servidor estático embutido (local, Render e Docker)."""

    _db: Optional[RadarDatabase] = None

    def handle(self) -> None:
        # Navegador que fecha a aba ou cancela um fetch no meio da resposta não é erro do servidor:
        # sem isto, cada caso gerava um traceback "Broken pipe" inteiro no log do Render.
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            memoria.devolver_memoria()

    @classmethod
    def get_db(cls) -> Any:
        """Seleciona Supabase (quando configurado) ou inicializa SQLite local sob demanda."""
        if is_supabase_configured():
            if cls._db is None or getattr(cls._db, "backend_name", "") != "supabase":
                cls._db = get_database(DB_PATH)
            return cls._db

        ensure_runtime_files()
        if (
            cls._db is None
            or getattr(cls._db, "backend_name", "") != "sqlite"
            or cls._db.db_path != DB_PATH
            or not DB_PATH.exists()
        ):
            cls._db = RadarDatabase(DB_PATH)
        return cls._db

    def auto_atualizador(self) -> AutoAtualizador:
        return get_auto_atualizador()

    def _sent_admin_token(self) -> str:
        headers = getattr(self, "headers", None)
        if headers is None:
            return ""
        direct = str(headers.get("X-Radar-Token") or "").strip()
        if direct:
            return direct
        auth = str(headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    def _is_direct_local_request(self) -> bool:
        """Verdadeiro só para acesso local direto, sem proxy e com Host local (evita DNS rebinding)."""
        client = getattr(self, "client_address", None) or ("",)
        if str(client[0]) not in _LOOPBACK_ADDRESSES:
            return False
        headers = getattr(self, "headers", None)
        if headers is None:
            return True
        if any(headers.get(h) for h in _PROXY_HEADERS):
            return False
        host = str(headers.get("Host") or "").strip()
        if host:
            try:
                hostname = (urllib.parse.urlsplit(f"//{host}").hostname or "").lower()
            except ValueError:
                return False
            if hostname not in _LOOPBACK_HOSTNAMES:
                return False
        return True

    def _client_ip(self) -> str:
        """IP real do cliente. No Render há um proxy na frente: o último X-Forwarded-For é o que ele anotou."""
        client = getattr(self, "client_address", None) or ("",)
        ip = str(client[0])
        if os.environ.get("RENDER"):
            headers = getattr(self, "headers", None)
            xff = str((headers.get("X-Forwarded-For") if headers is not None else "") or "")
            partes = [p.strip() for p in xff.split(",") if p.strip()]
            if partes:
                ip = partes[-1]
        return ip[:64]

    def _is_write_authorized(self) -> bool:
        """Decide se a requisição pode gravar dados (POST ou reidratação por headers/cookies)."""
        self._token_bloqueado_s = 0
        expected = os.environ.get(ADMIN_TOKEN_ENV, "").strip()
        if expected:
            sent = self._sent_admin_token()
            if not sent:
                return False
            ip = self._client_ip()
            bloqueio = LIMITE_TENTATIVAS_TOKEN.segundos_bloqueado(ip)
            if bloqueio:
                self._token_bloqueado_s = bloqueio
                return False
            # Comparação em tempo constante (não revela quantos caracteres acertou).
            if hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8")):
                return True
            if LIMITE_TENTATIVAS_TOKEN.registrar_falha(ip, sent):
                logger.warning("Token de administração inválido vindo de %s", ip)
            return False
        return self._is_direct_local_request()

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        """Nas rotas /api/ o erro sai em JSON ({"erro": ...}), como o resto da API; fora delas, HTML padrão."""
        caminho = urllib.parse.urlsplit(getattr(self, "path", "") or "").path
        if not caminho.startswith("/api/"):
            super().send_error(code, message, explain)
            return
        try:
            texto = message or self.responses.get(code, ("Erro",))[0]
            self.send_json_response({"erro": texto}, status=code)
        except Exception:
            super().send_error(code, message, explain)

    def _dentro_do_limite_pesado(self) -> bool:
        """Rotas que leem todas as tabelas da Transparência: no máximo MAX_PESADAS_POR_IP por minuto por IP."""
        espera = LIMITE_PESADAS.tentar(self._client_ip())
        if not espera:
            return True
        self.send_json_response(
            {"erro": f"Muitas consultas seguidas. Tente de novo em {espera} segundos."},
            status=429,
            extra_headers={"Retry-After": str(espera)},
        )
        return False

    def _handle_auto_abrir(self) -> None:
        self._read_json_body()  # só esvazia a conexão: nenhum campo do corpo é usado
        espera = LIMITE_ABRIR.tentar(self._client_ip())
        if espera:
            self.send_json_response(
                {"erro": f"Muitas chamadas seguidas. Tente de novo em {espera} segundos."},
                status=429,
                extra_headers={"Retry-After": str(espera)},
            )
            return
        if not auto_atualizacao_habilitada():
            self.send_json_response({"desabilitada": True, "em_andamento": False, "iniciadas": [], "tarefas": {}})
            return
        self.send_json_response(self.auto_atualizador().disparar({}))

    def _reject_unauthorized_write(self) -> None:
        bloqueio = int(getattr(self, "_token_bloqueado_s", 0) or 0)
        if bloqueio:
            self.send_json_response(
                {"erro": f"Muitas tentativas de token erradas. Tente de novo em {bloqueio} segundos."},
                status=429,
                extra_headers={"Retry-After": str(bloqueio)},
            )
            return
        if os.environ.get(ADMIN_TOKEN_ENV, "").strip():
            self.send_json_response(
                {"erro": "Token de administração ausente ou inválido. Envie o header X-Radar-Token."},
                status=401,
            )
        else:
            self.send_json_response(
                {
                    "erro": (
                        "Gravação desabilitada: defina RADAR_ADMIN_TOKEN no servidor para permitir "
                        "alterações fora do acesso local direto."
                    )
                },
                status=403,
            )

    def end_headers(self) -> None:
        # O navegador não "adivinha" o tipo do arquivo (evita servir algo como script por engano).
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        # Nenhum outro site pode embutir o painel (evita clique enganado em "Arquivar tudo").
        self.send_header("X-Frame-Options", "DENY")
        if os.environ.get("RENDER"):
            # No Render o acesso é sempre por HTTPS: o navegador passa a recusar HTTP puro.
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def _resolve_route(self) -> Tuple[str, Dict[str, List[str]]]:
        """Separa o caminho da requisição e os parâmetros da query string."""
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        return parsed.path or "/", query

    def do_OPTIONS(self) -> None:
        # Sem Access-Control-Allow-Origin: o navegador bloqueia POST JSON vindo de outros sites.
        self.send_response(204)
        self.send_header("Allow", "GET, HEAD, POST, OPTIONS")
        self.end_headers()

    def do_HEAD(self) -> None:
        """Checagem de vida (o Render manda HEAD / ao subir o serviço): responde sem corpo e sem tocar no banco."""
        path, _ = self._resolve_route()
        if path in ("/", "/index.html", "/health", "/healthz"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
        else:
            self.send_response(405)
            self.send_header("Allow", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self) -> None:
        path, query = self._resolve_route()
        if path in ("/health", "/healthz"):
            # Ping de "manter acordado" (GitHub Actions a cada 10 min): não abre o banco nem dispara coleta.
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path in PWA_ARQUIVOS:
            self._send_pwa_file(path)
            return
        if path == "/api/push/chave-publica":
            self._handle_push_chave_publica()
            return
        if path == "/api/instagram/token":
            # Só data e situação: o valor do token nunca sai do servidor.
            self.send_json_response(token_instagram.MONITOR.situacao())
            return
        db = self.get_db()
        # 1. Página principal / Dashboard HTML
        if path in ("/", "/index.html", "/dashboard"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", PAINEL_CSP)
            html_bytes = get_dashboard_html().encode("utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        # 1.0 Prévia do visual novo (Pulso): página à parte, só de leitura; o painel em "/" não muda.
        if path in ("/pulso", "/pulso/"):
            pagina = resolve_static_file("pulso/index.html")
            if pagina is None:
                self.send_error(404, "Prévia não encontrada")
                return
            html_bytes = pagina.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", PAINEL_CSP)
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        # 1.1 Arquivos estáticos
        if path.startswith("/static/"):
            rel_name = path[len("/static/"):].lstrip("/")
            static_file = resolve_static_file(rel_name)
            if static_file is not None:
                mime, _ = mimetypes.guess_type(str(static_file))
                data = static_file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_error(404, "Arquivo estático não encontrado")
            return

        # 1.2 Visualizar Clipping
        if path in ("/clipping", "/clipping.html"):
            clipping_file = garantir_clipping(db, OUTPUT_DIR)
            if clipping_file is not None:
                text = clipping_file.read_text(encoding="utf-8")
                html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>Clipping do Dia - Radar de Pautas de Imperatriz</title>
  <link rel="stylesheet" href="/static/radar_tailwind.css?v=1">
</head>
<body class="bg-slate-50 text-slate-800 p-8 max-w-4xl mx-auto font-sans">
  <div class="mb-4 flex items-center justify-between">
    <a href="/" class="text-sm text-blue-600 hover:underline">← Voltar ao Radar</a>
    <a href="/api/clipping" class="text-xs bg-slate-200 px-3 py-1.5 rounded font-medium">Ver Markdown Bruto</a>
  </div>
  <pre class="whitespace-pre-wrap font-sans bg-white p-8 rounded-xl shadow border border-slate-200 leading-relaxed text-sm">{html_escape(text)}</pre>
</body>
</html>"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", PAINEL_CSP)
                b = html.encode("utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            self.send_error(404, "Clipping não encontrado")
            return

        # 4. Endpoint REST: Clipping diário em Markdown
        if path == "/api/auto-atualizar":
            st = self.auto_atualizador().status()
            st["habilitada"] = auto_atualizacao_habilitada()
            self.send_json_response(st)
            return

        metodo = ROTAS_GET.get(path)
        if metodo:
            getattr(self, metodo)(db, query, path)
            return

        # Rota não encontrada
        self.send_error(404, "Endpoint não encontrado")

    def _read_json_body(self) -> Dict[str, Any]:
        """Lê com segurança payload JSON opcional do corpo da requisição POST."""
        rfile = getattr(self, "rfile", None)
        if not rfile:
            return {}
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        try:
            raw = rfile.read(min(length, 262_144)).decode("utf-8", errors="replace").strip()
            if not raw:
                return {}
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def do_POST(self) -> None:
        path, _ = self._resolve_route()
        if path not in ROTAS_QUE_MUDAM_TRANSPARENCIA:
            self._do_post(path)
            return
        # Gravações que mudam o cruzamento descartam o resumo guardado antes e depois.
        invalidar_cache_transparencia()
        try:
            self._do_post(path)
        finally:
            invalidar_cache_transparencia()

    def _do_post(self, path: str) -> None:
        content_type = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            # Exigir JSON força o preflight CORS, que este servidor não autoriza para outras origens.
            self.send_json_response(
                {"erro": "Envie o corpo como JSON (Content-Type: application/json)."},
                status=415,
            )
            return
        try:
            tamanho = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            tamanho = -1
        if tamanho < 0 or tamanho > MAX_CORPO_POST:
            self.send_json_response({"erro": "Corpo da requisição inválido ou maior que 256 KB."}, status=413)
            return
        if path == "/api/auto-atualizar/abrir":
            # Público de propósito: só dispara as mesmas tarefas vencidas do agendador do servidor
            # (mesmos intervalos e travas). Ignora corpo e token: nenhum parâmetro do cliente vale aqui.
            self._handle_auto_abrir()
            return
        if not self._is_write_authorized():
            self._reject_unauthorized_write()
            return
        if path == "/api/pncp/sync":
            # Tratado antes de get_db(): qualquer falha (inclusive ao abrir o banco) vira JSON
            self._handle_pncp_sync()
            return
        if path == "/api/auto-atualizar":
            body = self._read_json_body()
            if not auto_atualizacao_habilitada():
                self.send_json_response({"desabilitada": True, "em_andamento": False, "iniciadas": [], "tarefas": {}})
                return
            consultas = body.get("consultas_adicionais")
            contexto = {"consultas_adicionais": [str(c) for c in consultas][:30] if isinstance(consultas, list) else None}
            self.send_json_response(self.auto_atualizador().disparar(contexto, forcar=bool(body.get("forcar"))))
            return
        if path.startswith("/api/push/"):
            self._handle_push_post(path)
            return
        db = self.get_db()
        body = self._read_json_body()

        # 1. Disparar ciclo de pautas sob demanda
        if path == "/api/executar":
            try:
                consultas = body.get("consultas_adicionais")
                if not isinstance(consultas, list):
                    consultas = None
                executor = lambda: executar_varredura(consultas)  # noqa: E731
                if body.get("segundo_plano"):
                    # A varredura leva minutos: roda em segundo plano e o painel acompanha por
                    # GET /api/auto-atualizar, sem segurar a conexão (evita timeout/Broken pipe).
                    self.auto_atualizador().iniciar_manual("varredura", executor)
                    self.send_json_response(
                        {"iniciada": True, "em_andamento": True, "acompanhar": "/api/auto-atualizar"}, status=202
                    )
                    return
                res = self.auto_atualizador().executar_manual("varredura", executor)
                self.send_json_response(res)
            except TarefaOcupada as e:
                self.send_json_response({"erro": mask_secrets(str(e)), "em_andamento": True}, status=409)
            except Exception as e:
                logger.error("Erro ao executar ciclo via web: %s", e, exc_info=True)
                self.send_json_response({"erro": mask_secrets(str(e))}, status=500)
            return

        # 2.0b Sincronizar Portal Transparência Fiorilli (2025-2026) sob demanda
        if path == "/api/transparencia/sync":
            try:
                raw_anos = body.get("anos")
                if isinstance(raw_anos, list):
                    anos = [int(a) for a in raw_anos if str(a) in ("2025", "2026")]
                else:
                    anos = []
                if not anos:
                    anos = list(FIORILLI_DEFAULT_YEARS)
                res = self.auto_atualizador().executar_manual(
                    "fiorilli", lambda: sincronizar_fiorilli(db, anos)
                )
                self.send_json_response(res, status=502 if res.get("erro") else 200)
            except TarefaOcupada as e:
                self.send_json_response({"erro": mask_secrets(str(e)), "em_andamento": True}, status=409)
            except Exception as e:
                logger.error("Erro ao sincronizar Fiorilli via web: %s", e, exc_info=True)
                self.send_json_response({"erro": mask_secrets(str(e))}, status=500)
            return

        metodo = ROTAS_POST.get(path)
        if metodo:
            getattr(self, metodo)(db, body, path)
            return

        self.send_error(404, "Endpoint POST não encontrado")

    def _handle_pncp_sync(self) -> None:
        """Sincroniza um lote do PNCP. Sempre responde JSON, com segredos mascarados."""
        if self.auto_atualizador().tarefa_rodando("pncp"):
            self.send_json_response(
                {"ok": False, "erro": "A atualização automática do PNCP está em andamento. Aguarde terminar.", "em_andamento": True},
                status=409,
            )
            return
        try:
            body = self._read_json_body()
            db = self.get_db()
            cursor = body.get("proxima_janela")
            modo = str(body.get("modo") or "auto").strip().lower()
            estado_cliente = body.get("estado_cliente")
            res = executar_lote(
                db,
                PncpClient.normalize_contrato,
                cursor=cursor if cursor else None,
                modo=modo,
                estado_cliente=estado_cliente if isinstance(estado_cliente, dict) else None,
            )
            res["storage_backend"] = getattr(db, "backend_name", "sqlite")
            if not res.get("erros"):
                web_push.notificar_em_segundo_plano(type(self).get_db, "pncp", res)
            res["lock_escopo"] = getattr(db, "sync_lock_escopo", "banco")
            res["estado_persistente"] = bool(getattr(db, "sync_estado_persistente", True))
            if res["storage_backend"] == "sqlite" and IS_RENDER:
                res["aviso_armazenamento"] = (
                    "Banco SQLite no disco temporário do Render: os dados se perdem quando o serviço reinicia. "
                    "Configure o Supabase para guardar de vez."
                )
            if res["erros"] and res["inseridos"] == 0 and res["atualizados"] == 0 and res["janelas_concluidas"] == 0:
                res["erro"] = "O PNCP não respondeu corretamente. Nada foi perdido; tente continuar mais tarde."
                self.send_json_response(res, status=502)
                return
            self.send_json_response(res)
        except SyncEmAndamento as exc:
            self.send_json_response({"ok": False, "erro": mask_secrets(str(exc)), "em_andamento": True}, status=409)
        except CursorInvalido as exc:
            self.send_json_response({"ok": False, "erro": f"Cursor de sincronização inválido: {mask_secrets(str(exc))}"}, status=400)
        except Exception as exc:
            logger.error("Erro ao sincronizar PNCP via web: %s", mask_secrets(str(exc)))
            self.send_json_response(
                {
                    "ok": False,
                    "erro": "Falha interna ao sincronizar o PNCP.",
                    "parcial": True,
                },
                status=500,
            )

    # ------------------------------------------------------------------
    # App instalável (PWA) e notificações push
    # ------------------------------------------------------------------
    def _send_pwa_file(self, path: str) -> None:
        nome, mime = PWA_ARQUIVOS[path]
        arquivo = resolve_static_file(nome)
        if arquivo is None:
            self.send_error(404, "Arquivo não encontrado")
            return
        data = arquivo.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        # O service worker precisa ser revalidado sempre para as atualizações chegarem.
        self.send_header("Cache-Control", "no-cache" if path == "/sw.js" else "public, max-age=86400")
        if path == "/sw.js":
            self.send_header("Service-Worker-Allowed", "/")
        self.end_headers()
        self.wfile.write(data)

    def _handle_push_chave_publica(self) -> None:
        if not web_push.push_configurado():
            self.send_json_response({"configurado": False, "chave_publica": None})
            return
        try:
            self.send_json_response({"configurado": True, "chave_publica": web_push.chave_publica_vapid()})
        except Exception as exc:  # noqa: BLE001
            logger.error("Chave VAPID inválida: %s", mask_secrets(str(exc)))
            self.send_json_response({"configurado": False, "chave_publica": None, "erro": "Chave VAPID inválida."})

    def _handle_push_post(self, path: str) -> None:
        body = self._read_json_body()
        if not web_push.push_configurado():
            self.send_json_response(
                {"ok": False, "erro": "Notificações não configuradas no servidor (RADAR_VAPID_PRIVATE_KEY)."}, status=503
            )
            return
        try:
            db = self.get_db()
            if path == "/api/push/inscrever":
                insc = web_push.validar_inscricao(body.get("inscricao"))
                web_push.salvar_inscricao(db, insc, str(self.headers.get("User-Agent") or ""))
                self.send_json_response({"ok": True})
            elif path == "/api/push/cancelar":
                endpoint = str(body.get("endpoint") or "").strip()
                if endpoint:
                    web_push.remover_inscricao(db, endpoint)
                self.send_json_response({"ok": True})
            elif path == "/api/push/testar":
                tot = web_push.enviar_para_todos(
                    db,
                    {
                        "title": "Radar de Pautas",
                        "body": "Notificações ligadas. Você será avisado de pautas e contratos novos.",
                        "url": "/",
                        "tag": "radar-teste",
                    },
                )
                self.send_json_response(dict(tot, ok=tot["enviadas"] > 0))
            else:
                self.send_json_response({"erro": "Rota não encontrada."}, status=404)
        except ValueError as exc:
            self.send_json_response({"ok": False, "erro": str(exc)}, status=400)
        except Exception as exc:  # noqa: BLE001
            msg = mask_secrets(str(exc))
            logger.error("Erro nas notificações push: %s", msg)
            if "push_inscricoes" in msg:
                msg = "Tabela push_inscricoes ausente no Supabase: aplique supabase/migrations/20261127_push_inscricoes.sql."
            else:
                msg = "Falha interna nas notificações."
            self.send_json_response({"ok": False, "erro": msg}, status=500)

    def send_json_response(self, data: Any, status: int = 200,
                           extra_headers: Optional[Dict[str, str]] = None) -> None:
        json_bytes = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = getattr(self, "headers", None)
        aceita_gzip = "gzip" in str((headers.get("Accept-Encoding") if headers is not None else "") or "").lower()
        comprimido = aceita_gzip and len(json_bytes) > 1400
        if comprimido:
            json_bytes = gzip.compress(json_bytes, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Vary", "Accept-Encoding")
        if comprimido:
            self.send_header("Content-Encoding", "gzip")
        for nome, valor in (extra_headers or {}).items():
            self.send_header(nome, valor)
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(json_bytes)))
        self.end_headers()
        self.wfile.write(json_bytes)


# ---------------------------------------------------------------------------
# Atualização automática ao abrir o painel (POST /api/auto-atualizar)
# ---------------------------------------------------------------------------
FIORILLI_INDISPONIVEL = (
    "Portal Transparência Fiorilli (porta :8079) indisponível ou lento neste ambiente. "
    "Você pode sincronizar localmente com `python scripts/fiorilli_sync.py --anos 2025 2026` "
    "e subir ao Supabase com `python scripts/supabase_sync.py --only-fiorilli`."
)
# Lotes do PNCP por rodada automática (~40 s cada); o restante continua na próxima abertura.
PNCP_AUTO_MAX_LOTES = 15
# Se outra sessão mexeu numa carga pendente há menos que isto, a automática não interfere.
PNCP_OUTRA_SESSAO_SEGUNDOS = 180


def sincronizar_fiorilli(db: Any, anos: List[int]) -> Dict[str, Any]:
    res = FiorilliClient(db, timeout=25).sync_imperatriz(anos=anos)
    res["storage_backend"] = getattr(db, "backend_name", "sqlite")
    if res.get("total_registros", 0) == 0 and res.get("erros"):
        res["erro"] = FIORILLI_INDISPONIVEL
    return res


def pncp_carga_ativa_em_outra_sessao(estado: Dict[str, Any], agora: Optional[datetime] = None) -> bool:
    """Carga pendente com lote recente = alguém (outra aba, script) está conduzindo; não atrapalhar."""
    if not estado or not estado.get("cursor_pendente"):
        return False
    try:
        ultima = datetime.fromisoformat(str(estado.get("ultima_execucao") or ""))
    except ValueError:
        return False
    agora = agora or datetime.now()
    return abs((agora - ultima).total_seconds()) < PNCP_OUTRA_SESSAO_SEGUNDOS


def auto_pncp(db: Any, lote: Callable[..., Dict[str, Any]] = executar_lote, max_lotes: int = PNCP_AUTO_MAX_LOTES) -> Dict[str, Any]:
    estado = db.get_pncp_sync_state() or {}
    if pncp_carga_ativa_em_outra_sessao(estado):
        return {"pulado": True, "motivo": "Carga do PNCP em andamento em outra sessão."}
    tot: Dict[str, Any] = {"inseridos": 0, "atualizados": 0, "ignorados": 0, "lotes": 0}
    novos: List[Dict[str, Any]] = []
    ultimo: Dict[str, Any] = {}
    for _ in range(max_lotes):
        try:
            ultimo = lote(db, PncpClient.normalize_contrato, modo="auto")
        except SyncEmAndamento:
            return dict(tot, pulado=True, motivo="Outra sincronização do PNCP está em andamento.")
        tot["lotes"] += 1
        for k in ("inseridos", "atualizados", "ignorados"):
            tot[k] += int(ultimo.get(k) or 0)
        novos.extend((ultimo.get("novos_amostra") or [])[: max(0, 5 - len(novos))])
        tot["novos_amostra"] = novos
        tot["modo"] = ultimo.get("modo")
        if ultimo.get("erros"):
            res = dict(tot, parcial=bool(ultimo.get("parcial")), progresso_pct=ultimo.get("progresso_pct"))
            if not (tot["inseridos"] or tot["atualizados"] or ultimo.get("janelas_concluidas")):
                res["erro"] = "O PNCP não respondeu corretamente. Nada foi perdido; tenta de novo na próxima abertura."
            return res
        if not ultimo.get("parcial"):
            break
    return dict(
        tot,
        parcial=bool(ultimo.get("parcial")),
        progresso_pct=ultimo.get("progresso_pct"),
        ultima_data_sincronizada=ultimo.get("ultima_data_sincronizada"),
    )


def _limpar_caches_apos_varredura() -> None:
    """A varredura do processo filho gravou direto no banco: o cache deste processo ficou velho."""
    CACHE_TABELAS.limpar()


def executar_varredura(consultas: Optional[List[str]] = None) -> Dict[str, Any]:
    """Varredura num processo filho de baixa prioridade, para o painel não travar durante ela."""
    if not processo_separado_habilitado():
        return run_radar_cycle(modo="web", consultas_adicionais=consultas)
    try:
        return executar_em_processo(modo="web", consultas=consultas, ao_terminar=_limpar_caches_apos_varredura)
    except FalhaVarreduraIsolada:
        # Se o filho morreu no meio (falta de memória, prazo), a execução ficou EM_ANDAMENTO.
        recuperar_execucoes_presas(RadarAPIHandler.get_db)
        raise


def _executores_padrao() -> Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]]:
    def varredura(ctx: Dict[str, Any]) -> Dict[str, Any]:
        return executar_varredura(ctx.get("consultas_adicionais"))

    def pncp(ctx: Dict[str, Any]) -> Dict[str, Any]:
        return auto_pncp(RadarAPIHandler.get_db())

    def fiorilli(ctx: Dict[str, Any]) -> Dict[str, Any]:
        return sincronizar_fiorilli(RadarAPIHandler.get_db(), list(FIORILLI_DEFAULT_YEARS))

    return {"varredura": varredura, "pncp": pncp, "fiorilli": fiorilli}


_AUTO: Optional[AutoAtualizador] = None


def _ao_concluir_tarefa(nome: str, resultado: Dict[str, Any]) -> None:
    if nome in TAREFAS_QUE_MUDAM_TRANSPARENCIA:
        invalidar_cache_transparencia()
    web_push.notificar_em_segundo_plano(RadarAPIHandler.get_db, nome, resultado)


def get_auto_atualizador() -> AutoAtualizador:
    global _AUTO
    if _AUTO is None:
        _AUTO = AutoAtualizador(
            _executores_padrao(),
            ao_concluir=_ao_concluir_tarefa,
        )
    return _AUTO


def recuperar_execucoes_presas(obter_db: Callable[[], Any]) -> int:
    """Ao subir, fecha execuções que um reinício anterior deixou em EM_ANDAMENTO. Nunca impede a subida."""
    try:
        db = obter_db()
        recuperar = getattr(db, "recover_interrupted_executions", None)
        if not callable(recuperar):
            return 0
        total = int(recuperar() or 0)
    except Exception as exc:  # noqa: BLE001 - o servidor sobe mesmo com o banco fora do ar
        logger.warning("Não foi possível recuperar execuções interrompidas: %s", mask_secrets(str(exc)))
        return 0
    if total:
        logger.info("Execuções interrompidas recuperadas ao iniciar: %d", total)
    return total


def aquecer_feed_em_segundo_plano(obter_db: Callable[[], Any]) -> None:
    """Monta o feed em cascata uma vez ao subir: as comparações de títulos ficam guardadas e a
    primeira abertura do painel não paga esse custo (segundos na CPU do Render Free)."""

    def aquecer() -> None:
        try:
            montar_feed(obter_db().get_all_pautas(incluir_arquivadas=True))
        except Exception as exc:  # noqa: BLE001 - só um aquecimento
            logger.warning("Aquecimento do feed falhou: %s", mask_secrets(str(exc)))

    threading.Thread(target=aquecer, name="radar-aquecer-feed", daemon=True).start()


def run_web_server(host: str = "0.0.0.0", port: int = 8000) -> None:
    memoria.limitar_arenas()
    server = ThreadingHTTPServer((host, port), RadarAPIHandler)
    logger.info("Radar de Pautas de Imperatriz rodando em http://%s:%d", host, port)
    recuperar_execucoes_presas(RadarAPIHandler.get_db)
    aquecer_feed_em_segundo_plano(RadarAPIHandler.get_db)
    if agendador_servidor_habilitado(padrao=IS_RENDER):
        iniciar_agendador(
            get_auto_atualizador,
            extras=[lambda: token_instagram.avisar_se_preciso(RadarAPIHandler.get_db)],
        )
        logger.info("Agendador do servidor ligado (coleta sozinho e envia notificações).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Encerrando servidor web...")
        server.server_close()


if __name__ == "__main__":
    port_env = int(os.environ.get("PORT", 8000))
    run_web_server(port=port_env)
