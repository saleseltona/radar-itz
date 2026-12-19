"""Banco falso + carga no painel. Uso: python carga.py <pasta do código> <nome>. Só dados inventados."""
import json, os, random, re, signal, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PASTA, NOME = os.path.abspath(sys.argv[1]), sys.argv[2]
RODADAS = int(os.environ.get("RODADAS", "40"))
ESPERA = int(os.environ.get("ESPERA", "65"))
rnd = random.Random(7)
PAL = ["".join(rnd.choice("bcdfglmnprstv") + rnd.choice("aeiou") for _ in range(rnd.randint(2, 4))) for _ in range(1500)]
frase = lambda n: " ".join(rnd.choice(PAL) for _ in range(n))
AGORA = datetime.now(timezone.utc)


def pauta(i):
    d = AGORA - timedelta(days=i * 23 / 2140)
    return {"id_pauta": f"P{i:06d}", "titulo_jornalistico": frase(11), "resumo_3_linhas": frase(60), "conteudo_integral": frase(420),
            "prioridade": "Alta", "pontuacao_editorial": 70, "url_original": f"https://exemplo.invalid/{i}", "fonte_principal": "Teste",
            "nivel_geografico": "N1", "municipio": "Imperatriz", "data_publicacao": d.strftime("%Y-%m-%d"),
            "data_hora_coleta": d.strftime("%Y-%m-%dT%H:%M:%S"), "atualizado_em": d.isoformat()}


TABELAS = {
    "pautas": [pauta(i) for i in range(2140)],
    "pautas_arquivadas": [{"id_pauta": f"P{i:06d}", "motivo": "", "atualizado_em": "2026-12-01"} for i in range(400, 2140)],
    "pendencias_apuracao": [{"id_pauta": f"P{i:06d}", "pendencia": frase(100), "atualizado_em": AGORA.isoformat()} for i in range(2130)],
    "fontes": [{"id": i, "nome": f"F{i}", "url": f"https://exemplo.invalid/f{i}", "tipo": "", "temas": ""} for i in range(29)],
}


class Banco(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); q = urllib.parse.parse_qs(u.query)
        linhas = TABELAS.get(u.path.rsplit("/", 1)[-1], [])
        if "atualizado_em" in q:
            linhas = linhas[:20]
        elif any(v[0].startswith(("eq.", "in.")) for v in q.values()):
            linhas = []
        m = re.match(r"(\d+)-(\d+)", self.headers.get("Range") or "0-999"); ini, fim = int(m[1]), int(m[2])
        total, parte = len(linhas), linhas[ini:fim + 1]
        corpo = json.dumps(parte, ensure_ascii=False).encode()
        self.send_response(200); self.send_header("Content-Range", f"{ini}-{ini+max(len(parte)-1,0)}/{total}")
        self.send_header("Content-Length", str(len(corpo))); self.end_headers(); self.wfile.write(corpo)

    do_HEAD = do_GET

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(201); self.send_header("Content-Length", "0"); self.end_headers()

    do_PATCH = do_POST


banco = ThreadingHTTPServer(("127.0.0.1", 0), Banco); threading.Thread(target=banco.serve_forever, daemon=True).start()
PORTA = 18080
medida = os.path.join(tempfile.gettempdir(), f"medida-{NOME}.json")
env = dict(os.environ, PORT=str(PORTA), HOST="127.0.0.1", SUPABASE_URL=f"http://127.0.0.1:{banco.server_port}",
           SUPABASE_SERVICE_ROLE_KEY="chave-falsa-de-teste", RADAR_STORAGE_BACKEND="supabase", RADAR_AGENDADOR_SERVIDOR="0",
           RADAR_AUTO_ATUALIZAR="0", RADAR_SUPABASE_CACHE_S="1", RADAR_ESPELHO_DIR=tempfile.mkdtemp(), MEDIDA_ARQ=medida)
log = open(os.path.join(tempfile.gettempdir(), f"servidor-{NOME}.log"), "w+")
proc = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "servidor_medido.py")],
                        cwd=PASTA, env=env, stdout=log, stderr=log)
ROTAS = ["/api/pautas?sort=recentes&campos=painel", "/api/pautas/cascata", "/api/stats", "/api/pendencias", "/api/fontes", "/"]
erros = []


def pedir(rota):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORTA}{rota}", timeout=120) as r:
            n = len(r.read())
            if rota.startswith("/api/pautas") and n < 10000: erros.append((rota, "resposta pequena", n))
    except Exception as e:
        erros.append((rota, str(e)))


def medir(quando):
    if not os.path.exists("/proc"): return print(quando, "(sem /proc)")
    if os.path.exists(medida): os.remove(medida)
    os.kill(proc.pid, signal.SIGUSR1)
    for _ in range(100):
        if os.path.exists(medida): break
        time.sleep(0.1)
    d = json.load(open(medida))
    rss = int(re.search(r"VmRSS:\s+(\d+)", open(f"/proc/{proc.pid}/status").read())[1]) / 1024
    print(f"RESULTADO {NOME:12} {quando:26} RSS={rss:6.1f} MB | glibc={d['glibc_MB']:6.1f} (livre {d['glibc_livre_MB']:6.1f}) "
          f"arenas={d['arenas']:2} | blocos Python={d['blocos_python']}", flush=True)


def juntos(n, rotas):
    ts = [threading.Thread(target=pedir, args=(rotas[i % len(rotas)],)) for i in range(n)]
    [t.start() for t in ts]; [t.join() for t in ts]


try:
    for _ in range(120):
        try: urllib.request.urlopen(f"http://127.0.0.1:{PORTA}/health", timeout=2).read(); break
        except Exception: time.sleep(0.5)
    time.sleep(5); medir("ao subir")
    for n in (1, 3, 6):
        for _ in range(3): juntos(n, ROTAS); time.sleep(1.1)
        medir(f"apos 3x {n} pedido(s)")
    for r in range(1, RODADAS + 1):
        juntos(12, ROTAS); time.sleep(1.1)
        if r in (RODADAS // 4, RODADAS // 2, RODADAS): medir(f"apos {r} aberturas duplas")
    time.sleep(ESPERA); pedir("/health"); time.sleep(1); medir(f"parado {ESPERA}s + /health")
finally:
    proc.terminate(); proc.wait()
    if erros:
        log.seek(0); print("ERROS", len(erros), erros[:5]); print(log.read()[-3000:]); sys.exit(1)
print("sem erros nos pedidos")
