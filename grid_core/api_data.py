"""Canvas, upload, STT and memory data endpoints for the GRID host API.

Extracted from GridAPIServer as a mixin; methods use the owning server's
runtime, refs and storage paths plus shared size/canvas limits.
"""

from __future__ import annotations

import base64
import json
import math
import mimetypes
import os
import re
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from grid_core.errors import note_swallowed

HERE = Path(__file__).resolve().parent.parent
RUN_DIR = HERE / "run"
MAX_UPLOAD_RAW_BYTES = 15_000_000
MAX_STT_AUDIO_BYTES = 12_000_000
MAX_CANVAS_NODES = 300
CANVAS_TYPES = {"note", "thread", "artifact", "rea", "dna", "subagent", "ref"}
CANVAS_COLORS = {"green", "cyan", "amber", "violet", "rose"}


class DataEndpointsMixin:
    def _canvas_path(self) -> Path:
        api_cfg = (self.config or {}).get("api") if isinstance(self.config, dict) else {}
        api_cfg = api_cfg if isinstance(api_cfg, dict) else {}
        raw = str(api_cfg.get("canvas_file") or "").strip()
        if not raw:
            return RUN_DIR / "canvas.json"
        candidate = Path(os.path.expanduser(raw))
        if not candidate.is_absolute():
            candidate = HERE / candidate
        return candidate

    @staticmethod
    def _canvas_clamp(value: Any, default: float, low: float, high: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        if not math.isfinite(number):
            return default
        return max(low, min(high, number))

    @classmethod
    def _sanitize_canvas_node(cls, raw: Any, index: int) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, dict):
            return None
        node_type = str(raw.get("type") or "note").strip().lower()
        if node_type not in CANVAS_TYPES:
            return None
        node_id = str(raw.get("id") or "").strip()[:80] or f"node-{uuid.uuid4().hex[:10]}"
        color = str(raw.get("color") or "green").strip().lower()
        if color not in CANVAS_COLORS:
            color = "green"
        meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
        try:
            if len(json.dumps(meta, ensure_ascii=False)) > 4000:
                meta = {}
        except (TypeError, ValueError):
            meta = {}
        created = raw.get("created_at")
        try:
            created = int(created)
        except (TypeError, ValueError):
            created = int(time.time() * 1000)
        return {
            "id": node_id,
            "type": node_type,
            "x": round(cls._canvas_clamp(raw.get("x"), 0.0, -50000.0, 50000.0), 2),
            "y": round(cls._canvas_clamp(raw.get("y"), 0.0, -50000.0, 50000.0), 2),
            "w": round(cls._canvas_clamp(raw.get("w"), 260.0, 160.0, 520.0), 2),
            "h": round(cls._canvas_clamp(raw.get("h"), 160.0, 90.0, 640.0), 2),
            "title": str(raw.get("title") or "")[:200],
            "text": str(raw.get("text") or "")[:8000],
            "color": color,
            "ref": str(raw.get("ref") or "")[:500],
            "meta": meta,
            "created_at": created,
            "order": index,
        }

    def _normalize_canvas(self, raw: Any) -> Dict[str, Any]:
        source = raw if isinstance(raw, dict) else {}
        nodes = []
        raw_nodes = source.get("nodes") if isinstance(source.get("nodes"), list) else []
        for index, item in enumerate(raw_nodes[:MAX_CANVAS_NODES]):
            node = self._sanitize_canvas_node(item, index)
            if node is not None:
                nodes.append(node)
        viewport = source.get("viewport") if isinstance(source.get("viewport"), dict) else {}
        return {
            "version": 1,
            "nodes": nodes,
            "viewport": {
                "x": round(self._canvas_clamp(viewport.get("x"), 40.0, -50000.0, 50000.0), 2),
                "y": round(self._canvas_clamp(viewport.get("y"), 40.0, -50000.0, 50000.0), 2),
                "zoom": round(self._canvas_clamp(viewport.get("zoom"), 1.0, 0.25, 2.5), 3),
            },
            "updated_at": str(source.get("updated_at") or ""),
        }

    def _canvas_load(self) -> Dict[str, Any]:
        path = self._canvas_path()
        with self._canvas_lock:
            try:
                raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            except (OSError, json.JSONDecodeError):
                raw = {}
        return {"ok": True, "canvas": self._normalize_canvas(raw)}

    def _canvas_save(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        source = body.get("canvas") if isinstance(body.get("canvas"), dict) else body
        if not isinstance(source, dict):
            return 400, {"ok": False, "error": "canvas payload is required"}
        raw_nodes = source.get("nodes", [])
        if not isinstance(raw_nodes, list):
            return 400, {"ok": False, "error": "canvas nodes must be a list"}
        if len(raw_nodes) > MAX_CANVAS_NODES:
            return 400, {
                "ok": False,
                "error": f"canvas supports at most {MAX_CANVAS_NODES} nodes",
            }
        canvas = self._normalize_canvas(source)
        canvas["updated_at"] = datetime.now().isoformat(timespec="seconds")
        path = self._canvas_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(path.suffix + ".tmp")
            temp.write_text(
                json.dumps(canvas, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            temp.replace(path)
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not save canvas: {exc}"}
        return 200, {"ok": True, "canvas": canvas}

    # -- uploads (attachments/media) ------------------------------------

    @staticmethod
    def _upload_kind(name: str, mime: str) -> str:
        mime = (mime or "").lower()
        ext = Path(name).suffix.lower()
        if mime.startswith("image/") or ext in {
            ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".svg",
        }:
            return "image"
        if mime.startswith("video/") or ext in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}:
            return "video"
        if mime.startswith("audio/") or ext in {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".opus"}:
            return "audio"
        if ext in {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".rtf"}:
            return "document"
        return "file"

    def _save_upload(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        raw_b64 = str(body.get("data") or body.get("data_base64") or "").strip()
        if raw_b64.startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            return 400, {"ok": False, "error": "upload data is required"}
        try:
            raw = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid base64 upload data"}
        if not raw:
            return 400, {"ok": False, "error": "upload is empty"}
        if len(raw) > MAX_UPLOAD_RAW_BYTES:
            return 413, {
                "ok": False,
                "error": f"upload is too large (max {MAX_UPLOAD_RAW_BYTES // 1_000_000} MB)",
            }
        original = os.path.basename(
            str(body.get("name") or "upload.bin").replace(chr(92), "/")
        )[:160]
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", original).strip("._") or "upload.bin"
        mime = (
            str(body.get("mime") or "").strip().lower()
            or mimetypes.guess_type(safe)[0]
            or "application/octet-stream"
        )
        try:
            self.uploads_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not create uploads dir: {exc}"}
        stored_name = (
            f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-"
            f"{uuid.uuid4().hex[:8]}-{safe}"
        )
        target = (self.uploads_dir / stored_name).resolve()
        if target.parent != self.uploads_dir.resolve():
            return 400, {"ok": False, "error": "invalid upload name"}
        try:
            target.write_bytes(raw)
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not save upload: {exc}"}
        relative = str(target)
        try:
            relative = str(target.relative_to(HERE.resolve()))
        except Exception as exc:
            note_swallowed(exc)
        return 200, {
            "ok": True,
            "file": {
                "name": original or safe,
                "stored_name": stored_name,
                "path": str(target),
                "relative_path": relative,
                "size": len(raw),
                "mime": mime,
                "kind": self._upload_kind(safe, mime),
            },
        }

    # -- local speech-to-text -------------------------------------------

    def _stt_status(self) -> Dict[str, Any]:
        from grid_core.stt import stt_status

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        return {"ok": True, **stt_status(cfg)}

    def _stt_transcribe(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        from grid_core.stt import SttError, transcribe_audio

        raw_b64 = str(
            body.get("audio_base64") or body.get("audio") or body.get("data") or ""
        ).strip()
        if raw_b64.startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            return 400, {"ok": False, "error": "audio data is required"}
        try:
            raw = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid base64 audio data"}
        if not raw:
            return 400, {"ok": False, "error": "audio is empty"}
        if len(raw) > MAX_STT_AUDIO_BYTES:
            return 413, {
                "ok": False,
                "error": f"audio is too large (max {MAX_STT_AUDIO_BYTES // 1_000_000} MB)",
            }
        mime = str(body.get("mime") or "audio/webm").strip().lower()
        suffix = mimetypes.guess_extension(mime) or ".webm"
        filename = os.path.basename(str(body.get("filename") or "dictation.webm"))
        ext = Path(filename).suffix.lower()
        if ext and re.fullmatch(r"[.][a-z0-9]{1,8}", ext):
            suffix = ext
        language = str(body.get("language") or "").strip()[:20]
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        fd, temp_path = tempfile.mkstemp(prefix="grid-stt-", suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            result = transcribe_audio(temp_path, cfg, language=language or None)
        except SttError as exc:
            text = str(exc)
            code = (
                503
                if ("No local speech" in text or "disabled" in text or "not available" in text)
                else 400
            )
            return code, {"ok": False, "error": text}
        except Exception as exc:
            return 500, {"ok": False, "error": f"transcription failed: {exc}"}
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        return 200, {"ok": True, **result}

    def _memory_info(self) -> Dict[str, Any]:
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        db = getattr(tools, "db", None) if tools is not None else None
        items = []
        if recaller is not None and hasattr(recaller, "profile_entries"):
            try:
                items.extend(recaller.profile_entries())
            except Exception as exc:
                note_swallowed(exc)
        counts = {}
        tombstones = []
        if db is not None:
            try:
                items.extend(db.list_memory_items(limit=200))
                counts = db.memory_counts()
                tombstones = db.list_memory_tombstones(50)
            except Exception as exc:
                note_swallowed(exc)
        model_entries = []
        nudges = []
        if recaller is not None:
            try:
                entries_fn = getattr(recaller, "user_model_entries", None)
                if callable(entries_fn):
                    value = entries_fn()
                    if isinstance(value, (list, tuple)):
                        model_entries = list(value)
            except Exception:
                model_entries = []
            try:
                pending_fn = getattr(recaller, "pending_nudges", None)
                if callable(pending_fn):
                    value = pending_fn()
                    if isinstance(value, (list, tuple)):
                        nudges = list(value)
            except Exception:
                nudges = []
        return {
            "ok": True,
            "items": items,
            "counts": counts,
            "tombstones": tombstones,
            "user_model": model_entries,
            "nudges": nudges,
        }

    def _memory_search(self, query: str, limit: int = 5) -> Dict[str, Any]:
        from grid_core.memory_search import hybrid_search_memory

        tools = getattr(self.runtime, "Tools", None)
        db = getattr(tools, "db", None) if tools is not None else None
        if db is None:
            return {"ok": False, "error": "memory store is unavailable", "results": []}
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        results = hybrid_search_memory(db, query, cfg, limit=limit)
        return {"ok": True, "query": query, "results": results}

    def _memory_forget(self, body: Dict[str, Any]):
        layer = str(body.get("layer") or "").strip().lower()
        item_id = str(body.get("item_id") or "").strip()
        fact = str(body.get("fact") or "").strip()
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        db = getattr(tools, "db", None) if tools is not None else None
        if layer == "profile":
            if recaller is None:
                return 500, {"ok": False, "error": "profile memory is unavailable"}
            if not fact and item_id:
                for entry in recaller.profile_entries():
                    if entry.get("item_id") == item_id:
                        fact = entry.get("text") or ""
                        break
            if not fact:
                return 400, {"ok": False, "error": "fact or item_id is required"}
            message = recaller.forget(fact)
            return 200, {"ok": True, "message": message, "layer": "profile"}
        if db is None:
            return 500, {"ok": False, "error": "memory store is unavailable"}
        removed = db.forget_memory_item(layer, item_id, reason="forgotten by user", text=fact)
        if not removed:
            return 404, {"ok": False, "error": "memory item not found"}
        return 200, {"ok": True, "removed": removed}

    def _memory_update(self, body: Dict[str, Any]):
        layer = str(body.get("layer") or "").strip().lower()
        item_id = str(body.get("item_id") or "").strip()
        text = str(body.get("text") or "").strip()
        tools = getattr(self.runtime, "Tools", None)
        db = getattr(tools, "db", None) if tools is not None else None
        if db is None:
            return 500, {"ok": False, "error": "memory store is unavailable"}
        if layer != "atom":
            return 400, {"ok": False, "error": "only atom memory supports in-place editing"}
        if not item_id.isdigit() or not text:
            return 400, {"ok": False, "error": "item_id and text are required"}
        if not db.update_memory_atom(int(item_id), text):
            return 404, {"ok": False, "error": "atom not found or blocked by a tombstone"}
        return 200, {"ok": True, "layer": "atom", "item_id": item_id, "text": text}
