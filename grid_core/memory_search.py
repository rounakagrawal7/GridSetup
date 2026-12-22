"""Hybrid memory recall: keyword/FTS-style scoring plus embeddings.

The embedding provider is pluggable. ``hash`` is a zero-dependency deterministic
fallback used offline and in tests; ``ollama`` and ``openai`` use local/remote
embedding endpoints. Keyword recall remains the safety net for exact terms,
IDs, dates and file paths.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import hashlib
import math
import re
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

try:
    import requests as _requests
except ImportError:  # pragma: no cover
    _requests = None

DEFAULT_SEMANTIC: Dict[str, Any] = {
    "enabled": True,
    "provider": "auto",
    "model": "nomic-embed-text",
    "base_url": "http://localhost:11434",
    "api_key_config": "openai_api_key",
    "dimensions": 256,
    "fallback": "hash",
    "keyword_weight": 0.45,
    "semantic_weight": 0.55,
    "top_k": 5,
}

_LAST_FAILURE = {"time": 0.0, "provider": ""}


def semantic_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    memory = (config or {}).get("memory") or {}
    semantic = memory.get("semantic") if isinstance(memory, dict) else {}
    policy = dict(DEFAULT_SEMANTIC)
    if isinstance(semantic, dict):
        policy.update(semantic)
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["provider"] = str(policy.get("provider") or "auto").strip().lower()
    policy["fallback"] = str(policy.get("fallback") or "hash").strip().lower()
    policy["model"] = str(policy.get("model") or "nomic-embed-text")
    policy["base_url"] = str(policy.get("base_url") or "http://localhost:11434").rstrip("/")
    policy["dimensions"] = max(8, int(policy.get("dimensions") or 256))
    try:
        policy["keyword_weight"] = float(policy.get("keyword_weight", 0.45))
        policy["semantic_weight"] = float(policy.get("semantic_weight", 0.55))
    except (TypeError, ValueError):
        policy["keyword_weight"] = 0.45
        policy["semantic_weight"] = 0.55
    try:
        policy["top_k"] = max(1, int(policy.get("top_k") or 5))
    except (TypeError, ValueError):
        policy["top_k"] = 5
    return policy


def embedding_model(config: Optional[Dict[str, Any]] = None) -> str:
    policy = semantic_policy(config)
    provider = policy["provider"]
    if provider == "hash":
        return f"hash-{policy['dimensions']}"
    if provider == "auto":
        return policy["model"] if policy["model"] else f"hash-{policy['dimensions']}"
    return policy["model"]


def _hash_embedding(text: str, dimensions: int = 256) -> List[float]:
    vector = [0.0] * dimensions
    tokens = re.findall(r"[a-z0-9_]{2,}", str(text or "").lower())
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        return vector
    return [value / norm for value in vector]


def _ollama_embedding(text: str, policy: Dict[str, Any]) -> List[float]:
    if _requests is None:
        raise RuntimeError("requests is required for Ollama embeddings")
    response = _requests.post(
        f"{policy['base_url']}/api/embeddings",
        json={"model": policy["model"], "prompt": text},
        timeout=8,
    )
    response.raise_for_status()
    data = response.json()
    vector = data.get("embedding") or data.get("embeddings", [[]])[0]
    if not vector:
        raise RuntimeError("Ollama returned no embedding")
    return [float(value) for value in vector]


def _openai_embedding(
    text: str,
    policy: Dict[str, Any],
    config: Optional[Dict[str, Any]],
) -> List[float]:
    if _requests is None:
        raise RuntimeError("requests is required for OpenAI embeddings")
    cfg = config or {}
    api_key = cfg.get(policy.get("api_key_config") or "openai_api_key") or ""
    if not api_key:
        raise RuntimeError("embedding API key is not configured")
    base_url = str(
        policy.get("base_url") or cfg.get("base_url") or "https://api.openai.com/v1"
    ).rstrip("/")
    if base_url.startswith("http://localhost:11434"):
        base_url = "https://api.openai.com/v1"
    response = _requests.post(
        f"{base_url}/embeddings",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": policy["model"], "input": text},
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    vector = (data.get("data") or [{}])[0].get("embedding")
    if not vector:
        raise RuntimeError("embeddings endpoint returned no vector")
    return [float(value) for value in vector]


def embed_text_with_model(
    text: str,
    config: Optional[Dict[str, Any]] = None,
) -> tuple[Optional[List[float]], str]:
    policy = semantic_policy(config)
    provider = policy["provider"]
    if not policy["enabled"] and provider not in ("hash",):
        return None, ""
    if provider == "hash":
        return _hash_embedding(text, policy["dimensions"]), f"hash-{policy['dimensions']}"
    candidates = ["ollama", "openai"] if provider == "auto" else [provider]
    for candidate in candidates:
        if candidate == "ollama" and not policy["model"]:
            continue
        if candidate == "openai" and not (
            (config or {}).get(policy.get("api_key_config") or "openai_api_key")
        ):
            continue
        last = _LAST_FAILURE
        if last["provider"] == candidate and time.time() - last["time"] < 60:
            continue
        try:
            if candidate == "ollama":
                return _ollama_embedding(text, policy), policy["model"]
            if candidate == "openai":
                return _openai_embedding(text, policy, config), policy["model"]
        except Exception:
            _LAST_FAILURE["provider"] = candidate
            _LAST_FAILURE["time"] = time.time()
    if policy["fallback"] == "hash":
        return _hash_embedding(text, policy["dimensions"]), f"hash-{policy['dimensions']}"
    return None, ""


def embed_text(
    text: str,
    config: Optional[Dict[str, Any]] = None,
) -> Optional[List[float]]:
    vector, _model = embed_text_with_model(text, config)
    return vector


def cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    a = list(left or [])
    b = list(right or [])
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a <= 0 or norm_b <= 0:
        return 0.0
    return dot / (norm_a * norm_b)


def ensure_embeddings(
    db,
    config: Optional[Dict[str, Any]] = None,
    force: bool = False,
    embedder: Optional[Callable[[str, Optional[Dict[str, Any]]], Optional[List[float]]]] = None,
) -> int:
    """Index active atoms/scenarios/refs whose embedding is missing or stale."""
    if db is None:
        return 0
    policy = semantic_policy(config)
    if not policy["enabled"] and policy["provider"] != "hash":
        return 0
    model = embedding_model(config)
    expected_models = {model}
    if policy["provider"] == "auto":
        expected_models.add(f"hash-{policy['dimensions']}")
    existing = {
        (row["layer"], row["item_id"]): row
        for row in db.list_memory_embeddings()
    }
    indexed = 0
    for item in db.memory_items_for_embedding():
        key = (item["layer"], item["item_id"])
        prior = existing.get(key)
        if (
            not force
            and prior
            and prior.get("content_hash") == item["content_hash"]
            and prior.get("model") in expected_models
        ):
            continue
        try:
            if embedder:
                vector = embedder(item["text"], config)
                actual_model = model
            else:
                vector, actual_model = embed_text_with_model(item["text"], config)
        except Exception:
            vector, actual_model = None, ""
        if vector:
            db.set_memory_embedding(
                item["layer"],
                item["item_id"],
                actual_model or model,
                vector,
                item["content_hash"],
            )
            indexed += 1
    return indexed


def semantic_scores(
    db,
    query: str,
    config: Optional[Dict[str, Any]] = None,
    embedder: Optional[Callable[[str, Optional[Dict[str, Any]]], Optional[List[float]]]] = None,
) -> List[Dict[str, Any]]:
    if db is None:
        return []
    query_vector = embedder(query, config) if embedder else embed_text(query, config)
    if not query_vector:
        return []
    rows = []
    for row in db.list_memory_embeddings():
        score = cosine_similarity(query_vector, row.get("vector") or [])
        rows.append({
            "layer": row["layer"],
            "item_id": row["item_id"],
            "score": score,
        })
    rows.sort(key=lambda item: item["score"], reverse=True)
    return rows


def hybrid_search_memory(
    db,
    query: str,
    config: Optional[Dict[str, Any]] = None,
    limit: Optional[int] = None,
    embedder: Optional[Callable[[str, Optional[Dict[str, Any]]], Optional[List[float]]]] = None,
    ensure_index: bool = True,
    *,
    project: Optional[str] = None,
    now: Optional[float] = None,
) -> List[Dict[str, Any]]:
    if db is None:
        return []
    policy = semantic_policy(config)
    top_k = limit or policy["top_k"]
    if policy["enabled"] and ensure_index:
        try:
            ensure_embeddings(db, config, embedder=embedder)
        except Exception as exc:
            note_swallowed(exc, "memory_search.hybrid_search_memory")
    from grid_core.memory_quality import rank_memory_rows, resolve_project

    scope = resolve_project(config, project)
    keyword_rows = db.search_memory_rows(
        query, max(top_k * 3, 10), project=(scope or None)
    )
    semantic_rows = (
        semantic_scores(db, query, config, embedder=embedder)
        if policy["enabled"]
        else []
    )
    all_items = db.list_memory_items(limit=500)
    active = {
        (item["layer"], item["item_id"]): item
        for item in all_items
        if not (item.get("meta") or {}).get("superseded_by")
    }
    merged: Dict[tuple, Dict[str, Any]] = {}
    for row in keyword_rows:
        key = (row["layer"], row["item_id"])
        item = active.get(key)
        if item is None:
            continue
        entry = merged.setdefault(key, {
            **item,
            "meta": item.get("meta") or row.get("meta") or {},
            "project": (item.get("meta") or row.get("meta") or {}).get("project", ""),
            "keyword_score": 0.0,
            "semantic_score": 0.0,
        })
        entry["keyword_score"] = min(1.0, float(row.get("score") or 0.0) / 2.0)
    for row in semantic_rows:
        if row["score"] <= 0:
            continue
        key = (row["layer"], row["item_id"])
        item = active.get(key)
        if item is None:
            continue
        entry = merged.setdefault(key, {
            **item,
            "meta": item.get("meta") or {},
            "project": (item.get("meta") or {}).get("project", ""),
            "keyword_score": 0.0,
            "semantic_score": 0.0,
        })
        entry["semantic_score"] = max(0.0, min(1.0, float(row["score"])))
    kw_weight = policy["keyword_weight"]
    sem_weight = policy["semantic_weight"]
    for entry in merged.values():
        entry["score"] = (
            kw_weight * entry["keyword_score"]
            + sem_weight * entry["semantic_score"]
        )
    results = rank_memory_rows(
        list(merged.values()),
        config,
        project=scope or project,
        now=now,
    )
    return results[:top_k]


def format_memory_rows(rows: List[Dict[str, Any]]) -> str:
    lines = []
    for row in rows:
        prov = row.get("provenance") or {}
        meta = []
        if prov.get("source_kind"):
            meta.append(str(prov["source_kind"]))
        if prov.get("source_session"):
            meta.append("session " + str(prov["source_session"])[:8])
        if prov.get("turn_start") or prov.get("turn_end"):
            meta.append(f"turns {prov.get('turn_start', 0)}-{prov.get('turn_end', 0)}")
        if prov.get("evidence_ref"):
            meta.append("ref " + str(prov["evidence_ref"]))
        label = f"[{row.get('layer', 'memory')}" + (
            (" · " + " · ".join(meta)) if meta else ""
        ) + "]"
        lines.append(f"- {label} {row.get('text', '')}")
    return "\n".join(lines)


def hybrid_recall(
    db,
    query: str,
    config: Optional[Dict[str, Any]] = None,
    limit: Optional[int] = None,
    embedder: Optional[Callable[[str, Optional[Dict[str, Any]]], Optional[List[float]]]] = None,
    *,
    project: Optional[str] = None,
) -> str:
    rows = hybrid_search_memory(
        db, query, config, limit=limit, embedder=embedder, project=project
    )
    if rows:
        return format_memory_rows(rows)
    if db is None:
        return ""
    try:
        return db.search_memory(
            query, limit or semantic_policy(config)["top_k"], project=project, config=config
        )
    except TypeError:
        return db.search_memory(query, limit or semantic_policy(config)["top_k"])
