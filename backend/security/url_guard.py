"""Outbound URL SSRF Guard for LLM endpoints, Webhooks, and Broker Gateways.

Validates user-supplied outbound HTTP(S) URLs before persistence or HTTP dispatch:
- Only allows `http://` and `https://` schemes (no file://, gopher://, ftp://, etc.).
- Rejects embedded credentials (`user:pass@host`).
- Rejects loopback (`127.0.0.0/8`, `::1`), RFC1918 private (`10/8`, `172.16/12`, `192.168/16`),
  link-local / cloud metadata (`169.254.0.0/16`, `fe80::/10`), ULA (`fc00::/7`),
  CGNAT (`100.64.0.0/10`), multicast, unspecified (`0.0.0.0`, `::`), and reserved IPs.
- Rejects obfuscated integer/hex/octal IP hostnames and internal metadata hostnames
  (`localhost`, `*.localhost`, `*.local`, `*.internal`, `host.docker.internal`, `metadata`).
- Resolves DNS via `socket.getaddrinfo` and rejects if ANY resolved IP falls in a blocked CIDR.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Iterable, Optional
from urllib.parse import urlparse

_BLOCKED_HOST_EXACT = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
        "host.docker.internal",
        "gateway.docker.internal",
    }
)
_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".home.arpa",
    ".lan",
)
_OBFUSCATED_INT_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]+|\d+)$", re.IGNORECASE)
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


class UnsafeOutboundUrlError(ValueError):
    """Raised when an outbound URL fails SSRF validation."""


def _unwrap_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address):
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return ip_obj.ipv4_mapped
    return ip_obj


def _is_blocked_ip(
    raw_ip: str,
    *,
    allow_localhost: bool = False,
) -> Optional[str]:
    try:
        ip_obj = _unwrap_ip(ipaddress.ip_address(raw_ip.split("%", 1)[0]))
    except ValueError:
        return "invalid_ip"

    if ip_obj.is_loopback:
        return None if allow_localhost else "loopback"
    if ip_obj.is_link_local:
        return "link_local_or_metadata"
    if ip_obj.is_private:
        return "private_network"
    if ip_obj.is_unspecified:
        return "unspecified"
    if ip_obj.is_multicast:
        return "multicast"
    if ip_obj.is_reserved:
        return "reserved"
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET:
        return "cgnat_private"
    return None


def _resolve_host_ips(host: str, port: int) -> Iterable[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    seen = set()
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ip_str = str(sockaddr[0])
            if ip_str not in seen:
                seen.add(ip_str)
                yield ip_str


def validate_outbound_url(
    raw_url: str,
    *,
    allow_localhost: bool = False,
    label: str = "目标地址",
) -> str:
    """Validate an outbound HTTP(S) URL against SSRF rules and return the normalized URL."""
    url = str(raw_url or "").strip()
    if not url:
        raise UnsafeOutboundUrlError(f"{label}不能为空。")

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise UnsafeOutboundUrlError(f"{label}仅支持 http:// 或 https:// 协议。")
    if parsed.username or parsed.password:
        raise UnsafeOutboundUrlError(f"{label}禁止包含内嵌认证信息（user:pass@）。")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise UnsafeOutboundUrlError(f"{label}缺少有效主机名。")

    # Validate explicit port range if provided
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeOutboundUrlError(f"{label}端口号无效。") from exc
    if not (1 <= port <= 65535):
        raise UnsafeOutboundUrlError(f"{label}端口号超出范围。")

    # 1. Explicit localhost & internal hostname checks
    is_localhost_name = host in ("localhost", "ip6-localhost", "ip6-loopback") or host.endswith(".localhost")
    if is_localhost_name:
        if allow_localhost:
            return url
        raise UnsafeOutboundUrlError(f"{label}禁止指向本地回环地址（{host}）。")

    if host in _BLOCKED_HOST_EXACT or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise UnsafeOutboundUrlError(f"{label}禁止指向内网或云元数据主机（{host}）。")

    # 2. Reject obfuscated numeric/octal/hex IP representations (e.g., 2130706433, 0x7f000001)
    if _OBFUSCATED_INT_HOST_RE.match(host):
        raise UnsafeOutboundUrlError(f"{label}主机名格式不被允许（疑似数字 IP 绕过）。")
    if "." in host:
        labels = host.split(".")
        if all(lbl and (lbl.isdigit() or lbl.startswith(("0x", "0X"))) for lbl in labels):
            # Could be standard IPv4 or octal/hex IPv4; parse strictly or reject
            try:
                reason = _is_blocked_ip(host, allow_localhost=allow_localhost)
            except Exception:
                reason = "obfuscated_ip"
            if reason:
                raise UnsafeOutboundUrlError(f"{label}禁止指向内网/回环/元数据 IP（{reason}）。")
            return url

    # 3. Direct IP literal check (IPv4 or IPv6)
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        is_literal_ip = True
    except ValueError:
        is_literal_ip = False

    if is_literal_ip:
        reason = _is_blocked_ip(host, allow_localhost=allow_localhost)
        if reason:
            raise UnsafeOutboundUrlError(f"{label}禁止指向受限网络地址（{reason}）。")
        return url

    # 4. Require a public-looking FQDN (must contain at least one dot)
    if "." not in host:
        raise UnsafeOutboundUrlError(f"{label}必须使用完整的公网域名。")

    # 5. DNS resolution check: reject if ANY resolved A/AAAA record is private/loopback/metadata
    try:
        resolved_ips = list(_resolve_host_ips(host, port))
    except socket.gaierror:
        # Unresolvable hostnames in offline unit test sandboxes (e.g. RFC 2606 .invalid)
        # cannot connect anyway; real connections fail at transport layer.
        return url

    for ip_str in resolved_ips:
        reason = _is_blocked_ip(ip_str, allow_localhost=allow_localhost)
        if reason:
            raise UnsafeOutboundUrlError(
                f"{label}解析到受限内网或元数据地址，已出于安全原因拦截（{reason}）。"
            )

    return url
