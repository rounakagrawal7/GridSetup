"""Evidence-bound REA graph, noise governor and retest ledger.

Every passive REA teardown produces ``evidence_graph.json`` beside the report.
Findings are only valid if they link to concrete artifacts with SHA-256 hashes,
the authorization scope rule and the exploration steps that discovered them.
The graph also provides asset and exploration views, retests, and a per-target
noise budget for passive request volume.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from grid_core.audit import redact_text


GRAPH_FILE = "evidence_graph.json"
FINDINGS_FILE = "evidence_findings.json"
DEFAULT_BUDGET = {
    "max_requests": 40,
    "max_assets": 200,
    "max_findings": 100,
    "max_seconds": 180.0,
    "min_interval_seconds": 0.0,
}
RETEST_STATUSES = {"resolved", "still_present", "inconclusive", "changed", "passed", "failed"}


class EvidenceError(ValueError):
    """Raised for invalid evidence graph/retest operations."""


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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _slug(value: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-")
    return (text[:80] or "item").lower()


class NoiseGovernor:
    """Passive request/asset/finding/time budget for one REA teardown."""

    def __init__(self, config: Optional[Dict[str, Any]] = None, *, clock: Optional[Any] = None):
        cfg = config if isinstance(config, dict) else {}
        raw = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
        merged = dict(DEFAULT_BUDGET)
        for key in DEFAULT_BUDGET:
            if key in cfg and key not in raw:
                merged[key] = cfg[key]
            if key in raw:
                merged[key] = raw[key]
        self.max_requests = max(1, int(merged.get("max_requests") or 40))
        self.max_assets = max(1, int(merged.get("max_assets") or 200))
        self.max_findings = max(1, int(merged.get("max_findings") or 100))
        self.max_seconds = max(1.0, float(merged.get("max_seconds") or 180.0))
        self.min_interval_seconds = max(0.0, float(merged.get("min_interval_seconds") or 0.0))
        self.clock = clock or time.time
        self.started_at = self.clock()
        self.requests = 0
        self.blocked_requests = 0
        self.assets = 0
        self.findings = 0
        self.stop_reason = ""
        self._last_request_at = 0.0
        self._blocked_log: List[str] = []

    def elapsed(self) -> float:
        return max(0.0, self.clock() - self.started_at)

    def can_request(self, url: str = "") -> Tuple[bool, str]:
        if self.stop_reason:
            return False, self.stop_reason
        if self.elapsed() >= self.max_seconds:
            self.stop_reason = f"time budget reached ({self.max_seconds:g}s)"
            return False, self.stop_reason
        if self.requests >= self.max_requests:
            self.stop_reason = f"request budget reached ({self.max_requests})"
            return False, self.stop_reason
        if self.min_interval_seconds > 0 and self._last_request_at:
            wait = self.min_interval_seconds - (self.clock() - self._last_request_at)
            if wait > 0:
                self.recommended_wait = wait
        return True, ""

    def record_blocked(self, url: str, reason: str) -> None:
        self.blocked_requests += 1
        if reason and not self.stop_reason:
            self.stop_reason = reason
        if len(self._blocked_log) < 20:
            self._blocked_log.append(f"{url}: {reason}")

    def record_request(self, url: str, status: int = 0, ok: bool = True) -> None:
        self.requests += 1
        self._last_request_at = self.clock()

    def record_counts(self, *, assets: Optional[int] = None, findings: Optional[int] = None) -> None:
        if assets is not None:
            self.assets = max(0, int(assets))
        if findings is not None:
            self.findings = max(0, int(findings))

    def record_stop(self, reason: str) -> None:
        if reason and not self.stop_reason:
            self.stop_reason = reason

    def remaining(self) -> Dict[str, Any]:
        return {
            "requests": max(0, self.max_requests - self.requests),
            "seconds": round(max(0.0, self.max_seconds - self.elapsed()), 2),
            "assets": max(0, self.max_assets - self.assets),
            "findings": max(0, self.max_findings - self.findings),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_requests": self.max_requests,
            "max_assets": self.max_assets,
            "max_findings": self.max_findings,
            "max_seconds": self.max_seconds,
            "min_interval_seconds": self.min_interval_seconds,
            "requests": self.requests,
            "blocked_requests": self.blocked_requests,
            "assets": self.assets,
            "findings": self.findings,
            "elapsed_seconds": round(self.elapsed(), 3),
            "remaining": self.remaining(),
            "stop_reason": self.stop_reason,
            "blocked_log": list(self._blocked_log),
        }


class EvidenceGraph:
    """Simple node/edge evidence graph persisted as JSON."""

    def __init__(self, target: str = "", host: str = ""):
        self.target = target
        self.host = host
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Dict[str, Any]] = []
        self._edge_keys: set = set()
        self.meta: Dict[str, Any] = {"version": 1, "created_at": _now_iso()}
        self.base_dir = ""

    def add_node(self, node_id: str, kind: str, label: str = "", **props: Any) -> Dict[str, Any]:
        node_id = str(node_id or "").strip()
        if not node_id:
            raise EvidenceError("node id is required")
        existing = self.nodes.get(node_id)
        if existing is not None and existing.get("kind") != kind:
            raise EvidenceError(f"node id collision: {node_id}")
        node = existing or {"id": node_id, "kind": kind, "label": label or node_id}
        if label:
            node["label"] = label
        node.update(props)
        self.nodes[node_id] = node
        return node

    def add_edge(
        self,
        source: str,
        target: str,
        relation: str,
        **props: Any,
    ) -> Dict[str, Any]:
        if source not in self.nodes:
            raise EvidenceError(f"edge source node missing: {source}")
        if target not in self.nodes:
            raise EvidenceError(f"edge target node missing: {target}")
        key = (source, target, relation)
        if key in self._edge_keys:
            for edge in self.edges:
                if (edge["source"], edge["target"], edge["relation"]) == key:
                    edge.update(props)
                    return edge
        edge = {
            "source": source,
            "target": target,
            "relation": relation,
            **props,
        }
        self.edges.append(edge)
        self._edge_keys.add(key)
        return edge

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "target": self.target,
            "host": self.host,
            "meta": dict(self.meta),
            "nodes": list(self.nodes.values()),
            "edges": list(self.edges),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EvidenceGraph":
        if not isinstance(data, dict):
            raise EvidenceError("evidence graph data must be an object")
        graph = cls(str(data.get("target") or ""), str(data.get("host") or ""))
        graph.meta = dict(data.get("meta") or {"version": 1})
        for node in data.get("nodes") or []:
            if not isinstance(node, dict) or not node.get("id"):
                continue
            graph.add_node(
                str(node["id"]),
                str(node.get("kind") or "unknown"),
                str(node.get("label") or ""),
                **{k: v for k, v in node.items() if k not in ("id", "kind", "label")},
            )
        for edge in data.get("edges") or []:
            if not isinstance(edge, dict):
                continue
            source, target, relation = edge.get("source"), edge.get("target"), edge.get("relation")
            if source in graph.nodes and target in graph.nodes and relation:
                graph.add_edge(
                    str(source),
                    str(target),
                    str(relation),
                    **{k: v for k, v in edge.items() if k not in ("source", "target", "relation")},
                )
        return graph

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        _write_atomic(target, json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n")
        return target

    @classmethod
    def load(cls, path: Path | str) -> "EvidenceGraph":
        target = Path(path)
        if target.is_dir():
            target = target / GRAPH_FILE
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise EvidenceError(f"evidence graph not readable: {exc}") from exc
        graph = cls.from_dict(data)
        graph.base_dir = str(target.parent.resolve())
        return graph

    def nodes_of_kind(self, kind: str) -> List[Dict[str, Any]]:
        return [node for node in self.nodes.values() if node.get("kind") == kind]

    def edges_for(self, node_id: str, relation: str = "", direction: str = "") -> List[Dict[str, Any]]:
        result = []
        for edge in self.edges:
            if relation and edge.get("relation") != relation:
                continue
            if direction in ("out", "outgoing") and edge.get("source") != node_id:
                continue
            if direction in ("in", "incoming") and edge.get("target") != node_id:
                continue
            if not direction and edge.get("source") != node_id and edge.get("target") != node_id:
                continue
            result.append(edge)
        return result

    def summary(self) -> Dict[str, Any]:
        kinds: Dict[str, int] = {}
        for node in self.nodes.values():
            kind = str(node.get("kind") or "unknown")
            kinds[kind] = kinds.get(kind, 0) + 1
        findings = self.nodes_of_kind("finding")
        bound = 0
        unbound: List[str] = []
        for finding in findings:
            evidence = self.edges_for(finding["id"], "supported_by", "out")
            if any(self.nodes.get(edge["target"], {}).get("kind") == "artifact" for edge in evidence):
                bound += 1
            else:
                unbound.append(finding["id"])
        return {
            "target": self.target,
            "host": self.host,
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "nodes_by_kind": kinds,
            "findings": len(findings),
            "bound_findings": bound,
            "unbound_findings": unbound,
            "retests": len(self.nodes_of_kind("retest")),
            "artifacts": len(self.nodes_of_kind("artifact")),
        }


def _add_artifact(graph: EvidenceGraph, report_dir: Path, relative: str) -> Optional[str]:
    if not relative:
        return None
    candidate = (report_dir / relative).resolve()
    try:
        candidate.relative_to(report_dir.resolve())
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    rel = candidate.relative_to(report_dir.resolve()).as_posix()
    node_id = f"artifact:{rel}"
    if node_id not in graph.nodes:
        graph.add_node(
            node_id,
            "artifact",
            label=rel,
            path=rel,
            sha256=sha256_file(candidate),
            bytes=candidate.stat().st_size,
        )
    return node_id


def build_evidence_graph(
    teardown: Any,
    manifest: Dict[str, Any],
    report_dir: Path | str,
    *,
    governor: Optional[NoiseGovernor] = None,
) -> Tuple[EvidenceGraph, List[Dict[str, Any]]]:
    """Create a verified evidence graph + redacted findings manifest."""
    report = Path(report_dir).expanduser().resolve()
    report.mkdir(parents=True, exist_ok=True)
    target = getattr(teardown, "target", None)
    target_url = str(getattr(target, "url", "") or manifest.get("target") or "")
    host = str(getattr(target, "host", "") or manifest.get("host") or "")
    graph = EvidenceGraph(target=target_url, host=host)
    graph.meta.update(
        {
            "created_at": _now_iso(),
            "backend": str(getattr(teardown, "backend", "") or manifest.get("backend") or ""),
            "authorization": str(getattr(teardown, "authorization", "") or manifest.get("authorization") or ""),
        }
    )
    max_assets = governor.max_assets if governor is not None else 200
    max_findings = governor.max_findings if governor is not None else 100

    # Core nodes and scope rule.
    graph.add_node("target", "target", label=host or target_url, url=target_url, host=host)
    graph.add_node(
        "scope:rule",
        "scope_rule",
        label="Authorization scope",
        rule=str(getattr(teardown, "authorization", "") or manifest.get("authorization") or ""),
        target=target_url,
        passive_only=True,
    )
    graph.add_edge("target", "scope:rule", "authorized_by")

    page = getattr(teardown, "page", None)
    final_url = str(getattr(page, "final_url", "") or target_url)
    page_asset = "asset:page:" + _slug(target_url)
    graph.add_node(
        page_asset,
        "asset",
        label=target_url,
        asset_type="page",
        url=target_url,
        final_url=final_url,
        status=int(getattr(page, "status", 0) or 0),
        title=str(getattr(page, "title", "") or ""),
    )
    graph.add_edge("target", page_asset, "has_asset")
    for rel in ("page.html", "headers.json"):
        artifact = _add_artifact(graph, report, rel)
        if artifact:
            graph.add_edge(page_asset, artifact, "observed_in")
            graph.add_edge(artifact, page_asset, "evidence_for")
    if "rea.json" in manifest or (report / "rea.json").is_file():
        artifact = _add_artifact(graph, report, "rea.json")
        if artifact:
            graph.add_edge("target", artifact, "has_artifact")
    if getattr(teardown, "screenshot_path", ""):
        artifact = _add_artifact(graph, report, "screenshot.png")
        if artifact:
            graph.add_edge(page_asset, artifact, "observed_in")

    # Exploration steps (ordered) and request nodes.
    backend = str(getattr(teardown, "backend", "") or manifest.get("backend") or "native")
    steps = [
        ("authorize", f"Authorized target ({graph.meta.get('authorization') or 'scope'})", ["scope:rule"]),
        ("fetch", f"Fetched {final_url} ({getattr(page, 'status', 0) or 'unknown'})", ["page.html", "headers.json"]),
        ("scripts", f"Analyzed {len(getattr(page, 'scripts', []) or [])} script references", ["page.html"]),
        ("endpoints", f"Extracted {len(getattr(teardown, 'endpoints', []) or [])} endpoint candidates", ["page.html"]),
        ("headers", f"Checked {len(getattr(teardown, 'missing_headers', []) or [])} missing security headers", ["headers.json"]),
        ("graph", "Built evidence-bound findings graph", [FINDINGS_FILE]),
    ]
    step_ids = {}
    for index, (key, detail, artifacts) in enumerate(steps, start=1):
        step_id = f"exploration:{key}"
        step_ids[key] = step_id
        graph.add_node(
            step_id,
            "exploration",
            label=detail,
            order=index,
            step=key,
            detail=detail,
            backend=backend,
            used_artifacts=list(artifacts),
        )
        graph.add_edge("target", step_id, "explored_by")
        graph.add_edge(step_id, "scope:rule", "within_scope")
    # Link artifacts to the fetch step.
    for rel in ("page.html", "headers.json"):
        artifact = f"artifact:{rel}"
        if artifact in graph.nodes:
            graph.add_edge(step_ids["fetch"], artifact, "used_artifact")
    if "artifact:rea.json" in graph.nodes:
        graph.add_edge(step_ids["fetch"], "artifact:rea.json", "used_artifact")
    if "artifact:screenshot.png" in graph.nodes:
        graph.add_edge(step_ids["fetch"], "artifact:screenshot.png", "used_artifact")

    request_id = "request:page"
    request_artifact = "artifact:headers.json" if "artifact:headers.json" in graph.nodes else ""
    graph.add_node(
        request_id,
        "request",
        label=f"GET {final_url}",
        method="GET",
        url=final_url,
        status=int(getattr(page, "status", 0) or 0),
        asset=page_asset,
        passive=True,
    )
    graph.add_edge(step_ids["fetch"], request_id, "issued_request")
    graph.add_edge(request_id, page_asset, "observed_asset")
    if request_artifact:
        graph.add_edge(request_id, request_artifact, "observed_in")

    # Assets: scripts, endpoints, third parties, forms and network resources.
    asset_ids: List[str] = [page_asset]

    def _add_asset(kind: str, key: str, label: str, parent: str, relation: str, artifact_rel: str = "page.html", **props: Any) -> Optional[str]:
        if len(asset_ids) >= max_assets:
            return None
        asset_id = f"asset:{kind}:{_slug(key)}"
        graph.add_node(asset_id, "asset", label=label, asset_type=kind, **props)
        if asset_id not in asset_ids:
            asset_ids.append(asset_id)
            graph.add_edge(parent, asset_id, relation)
            artifact = _add_artifact(graph, report, artifact_rel)
            if artifact:
                graph.add_edge(asset_id, artifact, "observed_in")
        return asset_id

    for url in getattr(page, "scripts", []) or []:
        _add_asset("script", url, str(url), page_asset, "loads", url=str(url))
    for url in getattr(teardown, "endpoints", []) or []:
        _add_asset("endpoint", url, str(url), page_asset, "references", url=str(url))
    for hostname in getattr(teardown, "third_party", []) or []:
        _add_asset(
            "third_party",
            hostname,
            str(hostname),
            page_asset,
            "connects_to",
            url=f"https://{hostname}",
        )
    for form_index, form in enumerate(getattr(page, "forms", []) or [], start=1):
        action = str((form or {}).get("action") or "")
        method = str((form or {}).get("method") or "GET")
        _add_asset(
            "form",
            f"{method}-{action}-{form_index}",
            f"{method} {action}",
            page_asset,
            "contains_form",
            action=action,
            method=method,
            inputs=str((form or {}).get("inputs") or ""),
        )
    network = getattr(teardown, "network", []) or []
    for index, entry in enumerate(network[:100], start=1):
        if len(asset_ids) >= max_assets:
            break
        req_id = f"request:network:{index}"
        url = str(getattr(entry, "url", "") or "")
        method = str(getattr(entry, "method", "") or "GET")
        res_asset = _add_asset(
            "resource",
            f"{method}-{url}",
            url,
            page_asset,
            "requested",
            artifact_rel="network.json",
            url=url,
            resource_type=str(getattr(entry, "resource_type", "") or ""),
        )
        graph.add_node(
            req_id,
            "request",
            label=f"{method} {url}",
            method=method,
            url=url,
            status=int(getattr(entry, "status", 0) or 0),
            resource_type=str(getattr(entry, "resource_type", "") or ""),
            failure=str(getattr(entry, "failure", "") or ""),
            passive=True,
        )
        graph.add_edge(step_ids["fetch"], req_id, "observed_request")
        if res_asset:
            graph.add_edge(req_id, res_asset, "observed_asset")
        artifact = _add_artifact(graph, report, "network.json")
        if artifact:
            graph.add_edge(req_id, artifact, "observed_in")

    # Findings (redacted) + evidence manifest file.
    findings: List[Dict[str, Any]] = []
    missing_headers = list(getattr(teardown, "missing_headers", []) or [])
    for header in missing_headers:
        if len(findings) >= max_findings:
            break
        severity = "medium" if header in ("content-security-policy", "strict-transport-security") else "low"
        findings.append(
            {
                "id": f"finding:missing-header:{_slug(header)}",
                "category": "missing_security_header",
                "severity": severity,
                "title": f"Missing security header: {header}",
                "detail": f"The observed response for {final_url} did not include the {header} header.",
                "asset": page_asset,
                "evidence_artifact": "headers.json",
                "step": step_ids["headers"],
                "raw_evidence": "header absent in headers.json",
            }
        )
    secrets = list(getattr(teardown, "secrets", []) or [])
    for index, item in enumerate(secrets, start=1):
        if len(findings) >= max_findings:
            break
        redacted = redact_text(str(item))
        findings.append(
            {
                "id": f"finding:potential-secret:{index}",
                "category": "potential_secret",
                "severity": "medium",
                "title": f"Potential secret pattern detected: {redacted.split(':', 1)[0]}",
                "detail": f"Redacted pattern match in downloaded public scripts: {redacted}",
                "asset": page_asset,
                "evidence_artifact": FINDINGS_FILE,
                "step": step_ids["scripts"],
                "raw_evidence": redacted,
            }
        )
    if getattr(page, "error", ""):
        if len(findings) < max_findings:
            findings.append(
                {
                    "id": "finding:fetch-error",
                    "category": "fetch_error",
                    "severity": "info",
                    "title": "Page fetch failed",
                    "detail": redact_text(str(getattr(page, "error", "")))[:300],
                    "asset": page_asset,
                    "evidence_artifact": "headers.json",
                    "step": step_ids["fetch"],
                }
            )
    findings_doc = {
        "version": 1,
        "target": target_url,
        "host": host,
        "generated_at": _now_iso(),
        "findings": [
            {key: value for key, value in item.items() if key not in ("asset", "step")}
            for item in findings
        ],
    }
    _write_atomic(
        report / FINDINGS_FILE,
        json.dumps(findings_doc, indent=2, ensure_ascii=False) + "\n",
    )
    _add_artifact(graph, report, FINDINGS_FILE)

    for item in findings:
        finding_id = item["id"]
        graph.add_node(
            finding_id,
            "finding",
            label=item["title"],
            category=item["category"],
            severity=item["severity"],
            detail=redact_text(item.get("detail") or ""),
            asset=item.get("asset") or page_asset,
        )
        graph.add_edge(finding_id, page_asset, "about")
        graph.add_edge(finding_id, "scope:rule", "authorized_by")
        if item.get("step") in graph.nodes:
            graph.add_edge(finding_id, item["step"], "discovered_in")
        artifact = _add_artifact(graph, report, str(item.get("evidence_artifact") or FINDINGS_FILE))
        if artifact:
            graph.add_edge(finding_id, artifact, "supported_by")
            graph.add_edge(artifact, finding_id, "evidence_for")
        graph.add_edge(step_ids["headers" if item["category"] == "missing_security_header" else "scripts" if item["category"] == "potential_secret" else "fetch"], finding_id, "produced_finding")

    if "artifact:page.html" in graph.nodes:
        graph.add_edge(step_ids["scripts"], "artifact:page.html", "used_artifact")
        graph.add_edge(step_ids["endpoints"], "artifact:page.html", "used_artifact")
    if "artifact:headers.json" in graph.nodes:
        graph.add_edge(step_ids["headers"], "artifact:headers.json", "used_artifact")
    graph.add_edge(step_ids["endpoints"], "scope:rule", "within_scope")
    if governor is not None:
        governor.record_counts(assets=len(asset_ids), findings=len(findings))
        graph.meta["noise_budget"] = governor.to_dict()
        if len(asset_ids) >= max_assets:
            graph.meta["assets_truncated"] = True
        if len(findings) >= max_findings:
            graph.meta["findings_truncated"] = True
    return graph, [
        {
            "id": item["id"],
            "category": item["category"],
            "severity": item["severity"],
            "title": item["title"],
            "evidence": item.get("evidence_artifact") or FINDINGS_FILE,
        }
        for item in findings
    ]


def verify_evidence_graph(
    graph_or_path: Any,
    report_dir: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Verify every finding is supported by existing, unmodified evidence files."""
    report = Path(report_dir).expanduser().resolve() if report_dir else None
    if isinstance(graph_or_path, EvidenceGraph):
        graph = graph_or_path
    else:
        path = Path(graph_or_path).expanduser()
        if path.is_dir():
            report = report or path.resolve()
            path = path / GRAPH_FILE
        graph = EvidenceGraph.load(path)
        report = report or path.parent.resolve()
    errors: List[str] = []
    bound = 0
    unbound: List[str] = []
    verified_artifacts: Dict[str, bool] = {}
    if report is None:
        errors.append("report directory is required to verify artifact hashes")
    for finding in graph.nodes_of_kind("finding"):
        fid = finding["id"]
        edges = graph.edges_for(fid, "supported_by", "out")
        artifact_targets = [
            edge["target"]
            for edge in edges
            if graph.nodes.get(edge["target"], {}).get("kind") == "artifact"
        ]
        if not artifact_targets:
            unbound.append(fid)
            errors.append(f"{fid}: no supporting artifact")
            continue
        ok = False
        for artifact_id in artifact_targets:
            if report is None:
                continue
            artifact = graph.nodes.get(artifact_id) or {}
            rel = str(artifact.get("path") or "")
            candidate = (report / rel).resolve()
            try:
                candidate.relative_to(report)
            except ValueError:
                errors.append(f"{fid}: artifact path escapes report directory: {rel}")
                continue
            if not candidate.is_file():
                errors.append(f"{fid}: evidence artifact missing: {rel}")
                continue
            actual = sha256_file(candidate)
            if artifact.get("sha256") and actual != artifact.get("sha256"):
                errors.append(f"{fid}: evidence hash mismatch for {rel}")
                continue
            verified_artifacts[artifact_id] = True
            ok = True
        if ok:
            bound += 1
        else:
            unbound.append(fid)
    findings_total = len(graph.nodes_of_kind("finding"))
    return {
        "ok": not errors and len(unbound) == 0,
        "findings": findings_total,
        "bound_findings": bound,
        "unbound_findings": unbound,
        "errors": errors,
        "verified_artifacts": sorted(verified_artifacts.keys()),
        "retests": len(graph.nodes_of_kind("retest")),
    }


