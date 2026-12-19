"""Sobe o app.py normal; a cada SIGUSR1 grava em MEDIDA_ARQ a memória vista por dentro do processo."""
import ctypes, json, os, re, runpy, signal, sys, tempfile

sys.path.insert(0, os.getcwd())


def medir(*_):
    libc = ctypes.CDLL(None)
    libc.fopen.restype = ctypes.c_void_p
    libc.malloc_info.argtypes = [ctypes.c_int, ctypes.c_void_p]
    libc.fclose.argtypes = [ctypes.c_void_p]
    caminho = os.path.join(tempfile.gettempdir(), f"mi-{os.getpid()}.xml")
    f = libc.fopen(caminho.encode(), b"w")
    libc.malloc_info(0, f)
    libc.fclose(f)
    xml = open(caminho).read()
    total = xml[xml.rindex("</heap>"):]
    livre = sum(int(n) for n in re.findall(r'<total type="(?:fast|rest)" count="\d+" size="(\d+)"', total))
    atual = int(re.search(r'<system type="current" size="(\d+)"', total).group(1))
    dados = {"arenas": xml.count("<heap "), "glibc_MB": atual / 2**20, "glibc_livre_MB": livre / 2**20,
             "blocos_python": sys.getallocatedblocks()}
    tmp = os.environ["MEDIDA_ARQ"] + ".tmp"
    open(tmp, "w").write(json.dumps(dados))
    os.replace(tmp, os.environ["MEDIDA_ARQ"])


if hasattr(signal, "SIGUSR1"):
    signal.signal(signal.SIGUSR1, medir)
runpy.run_path("app.py", run_name="__main__")
