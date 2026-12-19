"""Network egress policy for GRID tools.

The default policy is safe-by-default: an allowlist of the hosts GRID's built-in
services use, loopback access, and an explicit trusted-local override. Exact
hosts, suffix patterns (``*.example.com``), CIDR blocks and deny rules are
supported. DNS is not resolved during the decision.
"""

from __future__ import annotations

import contextlib
import contextvars
import fnmatch
import ipaddress
from typing import Any, Dict, Iterable, Optional, Tuple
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


def egress_allowed(
    url: str,
    config: Optional[Dict[str, Any]] = None,
    extra_allow: Optional[Iterable[str]] = None,
) -> Tuple[bool, str]:
    """Return (allowed, reason) for one outbound URL."""
    policy = network_policy(config)
    mode = policy["mode"]
    if mode == "open":
        return True, ""
    if mode in ("deny", "none", "blocked"):
        return False, "all outbound network access is disabled"

    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower().strip(".")
    if not host:
        return False, f"could not parse a host from {url!r}"
    if parsed.scheme not in ("http", "https"):
        return False, f"scheme {parsed.scheme or '(none)'} is not allowed"

    address = _literal_ip(host)
    if address is not None:
        # Link-local (cloud metadata e.g. 169.254.169.254), multicast,
        # unspecified and reserved ranges are never valid agent fetch targets,
        # even if a config allowlist or OSINT extra-host tries to allow them.
        if (
            address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
        ):
            return False, f"address {address} is blocked by security.network"

    for pattern in policy["deny"]:
        if _match_host(host, pattern):
            return False, f"host {host} is denied by security.network.deny"

    allow = list(policy["allow"]) + list(_EXTRA_ALLOW.get()) + list(extra_allow or [])
    for pattern in allow:
        if _match_host(host, pattern):
            return True, ""

    if address is not None:
        if address.is_loopback and policy.get("allow_loopback", True):
            return True, ""
        if address.is_private and policy.get("allow_private", False):
            return True, ""

    if host == "localhost" and policy.get("allow_loopback", True):
        return True, ""

    return False, (
        f"host {host} is not in security.network.allow "
        f"(mode={mode})"
    )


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
    every hop with :func:`egress_allowed`.
    """
    from urllib.parse import urljoin

    current = str(url or "").strip()
    verb = str(method or "GET").upper()
    request_kwargs = dict(kwargs)
    request_kwargs.pop("allow_redirects", None)
    for _hop in range(max(0, int(max_redirects)) + 1):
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
    effective_sandbox = sandbox["mode"]
    if sandbox["mode"] == "auto":
        effective_sandbox = "docker" if docker else "blocked"
    return {
        "network": network,
        "sandbox": sandbox,
        "docker_available": docker,
        "effective_sandbox": effective_sandbox,
        "trusted_local": (
            network["mode"] == "open" and sandbox["mode"] == "host"
        ),
    }
