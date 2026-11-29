"""
Acesso a URLs vindas de fora (fontes cadastradas pela redação, links de feeds e páginas).

O servidor roda no Render ao lado de serviços internos: uma URL que aponte para
127.0.0.1, 10.x, 169.254.169.254 (metadados da nuvem) ou um redirecionamento para
lá não pode ser lida pelo coletor (SSRF). Aqui só passam endereços públicos, e cada
redirecionamento é conferido de novo.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, List, Optional

MAX_REDIRECIONAMENTOS = 5

Resolvedor = Callable[[str], List[str]]


class UrlNaoPublica(urllib.error.URLError):
    """URL recusada: esquema não http(s), sem host ou com host que resolve para rede interna."""


def _resolver(host: str) -> List[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({str(info[4][0]) for info in infos})


def _ip_publico(ip: str) -> bool:
    try:
        endereco = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(endereco, ipaddress.IPv6Address) and endereco.ipv4_mapped:
        endereco = endereco.ipv4_mapped
    return bool(endereco.is_global) and not endereco.is_multicast


def motivo_url_nao_publica(url: str, resolver: Optional[Resolvedor] = None) -> str:
    """Devolve "" se a URL pode ser lida; senão, o motivo em português."""
    try:
        partes = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return "URL inválida"
    if partes.scheme not in ("http", "https"):
        return "Use um endereço http:// ou https://"
    host = partes.hostname or ""
    if not host:
        return "URL sem domínio"
    if partes.username or partes.password:
        return "URL com usuário/senha não é aceita"
    try:
        porta = partes.port
    except ValueError:
        return "Porta inválida"
    if porta not in (None, 80, 443, 8080, 8443):
        return "Porta não permitida"
    try:
        ips = [host] if _parece_ip(host) else (resolver or _resolver)(host)
    except (OSError, UnicodeError):
        return "Domínio não encontrado"
    if not ips:
        return "Domínio não encontrado"
    if not all(_ip_publico(ip) for ip in ips):
        return "Endereço aponta para rede interna"
    return ""


def _parece_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def url_publica(url: str, resolver: Optional[Resolvedor] = None) -> bool:
    return not motivo_url_nao_publica(url, resolver)


class _RedirecionamentoConferido(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECIONAMENTOS

    def __init__(self, resolver: Optional[Resolvedor]) -> None:
        super().__init__()
        self._resolver = resolver

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        motivo = motivo_url_nao_publica(newurl, self._resolver)
        if motivo:
            raise UrlNaoPublica(f"Redirecionamento recusado ({motivo})")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def abrir_url_publica(
    req: Any,
    timeout: float,
    resolver: Optional[Resolvedor] = None,
    abridor: Optional[urllib.request.OpenerDirector] = None,
) -> Any:
    """Como urllib.request.urlopen, mas recusa endereços internos, inclusive após redirecionamento.

    Resta uma janela entre a checagem de DNS e a conexão (DNS rebinding); para o coletor
    de pautas o risco que importa, o de URLs e redirecionamentos óbvios, fica fechado.
    """
    url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    motivo = motivo_url_nao_publica(url, resolver)
    if motivo:
        raise UrlNaoPublica(motivo)
    abridor = abridor or urllib.request.build_opener(_RedirecionamentoConferido(resolver))
    return abridor.open(req, timeout=timeout)
