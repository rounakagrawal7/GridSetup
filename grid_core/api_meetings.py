"""Meeting Notes HTTP endpoints for the GRID host API.

All storage stays local under the server's refs directory. Endpoints are
authenticated like the rest of /api/v1 and never call cloud services.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from grid_core.errors import note_swallowed
from grid_core.meetings import MeetingError, MeetingsStore, build_ics, render_markdown


class MeetingsEndpointsMixin:
    def _meetings_root(self) -> Path:
        refs = Path(getattr(self, "refs_dir", Path.cwd() / "refs" / "rea"))
        base = refs.parent if refs.name == "rea" else refs
        return base / "meetings"

    def _meetings_store(self) -> MeetingsStore:
        config = getattr(self, "config", None)
        return MeetingsStore(
            root=self._meetings_root(),
            config=config if isinstance(config, dict) else {},
        )

    def _meetings_list_endpoint(
        self, query: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        raw_query = str(query.get("q") or query.get("query") or "").strip()
        try:
            limit = int(query.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        limit = max(1, min(100, limit))
        try:
            store = self._meetings_store()
            meetings = (
                store.search(raw_query, limit=limit)
                if raw_query
                else store.list(limit=limit)
            )
        except MeetingError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {
            "ok": True,
            "query": raw_query,
            "meetings": meetings,
            "local_only": True,
        }

    def _meetings_detail_endpoint(
        self, meeting_id: str
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            store = self._meetings_store()
            meeting = store.load(meeting_id)
        except MeetingError as exc:
            return 400, {"ok": False, "error": str(exc)}
        if meeting is None:
            return 404, {"ok": False, "error": "meeting not found"}
        return 200, {
            "ok": True,
            "meeting": meeting,
            "markdown": render_markdown(meeting),
        }

    def _meetings_create_endpoint(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        source = body if isinstance(body, dict) else {}
        transcript = str(
            source.get("transcript")
            or source.get("text")
            or source.get("content")
            or ""
        )
        if not transcript.strip():
            return 400, {"ok": False, "error": "transcript is required"}
        if len(transcript) > 2_000_000:
            return 413, {"ok": False, "error": "transcript is too large"}
        attendees = source.get("attendees")
        if isinstance(attendees, str):
            attendees = [item.strip() for item in attendees.split(",") if item.strip()]
        elif not isinstance(attendees, list):
            attendees = []
        tags = source.get("tags")
        if isinstance(tags, str):
            tags = [item.strip() for item in tags.split(",") if item.strip()]
        elif not isinstance(tags, list):
            tags = []
        segments = source.get("segments")
        if not isinstance(segments, list):
            segments = None
        try:
            meeting = self._meetings_store().create_from_transcript(
                transcript,
                title=str(source.get("title") or ""),
                attendees=attendees,
                tags=tags,
                started_at=source.get("started_at"),
                ended_at=source.get("ended_at"),
                segments=segments,
                source="api",
            )
        except MeetingError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "meeting": meeting}

    def _meetings_life_endpoint(
        self, meeting_id: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        tools = getattr(self.runtime, "Tools", None)
        life = getattr(tools, "life", None) if tools is not None else None
        if life is None:
            return 503, {"ok": False, "error": "GRID Life is unavailable"}
        source = body if isinstance(body, dict) else {}
        try:
            result = self._meetings_store().apply_to_life(
                meeting_id,
                life,
                create_goal=bool(source.get("goal") or source.get("create_goal")),
            )
        except MeetingError as exc:
            text = str(exc)
            code = 404 if "not found" in text else 400
            return code, {"ok": False, "error": text}
        return 200, {"ok": True, **result}

    def _meetings_calendar_endpoint(
        self, meeting_id: str
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            store = self._meetings_store()
            meeting = store.require(meeting_id)
            result = store.export_ics(meeting_id)
            content = build_ics(meeting)
        except MeetingError as exc:
            text = str(exc)
            code = 404 if "not found" in text else 400
            return code, {"ok": False, "error": text}
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not write calendar file: {exc}"}
        return 200, {"ok": True, **result, "ics": content}
