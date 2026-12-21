"""Worktree-isolated coding fleet sessions with reviewer cards and approval-gated apply.

GRID does not implement another coding agent here. It gives an operator one
local view over parallel coding work in isolated git worktrees:

  * create a detached worktree per agent/session;
  * capture a reviewer card with changed files, bounded diff, optional test
    result and local screenshots;
  * require explicit human approval when tests pass;
  * apply only the exact approved diff to a clean repository at the same base
    commit (worktree changes after approval fail closed).

Sessions live under ``run/fleet/<session_id>/`` (protected from ops prune). All
git operations use argv lists without a shell; no network access, uploads or
auto-install.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from grid_core.audit import redact_text


DEFAULT_DIR = Path("run") / "fleet"
SESSION_ID_RE = re.compile(r"^fleet-[A-Za-z0-9_-]{4,80}$")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MAX_DIFF_BYTES = 1_500_000
MAX_CARD_DIFF_CHARS = 60_000
MAX_TEST_OUTPUT = 12_000
MAX_SCREENSHOT_BYTES = 15_000_000
NON_HUMAN_APPROVERS = {"agent", "assistant", "model", "llm", "bot", "ai", "system", "mcp"}


class FleetError(ValueError):
    """Raised for invalid fleet sessions, worktree failures or apply gates."""


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _check_human(approver: str) -> str:
    text = str(approver or "").strip()
    if not text or text.lower() in NON_HUMAN_APPROVERS:
        raise FleetError("only an explicit human approver can approve fleet changes")
    return text


def _trim(text: str, limit: int) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 40)].rstrip() + "\n...[truncated]"


class FleetManager:
    """Manage local git worktree coding sessions and reviewer cards."""

    def __init__(
        self,
        repo_root: Optional[Path | str] = None,
        root: Optional[Path | str] = None,
        config: Optional[Dict[str, Any]] = None,
        *,
        git_bin: Optional[str] = None,
        timeout: int = 180,
    ):
        self.config = config if isinstance(config, dict) else {}
        fleet_cfg = self.config.get("fleet") if isinstance(self.config.get("fleet"), dict) else {}
        self.git = git_bin or shutil.which("git") or "git"
        self.timeout = max(5, min(1800, int(timeout)))
        if repo_root:
            candidate = Path(repo_root).expanduser().resolve()
        else:
            found = self._run_git(["rev-parse", "--show-toplevel"], Path.cwd(), check=False)
            if found.returncode != 0:
                raise FleetError(f"not inside a git repository: {(found.stderr or '').strip()[:200]}")
            candidate = Path((found.stdout or "").strip()).resolve()
        self.repo_root = candidate
        env_root = str(os.environ.get("GRID_FLEET_ROOT") or "").strip()
        configured = str(fleet_cfg.get("dir") or "").strip()
        if root is not None:
            base = Path(root)
        elif configured:
            base = Path(os.path.expanduser(configured))
        elif env_root:
            base = Path(os.path.expanduser(env_root))
        else:
            base = self.repo_root / DEFAULT_DIR
        if not base.is_absolute():
            base = (Path.cwd() / base).resolve()
        self.root = base.resolve()
        self._lock = threading.RLock()

    # -- git helpers ----------------------------------------------------
    def _run_git(
        self,
        args: List[str],
        cwd: Path,
        *,
        check: bool = False,
        timeout: Optional[int] = None,
    ) -> subprocess.CompletedProcess:
        command = [self.git, *args]
        try:
            result = subprocess.run(
                command,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise FleetError("git is not installed or not on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise FleetError(f"git {args[0] if args else ''} timed out") from exc
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()[-300:]
            raise FleetError(f"git {args[0] if args else ''} failed: {detail}")
        return result

    def _session_dir(self, session_id: str) -> Path:
        sid = str(session_id or "").strip()
        if not sid or not SESSION_ID_RE.fullmatch(sid) or ".." in sid:
            raise FleetError(f"invalid fleet session id: {session_id!r}")
        path = (self.root / sid).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise FleetError("fleet session path escapes storage root") from exc
        return path

    def _new_id(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = f"fleet-{stamp}-{uuid.uuid4().hex[:4]}"
        guard = 0
        while (self.root / candidate).exists() and guard < 50:
            candidate = f"fleet-{stamp}-{uuid.uuid4().hex[:4]}"
            guard += 1
        return candidate

    def _save(self, session: Dict[str, Any]) -> Dict[str, Any]:
        session["updated_at"] = _now_iso()
        directory = self._session_dir(session["id"])
        _write_atomic(
            directory / "session.json",
            json.dumps(session, indent=2, ensure_ascii=False) + "\n",
        )
        review = session.get("review") if isinstance(session.get("review"), dict) else {}
        card = review.get("card") if isinstance(review.get("card"), dict) else None
        if card:
            _write_atomic(
                directory / "review" / "card.json",
                json.dumps(card, indent=2, ensure_ascii=False) + "\n",
            )
            _write_atomic(directory / "review" / "card.md", self.render_card(session))
        return session

    def _audit(self, session: Dict[str, Any], event: str, actor: str = "user", detail: Optional[Dict[str, Any]] = None) -> None:
        entry = {
            "ts": _now_iso(),
            "event": event,
            "actor": redact_text(actor)[:80],
            "detail": detail or {},
        }
        session.setdefault("audit", []).append(entry)
        if len(session["audit"]) > 500:
            session["audit"] = session["audit"][-500:]

    # -- sessions -------------------------------------------------------
    def create_session(
        self,
        title: str,
        *,
        base_ref: str = "HEAD",
        agent: str = "opencode",
        prompt: str = "",
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_ref = str(base_ref or "HEAD").strip()
        if not clean_ref or clean_ref.startswith("-") or any(ch.isspace() for ch in clean_ref):
            raise FleetError("base_ref must be a git ref without whitespace or leading '-'")
        inside = self._run_git(["rev-parse", "--is-inside-work-tree"], self.repo_root)
        if inside.returncode != 0 or (inside.stdout or "").strip().lower() != "true":
            raise FleetError("repo_root is not a git work tree")
        resolved = self._run_git(["rev-parse", "--verify", f"{clean_ref}^{{commit}}"], self.repo_root)
        if resolved.returncode != 0 or not (resolved.stdout or "").strip():
            raise FleetError(f"base ref not found: {base_ref}")
        base_commit = (resolved.stdout or "").strip().splitlines()[-1].strip()
        sid = str(session_id).strip() if session_id else self._new_id()
        if session_id and (not SESSION_ID_RE.fullmatch(sid) or ".." in sid):
            raise FleetError(f"invalid fleet session id: {session_id!r}")
        directory = self._session_dir(sid)
        if directory.exists():
            raise FleetError(f"fleet session already exists: {sid}")
        worktree = directory / "worktree"
        directory.mkdir(parents=True, exist_ok=True)
        added = self._run_git(
            ["worktree", "add", "--detach", str(worktree), base_commit],
            self.repo_root,
        )
        if added.returncode != 0:
            shutil.rmtree(directory, ignore_errors=True)
            detail = (added.stderr or added.stdout or "").strip()[-300:]
            raise FleetError(f"could not create git worktree: {detail or 'unknown error'}")
        now = _now_iso()
        session = {
            "version": 1,
            "id": sid,
            "title": redact_text(title).strip()[:160] or f"Fleet session {sid}",
            "agent": redact_text(agent).strip()[:60] or "agent",
            "prompt": redact_text(prompt).strip()[:4000],
            "repo_root": str(self.repo_root),
            "base_ref": clean_ref,
            "base_commit": base_commit,
            "worktree": str(worktree),
            "status": "active",
            "created_at": now,
            "updated_at": now,
            "approval": {
                "status": "pending",
                "approver": "",
                "approved_at": "",
                "notes": "",
            },
            "review": {"card": None, "tests": None, "screenshots": [], "captured_at": ""},
            "apply": {"applied_at": "", "patch": "", "files": []},
            "audit": [],
        }
        self._audit(session, "created", detail={"base_commit": base_commit, "agent": agent})
        self._save(session)
        return session

    def load(self, session_id: str) -> Optional[Dict[str, Any]]:
        path = self._session_dir(session_id) / "session.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FleetError(f"fleet session is not readable: {exc}") from exc
        if not isinstance(data, dict):
            raise FleetError("fleet session is invalid")
        return data

    def require(self, session_id: str) -> Dict[str, Any]:
        session = self.load(session_id)
        if session is None:
            raise FleetError(f"fleet session not found: {session_id}")
        return session

    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            limit = max(1, min(200, int(limit)))
        except (TypeError, ValueError):
            limit = 50
        if not self.root.is_dir():
            return []
        rows: List[Dict[str, Any]] = []
        for directory in self.root.iterdir():
            if not directory.is_dir():
                continue
            path = directory / "session.json"
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or not data.get("id"):
                continue
            review = data.get("review") if isinstance(data.get("review"), dict) else {}
            card = review.get("card") if isinstance(review.get("card"), dict) else {}
            approval = data.get("approval") if isinstance(data.get("approval"), dict) else {}
            rows.append(
                {
                    "id": data["id"],
                    "title": data.get("title") or "",
                    "agent": data.get("agent") or "",
                    "status": data.get("status") or "active",
                    "approval": approval.get("status") or "pending",
                    "changed_files": len(card.get("changed_files") or []),
                    "tests_passed": card.get("test_passed") if card else None,
                    "created_at": data.get("created_at") or "",
                    "updated_at": data.get("updated_at") or "",
                }
            )
        rows.sort(key=lambda row: row.get("updated_at") or row.get("created_at") or "", reverse=True)
        return rows[:limit]

    # -- diff / card ----------------------------------------------------
    def _worktree_patch(self, session: Dict[str, Any]) -> Tuple[str, str]:
        worktree = Path(str(session.get("worktree") or ""))
        if not worktree.is_dir():
            raise FleetError("fleet worktree is missing")
        self._run_git(["add", "-A"], worktree, check=True)
        try:
            diff = self._run_git(
                ["diff", "--cached", "--binary", str(session.get("base_commit") or "")],
                worktree,
                check=True,
            )
            patch = diff.stdout or ""
        finally:
            self._run_git(["reset", "-q"], worktree)
        if len(patch.encode("utf-8")) > MAX_DIFF_BYTES:
            raise FleetError(
                f"fleet diff is too large ({len(patch.encode('utf-8'))} bytes; max {MAX_DIFF_BYTES})"
            )
        import hashlib

        return patch, hashlib.sha256(patch.encode("utf-8")).hexdigest()

    def _changed_files(self, session: Dict[str, Any]) -> List[str]:
        worktree = Path(str(session.get("worktree") or ""))
        status = self._run_git(["status", "--porcelain"], worktree, check=True)
        files: List[str] = []
        for line in (status.stdout or "").splitlines():
            if not line.strip():
                continue
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1].strip()
            files.append(path)
        return files

    def _run_test_command(
        self,
        worktree: Path,
        test_command: Any,
        timeout: int,
    ) -> Dict[str, Any]:
        if isinstance(test_command, (list, tuple)):
            argv = [str(part) for part in test_command if str(part)]
        else:
            try:
                argv = shlex.split(str(test_command), posix=False)
            except ValueError as exc:
                raise FleetError(f"invalid test command: {exc}") from exc
            argv = [part.strip('"').strip("'") for part in argv if part.strip()]
        if not argv:
            raise FleetError("test_command is empty")
        effective_timeout = max(1, min(1800, int(timeout or 120)))
        try:
            completed = subprocess.run(
                argv,
                cwd=str(worktree),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=effective_timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            return {
                "command": argv,
                "command_text": " ".join(argv),
                "exit_code": 127,
                "passed": False,
                "timed_out": False,
                "output": f"test command not found: {argv[0]}",
            }
        except subprocess.TimeoutExpired:
            return {
                "command": argv,
                "command_text": " ".join(argv),
                "exit_code": 124,
                "passed": False,
                "timed_out": True,
                "output": f"test command timed out after {effective_timeout}s",
            }
        output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        return {
            "command": argv,
            "command_text": " ".join(argv),
            "exit_code": int(completed.returncode),
            "passed": completed.returncode == 0,
            "timed_out": False,
            "output": redact_text(output)[-MAX_TEST_OUTPUT:],
        }

    def attach_screenshot(
        self,
        session_id: str,
        path: Path | str,
        caption: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            if session.get("status") == "stopped":
                raise FleetError("fleet session is stopped")
            source = Path(path).expanduser()
            if not source.is_file():
                raise FleetError(f"screenshot file not found: {source}")
            suffix = source.suffix.lower()
            if suffix not in IMAGE_SUFFIXES:
                raise FleetError("screenshot must be a local PNG/JPG/WEBP/GIF/BMP image")
            size = source.stat().st_size
            if size > MAX_SCREENSHOT_BYTES:
                raise FleetError(f"screenshot is too large ({size} bytes; max {MAX_SCREENSHOT_BYTES})")
            directory = self._session_dir(session_id)
            target_dir = directory / "review" / "screenshots"
            target_dir.mkdir(parents=True, exist_ok=True)
            stem = SAFE_NAME_RE.sub("-", source.stem).strip("-") or "screenshot"
            name = f"{stem}{suffix}"
            guard = 1
            while (target_dir / name).exists():
                name = f"{stem}-{guard}{suffix}"
                guard += 1
            target = target_dir / name
            shutil.copy2(source, target)
            review = session.setdefault("review", {})
            shots = review.setdefault("screenshots", [])
            entry = {
                "file": f"review/screenshots/{name}",
                "name": name,
                "caption": redact_text(caption).strip()[:300],
                "bytes": size,
                "added_at": _now_iso(),
            }
            shots.append(entry)
            card = review.get("card")
            if isinstance(card, dict):
                card["screenshots"] = list(shots)
            # New review material invalidates prior approval.
            if (session.get("approval") or {}).get("status") == "approved":
                session["approval"] = {
                    "status": "pending",
                    "approver": "",
                    "approved_at": "",
                    "notes": "invalidated by new screenshot",
                }
                session["status"] = "review"
            self._audit(session, "screenshot_attached", detail={"file": entry["file"]})
            self._save(session)
            return entry

    def capture_card(
        self,
        session_id: str,
        *,
        test_command: Any = None,
        test_timeout: int = 120,
        screenshot_paths: Optional[List[Path | str]] = None,
        actor: str = "user",
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            if session.get("status") == "stopped":
                raise FleetError("fleet session is stopped")
            worktree = Path(str(session.get("worktree") or ""))
            if not worktree.is_dir():
                raise FleetError("fleet worktree is missing")
            tests = None
            if test_command:
                tests = self._run_test_command(worktree, test_command, test_timeout)
            patch, diff_sha = self._worktree_patch(session)
            changed = self._changed_files(session)
            stat = self._run_git(["diff", "--stat", str(session.get("base_commit") or "")], worktree)
            diff_stat = (stat.stdout or "").strip()
            review = session.setdefault("review", {})
            review_dir = self._session_dir(session_id) / "review"
            review_dir.mkdir(parents=True, exist_ok=True)
            if patch:
                _write_atomic(review_dir / "patch.diff", patch)
            for shot in screenshot_paths or []:
                self.attach_screenshot(session_id, shot)
                session = self.require(session_id)
                review = session.setdefault("review", {})
            card = {
                "version": 1,
                "session_id": session["id"],
                "title": session.get("title") or "",
                "agent": session.get("agent") or "",
                "generated_at": _now_iso(),
                "worktree": str(worktree),
                "base_commit": session.get("base_commit") or "",
                "changed_files": changed,
                "diff_stat": diff_stat,
                "diff": _trim(patch, MAX_CARD_DIFF_CHARS),
                "diff_chars": len(patch),
                "diff_sha256": diff_sha,
                "tests": tests,
                "test_passed": bool(tests and tests.get("passed")),
                "screenshots": list(review.get("screenshots") or []),
            }
            review["card"] = card
            review["tests"] = tests
            review["captured_at"] = card["generated_at"]
            session["status"] = "review"
            session["approval"] = {
                "status": "pending",
                "approver": "",
                "approved_at": "",
                "notes": "approval reset by new review card",
            }
            self._audit(
                session,
                "card_captured",
                actor=actor,
                detail={
                    "changed_files": len(changed),
                    "diff_sha256": diff_sha,
                    "test_passed": card["test_passed"],
                },
            )
            self._save(session)
            return card

    def render_card(self, session: Dict[str, Any]) -> str:
        review = session.get("review") if isinstance(session.get("review"), dict) else {}
        card = review.get("card") if isinstance(review.get("card"), dict) else None
        if not card:
            return f"# {session.get('title')}\n\nNo review card captured yet.\n"
        approval = session.get("approval") if isinstance(session.get("approval"), dict) else {}
        lines = [
            f"# {card.get('title') or session.get('title') or session['id']}",
            "",
            f"- Session: `{session['id']}`",
            f"- Agent: `{card.get('agent') or session.get('agent')}`",
            f"- Status: **{session.get('status')}**; approval: **{approval.get('status') or 'pending'}**",
            f"- Worktree: `{card.get('worktree')}`",
            f"- Base commit: `{card.get('base_commit')}`",
            f"- Changed files: {len(card.get('changed_files') or [])}",
            f"- Diff SHA-256: `{card.get('diff_sha256')}`",
            "",
            "## Changed files",
            "",
        ]
        lines.extend(f"- `{path}`" for path in card.get("changed_files") or []) if card.get("changed_files") else ["- (none)"]
        lines += ["", "## Diff stat", "", "```text", card.get("diff_stat") or "(no tracked diff)", "```", ""]
        tests = card.get("tests")
        lines.append("## Tests")
        lines.append("")
        if isinstance(tests, dict):
            lines.append(f"- Command: `{tests.get('command_text')}`")
            lines.append(f"- Exit code: `{tests.get('exit_code')}`; passed: `{tests.get('passed')}`")
            lines.append("")
            lines.append("```text")
            lines.append(str(tests.get("output") or "(no output)")[-4000:])
            lines.append("```")
        else:
            lines.append("- No test command was run for this card (approval will refuse until tests pass).")
        shots = card.get("screenshots") or []
        if shots:
            lines += ["", "## Screenshots", ""]
            for shot in shots:
                lines.append(f"- ![{shot.get('caption') or shot.get('name')}]({shot.get('file')})")
        lines += ["", "## Diff (bounded)", "", "```diff", card.get("diff") or "(empty)", "```", ""]
        if approval.get("notes"):
            lines += [f"Approval notes: {approval.get('notes')}", ""]
        lines += ["---", "_Review locally. Apply is allowed only after human approval with passing tests._", ""]
        return "\n".join(lines)

    def card_text(self, session_id: str) -> str:
        return self.render_card(self.require(session_id))

    # -- approval / apply ----------------------------------------------
    def approve(
        self,
        session_id: str,
        *,
        approver: str = "user",
        notes: str = "",
    ) -> Dict[str, Any]:
        approver_text = _check_human(approver)
        with self._lock:
            session = self.require(session_id)
            if session.get("status") == "stopped":
                raise FleetError("fleet session is stopped")
            review = session.get("review") if isinstance(session.get("review"), dict) else {}
            card = review.get("card") if isinstance(review.get("card"), dict) else None
            if not card:
                raise FleetError("capture a review card before approval")
            tests = card.get("tests")
            if not isinstance(tests, dict) or not tests.get("passed"):
                raise FleetError(
                    "approval requires a passing test result in the review card "
                    "(run capture with a test command that exits 0)"
                )
            session["approval"] = {
                "status": "approved",
                "approver": approver_text[:80],
                "approved_at": _now_iso(),
                "notes": redact_text(notes).strip()[:1000],
                "diff_sha256": card.get("diff_sha256") or "",
            }
            session["status"] = "approved"
            self._audit(session, "approved", actor=approver_text, detail={"notes": notes[:200]})
            self._save(session)
            return session["approval"]

    def deny(self, session_id: str, *, approver: str = "user", notes: str = "") -> Dict[str, Any]:
        approver_text = _check_human(approver)
        with self._lock:
            session = self.require(session_id)
            if session.get("status") == "applied":
                raise FleetError("session already applied")
            session["approval"] = {
                "status": "denied",
                "approver": approver_text[:80],
                "approved_at": _now_iso(),
                "notes": redact_text(notes).strip()[:1000],
            }
            if session.get("status") not in ("stopped",):
                session["status"] = "review"
            self._audit(session, "denied", actor=approver_text, detail={"notes": notes[:200]})
            self._save(session)
            return session["approval"]

    def stop(self, session_id: str, *, actor: str = "user", reason: str = "") -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            session["status"] = "stopped"
            if (session.get("approval") or {}).get("status") == "approved":
                session["approval"]["status"] = "cancelled"
            self._audit(session, "stopped", actor=actor, detail={"reason": reason[:200]})
            self._save(session)
            return session

    def apply(self, session_id: str, *, approver: str = "user") -> Dict[str, Any]:
        _check_human(approver)
        with self._lock:
            session = self.require(session_id)
            if session.get("status") == "stopped":
                raise FleetError("fleet session is stopped")
            if session.get("status") == "applied":
                raise FleetError("fleet session was already applied")
            approval = session.get("approval") if isinstance(session.get("approval"), dict) else {}
            if approval.get("status") != "approved":
                raise FleetError("apply requires explicit human approval first")
            review = session.get("review") if isinstance(session.get("review"), dict) else {}
            card = review.get("card") if isinstance(review.get("card"), dict) else None
            if not card or not card.get("test_passed"):
                raise FleetError("apply requires a review card with passing tests")
            main_status = self._run_git(["status", "--porcelain"], self.repo_root, check=True)
            if (main_status.stdout or "").strip():
                raise FleetError(
                    "main repository working tree is not clean; commit/stash changes before applying"
                )
            head = self._run_git(["rev-parse", "HEAD"], self.repo_root, check=True)
            head_sha = (head.stdout or "").strip()
            if head_sha != str(session.get("base_commit") or ""):
                raise FleetError(
                    "main repository HEAD changed since the worktree was created; "
                    "refresh/recreate the fleet session against the new base"
                )
            patch, current_sha = self._worktree_patch(session)
            if current_sha != str(card.get("diff_sha256") or ""):
                raise FleetError(
                    "worktree changed after the review card was captured; "
                    "capture a new card and re-approve"
                )
            if not patch.strip():
                raise FleetError("worktree has no changes to apply")
            review_dir = self._session_dir(session_id) / "review"
            patch_path = review_dir / "apply.patch"
            _write_atomic(patch_path, patch)
            check = self._run_git(["apply", "--check", "--index", str(patch_path)], self.repo_root)
            if check.returncode != 0:
                detail = (check.stderr or check.stdout or "").strip()[-300:]
                raise FleetError(f"patch does not apply cleanly: {detail or 'unknown error'}")
            applied = self._run_git(["apply", "--index", str(patch_path)], self.repo_root)
            if applied.returncode != 0:
                detail = (applied.stderr or applied.stdout or "").strip()[-300:]
                raise FleetError(f"git apply failed: {detail or 'unknown error'}")
            session["status"] = "applied"
            session["apply"] = {
                "applied_at": _now_iso(),
                "patch": str(patch_path),
                "files": list(card.get("changed_files") or []),
            }
            self._audit(
                session,
                "applied",
                actor=approver,
                detail={"files": len(card.get("changed_files") or []), "diff_sha256": current_sha},
            )
            self._save(session)
            return {
                "ok": True,
                "session_id": session_id,
                "files": list(card.get("changed_files") or []),
                "patch": str(patch_path),
                "diff_sha256": current_sha,
                "note": "Applied to the main working tree with git apply --index; review/commit manually.",
            }

    def cleanup(self, session_id: str, *, remove_worktree: bool = True) -> Dict[str, Any]:
        with self._lock:
            session = self.load(session_id)
            if session is None:
                return {"ok": False, "error": f"fleet session not found: {session_id}"}
            if session.get("status") == "applied":
                raise FleetError("apply sessions are kept as audit history; remove manually if desired")
            directory = self._session_dir(session_id)
            worktree = Path(str(session.get("worktree") or ""))
            if remove_worktree and worktree.is_dir():
                removed = self._run_git(
                    ["worktree", "remove", "--force", str(worktree)], self.repo_root
                )
                if removed.returncode != 0:
                    shutil.rmtree(worktree, ignore_errors=True)
                    self._run_git(["worktree", "prune"], self.repo_root)
            shutil.rmtree(directory, ignore_errors=True)
            return {"ok": True, "session_id": session_id, "removed": True}

    def doctor(self) -> Dict[str, Any]:
        git_path = shutil.which(self.git) or ""
        return {
            "ok": bool(git_path),
            "git": git_path,
            "repo_root": str(self.repo_root),
            "fleets_root": str(self.root),
            "sessions": len(self.list_sessions(limit=200)),
            "local_only": True,
            "note": "Worktree isolation uses local git only; no agent is launched automatically.",
        }