def find_report_dir(path: Path | str) -> Path:
    candidate = Path(path).expanduser().resolve()
    if candidate.is_file() and candidate.name == GRAPH_FILE:
        candidate = candidate.parent
    elif candidate.is_file():
        candidate = candidate.parent
    if not (candidate / GRAPH_FILE).is_file():
        raise EvidenceError(f"evidence graph not found under: {candidate}")
    return candidate


def record_retest(
    report_dir: Path | str,
    status: str,
    note: str = "",
    *,
    finding_ids: Optional[List[str]] = None,
    artifacts: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Append a retest node linked to findings and hashed local artifacts."""
    clean_status = str(status or "").strip().lower()
    if clean_status not in RETEST_STATUSES:
        raise EvidenceError(
            f"retest status must be one of: {', '.join(sorted(RETEST_STATUSES))}"
        )
    report = find_report_dir(report_dir)
    graph = EvidenceGraph.load(report)
    findings = graph.nodes_of_kind("finding")
    if finding_ids:
        wanted = {str(item) for item in finding_ids}
        targets = [node for node in findings if node["id"] in wanted]
        if len(targets) != len(wanted):
            missing = sorted(wanted - {node["id"] for node in targets})
            raise EvidenceError(f"unknown finding ids: {', '.join(missing)}")
    else:
        targets = findings
    existing_retests = graph.nodes_of_kind("retest")
    next_index = 1 + max(
        (int(node.get("index") or 0) for node in existing_retests), default=0
    )
    retest_id = f"retest:{next_index}"
    artifact_links: List[Dict[str, Any]] = []
    for raw in artifacts or []:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = report / candidate
        try:
            rel = candidate.resolve().relative_to(report.resolve()).as_posix()
        except ValueError as exc:
            raise EvidenceError(f"retest artifact must be inside the report directory: {raw}") from exc
        artifact = _add_artifact(graph, report, rel)
        if not artifact:
            raise EvidenceError(f"retest artifact not found: {rel}")
        artifact_links.append({"path": rel, "sha256": graph.nodes[artifact]["sha256"]})
    graph.add_node(
        retest_id,
        "retest",
        label=f"Retest #{next_index}: {clean_status}",
        index=next_index,
        status=clean_status,
        note=redact_text(note)[:1000],
        created_at=_now_iso(),
        artifacts=artifact_links,
    )
    for target in targets:
        graph.add_edge(target["id"], retest_id, "retested_by")
        graph.add_edge(retest_id, target["id"], "checked")
        if artifact_links:
            graph.add_edge(retest_id, f"artifact:{artifact_links[0]['path']}", "used_artifact")
    graph.meta.setdefault("retests", []).append(
        {
            "id": retest_id,
            "status": clean_status,
            "note": redact_text(note)[:300],
            "created_at": graph.nodes[retest_id]["created_at"],
            "findings": [target["id"] for target in targets],
        }
    )
    graph.save(report / GRAPH_FILE)
    manifest_path = report / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(manifest, dict):
                manifest.setdefault("retests", []).append(graph.meta["retests"][-1])
                _write_atomic(
                    manifest_path,
                    json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                )
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "ok": True,
        "retest_id": retest_id,
        "status": clean_status,
        "findings": [target["id"] for target in targets],
        "artifacts": artifact_links,
        "graph": str(report / GRAPH_FILE),
    }


def findings_view(graph: EvidenceGraph) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for finding in graph.nodes_of_kind("finding"):
        evidence = [
            {
                "path": graph.nodes[edge["target"]].get("path"),
                "sha256": graph.nodes[edge["target"]].get("sha256"),
            }
            for edge in graph.edges_for(finding["id"], "supported_by", "out")
            if graph.nodes.get(edge["target"], {}).get("kind") == "artifact"
        ]
        scopes = [
            edge["target"]
            for edge in graph.edges_for(finding["id"], "authorized_by", "out")
        ]
        steps = [
            edge["target"]
            for edge in graph.edges_for(finding["id"], "discovered_in", "out")
        ]
        retests = [
            graph.nodes[edge["target"]]
            for edge in graph.edges_for(finding["id"], "retested_by", "out")
            if edge["target"] in graph.nodes
        ]
        about = [
            edge["target"]
            for edge in graph.edges_for(finding["id"], "about", "out")
        ]
        rows.append(
            {
                "id": finding["id"],
                "title": finding.get("label"),
                "category": finding.get("category"),
                "severity": finding.get("severity"),
                "detail": finding.get("detail"),
                "about": about,
                "evidence": evidence,
                "scope_rules": scopes,
                "exploration": steps,
                "retests": [
                    {
                        "id": item.get("id"),
                        "status": item.get("status"),
                        "note": item.get("note"),
                        "created_at": item.get("created_at"),
                    }
                    for item in retests
                ],
            }
        )
    return rows


def assets_view(graph: EvidenceGraph) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for asset in graph.nodes_of_kind("asset"):
        findings = [
            edge["source"]
            for edge in graph.edges_for(asset["id"], direction="in")
            if graph.nodes.get(edge["source"], {}).get("kind") == "finding"
            and edge.get("relation") in ("about", "evidence_for")
        ]
        # Also findings connected about page asset via edges from finding -> asset.
        findings = sorted(set(findings))
        observed = [
            graph.nodes[edge["target"]].get("path")
            for edge in graph.edges_for(asset["id"], "observed_in", "out")
            if edge.get("target") in graph.nodes
        ]
        related = [
            {
                "relation": edge.get("relation"),
                "target": edge.get("target"),
            }
            for edge in graph.edges_for(asset["id"], direction="out")
            if graph.nodes.get(edge.get("target"), {}).get("kind") == "asset"
        ]
        rows.append(
            {
                "id": asset["id"],
                "type": asset.get("asset_type") or "asset",
                "label": asset.get("label"),
                "url": asset.get("url") or asset.get("final_url") or asset.get("action") or "",
                "status": asset.get("status"),
                "evidence": [item for item in observed if item],
                "findings": findings,
                "related": related,
            }
        )
    return rows


def exploration_view(graph: EvidenceGraph) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for step in sorted(
        graph.nodes_of_kind("exploration"), key=lambda node: int(node.get("order") or 0)
    ):
        artifacts = [
            graph.nodes[edge["target"]].get("path")
            for edge in graph.edges_for(step["id"], "used_artifact", "out")
            if edge.get("target") in graph.nodes
        ]
        requests = [
            graph.nodes[edge["target"]]
            for edge in graph.edges_for(step["id"], direction="out")
            if graph.nodes.get(edge.get("target"), {}).get("kind") == "request"
        ]
        produced = [
            edge["source"]
            for edge in graph.edges_for(step["id"], direction="in")
            if edge.get("relation") == "produced_finding"
        ]
        rows.append(
            {
                "id": step["id"],
                "order": step.get("order"),
                "label": step.get("label"),
                "detail": step.get("detail"),
                "backend": step.get("backend"),
                "artifacts": [item for item in artifacts if item],
                "requests": [
                    {
                        "method": req.get("method"),
                        "url": req.get("url"),
                        "status": req.get("status"),
                    }
                    for req in requests
                ],
                "findings": sorted(set(produced)),
            }
        )
    return rows


def summary_text(graph: EvidenceGraph, verification: Optional[Dict[str, Any]] = None) -> str:
    summary = graph.summary()
    verify = verification or verify_evidence_graph(
        graph, getattr(graph, "base_dir", "") or None
    )
    lines = [
        f"REA evidence graph - {summary.get('host') or summary.get('target')}",
        f"  nodes: {summary['nodes']} | edges: {summary['edges']} | artifacts: {summary['artifacts']}",
        f"  findings: {summary['findings']} (bound: {summary['bound_findings']}, unbound: {len(summary['unbound_findings'])})",
        f"  retests: {summary['retests']} | verified: {'OK' if verify.get('ok') else 'FAILED'}",
    ]
    for error in verify.get("errors") or []:
        lines.append(f"  error: {error}")
    if summary.get("nodes_by_kind"):
        lines.append(
            "  kinds: "
            + ", ".join(f"{kind}={count}" for kind, count in sorted(summary["nodes_by_kind"].items()))
        )
    return "\n".join(lines)


def findings_text(graph: EvidenceGraph) -> str:
    rows = findings_view(graph)
    if not rows:
        return "No findings recorded in this evidence graph."
    lines = [f"Findings ({len(rows)}):"]
    for row in rows:
        lines.append(
            f"- {row['id']} [{row.get('severity')}] {row.get('category')}: {row.get('title')}"
        )
        for evidence in row.get("evidence") or []:
            lines.append(
                f"    evidence: {evidence.get('path')} sha256={str(evidence.get('sha256') or '')[:16]}..."
            )
        lines.append(f"    about: {', '.join(row.get('about') or []) or '(none)'}")
        lines.append(
            f"    scope: {', '.join(row.get('scope_rules') or []) or '(none)'} "
            f"| exploration: {', '.join(row.get('exploration') or []) or '(none)'}"
        )
        if row.get("retests"):
            lines.append(
                "    retests: "
                + ", ".join(
                    f"{item.get('id')}={item.get('status')}" for item in row["retests"]
                )
            )
    return "\n".join(lines)


def assets_text(graph: EvidenceGraph) -> str:
    rows = assets_view(graph)
    lines = [f"Assets ({len(rows)}):"]
    for row in rows:
        lines.append(
            f"- {row['id']} [{row['type']}] {row.get('label') or row.get('url')}"
            f"{' status=' + str(row['status']) if row.get('status') else ''}"
        )
        if row.get("evidence"):
            lines.append("    evidence: " + ", ".join(row["evidence"]))
        if row.get("findings"):
            lines.append("    findings: " + ", ".join(row["findings"]))
    return "\n".join(lines)


def exploration_text(graph: EvidenceGraph) -> str:
    rows = exploration_view(graph)
    if not rows:
        return "No exploration steps recorded."
    lines = [f"Exploration ({len(rows)} steps):"]
    for row in rows:
        lines.append(f"{row['order']}. {row['id']}: {row['label'] or row['detail']}")
        if row.get("artifacts"):
            lines.append("   artifacts: " + ", ".join(row["artifacts"]))
        if row.get("requests"):
            lines.append(
                "   requests: "
                + ", ".join(
                    f"{req.get('method')} {req.get('url')} [{req.get('status')}]"
                    for req in row["requests"]
                )
            )
        if row.get("findings"):
            lines.append("   findings: " + ", ".join(row["findings"]))
    return "\n".join(lines)
