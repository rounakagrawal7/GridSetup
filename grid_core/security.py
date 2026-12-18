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
    "allow_private": True,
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

    for pattern in policy["deny"]:
        if _match_host(host, pattern):
            return False, f"host {host} is denied by security.network.deny"

    allow = list(policy["allow"]) + list(_EXTRA_ALLOW.get()) + list(extra_allow or [])
    for pattern in allow:
        if _match_host(host, pattern):
            return True, ""

    address = _literal_ip(host)
    if address is not None:
        if address.is_loopback and policy.get("allow_loopback", True):
            return True, ""
        if address.is_private and policy.get("allow_private", True):
            return True, ""

    if host == "localhost" and policy.get("allow_loopback", True):
        return True, ""

    return False, (
        f"host {host} is not in security.network.allow "
        f"(mode={mode})"
    )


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
