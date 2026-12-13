"""Network egress policy for GRID tools.

The policy is deliberately small and deterministic: modes, exact/suffix host
patterns, CIDR blocks, and explicit deny rules. DNS is not resolved during the
decision; a hostname must match an allow pattern, while literal IPs can also
match the loopback/private switches.
"""

from __future__ import annotations

import fnmatch
import ipaddress
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

DEFAULT_NETWORK: Dict[str, Any] = {
    "mode": "open",
    "allow": ["localhost", "127.0.0.1", "::1"],
    "deny": [],
    "allow_loopback": True,
    "allow_private": True,
}

DEFAULT_SANDBOX: Dict[str, Any] = {
    "mode": "host",
    "backend": "docker",
    "image": "python:3.12-slim",
    "network": "none",
    "memory": "512m",
    "cpus": "1",
    "pids_limit": 128,
    "user": "",
    "pull": False,
}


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
    policy["mode"] = str(policy.get("mode") or "open").strip().lower()
    policy["allow"] = [str(item) for item in policy.get("allow") or []]
    policy["deny"] = [str(item) for item in policy.get("deny") or []]
    return policy


def sandbox_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    security = _config(config)
    policy = dict(DEFAULT_SANDBOX)
    override = security.get("sandbox")
    if isinstance(override, dict):
        policy.update(override)
    policy["mode"] = str(policy.get("mode") or "host").strip().lower()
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

    for pattern in policy["allow"]:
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


def security_status(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    network = network_policy(config)
    sandbox = sandbox_policy(config)
    return {
        "network": network,
        "sandbox": sandbox,
    }
