"""Network egress policy for GRID tools.

The default policy is safe-by-default: an allowlist of the hosts GRID's built-in
services use, loopback access, and an explicit trusted-local override. Exact
hosts, suffix patterns (``*.example.com``), CIDR blocks and deny rules are
supported. Guarded HTTP requests resolve allowlisted hostnames, validate every
resolved address and pin the connection to the vetted IP so DNS answers cannot
smuggle a request into link-local/private ranges.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import contextlib
import contextvars
import fnmatch
import ipaddress
import socket
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

# Hosts used by GRID's own built-in tools. Arbitrary web_fetch/http_request
# destinations are blocked until the user adds them to security.network.allow or
# enables the trusted-local override.
DEFAULT_ALLOW = [
    "localhost",
    "127.0.0.1",
    "::1",
    # Web search
    "duckduckgo.com",
    "*.duckduckgo.com",
    # Weather
    "wttr.in",
    "api.open-meteo.com",
    "geocoding-api.open-meteo.com",
    # Messaging
    "api.telegram.org",
    # Flight / satellite / radio
    "opensky-network.org",
    "celestrak.org",
    "api.wheretheiss.at",
    "api.open-notify.org",
    "*.radio-browser.info",
    "kiwisdr.com",
    "rx.linkfanel.net",
    "rx.skywavelinux.com",
    # Social
    "moltbook.com",
    "www.moltbook.com",
    # OSINT services
    "crt.sh",
    "ip-api.com",
    "api.hackertarget.com",
    "webarchive.subdomainfinder.c99.nl",
    "github.com",
    "api.github.com",
    "x.com",
    "reddit.com",
    "www.reddit.com",
    "instagram.com",
    "medium.com",
    "keybase.io",
    "t.me",
    "pypi.org",
    "tiktok.com",
    "pinterest.com",
    "snapchat.com",
    "facebook.com",
    "youtube.com",
    "twitch.tv",
    "dev.to",
    "bitbucket.org",
    "gitlab.com",
    "vk.com",
    "steamcommunity.com",
    "open.spotify.com",
    "gravatar.com",
    "truecaller.com",
    "sync.me",
    "signal.me",
    "wa.me",
    "haveibeenpwned.com",
    "emailrep.io",
    # Google Calendar / Sheets
    "accounts.google.com",
    "oauth2.googleapis.com",
    "www.googleapis.com",
    "docs.google.com",
    "google.com",
    "www.google.com",
]

DEFAULT_NETWORK: Dict[str, Any] = {
    "mode": "allowlist",
    "allow": list(DEFAULT_ALLOW),
    "deny": [],
    "allow_loopback": True,
    # LAN/private IP access must be explicit; link-local metadata is always blocked.
    "allow_private": False,
}

DEFAULT_SANDBOX: Dict[str, Any] = {
    # auto = Docker when available, fail closed when not; host is the explicit
    # trusted-local override.
    "mode": "auto",
    "backend": "docker",
    "machine": "",
    "image": "python:3.12-slim",
    "network": "none",
    "memory": "512m",
    "cpus": "1",
    "pids_limit": 128,
    "user": "",
    "pull": False,
}

_EXTRA_ALLOW: contextvars.ContextVar[Tuple[str, ...]] = contextvars.ContextVar(
    "grid_egress_extra_allow", default=()
)


@contextlib.contextmanager
def extra_egress_hosts(patterns: Iterable[str]):
    """Temporarily allow hosts for one explicit operation (OSINT target/REA)."""
    values = tuple(
        str(pattern).strip().lower()
        for pattern in (patterns or [])
        if str(pattern).strip()
    )
    token = _EXTRA_ALLOW.set(values)
    try:
        yield
    finally:
        _EXTRA_ALLOW.reset(token)


def _config(value: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if value and isinstance(value.get("security"), dict):
        return value["security"]
    return value if isinstance(value, dict) else {}


def network_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    security = _config(config)
    policy = dict(DEFAULT_NETWORK)
    override = security.get("network")
    if isinstance(override, dict):
        policy.update(override)
    policy["mode"] = str(policy.get("mode") or DEFAULT_NETWORK["mode"]).strip().lower()
    policy["allow"] = [str(item) for item in policy.get("allow") or []]
    policy["deny"] = [str(item) for item in policy.get("deny") or []]
    return policy


def sandbox_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    security = _config(config)
    policy = dict(DEFAULT_SANDBOX)
    override = security.get("sandbox")
    if isinstance(override, dict):
        policy.update(override)
    policy["mode"] = str(policy.get("mode") or DEFAULT_SANDBOX["mode"]).strip().lower()
    policy["backend"] = str(policy.get("backend") or "docker").strip().lower()
    policy["network"] = str(policy.get("network") or "none").strip().lower()
    landlock = security.get("landlock") if isinstance(security.get("landlock"), dict) else {}
    policy["landlock_enforce"] = bool(landlock.get("enforce", False))
    return policy


def _match_host(host: str, pattern: str) -> bool:
    host = host.lower().strip(".")
    pattern = pattern.lower().strip().strip(".")
    if not pattern:
        return False
    if "/" in pattern:
        try:
            network = ipaddress.ip_network(pattern, strict=False)
            address = ipaddress.ip_address(host)
            return address in network
        except ValueError:
            return False
    if pattern.startswith("*."):
        return host.endswith(pattern[1:])
    if pattern.startswith("."):
        return host.endswith(pattern)
    return fnmatch.fnmatch(host, pattern) or host == pattern


def _literal_ip(host: str):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _never_allowed_address(address) -> bool:
    """Addresses that are never valid agent egress targets, even in open mode."""
    return bool(
        address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        or address.is_reserved
    )


def _parse_http_target(url: str) -> Tuple[Any, str, bool, str]:
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower().strip(".")
    if not host:
        return parsed, host, False, f"could not parse a host from {url!r}"
    if parsed.scheme not in ("http", "https"):
        return parsed, host, False, f"scheme {parsed.scheme or '(none)'} is not allowed"
    return parsed, host, True, ""


def _resolve_host_addresses(host: str, port: int = 0) -> List[str]:
    literal = _literal_ip(host)
    if literal is not None:
        return [str(literal)]
    infos = socket.getaddrinfo(
        host,
        port or 0,
        socket.AF_UNSPEC,
        socket.SOCK_STREAM,
    )
    addresses: List[str] = []
    for info in infos:
        try:
            address = str(info[4][0]).split("%", 1)[0]
        except Exception:
            continue
        if address and address not in addresses:
            addresses.append(address)
    return addresses


def _resolved_address_block_reason(
    address,
    policy: Dict[str, Any],
    host: str,
    allow_patterns: List[str],
) -> str:
    if _never_allowed_address(address):
        return f"address {address} is blocked by security.network"
    for pattern in policy.get("deny") or []:
        if _match_host(str(address), str(pattern)):
            return f"address {address} is denied by security.network.deny"
    mode = str(policy.get("mode") or "allowlist").lower()
    if mode == "open":
        return ""
    is_localhost_name = host == "localhost" or host.endswith(".localhost")
    if address.is_loopback:
        if is_localhost_name:
            if policy.get("allow_loopback", True):
                return ""
            return f"loopback address {address} is blocked by security.network"
        if policy.get("allow_private", False):
            return ""
        if any(_match_host(str(address), pattern) for pattern in allow_patterns):
            return ""
        return (
            f"host {host} resolves to loopback address {address}, "
            "blocked by security.network"
        )
    if address.is_private:
        if policy.get("allow_private", False):
            return ""
        if any(_match_host(str(address), pattern) for pattern in allow_patterns):
            return ""
        return (
            f"host {host} resolves to private address {address}, "
            "blocked by security.network"
        )
    return ""


def _validate_resolved_host(
    host: str,
    policy: Dict[str, Any],
    allow_patterns: List[str],
    port: int = 0,
    *,
    fail_open_on_dns_error: bool = False,
) -> Tuple[bool, str]:
    try:
        addresses = _resolve_host_addresses(host, port)
    except Exception as exc:
        if fail_open_on_dns_error:
            return True, ""
        return False, f"could not resolve host {host}: {exc}"
    if not addresses:
        if fail_open_on_dns_error:
            return True, ""
        return False, f"host {host} did not resolve"
    for raw in addresses:
        address = _literal_ip(raw)
        if address is None:
            return False, f"host {host} resolved to invalid address {raw}"
        reason = _resolved_address_block_reason(
            address, policy, host, allow_patterns
        )
        if reason:
            return False, reason
    return True, ""


def egress_allowed(
    url: str,
    config: Optional[Dict[str, Any]] = None,
    extra_allow: Optional[Iterable[str]] = None,
    *,
    resolve: bool = False,
    fail_open_on_dns_error: bool = False,
) -> Tuple[bool, str]:
    """Return (allowed, reason) for one outbound URL.

    With ``resolve=True`` allowlisted hostnames are DNS-resolved too, and any
    answer in a blocked range rejects the whole hostname. Guarded requests use
    :func:`resolve_egress_target` so the connection is pinned to the checked IP.
    """
    policy = network_policy(config)
    mode = policy["mode"]
    if mode in ("deny", "none", "blocked"):
        return False, "all outbound network access is disabled"

    parsed, host, valid_target, target_reason = _parse_http_target(url)
    if not valid_target:
        return False, target_reason
    address = _literal_ip(host)
    if address is not None and _never_allowed_address(address):
        return False, f"address {address} is blocked by security.network"

    allow = list(policy["allow"]) + list(_EXTRA_ALLOW.get()) + list(extra_allow or [])
    if mode == "open":
        if resolve and address is None and host != "localhost" and not host.endswith(".localhost"):
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            return _validate_resolved_host(
                host,
                policy,
                allow,
                port,
                fail_open_on_dns_error=fail_open_on_dns_error,
            )
        return True, ""

    for pattern in policy["deny"]:
        if _match_host(host, pattern):
            return False, f"host {host} is denied by security.network.deny"

    matched = any(_match_host(host, pattern) for pattern in allow)
    if not matched:
        if address is not None:
            if address.is_loopback and policy.get("allow_loopback", True):
                matched = True
            elif address.is_private and policy.get("allow_private", False):
                matched = True
        elif host == "localhost" and policy.get("allow_loopback", True):
            matched = True
    if not matched:
        return False, (
            f"host {host} is not in security.network.allow "
            f"(mode={mode})"
        )

    if address is not None:
        return True, ""
    if not resolve:
        return True, ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return _validate_resolved_host(
        host,
        policy,
        allow,
        port,
        fail_open_on_dns_error=fail_open_on_dns_error,
    )


def resolve_egress_target(
    url: str,
    config: Optional[Dict[str, Any]] = None,
    extra_allow: Optional[Iterable[str]] = None,
) -> Tuple[Optional[str], str]:
    """Validate a URL and return the IP its request should be pinned to."""
    allowed, reason = egress_allowed(url, config, extra_allow)
    if not allowed:
        return None, reason
    parsed, host, valid_target, target_reason = _parse_http_target(url)
    if not valid_target:
        return None, target_reason
    literal = _literal_ip(host)
    if literal is not None:
        return str(literal), ""
    policy = network_policy(config)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addresses = _resolve_host_addresses(host, port)
    except Exception as exc:
        return None, f"could not resolve host {host}: {exc}"
    if not addresses:
        return None, f"host {host} did not resolve"
    allow = list(policy["allow"]) + list(_EXTRA_ALLOW.get()) + list(extra_allow or [])
    for raw in addresses:
        address = _literal_ip(raw)
        if address is None:
            return None, f"host {host} resolved to invalid address {raw}"
        reason = _resolved_address_block_reason(address, policy, host, allow)
        if reason:
            return None, reason
    return addresses[0], ""


def _can_pin_requests(requests_module: Any) -> bool:
    adapters = getattr(requests_module, "adapters", None)
    adapter_cls = getattr(adapters, "HTTPAdapter", None)
    return bool(
        callable(getattr(requests_module, "Session", None))
        and isinstance(adapter_cls, type)
        and hasattr(adapter_cls, "build_connection_pool_key_attributes")
    )


def _pinned_adapter_class(adapter_cls):
    class _PinnedAdapter(adapter_cls):
        def __init__(self, *args: Any, **kwargs: Any):
            super().__init__(*args, **kwargs)
            self._grid_pins: Dict[str, str] = {}

        def pin(self, host: str, address: str) -> None:
            self._grid_pins[str(host or "").lower().strip(".")] = str(address)

        def build_connection_pool_key_attributes(
            self, request: Any, verify: Any, cert: Any = None
        ):
            host_params, pool_kwargs = super().build_connection_pool_key_attributes(
                request, verify, cert
            )
            try:
                request_host = (urlparse(request.url).hostname or "").lower().strip(".")
            except Exception:
                request_host = ""
            pinned = self._grid_pins.get(request_host)
            if pinned and _literal_ip(request_host) is None:
                host_params["host"] = pinned
                if str(host_params.get("scheme") or "").lower() == "https":
                    pool_kwargs["server_hostname"] = request_host
                    pool_kwargs["assert_hostname"] = request_host
            return host_params, pool_kwargs

    return _PinnedAdapter


class EgressError(RuntimeError):
    """Raised when a guarded HTTP request violates security.network."""


def safe_request(
    requests_module: Any,
    method: str,
    url: str,
    config: Optional[Dict[str, Any]] = None,
    *,
    timeout: float = 15,
    max_redirects: int = 5,
    **kwargs: Any,
):
    """Make one HTTP request, checking policy on the initial URL and each redirect.

    ``requests`` follows redirects automatically by default, which would let an
    allow-listed host bounce GRID to a blocked destination. This wrapper sends
    ``allow_redirects=False`` and resolves redirects manually after re-checking
    every hop with :func:`egress_allowed`. With the real ``requests`` package it
    also resolves each host, validates all returned IPs and pins the connection
    to the vetted address (TLS SNI/cert verification still uses the hostname).
    """
    from urllib.parse import urljoin

    current = str(url or "").strip()
    verb = str(method or "GET").upper()
    request_kwargs = dict(kwargs)
    request_kwargs.pop("allow_redirects", None)
    pin_path = _can_pin_requests(requests_module)
    session = None
    adapter = None
    if pin_path:
        adapter = _pinned_adapter_class(requests_module.adapters.HTTPAdapter)()
        session = requests_module.Session()
        try:
            session.trust_env = False
        except Exception as exc:
            note_swallowed(exc, "security.safe_request")
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        request_kwargs.pop("proxies", None)
    try:
        for _hop in range(max(0, int(max_redirects)) + 1):
            if pin_path:
                pinned, reason = resolve_egress_target(current, config)
                if not pinned:
                    raise EgressError(reason or "blocked by security.network")
                parsed, host, valid_target, target_reason = _parse_http_target(current)
                if not valid_target:
                    raise EgressError(target_reason or "blocked by security.network")
                adapter.pin(host, pinned)
                response = session.request(
                    verb,
                    current,
                    timeout=timeout,
                    allow_redirects=False,
                    **request_kwargs,
                )
            else:
                allowed, reason = egress_allowed(current, config)
                if not allowed:
                    raise EgressError(reason or "blocked by security.network")
                request_fn = getattr(requests_module, "request", None)
                if callable(request_fn):
                    response = request_fn(
                        verb,
                        current,
                        timeout=timeout,
                        allow_redirects=False,
                        **request_kwargs,
                    )
                else:
                    verb_fn = getattr(requests_module, verb.lower(), None)
                    if not callable(verb_fn):
                        raise EgressError(f"unsupported HTTP method {verb}")
                    response = verb_fn(
                        current,
                        timeout=timeout,
                        allow_redirects=False,
                        **request_kwargs,
                    )
            status = int(getattr(response, "status_code", 0) or 0)
            headers = getattr(response, "headers", {}) or {}
            location = ""
            try:
                location = headers.get("Location") or headers.get("location") or ""
            except Exception:
                location = ""
            if status in (301, 302, 303, 307, 308) and location:
                if status == 303 or (status in (301, 302) and verb == "POST"):
                    verb = "GET"
                    request_kwargs.pop("data", None)
                    request_kwargs.pop("json", None)
                current = urljoin(current, str(location))
                continue
            return response
        raise EgressError("too many redirects")
    finally:
        if session is not None:
            try:
                session.close()
            except Exception as exc:
                note_swallowed(exc, "security.safe_request")


def apply_preset(security: Optional[Dict[str, Any]], preset: str) -> Dict[str, Any]:
    """Return a security block configured for ``safe`` or ``trusted_local``."""
    result = dict(security or {})
    network = dict(result.get("network") or {})
    sandbox = dict(result.get("sandbox") or {})
    if preset == "trusted_local":
        network["mode"] = "open"
        sandbox["mode"] = "host"
    else:
        network["mode"] = "allowlist"
        if not network.get("allow"):
            network["allow"] = list(DEFAULT_ALLOW)
        sandbox["mode"] = "auto"
    result["network"] = network
    result["sandbox"] = sandbox
    return result


def security_status(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    network = network_policy(config)
    sandbox = sandbox_policy(config)
    try:
        from grid_core.sandbox import docker_available

        docker = bool(docker_available())
    except Exception:
        docker = False
    execution_backends = {}
    try:
        from grid_core.execution import execution_backend_schema

        execution_backends = execution_backend_schema()
    except Exception as exc:
        note_swallowed(exc, "security.security_status")
    landlock = {}
    try:
        from grid_core.landlock import landlock_status

        landlock = landlock_status(config)
    except Exception:
        landlock = {}
    effective_sandbox = sandbox["mode"]
    if sandbox["mode"] == "auto":
        effective_sandbox = "docker" if docker else "blocked"
    return {
        "network": network,
        "sandbox": sandbox,
        "docker_available": docker,
        "effective_sandbox": effective_sandbox,
        "execution_backends": execution_backends,
        "landlock": landlock,
        "trusted_local": (
            network["mode"] == "open" and sandbox["mode"] == "host"
        ),
    }
