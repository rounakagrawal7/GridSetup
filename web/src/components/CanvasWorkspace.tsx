import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  Check,
  Clock,
  Copy,
  Database,
  ExternalLink,
  FileText,
  GitBranch,
  Globe,
  GripVertical,
  Layers,
  Maximize2,
  Pencil,
  Pin,
  Plus,
  RotateCcw,
  Save,
  Search,
  Trash2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import {
  ApiError,
  getCanvas,
  getDnaGenerations,
  getMemory,
  getReaReports,
  getSubagents,
  saveCanvas,
} from "../api";
import type {
  CanvasColor,
  CanvasDocument,
  CanvasNode,
  CanvasNodeType,
  CanvasViewport,
  ChatItem,
  DnaGeneration,
  MemoryItem,
  ReaReportSummary,
  SessionState,
  SubagentRun,
  ThreadSummary,
} from "../types";

const COLORS: CanvasColor[] = ["green", "cyan", "amber", "violet", "rose"];
const MIN_ZOOM = 0.3;
const MAX_ZOOM = 2.2;
const DEFAULT_VIEWPORT: CanvasViewport = { x: 40, y: 40, zoom: 1 };

type PaletteTab = "threads" | "artifacts" | "rea" | "dna" | "subagents" | "refs";
type SaveState = "idle" | "saving" | "saved" | "error";

interface PinItem {
  key: string;
  type: CanvasNodeType;
  title: string;
  subtitle: string;
  text: string;
  ref: string;
  meta: Record<string, unknown>;
  color: CanvasColor;
}

function nodeId(): string {
  return `node-${crypto.randomUUID()}`;
}

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function shortText(value: string, limit = 180): string {
  const text = String(value || "").replace(/\s+/g, " ").trim();
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

function nodeWidth(node: CanvasNode): number {
  return node.w || 260;
}

function nodeHeight(node: CanvasNode): number {
  return node.h || (node.type === "note" ? 180 : 160);
}

function formatWhen(value?: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 16);
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

function cycleColor(color: CanvasColor): CanvasColor {
  const index = COLORS.indexOf(color);
  return COLORS[(index + 1) % COLORS.length];
}

function collectSessionArtifacts(items: ChatItem[]): Array<{ path: string; kind: string }> {
  const seen = new Map<string, { path: string; kind: string }>();
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index];
    if (item.kind === "artifact" && item.path && !seen.has(item.path)) {
      seen.set(item.path, { path: item.path, kind: item.artifactKind || "artifact" });
    } else if (item.kind === "tool" && item.artifacts?.length) {
      for (const path of item.artifacts) {
        if (path && !seen.has(path)) {
          seen.set(path, { path, kind: item.name || "artifact" });
        }
      }
    }
  }
  return Array.from(seen.values());
}

function TypeIcon({ type }: { type: CanvasNodeType }) {
  if (type === "thread") return <Layers size={12} />;
  if (type === "artifact") return <FileText size={12} />;
  if (type === "rea") return <Globe size={12} />;
  if (type === "dna") return <GitBranch size={12} />;
  if (type === "subagent") return <Clock size={12} />;
  if (type === "ref") return <Database size={12} />;
  return <Pencil size={12} />;
}

function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="ghost-btn tiny canvas-copy-btn"
      onClick={async (event) => {
        event.stopPropagation();
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1300);
        } catch {
          // clipboard unavailable
        }
      }}
    >
      {copied ? <Check size={11} /> : <Copy size={11} />} {copied ? "Copied" : label}
    </button>
  );
}

