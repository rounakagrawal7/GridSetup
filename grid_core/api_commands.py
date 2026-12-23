"""Terminal-style local command handlers for the GRID host API.

Extracted from GridAPIServer as a mixin so the command reference and routing
logic can evolve independently from the HTTP transport. Methods rely on the
server instance's runtime, schedules, gateway and pairing managers.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Tuple

from grid_core.errors import note_swallowed
from grid_core.gateway import GatewayError
from grid_core.scheduler import schedule_slash_command


class CommandHandlersMixin:
    def _cmd_plugins(self, args: str) -> str:
        from grid_core.plugins import PluginError

        manager = self._plugin_manager()
        body = str(args or "").strip()
        if not body or body.lower() == "list":
            rows = manager.list_plugins()
            if not rows:
                return "No plugins installed. Use /plugins install <local-folder>."
            lines = ["Installed plugins:"]
            for row in rows:
                state = "enabled" if row.get("enabled") else "disabled"
                integrity = "ok" if row.get("integrity_ok") else "TAMPERED"
                lines.append(
                    f"  {row['id']}  {row.get('name', '')} v{row.get('version', '')} "
                    f"[{row.get('kind', 'content')}] {state} ({integrity})"
                )
            return "\n".join(lines)
        sub, _, rest = body.partition(" ")
        sub = sub.lower()
        rest = rest.strip()
        if sub == "help":
            return (
                "Plugins:\n"
                "  /plugins list\n"
                "  /plugins install <local-folder>\n"
                "  /plugins enable|disable|remove <id>\n"
                "  /plugins run <id> | <input>"
            )
        try:
            audit = getattr(self, "_audit", None)
            if sub == "install":
                if not rest:
                    return "Usage: /plugins install <local-folder>"
                row = manager.install(rest)
                if callable(audit):
                    audit(f"plugin installed id={row['id']} version={row['version']} source=slash")
                return f"Installed {row['id']} v{row['version']} (disabled; use /plugins enable {row['id']})."
            if sub in ("enable", "disable"):
                if not rest:
                    return f"Usage: /plugins {sub} <id>"
                row = manager.set_enabled(rest, sub == "enable")
                if callable(audit):
                    audit(f"plugin {sub}d id={row['id']} source=slash")
                return f"{row['id']} is now {sub}d."
            if sub == "remove":
                if not rest:
                    return "Usage: /plugins remove <id>"
                manager.remove(rest)
                if callable(audit):
                    audit(f"plugin removed id={rest} source=slash")
                return f"Removed plugin {rest}."
            if sub == "run":
                plugin_id, _, tool_input = rest.partition("|")
                plugin_id = plugin_id.strip()
                if not plugin_id:
                    return "Usage: /plugins run <id> | <input>"
                result = manager.run_tool(plugin_id, tool_input.strip())
                if callable(audit):
                    audit(f"plugin tool run id={plugin_id} source=slash")
                return result
        except PluginError as exc:
            return f"Plugin error: {exc}"
        return "Usage: /plugins list|install|enable|disable|remove|run|help"

    def _cmd_memory(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        if recaller is None:
            return "Memory layer not active (needs duckdb). Restart GRID with --install-missing to install DuckDB automatically."
        sub = args.strip()
        low = sub.lower()
        if low in ("", "status", "show"):
            counts = ""
            if getattr(recaller, "db", None) is not None:
                try:
                    data = recaller.db.memory_counts()
                    counts = (
                        f"\natoms={data.get('atoms', 0)} scenarios={data.get('scenarios', 0)} "
                        f"refs={data.get('refs', 0)} tombstones={data.get('tombstones', 0)} "
                        f"embeddings={data.get('embeddings', 0)}"
                    )
                except Exception as exc:
                    note_swallowed(exc)
            return (
                f"{tools._memory_status()}{counts}\n\n"
                "Tip: /memory list shows provenance; /memory search <q> uses hybrid recall; "
                "/memory history <q> searches past sessions; /memory context shows tokens; "
                "/memory nudges lists suggestions; /memory consolidate merges duplicates."
            )
        if low == "list":
            return recaller.memory_list_text()
        if low.startswith("search "):
            from grid_core.memory_search import hybrid_search_memory, format_memory_rows

            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            loader = getattr(self.runtime, "load_config", None)
            cfg = loader() if callable(loader) else {}
            rows = hybrid_search_memory(db, sub[7:].strip(), cfg, limit=5)
            return format_memory_rows(rows) or "No matching memory."
        if low in ("sessions", "history", "transcripts"):
            return recaller.transcript_sessions_text()
        if low.startswith("history ") or low.startswith("sessions "):
            query = sub.split(maxsplit=1)[1].strip()
            return recaller.transcript_history_text(query, limit=5)
        if low == "summarize-session" or low.startswith("summarize-session "):
            sid = sub.split(maxsplit=1)[1].strip() if " " in sub else ""
            return recaller.summarize_session(sid)
        if low in ("usermodel", "user-model"):
            return recaller.user_model_text()
        if low == "nudges":
            return recaller.memory_nudges_text()
        if low.startswith("nudge "):
            parts = sub.split(maxsplit=2)
            action = parts[1].lower() if len(parts) > 1 else ""
            target_id = parts[2].strip() if len(parts) > 2 else ""
            if action == "accept" and target_id:
                return recaller.accept_nudge(target_id)
            if action == "dismiss" and target_id:
                return recaller.dismiss_nudge(target_id)
            return "Usage: /memory nudge accept <id> | /memory nudge dismiss <id>"
        if low == "consolidate":
            return recaller.consolidate()
        if low == "context":
            from grid_context import format_context_breakdown, merge_compression_info

            breakdown = merge_compression_info(
                getattr(self.orchestrator, "last_context_breakdown", None),
                getattr(
                    getattr(self.orchestrator, "backend", None),
                    "last_compression",
                    None,
                ),
            )
            return format_context_breakdown(breakdown)
        if low == "tombstones":
            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            rows = db.list_memory_tombstones(20)
            if not rows:
                return "No tombstones."
            return "\n".join(
                f"- [{row['layer']}] {row['content_hash'][:8]} {row['preview']} ({row['reason']})"
                for row in rows
            )
        if low.startswith("forget-item "):
            parts = sub.split(maxsplit=2)
            if len(parts) < 3:
                return "Usage: /memory forget-item <atom|scenario|ref|profile> <id> [text]"
            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            layer, item_id = parts[1].lower(), parts[2].split()[0]
            extra = parts[2].split(maxsplit=1)[1] if " " in parts[2] else ""
            if layer == "profile" and not extra:
                for entry in recaller.profile_entries():
                    if entry.get("item_id") == item_id:
                        extra = entry.get("text") or ""
                        break
                if extra:
                    return recaller.forget(extra)
            removed = db.forget_memory_item(layer, item_id, text=extra)
            return f"Forgotten: {removed}" if removed else "No such memory item."
        if low.startswith("edit "):
            parts = sub.split(maxsplit=2)
            if len(parts) < 3 or not parts[1].isdigit():
                return "Usage: /memory edit <atom_id> <new text>"
            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            ok = db.update_memory_atom(int(parts[1]), parts[2])
            return "Memory updated." if ok else "Could not update memory."
        if low in ("profile", "user", "about"):
            return recaller.profile_text()
        if low.startswith("add "):
            return recaller.remember(sub[4:].strip())
        if low.startswith("forget "):
            return recaller.forget(sub[7:].strip())
        if low in ("build-profile", "build profile", "backfill", "learn"):
            added = recaller.backfill_profile()
            return f"Profile updated: {added} new fact(s).\n\n{recaller.profile_text()}"
        if low in ("clear-profile", "reset-profile"):
            return recaller.clear_profile()
        if low in ("clear", "reset"):
            recaller.db.clear_memory()
            return "Layered memory cleared (profile untouched)."
        return f"{tools._memory_status()}\n\n{tools._memory_recall(sub)}"

    def _cmd_life(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        life = getattr(tools, "life", None) if tools is not None else None
        if life is None:
            return "GRID Life needs DuckDB. Restart GRID with --install-missing to install DuckDB automatically."
        body = args.strip()
        if not body:
            return (
                f"{life.status_text()}\n\n"
                "Desktop: /life status|help|log|diary|goals|goal|commitments|"
                "commitment|pause|resume|identity. Live autopilot loops "
                "stay in the terminal."
            )
        parts = body.split(maxsplit=2)
        sub = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if sub in ("status", "show"):
            return life.status_text()
        if sub == "help":
            return (
                "GRID autopilot\n"
                "  /life              status\n"
                "  /life status       current state\n"
                "  /life log [n]      recent activity\n"
                "  /life diary [n]    GRID's own diary entries\n"
                "  /life goals        active goals\n"
                "  /life goal add <title> | /life goal done <id>\n"
                "  /life commitments  open commitments\n"
                "  /life commitment add <text> | /life commitment done <id>\n"
                "  /life pause|resume stop or resume autonomous work\n"
                "  /life identity     persona and identity\n"
                "Live autopilot loops are interactive and stay in the terminal."
            )
        if sub == "log":
            limit = int(arg) if arg.isdigit() else 20
            return life.log_text(limit)
        if sub == "diary":
            limit = int(arg) if arg.isdigit() else 10
            return life.diary_text(limit)
        if sub == "goals":
            return life.goals_text()
        if sub == "goal":
            action, _, rest = arg.partition(" ")
            if action == "add" and rest.strip():
                title = rest.strip()
                goal_type = "once"
                if title.lower().startswith("ongoing "):
                    goal_type = "ongoing"
                    title = title[8:].strip()
                return life.add_goal(title, goal_type=goal_type)
            if action == "done" and rest.strip():
                return life.complete_goal(rest.strip())
            return "Usage: /life goal add <title> | /life goal done <id>"
        if sub == "commitments":
            return life.commitments_text()
        if sub == "commitment":
            action, _, rest = arg.partition(" ")
            if action == "add" and rest.strip():
                return life.add_commitment(rest.strip())
            if action == "done" and rest.strip():
                return life.complete_commitment(rest.strip())
            return "Usage: /life commitment add <description> | /life commitment done <id>"
        if sub == "pause":
            return life.set_paused(True)
        if sub == "resume":
            return life.set_paused(False)
        if sub == "identity":
            return life.identity_text()
        return (
            "Usage: /life [status|help|log|diary|goals|goal|commitments|"
            "commitment|pause|resume|identity]"
        )

    def _cmd_plan(self, _args: str) -> str:
        current = bool(getattr(self.orchestrator, "plan_mode", False))
        self.orchestrator.plan_mode = not current
        return f"Planner mode {'enabled' if self.orchestrator.plan_mode else 'disabled'}."

    def _cmd_ref(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        ref_id = args.strip()
        if not ref_id:
            return "Usage: /ref <id> — read an offloaded tool output; /ref search <query>."
        if ref_id.lower().startswith("search "):
            search = getattr(tools, "_ref_search", None)
            if not callable(search):
                return "Ref search is unavailable."
            return search(ref_id[7:].strip())
        if recaller is None:
            return "Memory layer not active."
        return recaller.read_ref(ref_id)

    def _cmd_compact(self, _args: str) -> str:
        orchestrator = getattr(self, "orchestrator", None)
        compact = getattr(orchestrator, "compact_history", None)
        if not callable(compact):
            return "Context compaction is not available."
        return str(compact())

    def _cmd_prompt(self, _args: str) -> str:
        orchestrator = getattr(self, "orchestrator", None)
        stats = getattr(orchestrator, "prompt_stats_text", None)
        if not callable(stats):
            return "Prompt stats are not available."
        return str(stats())

    def _cmd_security(self, args: str) -> str:
        from grid_core.security import apply_preset, security_status

        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        if not callable(loader) or not callable(saver):
            return "Security configuration is unavailable."
        cfg = loader() or {}
        security = dict(cfg.get("security") or {})
        parts = str(args or "").strip().split(maxsplit=1)
        sub = parts[0].lower() if parts else "status"
        arg = parts[1].strip() if len(parts) > 1 else ""
        if sub in ("doctor", "audit", "storage", "retention", "briefing", "prune", "diagnostics"):
            if sub == "briefing":
                from grid_ops import ops_main

                return str(ops_main(f"briefing {arg}".strip()))
            from grid_core.ops import (
                audit_and_fix,
                audit_text,
                diagnostics_bundle,
                prune_report_text,
                prune_storage,
                storage_report_text,
            )

            tools = getattr(self.runtime, "Tools", None)
            base = Path(str(getattr(tools, "workspace", "") or os.getcwd()))
            if sub in ("doctor", "audit"):
                fix = "--fix" in sub.split() or "--fix" in parts
                result = audit_and_fix(cfg, base, apply=fix)
                if fix and result.get("changed"):
                    saver({"security": result["config"].get("security", security)})
                return audit_text(result["findings"], result["fixes"] if fix else None)
            if sub in ("storage", "retention"):
                return storage_report_text(cfg, base)
            if sub == "prune":
                return prune_report_text(prune_storage(cfg, base, apply=True))
            result = diagnostics_bundle(cfg, base, output=arg or None)
            if not result.get("ok"):
                return f"Diagnostics failed: {result.get('error')}"
            return f"Diagnostics bundle written to {result.get('path')} ({result.get('size_bytes')} bytes)"
        if sub in ("safe", "trusted_local"):
            security = apply_preset(security, sub)
            saver({"security": security})
        elif sub in ("allow", "deny", "remove") and arg:
            network = dict(security.get("network") or {})
            allow = list(network.get("allow") or [])
            deny = list(network.get("deny") or [])
            if sub == "allow" and arg not in allow:
                allow.append(arg)
            elif sub == "deny" and arg not in deny:
                deny.append(arg)
            elif sub == "remove":
                allow = [item for item in allow if item != arg]
                deny = [item for item in deny if item != arg]
            network["allow"] = allow
            network["deny"] = deny
            security["network"] = network
            saver({"security": security})
        status = security_status({"security": security})
        network = status["network"]
        sandbox = status["sandbox"]
        landlock = status.get("landlock") or {}
        lines = [
            f"Network: {network.get('mode')} (allow={len(network.get('allow') or [])}, deny={len(network.get('deny') or [])})",
            f"Sandbox: {sandbox.get('mode')} · effective={status.get('effective_sandbox')} · docker={'yes' if status.get('docker_available') else 'no'}",
            f"Landlock: {'available' if landlock.get('available') else 'unavailable'}"
            + (f" (ABI v{landlock.get('abi_version')})" if landlock.get("abi_version") else "")
            + (f" - {landlock.get('reason')}" if landlock.get("reason") else ""),
            f"Trusted local: {'ON' if status.get('trusted_local') else 'OFF'}",
            "Usage: /security [status|safe|trusted_local|allow <host>|deny <host>|remove <host>]",
        ]
        return "\n".join(lines)

    def _cmd_ops(self, args: str) -> str:
        from grid_ops import ops_main

        return str(ops_main(args.strip() or "help"))

    def _cmd_subagents(self, args: str) -> str:
        from grid_core.subagents import subagents_command

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        tools = getattr(self.runtime, "Tools", None)
        backend = getattr(self.orchestrator, "backend", None)
        return subagents_command(
            args, tools=tools, config=cfg, backend=backend
        )

    def _cmd_browser(self, args: str) -> str:
        from grid_core.browser import browser_command

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        tools = getattr(self.runtime, "Tools", None)
        workspace = str(
            getattr(tools, "workspace", "") if tools is not None else ""
        )
        return browser_command(
            args or "status",
            config=cfg,
            workspace=workspace,
        )

    def _cmd_voice(self, args: str) -> str:
        from grid_core.voice import voice_command

        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        cfg = loader() if callable(loader) else {}
        tools = getattr(self.runtime, "Tools", None)
        workspace = str(
            getattr(tools, "workspace", "") if tools is not None else ""
        )
        return voice_command(
            args or "status",
            config=cfg,
            workspace=workspace,
            save=saver if callable(saver) else None,
        )

    def _cmd_rea(self, args: str) -> str:
        from grid_rea import authorize_host, list_allowlist, revoke_host

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        security = cfg.get("security") or {}
        body = args.strip()
        sub, _, arg = body.partition(" ")
        sub = sub.lower()
        if not body or sub in ("help", "status"):
            return (
                "GRID REA — authorized passive teardown\n"
                "  /rea <url>                 inspect a site (must be authorized)\n"
                "  /rea authorized <url>      one-off explicit authorization\n"
                "  /rea authorize <host>      add a host to the allowlist\n"
                "  /rea revoke <host>         remove a host\n"
                "  /rea list                  show the allowlist\n\n"
                f"{list_allowlist(security)}"
            )
        if sub == "list":
            return list_allowlist(security)
        if sub in ("authorize", "revoke"):
            host = arg.strip()
            if not host:
                return f"Usage: /rea {sub} <host>"
            fn = authorize_host if sub == "authorize" else revoke_host
            security, message = fn(security, host)
            save = getattr(self.runtime, "save_config", None)
            if callable(save):
                try:
                    save({"security": security})
                except Exception as exc:
                    note_swallowed(exc)
            return message
        if sub == "authorized":
            return "Use /rea authorized <url> from the desktop to run a teardown."
        return "Usage: /rea [authorized <url>|authorize|revoke|list|status|help]"

    def _cmd_jobs(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        manager = getattr(tools, "skills", None) if tools is not None else None
        if manager is None:
            return "Skill system not initialized."
        sub = args.strip()
        if not sub or sub == "list":
            skills = manager.list_skills()
            if not skills:
                return "No skills defined yet."
            lines = [f"Skills ({len(skills)}):"]
            for skill in skills:
                status = "enabled" if skill.get("enabled") else "disabled"
                lines.append(
                    f"  {str(skill.get('name', '')).ljust(20)} "
                    f"{status.ljust(8)} {skill.get('description', '')}"
                )
            return "\n".join(lines)
        if sub.startswith("show "):
            name = sub.split(maxsplit=1)[1].strip().lower().replace(" ", "_")
            info = manager.skills.get(name)
            if not info:
                return f"Skill '{name}' not found."
            code = manager.get_code(name) or ""
            lines = [
                f"Skill: {name}",
                f"Description: {info.get('description', '')}",
                f"Input:       {info.get('input_desc', '')}",
                f"Status:      {'enabled' if info.get('enabled', True) else 'disabled'}",
            ]
            if info.get("schema"):
                lines.append(f"Schema:      {json.dumps(info['schema'], indent=2)}")
            if code:
                lines.append("Code:")
                lines.extend(f"  {line}" for line in code.splitlines())
            return "\n".join(lines)
        if sub.startswith("toggle "):
            name = sub.split(maxsplit=1)[1].strip().lower().replace(" ", "_")
            return manager.toggle(name)
        if sub in ("usage", "stats"):
            from grid_core.skill_usage import usage_report_text

            return usage_report_text()
        if sub in ("suggest", "suggestions"):
            from grid_core.skill_usage import suggestions_text

            return suggestions_text()
        return (
            "Desktop supports /jobs list, /jobs show <name>, /jobs toggle <name>, "
            "/jobs usage and /jobs suggest. Create, edit and delete skills in the "
            "terminal client."
        )

    def _cmd_pb(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        pb = getattr(tools, "pb", None) if tools is not None else None
        if pb is None:
            try:
                from grid_pb import PocketBaseManager

                pb = PocketBaseManager()
                if tools is not None:
                    tools.pb = pb
            except Exception as exc:
                return f"PocketBase support unavailable: {exc}"
        sub = args.strip().lower()
        if not sub or sub == "status":
            status = pb.status_text()
            if not pb.is_running():
                binary = pb._find_binary()
                status += (
                    f"\n  Binary:   {binary}"
                    if binary
                    else "\n  Binary:   not installed — run /pb install"
                )
            return status
        if sub == "start":
            if not pb._find_binary():
                return "PocketBase binary not found. Run /pb install first."
            return "PocketBase started." if pb.start() else "Failed to start PocketBase."
        if sub == "stop":
            pb.stop()
            return "PocketBase stopped."
        if sub in ("install", "download"):
            if pb.download():
                return "PocketBase downloaded. Run /pb start to launch it."
            return "PocketBase download failed. Try manually from https://pocketbase.io"
        if sub == "sync":
            if not getattr(pb, "token", None):
                return "PocketBase not connected. Start it first with /pb start."
            memory = getattr(tools, "memory_ref", None)
            if memory is None:
                return "Memory not available."
            pb.sync_memory(memory.history, "grid")
            return "Memory synced to PocketBase."
        return "Usage: /pb [status|start|stop|install|sync]"

    def _cmd_persona(self, args: str) -> str:
        from grid_agent_social import moltbook_social

        sub = args.strip()
        result = moltbook_social(f"persona {sub}".strip())
        tools = getattr(self.runtime, "Tools", None)
        life = getattr(tools, "life", None) if tools is not None else None
        if life is not None:
            low = sub.lower()
            if low.startswith("set ") and "error:" not in result.lower():
                life.adopt_persona(sub[4:].strip())
            elif low == "clear":
                life.clear_persona()
        return result

    def _cmd_social(self, args: str) -> str:
        from grid_agent_social import moltbook_social

        return moltbook_social(args.strip() or "help")

    def _cmd_comms(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        if tools is None or not hasattr(tools, "_comms"):
            return "Communication tools are unavailable."
        return str(tools._comms(args.strip()))

    def _cmd_ctf(self, args: str) -> str:
        from grid_ctf import ctf_main

        return ctf_main(args.strip() or "help")

    def _cmd_game(self, args: str) -> str:
        from grid_game import game_main

        return str(game_main(args.strip() or "help"))

    def _cmd_video(self, args: str) -> str:
        from grid_video import video_main

        return str(video_main(args.strip() or "help"))

    def _cmd_last30days(self, args: str) -> str:
        from grid_research30 import research30_main

        return str(research30_main(args.strip() or "help"))

    def _cmd_cli_harness(self, args: str) -> str:
        from grid_cli_harness import cli_harness_main

        return str(cli_harness_main(args.strip() or "help"))

    def _cmd_machines(self, args: str) -> str:
        from grid_machines import machines_main

        return str(machines_main(args.strip() or "list"))

    def _cmd_catalog(self, args: str) -> str:
        from grid_plugin_catalog import catalog_main

        return str(catalog_main(args.strip() or "list"))

    def _cmd_meeting(self, args: str) -> str:
        from grid_meetings import meetings_main

        tools = getattr(self.runtime, "Tools", None)
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        root = self._meetings_root() if hasattr(self, "_meetings_root") else None
        return str(
            meetings_main(
                args.strip() or "help",
                root=root,
                config=cfg if isinstance(cfg, dict) else {},
                life=getattr(tools, "life", None) if tools is not None else None,
            )
        )

    def _cmd_gcal(self, args: str) -> str:
        from grid_google import google_calendar

        return google_calendar(args.strip() or "help")

    def _cmd_gsheet(self, args: str) -> str:
        from grid_sheets import google_sheets

        return google_sheets(args.strip() or "help")

    def _cmd_save(self, _args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        memory = getattr(tools, "memory_ref", None) if tools is not None else None
        if memory is None:
            return "Conversation memory unavailable."
        memory.save()
        name = getattr(self.runtime, "MEMORY_FILE", "memory.json")
        message = f"Memory saved to '{name}'."
        pb = getattr(tools, "pb", None) if tools is not None else None
        if pb is not None and getattr(pb, "token", None):
            try:
                pb.sync_memory(memory.history, "grid")
                message += " Synced to PocketBase."
            except Exception as exc:
                message += f" PocketBase sync failed: {exc}"
        return message

    def _shutdown_host(self) -> Tuple[int, Dict[str, Any]]:
        try:
            message = self._cmd_save("")
        except Exception as exc:
            message = f"Memory save failed: {exc}"
        setattr(self.runtime, "EXPLICIT_SHUTDOWN", True)
        return 200, {
            "ok": True,
            "message": f"{message} GRID host is shutting down.",
            "saved": not message.startswith("Memory save failed"),
        }

    def _cmd_export(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        memory = getattr(tools, "memory_ref", None) if tools is not None else None
        if memory is None:
            return "Conversation memory unavailable."
        export = getattr(self.runtime, "export_history", None)
        if not callable(export):
            return "Export is unavailable in this runtime."
        fmt = (args.strip() or "txt").split()[0].lower()
        return str(export(memory, fmt))

    def _cmd_model(self, _args: str) -> str:
        info = self._model_info()
        return (
            f"Active model: {info.get('model') or '(unknown)'}\n"
            f"Available: {', '.join(info.get('models') or []) or '(none detected)'}\n"
            "Use Change model in the desktop sidebar to switch."
        )

    def _cmd_tools(self, _args: str) -> str:
        info = self._tools_info()
        lines = [f"GRID tools ({info['count']}):"]
        lines.extend(
            f"  {row['name'].ljust(22)} = {row['description']}"
            for row in info["tools"]
        )
        return "\n".join(lines)

    def _cmd_pair(self, _args: str) -> str:
        status = self.pairing.status()
        url = f"http://{self._lan_ip()}:{self.port}"
        return (
            "Pair an Android device:\n"
            f"  Host URL: {url}\n"
            f"  Code: {status['code']}  (valid {status['expires_in']}s)\n"
            "On the phone: Find GRID -> choose this host -> enter the code."
        )

    def _cmd_gateway(self, args: str) -> str:
        body = args.strip()
        sub, _, rest = body.partition(" ")
        sub = sub.lower()
        if sub in ("", "status"):
            status = self.gateway.status()
            lines = ["Messaging gateway channels:"]
            for name, info in status["channels"].items():
                lines.append(
                    f"  {name.ljust(9)} enabled={'yes' if info.get('enabled') else 'no '} "
                    f"send={'yes' if info.get('can_send') else 'no '} "
                    f"receive={'yes' if info.get('can_receive') else 'no '} "
                    f"configured={'yes' if info.get('configured') else 'no'}"
                )
            lines.append(
                "Send channels: "
                + (", ".join(status.get("send_channels") or []) or "(none)")
            )
            lines.append(
                "Configure credentials in Settings -> Messaging or config.json "
                "(gateway.channels)."
            )
            return "\n".join(lines)
        if sub == "send":
            channel, _, text = rest.partition(" ")
            if not channel or not text.strip():
                return "Usage: /gateway send <channel> <text>"
            try:
                result = self.gateway.send(channel, text.strip())
            except GatewayError as exc:
                return f"Gateway send failed: {exc}"
            return (
                f"Sent via {result.get('channel')} "
                f"({result.get('messages')} message(s))."
            )
        return "Usage: /gateway [status|send <channel> <text>]"

    def _cmd_schedule(self, args: str) -> str:
        return schedule_slash_command(self.schedules, args.strip(), "", "web")

    def _cmd_help(self, _args: str) -> str:
        return (
            "Local commands:\n"
            "  /help              = this list\n"
            "  /new, /clear       = client-side thread controls\n"
            "  /model             = active model and available models\n"
            "  /tokens            = session token and timing stats\n"
            "  /tools             = list every GRID tool\n"
            "  /pair              = host URL + code to pair the Android app\n"
            "  /tool <name> <in>  = run a tool through the agent\n"
            "  /rea authorized <url> = authorized passive teardown\n"
            "  /memory ...        = recall, add, profile, backfill\n"
            "  /subagents ...     = status, roles, history, run\n"
            "  /browser ...       = status, open, text, click, fill, screenshot\n"
      "  /voice ...         = status, voices, speak, save, stop, auto, gender, set\n"
            "  /life ...          = status, goals, commitments, tick\n"
            "  /schedule ...      = list/add/remove/pause/resume/run scheduled prompts\n"
            "  /gateway ...       = messaging channel status and test sends\n"
            "  /plan              = toggle planner mode\n"
            "  /compact           = compact stored history into a checkpoint\n"
            "  /prompt            = prompt surface size and budget\n"
            "  /ref <id>          = read an offloaded tool output\n"
            "  /jobs ...          = list/show/toggle dynamic skills\n"
            "  /persona ...       = view or set GRID persona\n"
            "  /social ...        = Moltbook social platform\n"
            "  /pb ...            = PocketBase status/start/stop/sync\n"
            "  /export [fmt]      = export server chat history\n"
            "  /save              = save server conversation memory\n"
            "  /comms ...         = communication tools reference\n"
            "  /ctf ...           = local CTF sandbox\n"
            "  /game ...          = game worlds\n"
            "  /video ...         = local video editor (probe/cut/fit/caption/loudness/export)\n"
            "  /last30days ...    = recent social/web research (last 30 days)\n"
            "  /cli_harness ...   = CLI-Anything app harness catalog and runner\n"
            "  /machines ...      = run commands on named SSH/Docker machines\n"
            "  /plugins ...       = list/install/enable/disable/remove/run local plugins\n"
            "  /catalog ...       = license-vetted skill/plugin catalog and importer\n"
            "  /meeting ...       = local-first meeting notes (new/import/transcribe/list/show/search/apply/calendar)\n"
            "  /ops ...           = audit [--fix], storage, prune, diagnostics\n"
            "  /gcal ...          = Google Calendar\n"
            "  /gsheet ...        = Google Sheets + Excel\n"
            "Type / to autocomplete; ↑↓ select, Tab complete."
        )

    def _local_command(self, raw: str) -> Tuple[int, Dict[str, Any]]:
        command = str(raw or "").strip()
        if not command.startswith("/"):
            return 400, {"ok": False, "error": "command must start with /"}
        name, _, args = command.partition(" ")
        name = name.lower()
        handlers = {
            "/plugins": self._cmd_plugins,
            "/help": self._cmd_help,
            "/memory": self._cmd_memory,
            "/security": self._cmd_security,
            "/subagents": self._cmd_subagents,
            "/browser": self._cmd_browser,
            "/voice": self._cmd_voice,
            "/life": self._cmd_life,
            "/schedule": self._cmd_schedule,
            "/gateway": self._cmd_gateway,
            "/rea": self._cmd_rea,
            "/plan": self._cmd_plan,
            "/compact": self._cmd_compact,
            "/prompt": self._cmd_prompt,
            "/ref": self._cmd_ref,
            "/jobs": self._cmd_jobs,
            "/pb": self._cmd_pb,
            "/persona": self._cmd_persona,
            "/social": self._cmd_social,
            "/comms": self._cmd_comms,
            "/ctf": self._cmd_ctf,
            "/game": self._cmd_game,
            "/video": self._cmd_video,
            "/last30days": self._cmd_last30days,
            "/cli_harness": self._cmd_cli_harness,
            "/machines": self._cmd_machines,
            "/catalog": self._cmd_catalog,
            "/meeting": self._cmd_meeting,
            "/ops": self._cmd_ops,
            "/gcal": self._cmd_gcal,
            "/gsheet": self._cmd_gsheet,
            "/save": self._cmd_save,
            "/export": self._cmd_export,
            "/model": self._cmd_model,
            "/tools": self._cmd_tools,
            "/pair": self._cmd_pair,
        }
        handler = handlers.get(name)
        if handler is None:
            return 400, {"ok": False, "error": f"unknown local command: {name}"}
        try:
            output = handler(args)
        except Exception as exc:
            return 500, {"ok": False, "error": f"{name} failed: {exc}"}
        if not isinstance(output, str):
            output = str(output)
        return 200, {"ok": True, "command": name, "output": output}
