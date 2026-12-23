"""Permission policy for autonomous GRID actions.

The model proposes a tool; this module decides whether it may run. Chat remains
unchanged unless a policy is installed by the awake runner.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import contextvars
import os
import re
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Optional, Set, Tuple

HOST_FALLBACK_RISK = (
    "dangerous host fallback (Docker unavailable; one-off approval)"
)
_HOST_FALLBACK_GRANT: contextvars.ContextVar = contextvars.ContextVar(
    "grid_host_fallback_grant", default=None
)


def approval_grants_host(answer: Any) -> bool:
    return answer in (
        True,
        "y",
        "yes",
        "once",
        "allow",
        "allowed",
        "a",
        "always",
    )


def grant_host_fallback(tool_name: str, tool_input: str = "") -> None:
    _HOST_FALLBACK_GRANT.set(
        (str(tool_name or "").strip().lower(), str(tool_input or ""))
    )


def consume_host_fallback(tool_name: str, tool_input: str = "") -> bool:
    grant = _HOST_FALLBACK_GRANT.get()
    if not grant:
        return False
    if grant == (
        str(tool_name or "").strip().lower(),
        str(tool_input or ""),
    ):
        _HOST_FALLBACK_GRANT.set(None)
        return True
    return False


def clear_host_fallback() -> None:
    _HOST_FALLBACK_GRANT.set(None)


READ_ONLY: Set[str] = {
    "db_analytics", "db_query", "dns_lookup", "document_read", "dork", "file_search",
    "get_cwd", "list_directory", "list_skills", "read_file",
    "skill_load", "skill_read", "skill_search", "skills_list", "memory_recall",
    # memory_add writes only the user profile and is explicitly user-requested.
    "memory_add",
    "tool_search", "tool_describe",
    "mcp_servers", "mcp_tools", "memory_status", "netstat", "osint",
    "pb_status", "ping", "ref_read", "satellite", "screen_res",
    "subagent", "system_info", "table", "telegram_status",
    "weather", "web_fetch", "web_search", "youtube_transcript",
}

SENSITIVE_READ: Set[str] = {
    "analyze_image", "camera_check", "compare_faces", "detect_faces",
    "screenshot", "screenshot_ocr", "video_analyze", "webcam",
}

LOCAL_WRITE: Set[str] = {
    "create_directory", "ctf", "game", "meetings", "save_skill", "video", "voice",
    "write_file",
}

EXTERNAL: Set[str] = {
    "browser", "catalog", "email_send", "gcal", "ghostcam", "gsheet", "http_request",
    "last30days", "mcp_call", "sherlock_scan",
    "nc_banner_grab", "nc_connect", "nc_scan", "nc_transfer", "nmap_scan",
    "pb_sync", "pb_upload", "social", "telegram_send",
}

HARDWARE: Set[str] = {
    "micro", "radio",
}

DANGEROUS: Set[str] = {
    "cli_harness", "delete_file", "delete_skill", "install_package",
    "machines", "mouse_click", "mouse_move",
    "mouse_scroll", "nc_chat", "nc_listen", "nc_proxy", "ops", "pilot", "press_keys",
    "process_manager", "run_code", "run_command", "type_text",
    "nuclei_scan", "pio_build", "rea",
}

RISK_LABELS = {
    "read": "read-only",
    "sensitive": "private data (screen/camera)",
    "protected": "sensitive local file or path",
    "local_write": "writes local files",
    "external": "sends data or acts on the network",
    "hardware": "controls attached hardware",
    "dangerous": "can run code or change the machine",
    "confirm": "unclassified; confirm first",
}

# Inputs that are never ordinary read-only calls: credentials/config, key
# material, and paths outside the configured workspace. Protected inputs need
# explicit approval even in modes that normally auto-approve file access.
SENSITIVE_BASENAMES = {
    "config.json",
    ".env",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "credentials.json",
    "secrets.json",
    "moltbook_agents.json",
    "api_token",
    "dna_token",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
}
SENSITIVE_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".keystore",
    ".jks",
    ".kdbx",
)
SENSITIVE_DIR_NAMES = {".ssh", ".gnupg", ".aws", ".azure", "gcloud"}
PROTECTED_FILE_TOOLS = {
    "read_file",
    "write_file",
    "delete_file",
    "create_directory",
    "list_directory",
    "file_search",
    "document_read",
    "data_analyze",
    "analyze_image",
    "detect_faces",
    "compare_faces",
    "video_analyze",
}

DESTRUCTIVE_COMMAND_RE = re.compile(
    r"(?im)(?:^|[&|;]\s*)(?:del|erase|rd|rmdir|rm|remove-item|clear-content|"
    r"set-content|out-file|move-item|rename-item|truncate|shred|wipe|sdelete|"
    r"move|mv|robocopy|rsync|clear-disk|format-volume|format|diskpart|"
    r"fdisk|mkfs(?:\.\w+)?|shutdown|restart-computer|stop-computer|"
    r"reg\s+delete|takeown|icacls|chmod|chown|taskkill|stop-process)\b"
)
DESTRUCTIVE_REDIRECT_RE = re.compile(
    r"(?<![0-9&])>{1,2}(?![&])\s*[^\s|&]+"
)
DESTRUCTIVE_CODE_RE = re.compile(
    r"(?i)(?:os\.(?:remove|unlink|rmdir|rename|replace|system|popen)|"
    r"shutil\.(?:rmtree|move|copy|copy2|copyfile)|"
    r"subprocess\.(?:run|call|Popen|check_call|check_output)|"
    r"\.unlink\s*\(|\.rmdir\s*\(|\.write_text\s*\(|\.write_bytes\s*\(|"
    r"open\s*\([^)]*['\"][wax]|send2trash|remove-item|clear-content|"
    r"clear-disk|format-volume)"
)

DESTRUCTIVE_TOOLS = {"delete_file", "delete_skill"}


def policy_from_config(
    config: Optional[Dict[str, Any]] = None,
    approval_callback: Optional[Callable[[str, str, str], Any]] = None,
) -> "PermissionPolicy":
    """Build a policy from a full config dict or a permissions block."""
    cfg = config if isinstance(config, dict) else {}
    perms = cfg.get("permissions")
    if not isinstance(perms, dict):
        if any(key in cfg for key in ("mode", "auto_approve", "deny")):
            perms = cfg
        else:
            perms = {}

    def _host_fallback_check() -> bool:
        try:
            from grid_core.sandbox import host_fallback_required
            from grid_core.security import sandbox_policy

            return host_fallback_required(sandbox_policy(cfg))
        except Exception:
            return False

    return PermissionPolicy(
        perms or {"mode": "ask"},
        approval_callback=approval_callback,
        host_fallback_check=_host_fallback_check,
    )


def _extract_tool_paths(tool_name: str, tool_input: str) -> list[str]:
    name = (tool_name or "").strip().lower()
    text = str(tool_input or "").strip()
    if not text or name not in PROTECTED_FILE_TOOLS:
        return []
    if name == "write_file":
        return [text.split("\n---\n", 1)[0].strip()]
    if name == "compare_faces":
        return [part.strip() for part in text.split("|")[:2] if part.strip()]
    if name == "file_search":
        try:
            parts = shlex.split(text)
        except ValueError:
            parts = text.split()
        return [parts[1]] if len(parts) >= 2 else []
    if name == "data_analyze":
        first = text.splitlines()[0].strip()
        if first.startswith(("http://", "https://")):
            return []
        candidate = first.split()[0] if first.split() else ""
        if candidate and (
            os.path.isabs(candidate)
            or "/" in candidate
            or "\\" in candidate
            or os.path.exists(candidate)
        ):
            return [candidate]
        return []
    return [text.splitlines()[0].strip()]


def sensitive_path_reason(tool_name: str, tool_input: str = "") -> str:
    """Return why a file-tool input needs explicit approval, or ''."""
    paths = _extract_tool_paths(tool_name, tool_input)
    if not paths:
        return ""
    try:
        from grid_tools import Tools as _Tools

        workspace = Path(getattr(_Tools, "workspace", os.getcwd())).expanduser().resolve()
    except Exception:
        workspace = Path(os.getcwd()).resolve()
    for raw in paths:
        raw = str(raw or "").strip().strip('"').strip("'")
        if not raw:
            continue
        candidate = Path(os.path.expanduser(raw))
        if not candidate.is_absolute():
            candidate = workspace / candidate
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        low_name = resolved.name.lower()
        parts = [part.lower() for part in resolved.parts]
        if (
            low_name in SENSITIVE_BASENAMES
            or low_name.startswith(".env")
            or low_name.endswith(SENSITIVE_SUFFIXES)
            or any(part in SENSITIVE_DIR_NAMES for part in parts)
            or (len(parts) >= 2 and parts[-2:] == [".git", "config"])
        ):
            return f"sensitive path '{raw}'"
        try:
            resolved.relative_to(workspace)
        except ValueError:
            return f"path '{raw}' is outside workspace {workspace}"
    return ""


def effective_risk(
    tool_name: str,
    tool_input: str = "",
    *,
    config: Optional[Dict[str, Any]] = None,
) -> str:
    """Risk class for one tool call, including input-dependent rules."""
    name = (tool_name or "").strip().lower()
    risk = classify_tool(name)
    if name == "subagent":
        text = str(tool_input or "").strip().lower()
        if text in ("", "list", "roles", "help") or text.startswith(("list ", "help ")):
            risk = "read"
        else:
            try:
                from grid_core.subagents import subagent_input_risk

                risk = subagent_input_risk(str(tool_input or ""), config=config)
            except Exception as exc:
                note_swallowed(exc, "grid_permissions.effective_risk")
    elif name == "social" and social_is_read_only(tool_input):
        risk = "read"
    elif name == "browser" and browser_is_read_only(tool_input):
        risk = "read"
    elif name == "voice" and voice_is_read_only(tool_input):
        risk = "read"
    if risk in ("read", "local_write", "sensitive") and sensitive_path_reason(
        name, tool_input
    ):
        return "protected"
    return risk


def is_destructive_action(tool_name: str, tool_input: str = "") -> bool:
    """True when a tool call could delete, overwrite or shut down the machine."""
    name = (tool_name or "").strip().lower()
    text = str(tool_input or "")
    if name in DESTRUCTIVE_TOOLS:
        return True
    if name in ("write_file", "create_directory") and sensitive_path_reason(name, text):
        return True
    if name == "run_command":
        return bool(
            DESTRUCTIVE_COMMAND_RE.search(text)
            or DESTRUCTIVE_REDIRECT_RE.search(text)
        )
    if name == "run_code":
        return bool(DESTRUCTIVE_CODE_RE.search(text))
    if name == "process_manager":
        return bool(re.search(r"(?i)\b(?:kill|taskkill|stop-process)\b", text))
    return False


def classify_tool(tool_name: str) -> str:
    """Return the risk class for a tool. Unknown tools are conservative."""
    name = (tool_name or "").strip().lower()
    if name in DANGEROUS:
        return "dangerous"
    if name in HARDWARE:
        return "hardware"
    if name in EXTERNAL:
        return "external"
    if name in LOCAL_WRITE:
        return "local_write"
    if name in SENSITIVE_READ:
        return "sensitive"
    if name in READ_ONLY:
        return "read"
    return "confirm"


SOCIAL_READ_COMMANDS = {
    "help", "history", "summary", "digest", "status_report", "whats_up",
    "analyze", "analysis", "report", "stats", "trend", "progress",
    "timeline", "timeseries", "feed", "posts", "post", "comments",
    "search", "profile", "submolts", "agents", "persona", "status",
}

BROWSER_READ_COMMANDS = {
    "help", "status", "install", "tabs", "info", "title", "url", "text",
    "html", "links", "screenshot", "pdf", "close",
}


def browser_is_read_only(tool_input: str) -> bool:
    """Page inspection and local artifact capture do not send new data."""
    text = str(tool_input or "").strip()
    if not text:
        return True
    action = text.split(maxsplit=1)[0].lower()
    if action in ("goto", "navigate"):
        return False
    return action in BROWSER_READ_COMMANDS


VOICE_READ_COMMANDS = {"status", "voices", "list", "help", "stop", "?"}


def voice_is_read_only(tool_input: str) -> bool:
    """Inspection and stopping playback do not create output."""
    text = str(tool_input or "").strip()
    if not text:
        return True
    action = text.split(maxsplit=1)[0].lower()
    return action in VOICE_READ_COMMANDS


def social_is_read_only(tool_input: str) -> bool:
    """Social reads (history/feed/search/post lookup) should not need approval."""
    text = re.sub(
        r"^(?:social|moltbook)\s+", "", str(tool_input or "").strip(), flags=re.I
    )
    command, _, args = text.partition(" ")
    command = command.lower()
    if command == "persona":
        sub = args.strip().lower()
        return not (sub == "clear" or sub.startswith("set "))
    if command == "post":
        return "|" not in args
    return command in SOCIAL_READ_COMMANDS


class PermissionPolicy:
    """Ask/auto/read-only/life policy with per-session approvals.

    config:
        mode: "ask" | "auto" | "read_only" | "life"
        auto_approve: [tool names]
        deny: [tool names]

    life mode allows normal autonomous work and only stops for deletion,
    disk/format and shutdown actions.
    """

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        approval_callback: Optional[Callable[[str, str, str], Any]] = None,
        host_fallback_check: Optional[Callable[[], bool]] = None,
    ):
        config = config or {}
        self.mode = str(config.get("mode", "ask")).strip().lower()
        if self.mode not in ("ask", "auto", "read_only", "life"):
            self.mode = "ask"
        self.auto_approve = {
            str(name).strip().lower()
            for name in (config.get("auto_approve") or [])
            if str(name).strip()
        }
        self.deny = {
            str(name).strip().lower()
            for name in (config.get("deny") or [])
            if str(name).strip()
        }
        self.approval_callback = approval_callback
        self.host_fallback_check = host_fallback_check
        self.session_approvals: Set[str] = set()

    def describe(self, tool_name: str) -> str:
        return RISK_LABELS.get(classify_tool(tool_name), RISK_LABELS["confirm"])

    def allow(self, tool_name: str, tool_input: str = "") -> Tuple[bool, str]:
        name = (tool_name or "").strip().lower()
        if not name:
            return False, "empty tool name"
        if name in self.deny:
            return False, "denied by permissions.deny"

        if name == "install_package":
            try:
                from grid_core.deps import normalize_package_spec

                package = normalize_package_spec(tool_input)
            except ValueError as exc:
                return False, str(exc)
            return self.allow_package_install(package)

        # When the Docker sandbox is unavailable, running a shell command on
        # the host needs a narrow, one-off approval. It is never remembered by
        # "always" or auto_approve; the user can still enable the explicit
        # Trusted local preset if they want that for a whole session.
        if name in ("run_command", "run_code") and self.host_fallback_check:
            try:
                needs_host = bool(self.host_fallback_check())
            except Exception:
                needs_host = False
            if needs_host:
                if self.mode == "read_only":
                    return False, "dangerous host command blocked in read-only mode"
                if self.approval_callback is None:
                    return False, (
                        "Docker is unavailable; running on the host needs "
                        "one-off approval and no approver is attached"
                    )
                answer = self.approval_callback(
                    name, tool_input, HOST_FALLBACK_RISK
                )
                if approval_grants_host(answer):
                    grant_host_fallback(name, tool_input)
                    return True, "approved once on the host (Docker unavailable)"
                return False, "user denied host command"

        if name in self.auto_approve or name in self.session_approvals:
            return True, "auto-approved"

        risk = effective_risk(name, tool_input)
        if risk == "read":
            return True, "read-only"
        if (
            self.mode == "life"
            and risk != "protected"
            and not is_destructive_action(name, tool_input)
        ):
            return True, f"life mode allows {risk}"
        if self.mode == "read_only":
            return False, f"{risk} blocked in read-only mode"
        if self.mode == "auto" and risk in ("local_write", "external", "hardware"):
            return True, f"auto mode allows {risk}"
        if self.approval_callback is None:
            return False, f"{risk} requires approval and no approver is attached"

        answer = self.approval_callback(name, tool_input, risk)
        if answer in (True, "y", "yes", "allow", "allowed"):
            return True, "approved once"
        if answer in ("a", "always"):
            self.session_approvals.add(name)
            return True, "approved for this session"
        return False, "user denied"

    def allow_package_install(
        self,
        package: str,
        purpose: str = "",
        tool_name: str = "",
    ) -> Tuple[bool, str]:
        """Approval gate for installing an optional Python package."""
        name = "install_package"
        if name in self.deny:
            return False, "denied by permissions.deny"
        if self.mode == "read_only":
            return False, "package install blocked in read-only mode"
        if name in self.auto_approve or name in self.session_approvals:
            return True, "auto-approved"
        if self.approval_callback is None:
            return False, "package install requires approval and no approver is attached"
        detail = str(package or "").strip()
        if purpose and str(tool_name or "").strip():
            detail = f"{detail} (for {tool_name})"
        elif purpose:
            detail = f"{detail} ({purpose})"
        answer = self.approval_callback(
            name,
            detail,
            "installs a Python package into GRID's user runtime (network + code)",
        )
        if answer in (True, "y", "yes", "allow", "allowed"):
            return True, "approved once"
        if answer in ("a", "always"):
            self.session_approvals.add(name)
            return True, "approved for this session"
        return False, "user denied"

    def approve_host_command(self, tool_name: str, tool_input: str = "") -> bool:
        """Prompt once for running this exact command directly on the host."""
        name = (tool_name or "").strip().lower()
        if not name or name in self.deny or self.mode == "read_only":
            return False
        if self.approval_callback is None:
            return False
        try:
            answer = self.approval_callback(
                name, str(tool_input or ""), HOST_FALLBACK_RISK
            )
        except Exception:
            return False
        return approval_grants_host(answer)