export function CanvasWorkspace({
  session,
  threads,
  onOpenThread,
  onAuthLost,
}: {
  session: SessionState;
  threads: ThreadSummary[];
  onOpenThread: (id: string) => void;
  onAuthLost: () => void;
}) {
  const [nodes, setNodes] = useState<CanvasNode[]>([]);
  const [viewport, setViewport] = useState<CanvasViewport>(DEFAULT_VIEWPORT);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [saveError, setSaveError] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [editText, setEditText] = useState("");
  const [draggingId, setDraggingId] = useState("");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteTab, setPaletteTab] = useState<PaletteTab>("threads");
  const [paletteQuery, setPaletteQuery] = useState("");
  const [paletteLoading, setPaletteLoading] = useState(false);
  const [paletteError, setPaletteError] = useState("");
  const [sourcesLoaded, setSourcesLoaded] = useState(false);
  const [reports, setReports] = useState<ReaReportSummary[]>([]);
  const [generations, setGenerations] = useState<DnaGeneration[]>([]);
  const [runs, setRuns] = useState<SubagentRun[]>([]);
  const [refs, setRefs] = useState<MemoryItem[]>([]);
  const [confirmClear, setConfirmClear] = useState(false);

  const stageRef = useRef<HTMLDivElement>(null);
  const nodesRef = useRef<CanvasNode[]>([]);
  const viewportRef = useRef<CanvasViewport>(DEFAULT_VIEWPORT);
  const saveTimerRef = useRef<number | null>(null);
  const pendingSaveRef = useRef<CanvasDocument | null>(null);
  const dragRef = useRef<{
    id: string;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);
  const panRef = useRef<{
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);
  const bootedRef = useRef(false);

  const sessionArtifacts = useMemo(
    () => collectSessionArtifacts(session.items),
    [session.items],
  );

  const queueSave = useCallback(
    (nextNodes: CanvasNode[], nextViewport: CanvasViewport) => {
      pendingSaveRef.current = {
        version: 1,
        nodes: nextNodes,
        viewport: nextViewport,
      };
      setSaveState("saving");
      setSaveError("");
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      saveTimerRef.current = window.setTimeout(async () => {
        saveTimerRef.current = null;
        const payload = pendingSaveRef.current;
        if (!payload) return;
        pendingSaveRef.current = null;
        try {
          await saveCanvas(payload);
          setSaveState("saved");
          setSaveError("");
        } catch (exc) {
          if (exc instanceof ApiError && exc.status === 401) {
            onAuthLost();
            return;
          }
          setSaveState("error");
          setSaveError(exc instanceof Error ? exc.message : "Could not save canvas.");
        }
      }, 450);
    },
    [onAuthLost],
  );

  const commitNodes = useCallback(
    (next: CanvasNode[], nextViewport?: CanvasViewport) => {
      nodesRef.current = next;
      setNodes(next);
      const view = nextViewport || viewportRef.current;
      queueSave(next, view);
    },
    [queueSave],
  );

  const commitViewport = useCallback(
    (next: CanvasViewport) => {
      viewportRef.current = next;
      setViewport(next);
      queueSave(nodesRef.current, next);
    },
    [queueSave],
  );

  useEffect(() => {
    if (bootedRef.current) return;
    bootedRef.current = true;
    let cancelled = false;
    (async () => {
      try {
        const res = await getCanvas();
        if (cancelled) return;
        const canvas = res.canvas;
        const loadedNodes = canvas.nodes || [];
        const view =
          canvas.viewport &&
          Number.isFinite(canvas.viewport.x) &&
          Number.isFinite(canvas.viewport.y) &&
          Number.isFinite(canvas.viewport.zoom)
            ? canvas.viewport
            : DEFAULT_VIEWPORT;
        nodesRef.current = loadedNodes;
        viewportRef.current = view;
        setNodes(loadedNodes);
        setViewport(view);
        setLoaded(true);
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        if (!cancelled) {
          setLoadError(
            exc instanceof Error ? exc.message : "Could not load workspace canvas.",
          );
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
        saveTimerRef.current = null;
      }
      const pending = pendingSaveRef.current;
      if (pending) {
        pendingSaveRef.current = null;
        void saveCanvas(pending).catch(() => undefined);
      }
    };
    // Load once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Native non-passive wheel listener so ctrl-wheel / trackpad zoom works.
  useEffect(() => {
    const stage = stageRef.current;
    if (!stage || !loaded) return;
    const onWheel = (event: WheelEvent) => {
      if (paletteOpen && (event.target as HTMLElement).closest(".canvas-palette")) {
        return;
      }
      event.preventDefault();
      const rect = stage.getBoundingClientRect();
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      const previous = viewportRef.current;
      const factor = event.deltaY < 0 ? 1.1 : 1 / 1.1;
      const zoom = Number(clamp(previous.zoom * factor, MIN_ZOOM, MAX_ZOOM).toFixed(3));
      const next: CanvasViewport = {
        zoom,
        x: Math.round(mx - (mx - previous.x) * (zoom / previous.zoom)),
        y: Math.round(my - (my - previous.y) * (zoom / previous.zoom)),
      };
      viewportRef.current = next;
      setViewport(next);
      queueSave(nodesRef.current, next);
    };
    stage.addEventListener("wheel", onWheel, { passive: false });
    return () => stage.removeEventListener("wheel", onWheel);
  }, [loaded, paletteOpen, queueSave]);

  async function loadPaletteSources() {
    if (sourcesLoaded || paletteLoading) return;
    setPaletteLoading(true);
    setPaletteError("");
    try {
      const [reportsRes, gensRes, subagentsRes, memoryRes] = await Promise.all([
        getReaReports().catch(() => null),
        getDnaGenerations().catch(() => null),
        getSubagents().catch(() => null),
        getMemory().catch(() => null),
      ]);
      setReports(reportsRes?.reports || []);
      setGenerations(gensRes?.generations || []);
      setRuns(subagentsRes?.runs || []);
      setRefs((memoryRes?.items || []).filter((item) => item.layer === "ref"));
      setSourcesLoaded(true);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setPaletteError(
        exc instanceof Error ? exc.message : "Could not load canvas sources.",
      );
    } finally {
      setPaletteLoading(false);
    }
  }

  function togglePalette() {
    const next = !paletteOpen;
    setPaletteOpen(next);
    if (next) void loadPaletteSources();
  }

  function viewportCenter() {
    const rect = stageRef.current?.getBoundingClientRect();
    const view = viewportRef.current;
    const width = rect?.width || 800;
    const height = rect?.height || 560;
    return {
      x: (width / 2 - view.x) / view.zoom,
      y: (height / 2 - view.y) / view.zoom,
      width,
      height,
    };
  }

  function addNote() {
    const center = viewportCenter();
    const cascade = (nodesRef.current.length % 6) * 26;
    const color = COLORS[nodesRef.current.length % COLORS.length];
    const node: CanvasNode = {
      id: nodeId(),
      type: "note",
      x: Math.round(center.x - 130 + cascade),
      y: Math.round(center.y - 80 + cascade),
      w: 270,
      h: 180,
      title: "New note",
      text: "",
      color,
      ref: "",
      meta: {},
      created_at: Date.now(),
    };
    commitNodes([...nodesRef.current, node]);
    setSelectedId(node.id);
    setEditingId(node.id);
    setEditTitle(node.title);
    setEditText("");
    setPaletteOpen(false);
    stageRef.current?.focus();
  }

  function saveEditing() {
    if (!editingId) return;
    const title = editTitle.trim() || "Untitled note";
    const next = nodesRef.current.map((node) =>
      node.id === editingId ? { ...node, title, text: editText.slice(0, 8000) } : node,
    );
    setEditingId("");
    commitNodes(next);
  }

  function removeNode(id: string) {
    const next = nodesRef.current.filter((node) => node.id !== id);
    if (selectedId === id) setSelectedId("");
    if (editingId === id) setEditingId("");
    commitNodes(next);
  }

  function bringToFront(id: string) {
    const current = nodesRef.current;
    const index = current.findIndex((node) => node.id === id);
    if (index < 0 || index === current.length - 1) return;
    const next = [...current.slice(0, index), ...current.slice(index + 1), current[index]];
    commitNodes(next);
  }

  function focusNode(node: CanvasNode) {
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect) return;
    const view = viewportRef.current;
    const next: CanvasViewport = {
      zoom: view.zoom,
      x: Math.round(rect.width / 2 - (node.x + nodeWidth(node) / 2) * view.zoom),
      y: Math.round(rect.height / 2 - (node.y + nodeHeight(node) / 2) * view.zoom),
    };
    commitViewport(next);
  }

  function pinItem(item: PinItem) {
    const existing = nodesRef.current.find(
      (node) => node.type === item.type && node.ref === item.ref,
    );
    if (existing) {
      setSelectedId(existing.id);
      bringToFront(existing.id);
      focusNode(existing);
      return;
    }
    if (nodesRef.current.length >= 300) {
      setSaveState("error");
      setSaveError("Canvas supports at most 300 cards.");
      return;
    }
    const center = viewportCenter();
    const cascade = (nodesRef.current.length % 6) * 24;
    const width = item.type === "note" ? 270 : 270;
    const height = item.type === "note" ? 180 : 160;
    const node: CanvasNode = {
      id: nodeId(),
      type: item.type,
      x: Math.round(center.x - width / 2 + cascade),
      y: Math.round(center.y - height / 2 + cascade),
      w: width,
      h: height,
      title: item.title.slice(0, 200),
      text: item.text.slice(0, 8000),
      color: item.color,
      ref: item.ref.slice(0, 500),
      meta: item.meta || {},
      created_at: Date.now(),
    };
    commitNodes([...nodesRef.current, node]);
    setSelectedId(node.id);
    stageRef.current?.focus();
  }

  function zoomBy(factor: number) {
    const rect = stageRef.current?.getBoundingClientRect();
    const width = rect?.width || 800;
    const height = rect?.height || 560;
    const previous = viewportRef.current;
    const zoom = Number(clamp(previous.zoom * factor, MIN_ZOOM, MAX_ZOOM).toFixed(3));
    const mx = width / 2;
    const my = height / 2;
    commitViewport({
      zoom,
      x: Math.round(mx - (mx - previous.x) * (zoom / previous.zoom)),
      y: Math.round(my - (my - previous.y) * (zoom / previous.zoom)),
    });
  }

  function fitView() {
    const current = nodesRef.current;
    const rect = stageRef.current?.getBoundingClientRect();
    if (!current.length || !rect) {
      commitViewport({ ...DEFAULT_VIEWPORT });
      return;
    }
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const node of current) {
      minX = Math.min(minX, node.x);
      minY = Math.min(minY, node.y);
      maxX = Math.max(maxX, node.x + nodeWidth(node));
      maxY = Math.max(maxY, node.y + nodeHeight(node));
    }
    const pad = 56;
    const bw = Math.max(160, maxX - minX);
    const bh = Math.max(100, maxY - minY);
    const zoom = Number(
      clamp(
        Math.min((rect.width - pad * 2) / bw, (rect.height - pad * 2) / bh, 1.35),
        MIN_ZOOM,
        1.35,
      ).toFixed(3),
    );
    const next: CanvasViewport = {
      zoom,
      x: Math.round((rect.width - bw * zoom) / 2 - minX * zoom),
      y: Math.round((rect.height - bh * zoom) / 2 - minY * zoom),
    };
    commitViewport(next);
  }

  function clearBoard() {
    setConfirmClear(false);
    setSelectedId("");
    setEditingId("");
    commitNodes([]);
  }

  function handleStagePointerDown(event: React.PointerEvent<HTMLDivElement>) {
    const target = event.target as HTMLElement;
    if (
      target.closest(".canvas-node") ||
      target.closest(".canvas-toolbar") ||
      target.closest(".canvas-palette") ||
      target.closest(".canvas-empty") ||
      target.closest("button")
    ) {
      return;
    }
    if (event.button !== 0 && event.button !== 1) return;
    stageRef.current?.focus();
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    panRef.current = {
      startX: event.clientX,
      startY: event.clientY,
      originX: viewportRef.current.x,
      originY: viewportRef.current.y,
      moved: false,
    };
    setSelectedId("");
    setPaletteOpen(false);
  }

  function handleStagePointerMove(event: React.PointerEvent<HTMLDivElement>) {
    const pan = panRef.current;
    if (!pan) return;
    const dx = event.clientX - pan.startX;
    const dy = event.clientY - pan.startY;
    if (Math.abs(dx) > 2 || Math.abs(dy) > 2) pan.moved = true;
    const next = {
      ...viewportRef.current,
      x: Math.round(pan.originX + dx),
      y: Math.round(pan.originY + dy),
    };
    viewportRef.current = next;
    setViewport(next);
  }

  function handleStagePointerUp(event: React.PointerEvent<HTMLDivElement>) {
    const pan = panRef.current;
    panRef.current = null;
    if (!pan) return;
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // pointer capture already released
    }
    if (pan.moved) queueSave(nodesRef.current, viewportRef.current);
  }

  function handleNodePointerDown(
    event: React.PointerEvent<HTMLElement>,
    node: CanvasNode,
  ) {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (target.closest("button, input, textarea, select, a")) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = {
      id: node.id,
      startX: event.clientX,
      startY: event.clientY,
      originX: node.x,
      originY: node.y,
      moved: false,
    };
    setSelectedId(node.id);
    setDraggingId(node.id);
    stageRef.current?.focus();
  }

  function handleNodePointerMove(event: React.PointerEvent<HTMLElement>) {
    const drag = dragRef.current;
    if (!drag) return;
    event.stopPropagation();
    const dx = (event.clientX - drag.startX) / viewportRef.current.zoom;
    const dy = (event.clientY - drag.startY) / viewportRef.current.zoom;
    if (Math.abs(event.clientX - drag.startX) > 2 || Math.abs(event.clientY - drag.startY) > 2) {
      drag.moved = true;
    }
    const next = nodesRef.current.map((node) =>
      node.id === drag.id
        ? {
            ...node,
            x: Math.round((drag.originX + dx) * 10) / 10,
            y: Math.round((drag.originY + dy) * 10) / 10,
          }
        : node,
    );
    nodesRef.current = next;
    setNodes(next);
  }

  function handleNodePointerUp(event: React.PointerEvent<HTMLElement>) {
    const drag = dragRef.current;
    if (!drag) return;
    dragRef.current = null;
    setDraggingId("");
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // ignore
    }
    if (drag.moved) {
      commitNodes(nodesRef.current);
    } else {
      bringToFront(drag.id);
    }
  }

  function handleStageKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, [contenteditable='true']")) return;
    if (event.key === "Escape") {
      setSelectedId("");
      setEditingId("");
      setPaletteOpen(false);
      return;
    }
    if ((event.key === "Delete" || event.key === "Backspace") && selectedId) {
      event.preventDefault();
      removeNode(selectedId);
    }
  }

  const paletteItems = useMemo<PinItem[]>(() => {
    if (paletteTab === "threads") {
      return threads.map((thread) => ({
        key: thread.id,
        type: "thread",
        title: thread.title || "Untitled briefing",
        subtitle: `${thread.message_count} messages · ${formatWhen(thread.updated_at)}`,
        text: "",
        ref: thread.id,
        meta: {
          message_count: thread.message_count,
          updated_at: thread.updated_at,
        },
        color: "cyan",
      }));
    }
    if (paletteTab === "artifacts") {
      return sessionArtifacts.map((artifact) => ({
        key: artifact.path,
        type: "artifact",
        title: baseName(artifact.path),
        subtitle: `${artifact.kind} · ${artifact.path}`,
        text: artifact.path,
        ref: artifact.path,
        meta: { kind: artifact.kind, path: artifact.path },
        color: "amber",
      }));
    }
    if (paletteTab === "rea") {
      return reports.map((report) => ({
        key: report.id,
        type: "rea",
        title: report.target || report.host || report.id,
        subtitle: `${report.backend || "rea"} · ${formatWhen(report.generated_at)}`,
        text: report.report_path || "",
        ref: report.id,
        meta: {
          target: report.target,
          host: report.host,
          backend: report.backend,
          authorization: report.authorization,
          generated_at: report.generated_at,
          counts: report.counts || {},
          report_path: report.report_path,
          screenshot_path: report.screenshot_path || "",
        },
        color: "violet",
      }));
    }
    if (paletteTab === "dna") {
      return generations.map((row) => ({
        key: `${row.generation}-${row.proposal_id || row.name}`,
        type: "dna",
        title: `${row.name || "skill"} · gen ${row.generation}`,
        subtitle: `${row.kind || "skill"} · tests ${row.tests_ok ? "pass" : "fail"}${
          row.rolled_back ? " · rolled back" : " · active"
        }`,
        text: `${row.kind || "skill"} · Generation ${row.generation} · ${
          row.rolled_back ? "rolled back" : "active"
        } · tests ${row.tests_ok ? "pass" : "fail"}`,
        ref: row.proposal_id || `gen-${row.generation}`,
        meta: {
          generation: row.generation,
          name: row.name,
          kind: row.kind,
          approver: row.approver,
          room_id: row.room_id,
          proposal_id: row.proposal_id,
          rolled_back: Boolean(row.rolled_back),
        },
        color: "green",
      }));
    }
    if (paletteTab === "subagents") {
      return runs.map((run) => ({
        key: run.id,
        type: "subagent",
        title: `${run.role} · ${run.status}`,
        subtitle: shortText(run.task, 100),
        text: shortText(run.result, 700),
        ref: run.id,
        meta: {
          role: run.role,
          status: run.status,
          duration_ms: run.duration_ms,
          created_at: run.created_at,
        },
        color: "amber",
      }));
    }
    return refs.map((ref) => ({
      key: ref.item_id,
      type: "ref",
      title: ref.title || `ref ${ref.item_id}`,
      subtitle: shortText(ref.text, 110),
      text: ref.text || "",
      ref: ref.item_id,
      meta: {
        tool_name: ref.tool_name || "",
        target: ref.target || "",
        ref_path: ref.ref_path || "",
      },
      color: "cyan",
    }));
  }, [paletteTab, threads, sessionArtifacts, reports, generations, runs, refs]);

  const visiblePaletteItems = useMemo(() => {
    const query = paletteQuery.trim().toLowerCase();
    if (!query) return paletteItems;
    return paletteItems.filter((item) =>
      `${item.title} ${item.subtitle} ${item.text}`.toLowerCase().includes(query),
    );
  }, [paletteItems, paletteQuery]);

  const paletteCounts = useMemo(
    () => ({
      threads: threads.length,
      artifacts: sessionArtifacts.length,
      rea: reports.length,
      dna: generations.length,
      subagents: runs.length,
      refs: refs.length,
    }),
    [threads.length, sessionArtifacts.length, reports.length, generations.length, runs.length, refs.length],
  );

  function renderNodeBody(node: CanvasNode) {
    if (node.type === "note") {
      if (editingId === node.id) {
        return (
          <div className="canvas-note-edit">
            <input
              className="text-input"
              value={editTitle}
              placeholder="Note title"
              onChange={(event) => setEditTitle(event.target.value)}
            />
            <textarea
              className="text-area"
              rows={4}
              autoFocus
              placeholder="Write anything — plans, findings, next steps…"
              value={editText}
              onChange={(event) => setEditText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  saveEditing();
                }
                if (event.key === "Escape") {
                  event.stopPropagation();
                  setEditingId("");
                }
              }}
            />
            <div className="canvas-node-actions">
              <button
                type="button"
                className="ghost-btn tiny"
                onClick={() => setEditingId("")}
              >
                Cancel
              </button>
              <button
                type="button"
                className="primary-btn tiny"
                onClick={saveEditing}
              >
                <Check size={11} /> Save note
              </button>
            </div>
          </div>
        );
      }
      return (
        <>
          <div
            className="canvas-node-text"
            onDoubleClick={() => {
              setEditingId(node.id);
              setEditTitle(node.title);
              setEditText(node.text);
            }}
          >
            {node.text || "Double-click to edit this note."}
          </div>
          <div className="canvas-node-actions">
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={() => {
                setEditingId(node.id);
                setEditTitle(node.title);
                setEditText(node.text);
              }}
            >
              <Pencil size={11} /> Edit note
            </button>
          </div>
        </>
      );
    }
    if (node.type === "thread") {
      const count = node.meta?.message_count;
      const when = String(node.meta?.updated_at || "");
      return (
        <>
          <div className="canvas-node-text">
            {count !== undefined ? `${count} messages` : "Saved thread"}
            {when ? ` · ${formatWhen(when)}` : ""}
            {node.ref ? `\n${node.ref}` : ""}
          </div>
          <div className="canvas-node-actions">
            {node.ref ? (
              <button
                type="button"
                className="primary-btn tiny"
                onClick={() => onOpenThread(node.ref)}
              >
                <ExternalLink size={11} /> Open thread
              </button>
            ) : null}
          </div>
        </>
      );
    }
    if (node.type === "artifact") {
      return (
        <>
          <div className="canvas-node-text mono">{node.ref || node.text}</div>
          <div className="canvas-node-actions">
            <CopyButton text={node.ref || node.text} label="Copy path" />
          </div>
        </>
      );
    }
    if (node.type === "rea") {
      const reportPath = String(node.meta?.report_path || node.text || "");
      const counts = node.meta?.counts;
      let countText = "";
      if (counts && typeof counts === "object") {
        countText = Object.entries(counts as Record<string, unknown>)
          .slice(0, 4)
          .map(([key, value]) => `${key}: ${String(value)}`)
          .join(" · ");
      }
      return (
        <>
          <div className="canvas-node-text">
            {countText || "Authorized passive teardown report"}
            {node.meta?.backend ? `\nbackend: ${String(node.meta.backend)}` : ""}
            {node.meta?.generated_at ? ` · ${formatWhen(String(node.meta.generated_at))}` : ""}
          </div>
          <div className="canvas-node-actions">
            {reportPath ? <CopyButton text={reportPath} label="Copy report path" /> : null}
          </div>
        </>
      );
    }
    if (node.type === "dna") {
      return (
        <>
          <div className="canvas-node-text">{node.text}</div>
          <div className="canvas-node-actions">
            {String(node.meta?.proposal_id || "") ? (
              <CopyButton text={String(node.meta.proposal_id)} label="Copy proposal id" />
            ) : null}
          </div>
        </>
      );
    }
    if (node.type === "subagent") {
      const duration = Number(node.meta?.duration_ms || 0);
      return (
        <>
          <div className="canvas-node-subtitle">
            {shortText(String(node.meta?.task || ""), 140)}
          </div>
          {node.text ? <div className="canvas-node-text">{node.text}</div> : null}
          <div className="canvas-node-actions">
            <span className="canvas-node-meta mono">
              {duration ? `${(duration / 1000).toFixed(1)}s · ` : ""}
              {String(node.meta?.created_at || "")}
            </span>
          </div>
        </>
      );
    }
    if (node.type === "ref") {
      return (
        <>
          {node.meta?.target ? (
            <div className="canvas-node-subtitle mono">
              {String(node.meta.tool_name || "ref")}: {shortText(String(node.meta.target), 90)}
            </div>
          ) : null}
          <div className="canvas-node-text">{node.text || node.ref}</div>
          <div className="canvas-node-actions">
            <CopyButton text={node.ref} label="Copy ref id" />
          </div>
        </>
      );
    }
    return <div className="canvas-node-text">{node.text}</div>;
  }

  return (
    <div className="workspace-view canvas-workspace">
      <div className="canvas-shell">
        <div className="canvas-toolbar">
          <div className="canvas-toolbar-group">
            <button type="button" className="primary-btn small" onClick={addNote}>
              <Plus size={13} /> Add note
            </button>
            <button
              type="button"
              className={`ghost-btn small ${paletteOpen ? "active" : ""}`}
              onClick={togglePalette}
              aria-expanded={paletteOpen}
            >
              <Pin size={13} /> Pin from host
            </button>
          </div>
          <div className="canvas-toolbar-group canvas-zoom-group">
            <button
              type="button"
              className="icon-btn small"
              onClick={() => zoomBy(1 / 1.15)}
              aria-label="Zoom out"
              title="Zoom out"
            >
              <ZoomOut size={13} />
            </button>
            <span className="canvas-zoom-label mono">
              {Math.round(viewport.zoom * 100)}%
            </span>
            <button
              type="button"
              className="icon-btn small"
              onClick={() => zoomBy(1.15)}
              aria-label="Zoom in"
              title="Zoom in"
            >
              <ZoomIn size={13} />
            </button>
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={fitView}
              title="Fit all cards"
            >
              <Maximize2 size={11} /> Fit
            </button>
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={() => commitViewport({ ...DEFAULT_VIEWPORT })}
              title="Reset view"
            >
              <RotateCcw size={11} /> Reset
            </button>
          </div>
          <div className="canvas-toolbar-group canvas-toolbar-right">
            <span className={`canvas-save-state ${saveState}`}>
              {saveState === "saving" ? (
                <>
                  <Save size={11} className="spin" /> Saving…
                </>
              ) : saveState === "error" ? (
                <>
                  <X size={11} /> Save failed
                </>
              ) : (
                <>
                  <Check size={11} /> {saveState === "saved" ? "Saved" : "Host canvas"}
                </>
              )}
            </span>
            {nodes.length ? (
              confirmClear ? (
                <>
                  <button
                    type="button"
                    className="ghost-btn tiny"
                    onClick={() => setConfirmClear(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="ghost-btn tiny danger"
                    onClick={clearBoard}
                  >
                    Confirm clear
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  className="ghost-btn tiny danger"
                  onClick={() => setConfirmClear(true)}
                >
                  <Trash2 size={11} /> Clear
                </button>
              )
            ) : null}
          </div>
        </div>

        {saveError ? (
          <div className="canvas-save-error" role="alert">
            {saveError}
          </div>
        ) : null}

        <div
          ref={stageRef}
          className={`canvas-viewport ${draggingId ? "dragging" : ""}`}
          tabIndex={0}
          onPointerDown={handleStagePointerDown}
          onPointerMove={handleStagePointerMove}
          onPointerUp={handleStagePointerUp}
          onPointerCancel={handleStagePointerUp}
          onKeyDown={handleStageKeyDown}
          data-testid="canvas-viewport"
        >
          <div
            className="canvas-world"
            style={{
              transform: `translate(${viewport.x}px, ${viewport.y}px) scale(${viewport.zoom})`,
            }}
          >
            {nodes.map((node) => {
              const editing = editingId === node.id;
              return (
                <article
                  key={node.id}
                  className={`canvas-node node-${node.type} color-${node.color} ${
                    selectedId === node.id ? "selected" : ""
                  } ${draggingId === node.id ? "dragging" : ""}`}
                  style={{
                    left: node.x,
                    top: node.y,
                    width: nodeWidth(node),
                    minHeight: nodeHeight(node),
                  }}
                  onPointerDown={(event) => handleNodePointerDown(event, node)}
                  onPointerMove={handleNodePointerMove}
                  onPointerUp={handleNodePointerUp}
                  onPointerCancel={handleNodePointerUp}
                  onClick={(event) => {
                    event.stopPropagation();
                    setSelectedId(node.id);
                  }}
                >
                  <header className="canvas-node-head">
                    <span className="canvas-node-grip" aria-hidden="true">
                      <GripVertical size={12} />
                    </span>
                    <span className="canvas-node-kind">
                      <TypeIcon type={node.type} /> {node.type}
                    </span>
                    <strong title={node.title}>{node.title || "Untitled"}</strong>
                    <div className="canvas-node-tools">
                      <button
                        type="button"
                        className={`canvas-color-dot color-${node.color}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          commitNodes(
                            nodesRef.current.map((item) =>
                              item.id === node.id
                                ? { ...item, color: cycleColor(item.color) }
                                : item,
                            ),
                          );
                        }}
                        title="Cycle card color"
                        aria-label="Cycle card color"
                      />
                      <button
                        type="button"
                        className="icon-btn small danger"
                        onClick={(event) => {
                          event.stopPropagation();
                          removeNode(node.id);
                        }}
                        title="Remove from canvas"
                        aria-label="Remove from canvas"
                      >
                        <X size={11} />
                      </button>
                    </div>
                  </header>
                  <div
                    className="canvas-node-body"
                    onDoubleClick={(event) => {
                      if (node.type === "note" && !editing) {
                        event.stopPropagation();
                        setEditingId(node.id);
                        setEditTitle(node.title);
                        setEditText(node.text);
                      }
                    }}
                  >
                    {renderNodeBody(node)}
                  </div>
                </article>
              );
            })}
          </div>

          {loading ? (
            <div className="canvas-empty">
              <span className="eyebrow">WORKSPACE CANVAS // LOADING</span>
              <p>Reading canvas from host…</p>
            </div>
          ) : loadError ? (
            <div className="canvas-empty error">
              <span className="eyebrow">CANVAS UNAVAILABLE</span>
              <p>{loadError}</p>
            </div>
          ) : !nodes.length ? (
            <div className="canvas-empty">
              <div className="canvas-empty-glyph">
                <Layers size={26} />
              </div>
              <span className="eyebrow">WORKSPACE CANVAS // EMPTY</span>
              <h2>Arrange your mission space.</h2>
              <p>
                Add sticky notes or pin threads, artifacts, REA reports, DNA
                generations, subagent runs and refs from the host. Drag the
                background to pan, scroll to zoom, and drag cards to organize.
              </p>
              <div className="canvas-empty-actions">
                <button type="button" className="primary-btn small" onClick={addNote}>
                  <Plus size={13} /> Add first note
                </button>
                <button type="button" className="ghost-btn small" onClick={togglePalette}>
                  <Pin size={13} /> Pin from host
                </button>
              </div>
            </div>
          ) : null}

          <div className="canvas-hint mono">
            DRAG BACKGROUND TO PAN · SCROLL TO ZOOM · DRAG CARDS TO MOVE · DEL REMOVES
            SELECTED
          </div>

          {paletteOpen ? (
            <aside className="canvas-palette" aria-label="Pin from host">
              <header>
                <div>
                  <span className="eyebrow">PIN FROM HOST</span>
                  <strong>Add cards to canvas</strong>
                </div>
                <button
                  type="button"
                  className="icon-btn small"
                  onClick={() => setPaletteOpen(false)}
                  aria-label="Close pin panel"
                >
                  <X size={13} />
                </button>
              </header>
              <div className="canvas-palette-tabs" role="tablist">
                {(
                  [
                    ["threads", "Threads"],
                    ["artifacts", "Artifacts"],
                    ["rea", "REA"],
                    ["dna", "DNA"],
                    ["subagents", "Subagents"],
                    ["refs", "Refs"],
                  ] as Array<[PaletteTab, string]>
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={paletteTab === id}
                    className={paletteTab === id ? "active" : ""}
                    onClick={() => setPaletteTab(id)}
                  >
                    {label} <b>{paletteCounts[id]}</b>
                  </button>
                ))}
              </div>
              <div className="memory-search-input-wrap canvas-palette-search">
                <Search size={13} />
                <input
                  className="text-input"
                  placeholder="Filter cards…"
                  value={paletteQuery}
                  onChange={(event) => setPaletteQuery(event.target.value)}
                />
              </div>
              {paletteError ? (
                <div className="canvas-palette-error">{paletteError}</div>
              ) : null}
              <div className="canvas-palette-list">
                {(paletteLoading || (paletteTab !== "threads" && paletteTab !== "artifacts" && !sourcesLoaded)) ? (
                  <div className="workspace-empty compact">Loading sources…</div>
                ) : visiblePaletteItems.length === 0 ? (
                  <div className="workspace-empty compact">
                    {paletteTab === "artifacts"
                      ? "No artifacts in the current session yet. Run a tool that emits an artifact first."
                      : paletteTab === "rea"
                        ? "No REA reports yet. Run an authorized teardown first."
                        : paletteTab === "dna"
                          ? "No DNA generations yet. Approve a Level 2 proposal first."
                          : paletteTab === "subagents"
                            ? "No subagent runs yet."
                            : paletteTab === "refs"
                              ? "No memory refs yet."
                              : "Nothing matches this filter."}
                  </div>
                ) : (
                  visiblePaletteItems.map((item) => {
                    const pinned = nodes.some(
                      (node) => node.type === item.type && node.ref === item.ref,
                    );
                    return (
                      <button
                        key={item.key}
                        type="button"
                        className={`canvas-pin-row ${pinned ? "pinned" : ""}`}
                        onClick={() => pinItem(item)}
                      >
                        <span className="canvas-pin-icon">
                          <TypeIcon type={item.type} />
                        </span>
                        <span className="canvas-pin-copy">
                          <strong>{item.title}</strong>
                          <small>{item.subtitle}</small>
                        </span>
                        <span className="canvas-pin-action">
                          {pinned ? "Focus" : "Pin"}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </aside>
          ) : null}
        </div>
      </div>
    </div>
  );
}
