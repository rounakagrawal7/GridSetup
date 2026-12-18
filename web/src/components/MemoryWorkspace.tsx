import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BrainCircuit,
  Check,
  Database,
  FileText,
  Layers,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Trash2,
  User,
  X,
} from "lucide-react";
import {
  ApiError,
  addMemoryFact,
  forgetMemory,
  getMemory,
  runCommand,
  searchMemory,
  updateMemoryAtom,
} from "../api";
import type {
  MemoryInfo,
  MemoryItem,
  MemoryNudge,
  MemorySearchResult,
  MemoryTombstone,
  UserModelTrait,
} from "../types";

type MemoryTab =
  | "all"
  | "profile"
  | "usermodel"
  | "atom"
  | "scenario"
  | "ref"
  | "nudges"
  | "tombstones";

const TABS: Array<{ id: MemoryTab; label: string }> = [
  { id: "all", label: "All" },
  { id: "profile", label: "Profile" },
  { id: "usermodel", label: "User model" },
  { id: "atom", label: "Atoms" },
  { id: "scenario", label: "Scenarios" },
  { id: "ref", label: "Refs" },
  { id: "nudges", label: "Nudges" },
  { id: "tombstones", label: "Tombstones" },
];

function layerLabel(layer: string): string {
  const map: Record<string, string> = {
    profile: "Profile",
    atom: "Atom",
    scenario: "Scenario",
    ref: "Ref",
  };
  return map[layer] || layer;
}

function layerIcon(layer: string) {
  if (layer === "profile") return <User size={12} />;
  if (layer === "atom") return <Sparkles size={12} />;
  if (layer === "scenario") return <Layers size={12} />;
  if (layer === "ref") return <FileText size={12} />;
  return <Database size={12} />;
}

function formatWhen(value?: string): string {
  if (!value) return "";
  const date = new Date(value.replace(" ", "T"));
  if (Number.isNaN(date.getTime())) return value.slice(0, 16);
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

function provenanceChips(item: MemoryItem): string[] {
  const chips: string[] = [];
  const prov = item.provenance || {};
  if (prov.source_kind) chips.push(String(prov.source_kind));
  if (prov.status && prov.status !== "active") chips.push(String(prov.status));
  if (prov.turn_start || prov.turn_end) {
    chips.push(`turns ${prov.turn_start ?? 0}–${prov.turn_end ?? 0}`);
  }
  if (prov.evidence_ref) chips.push(`ref ${String(prov.evidence_ref).slice(0, 14)}`);
  if (prov.origin_model) chips.push(String(prov.origin_model));
  if (prov.source_session) chips.push(`session ${String(prov.source_session).slice(0, 8)}`);
  if (typeof prov.confidence === "number") {
    chips.push(`conf ${prov.confidence.toFixed(2)}`);
  }
  if (item.created_at) chips.push(formatWhen(item.created_at));
  return chips;
}

export function MemoryWorkspace({ onAuthLost }: { onAuthLost: () => void }) {
  const [info, setInfo] = useState<MemoryInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string>("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [tab, setTab] = useState<MemoryTab>("all");
  const [newFact, setNewFact] = useState("");
  const [query, setQuery] = useState("");
  const [searchedQuery, setSearchedQuery] = useState("");
  const [results, setResults] = useState<MemorySearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [confirmForget, setConfirmForget] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editText, setEditText] = useState("");

  const handleFailure = useCallback(
    (exc: unknown, prefix: string) => {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`${prefix}: ${exc instanceof Error ? exc.message : "request failed"}`);
    },
    [onAuthLost],
  );

  const loadMemory = useCallback(async () => {
    try {
      const data = await getMemory();
      setInfo(data);
      setError("");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      if (exc instanceof ApiError && exc.status === 503) {
        setInfo(null);
        setError(exc.message);
        return;
      }
      setError(
        `Could not load memory: ${exc instanceof Error ? exc.message : "host unreachable"}`,
      );
    } finally {
      setLoading(false);
    }
  }, [onAuthLost]);

  useEffect(() => {
    void loadMemory();
  }, [loadMemory]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const items = info?.items || [];
  const tombstones = info?.tombstones || [];
  const userModel = info?.user_model || [];
  const nudges = info?.nudges || [];
  const counts = info?.counts || {};
  const profileCount = useMemo(
    () => items.filter((item) => item.layer === "profile").length,
    [items],
  );

  const filteredItems = useMemo(() => {
    if (tab === "all") return items;
    if (tab === "usermodel" || tab === "nudges" || tab === "tombstones") return [];
    return items.filter((item) => item.layer === tab);
  }, [items, tab]);

  const tabCount = useCallback(
    (id: MemoryTab): number => {
      if (id === "all") return items.length;
      if (id === "tombstones") return tombstones.length;
      if (id === "profile") return profileCount;
      if (id === "usermodel") return userModel.length;
      if (id === "nudges") return nudges.length;
      if (id === "atom") return counts.atoms ?? items.filter((i) => i.layer === "atom").length;
      if (id === "scenario") {
        return counts.scenarios ?? items.filter((i) => i.layer === "scenario").length;
      }
      return counts.refs ?? items.filter((i) => i.layer === "ref").length;
    },
    [items, tombstones.length, profileCount, userModel.length, nudges.length, counts],
  );

  async function runSearch(rawQuery = query) {
    const trimmed = rawQuery.trim();
    if (!trimmed) {
      setSearchedQuery("");
      setResults([]);
      return;
    }
    setSearching(true);
    setError("");
    try {
      const res = await searchMemory(trimmed, 10);
      setResults(res.results || []);
      setSearchedQuery(trimmed);
    } catch (exc) {
      handleFailure(exc, "Memory search failed");
    } finally {
      setSearching(false);
    }
  }

  async function refreshAfterMutation() {
    await loadMemory();
    if (searchedQuery) await runSearch(searchedQuery);
  }

  async function submitFact() {
    const text = newFact.trim();
    if (!text || busy) return;
    setBusy("add");
    setError("");
    try {
      const res = await addMemoryFact(text);
      setNotice(res.message || "Saved to your profile.");
      if (!res.message || res.message.startsWith("Saved")) setNewFact("");
      await refreshAfterMutation();
    } catch (exc) {
      handleFailure(exc, "Could not add fact");
    } finally {
      setBusy("");
    }
  }

  async function saveEdit(item: MemoryItem) {
    const text = editText.trim();
    if (!text || busy) return;
    setBusy(`edit:${item.item_id}`);
    setError("");
    try {
      await updateMemoryAtom(item.item_id, text);
      setEditingId("");
      setEditText("");
      setNotice("Atom updated — provenance marked edited and embedding cleared.");
      await refreshAfterMutation();
    } catch (exc) {
      handleFailure(exc, "Could not update atom");
    } finally {
      setBusy("");
    }
  }

  async function confirmForgetItem(target: {
    layer: string;
    item_id: string;
    text: string;
  }) {
    if (busy) return;
    setBusy(`forget:${target.layer}:${target.item_id}`);
    setError("");
    try {
      const res = await forgetMemory({
        layer: target.layer,
        item_id: target.item_id,
        fact: target.layer === "profile" ? target.text : undefined,
      });
      setConfirmForget("");
      setNotice(
        res.message ||
          `Forgotten ${layerLabel(target.layer).toLowerCase()} — a tombstone now blocks re-adding it.`,
      );
      await refreshAfterMutation();
    } catch (exc) {
      handleFailure(exc, "Could not forget memory");
    } finally {
      setBusy("");
    }
  }

  function renderItem(item: MemoryItem) {
    const key = `${item.layer}:${item.item_id}`;
    const confirmOpen = confirmForget === key;
    const editing = editingId === item.item_id && item.layer === "atom";
    const chips = provenanceChips(item);
    return (
      <article key={key} className={`memory-card layer-${item.layer}`}>
        <header className="memory-card-head">
          <span className="memory-layer-badge">
            {layerIcon(item.layer)} {layerLabel(item.layer)}
          </span>
          <span className="memory-id mono">
            {item.layer === "ref" ? item.item_id : `#${item.item_id}`}
          </span>
          {item.title ? <span className="memory-title">{item.title}</span> : null}
          <div className="memory-card-actions">
            {item.layer === "atom" && !editing ? (
              <button
                type="button"
                className="ghost-btn tiny"
                disabled={Boolean(busy)}
                onClick={() => {
                  setEditingId(item.item_id);
                  setEditText(item.text);
                  setConfirmForget("");
                }}
              >
                <Pencil size={11} /> Edit
              </button>
            ) : null}
            <button
              type="button"
              className="ghost-btn tiny danger"
              disabled={Boolean(busy) || editing}
              onClick={() => {
                setConfirmForget(confirmOpen ? "" : key);
                setEditingId("");
              }}
            >
              <Trash2 size={11} /> Forget
            </button>
          </div>
        </header>

        {editing ? (
          <div className="memory-edit-box">
            <textarea
              className="text-area"
              rows={2}
              value={editText}
              onChange={(event) => setEditText(event.target.value)}
            />
            <div className="memory-edit-actions">
              <button
                type="button"
                className="ghost-btn tiny"
                onClick={() => {
                  setEditingId("");
                  setEditText("");
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="primary-btn tiny"
                disabled={Boolean(busy) || !editText.trim()}
                onClick={() => void saveEdit(item)}
              >
                <Check size={11} /> Save atom
              </button>
            </div>
          </div>
        ) : (
          <div className="memory-card-text">{item.text || "(empty)"}</div>
        )}

        {confirmOpen ? (
          <div className="memory-confirm">
            <ShieldAlert size={14} />
            <div>
              <strong>Forget this {layerLabel(item.layer).toLowerCase()}?</strong>
              <span>
                It is removed from recall and a tombstone blocks distillation or
                backfill from recreating it.
              </span>
            </div>
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={() => setConfirmForget("")}
            >
              Cancel
            </button>
            <button
              type="button"
              className="ghost-btn tiny danger"
              disabled={Boolean(busy)}
              onClick={() =>
                void confirmForgetItem({
                  layer: item.layer,
                  item_id: item.item_id,
                  text: item.text,
                })
              }
            >
              Confirm forget
            </button>
          </div>
        ) : null}

        {chips.length ? (
          <footer className="memory-provenance">
            {chips.map((chip) => (
              <span key={chip}>{chip}</span>
            ))}
          </footer>
        ) : null}
        {item.ref_path ? (
          <div className="memory-ref-path mono">{item.ref_path}</div>
        ) : null}
      </article>
    );
  }

  function renderSearchResult(result: MemorySearchResult) {
    const key = `search:${result.layer}:${result.item_id}`;
    const confirmOpen = confirmForget === key;
    const chips = provenanceChips(result);
    const score = Math.max(0, Math.min(1, result.score ?? 0));
    return (
      <article key={key} className={`memory-card search-result layer-${result.layer}`}>
        <header className="memory-card-head">
          <span className="memory-layer-badge">
            {layerIcon(result.layer)} {layerLabel(result.layer)}
          </span>
          <span className="memory-id mono">
            {result.layer === "ref" ? result.item_id : `#${result.item_id}`}
          </span>
          {result.title ? <span className="memory-title">{result.title}</span> : null}
          <span className="memory-score" title="Hybrid recall score">
            {Math.round(score * 100)}%
          </span>
          <div className="memory-card-actions">
            <button
              type="button"
              className="ghost-btn tiny danger"
              disabled={Boolean(busy)}
              onClick={() => setConfirmForget(confirmOpen ? "" : key)}
            >
              <Trash2 size={11} /> Forget
            </button>
          </div>
        </header>
        <div className="memory-score-bar" aria-hidden="true">
          <i style={{ width: `${Math.round(score * 100)}%` }} />
        </div>
        <div className="memory-card-text">{result.text || "(empty)"}</div>
        <div className="memory-score-detail mono">
          keyword {Math.round((result.keyword_score ?? 0) * 100)}% · semantic{" "}
          {Math.round((result.semantic_score ?? 0) * 100)}%
        </div>
        {confirmOpen ? (
          <div className="memory-confirm">
            <ShieldAlert size={14} />
            <div>
              <strong>Forget this memory?</strong>
              <span>A tombstone prevents it from being re-learned.</span>
            </div>
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={() => setConfirmForget("")}
            >
              Cancel
            </button>
            <button
              type="button"
              className="ghost-btn tiny danger"
              disabled={Boolean(busy)}
              onClick={() =>
                void confirmForgetItem({
                  layer: result.layer,
                  item_id: result.item_id,
                  text: result.text,
                })
              }
            >
              Confirm forget
            </button>
          </div>
        ) : null}
        {chips.length ? (
          <footer className="memory-provenance">
            {chips.map((chip) => (
              <span key={chip}>{chip}</span>
            ))}
          </footer>
        ) : null}
      </article>
    );
  }

  async function resolveNudge(nudge: MemoryNudge, action: "accept" | "dismiss") {
    if (busy) return;
    setBusy(`nudge:${action}:${nudge.id}`);
    setError("");
    try {
      const res = await runCommand(`/memory nudge ${action} ${nudge.id}`);
      setNotice(
        res.output ||
          (action === "accept"
            ? `Saved to profile: ${nudge.text}`
            : `Dismissed memory nudge ${nudge.id}.`),
      );
      await refreshAfterMutation();
    } catch (exc) {
      handleFailure(
        exc,
        action === "accept" ? "Could not accept nudge" : "Could not dismiss nudge",
      );
    } finally {
      setBusy("");
    }
  }

  function renderUserModelTrait(trait: UserModelTrait, index: number) {
    const confidence = Math.max(0, Math.min(1, Number(trait.confidence || 0)));
    return (
      <article
        key={`${trait.dimension}-${index}-${trait.text}`}
        className="memory-card usermodel-trait"
      >
        <header className="memory-card-head">
          <span className="memory-layer-badge">
            <Sparkles size={12} /> {trait.label || trait.dimension}
          </span>
          <span className="memory-score" title="Inferred confidence">
            {Math.round(confidence * 100)}%
          </span>
          <span className="memory-id mono">{trait.evidence || 1}× observed</span>
        </header>
        <div className="memory-card-text">{trait.text}</div>
        <div className="memory-score-bar" aria-hidden="true">
          <i style={{ width: `${Math.round(confidence * 100)}%` }} />
        </div>
        <footer className="memory-provenance">
          <span>inferred trait</span>
          <span>confidence {confidence.toFixed(2)}</span>
          <span>evidence {trait.evidence || 1}</span>
        </footer>
      </article>
    );
  }

  function renderNudge(nudge: MemoryNudge) {
    return (
      <article key={nudge.id} className="memory-card nudge-card">
        <header className="memory-card-head">
          <span className="memory-layer-badge">
            <Sparkles size={12} /> Nudge
          </span>
          <span className="memory-id mono">{nudge.id}</span>
          {nudge.created_at ? (
            <span className="memory-title">{formatWhen(nudge.created_at)}</span>
          ) : null}
          <div className="memory-card-actions">
            <button
              type="button"
              className="ghost-btn tiny"
              disabled={Boolean(busy)}
              onClick={() => void resolveNudge(nudge, "dismiss")}
            >
              <X size={11} /> Dismiss
            </button>
            <button
              type="button"
              className="primary-btn tiny"
              disabled={Boolean(busy)}
              onClick={() => void resolveNudge(nudge, "accept")}
            >
              <Check size={11} /> Save to profile
            </button>
          </div>
        </header>
        <div className="memory-card-text">{nudge.text}</div>
        <footer className="memory-provenance">
          <span>candidate durable fact</span>
          <span>not saved yet</span>
        </footer>
      </article>
    );
  }

  function renderTombstone(tomb: MemoryTombstone, index: number) {
    return (
      <article key={`${tomb.content_hash}-${index}`} className="memory-card tombstone">
        <header className="memory-card-head">
          <span className="memory-layer-badge tomb">
            <ShieldAlert size={12} /> {layerLabel(tomb.layer)}
          </span>
          <span className="memory-id mono">{tomb.content_hash.slice(0, 10)}</span>
          <span className="memory-title">{tomb.reason || "forgotten"}</span>
          <span className="memory-id mono">{formatWhen(tomb.created_at)}</span>
        </header>
        <div className="memory-card-text">{tomb.preview || "(no preview)"}</div>
        <footer className="memory-provenance">
          <span>tombstoned</span>
          <span>blocks distillation and backfill</span>
        </footer>
      </article>
    );
  }

  const stats = [
    { id: "profile" as MemoryTab, label: "Profile", value: profileCount },
    { id: "usermodel" as MemoryTab, label: "User model", value: userModel.length },
    { id: "atom" as MemoryTab, label: "Atoms", value: counts.atoms ?? 0 },
    { id: "scenario" as MemoryTab, label: "Scenarios", value: counts.scenarios ?? 0 },
    { id: "ref" as MemoryTab, label: "Refs", value: counts.refs ?? 0 },
    {
      id: "all" as MemoryTab,
      label: "Embeddings",
      value: counts.embeddings ?? 0,
      nonFilter: true,
    },
    { id: "nudges" as MemoryTab, label: "Nudges", value: nudges.length },
    { id: "tombstones" as MemoryTab, label: "Tombstones", value: counts.tombstones ?? 0 },
  ];

  return (
    <div className="workspace-view memory-workspace">
      <section className="memory-hero">
        <div className="memory-hero-copy">
          <span className="eyebrow">
            <BrainCircuit size={13} /> LAYERED MEMORY // DUCKDB + REFS
          </span>
          <h1>Memory</h1>
          <p>
            Your profile, inferred user model, atoms, scenarios, offloaded refs and
            pending nudges live on this host. Search with hybrid keyword + semantic
            recall, accept or dismiss nudges, edit atoms, and forget with tombstones
            so distillation cannot recreate them.
          </p>
        </div>
        <div className="memory-hero-side">
          <button
            type="button"
            className="ghost-btn small"
            onClick={() => void loadMemory()}
            disabled={loading || Boolean(busy)}
          >
            <RefreshCw size={12} className={loading ? "spin" : ""} />
            Refresh
          </button>
          <span className="memory-host-note mono">LOCAL // NEVER CLOUD-SYNCED</span>
        </div>
      </section>

      <div className="memory-stats">
        {stats.map((stat) => (
          <button
            key={stat.label}
            type="button"
            className={`memory-stat ${tab === stat.id && !stat.nonFilter ? "active" : ""}`}
            disabled={stat.nonFilter}
            onClick={() => {
              if (!stat.nonFilter) setTab(stat.id);
            }}
          >
            <span>{stat.label}</span>
            <strong>{stat.value}</strong>
          </button>
        ))}
      </div>

      {error ? (
        <div className="workspace-alert error">
          <ShieldAlert size={15} />
          <div>
            <strong>Memory unavailable</strong>
            <span>{error}</span>
          </div>
        </div>
      ) : null}
      {notice ? (
        <div className="workspace-alert success">
          <Check size={15} />
          <div>
            <span>{notice}</span>
          </div>
          <button
            type="button"
            className="icon-btn small"
            onClick={() => setNotice("")}
            aria-label="Dismiss notice"
          >
            <X size={12} />
          </button>
        </div>
      ) : null}

      <section className="memory-tools">
        <form
          className="memory-add-form"
          onSubmit={(event) => {
            event.preventDefault();
            void submitFact();
          }}
        >
          <label htmlFor="memory-add-fact" className="field-label">
            Add a durable fact to your profile
          </label>
          <div className="memory-input-row">
            <input
              id="memory-add-fact"
              className="text-input"
              placeholder="e.g. Prefers concise, tabular answers"
              value={newFact}
              onChange={(event) => setNewFact(event.target.value)}
            />
            <button
              type="submit"
              className="primary-btn small"
              disabled={Boolean(busy) || !newFact.trim()}
            >
              <Plus size={13} /> Add fact
            </button>
          </div>
        </form>

        <form
          className="memory-search-form"
          onSubmit={(event) => {
            event.preventDefault();
            void runSearch();
          }}
        >
          <label htmlFor="memory-search-input" className="field-label">
            Hybrid recall
          </label>
          <div className="memory-input-row">
            <div className="memory-search-input-wrap">
              <Search size={14} />
              <input
                id="memory-search-input"
                className="text-input"
                placeholder="Search memory — keyword + semantic"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </div>
            <button
              type="submit"
              className="ghost-btn small"
              disabled={searching || !query.trim()}
            >
              <Search size={13} /> {searching ? "Searching…" : "Search"}
            </button>
          </div>
        </form>
      </section>

      {searchedQuery ? (
        <section className="memory-search-results">
          <header className="memory-section-head">
            <span className="eyebrow">
              <Search size={12} /> HYBRID RECALL // {searchedQuery} //{" "}
              {results.length} result{results.length === 1 ? "" : "s"}
            </span>
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={() => {
                setSearchedQuery("");
                setResults([]);
                setQuery("");
              }}
            >
              <X size={11} /> Clear search
            </button>
          </header>
          <div className="memory-search-list">
            {searching ? (
              <div className="workspace-empty">Searching memory…</div>
            ) : results.length === 0 ? (
              <div className="workspace-empty">
                No memories matched “{searchedQuery}”.
              </div>
            ) : (
              results.map(renderSearchResult)
            )}
          </div>
        </section>
      ) : null}

      <section className="memory-browser">
        <header className="memory-browser-head">
          <div className="memory-tabs" role="tablist" aria-label="Memory layers">
            {TABS.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={tab === item.id}
                className={`memory-tab ${tab === item.id ? "active" : ""}`}
                onClick={() => setTab(item.id)}
              >
                {item.label}
                <b>{tabCount(item.id)}</b>
              </button>
            ))}
          </div>
          <span className="memory-list-meta mono">
            {tab === "tombstones"
              ? `${tombstones.length} tombstone${tombstones.length === 1 ? "" : "s"}`
              : tab === "usermodel"
                ? `${userModel.length} trait${userModel.length === 1 ? "" : "s"}`
                : tab === "nudges"
                  ? `${nudges.length} pending nudge${nudges.length === 1 ? "" : "s"}`
                  : `${filteredItems.length} item${filteredItems.length === 1 ? "" : "s"}`}
          </span>
        </header>

        <div className="memory-list">
          {loading && !info ? (
            <div className="workspace-empty">Reading layered memory…</div>
          ) : tab === "tombstones" ? (
            tombstones.length === 0 ? (
              <div className="workspace-empty">
                No tombstones yet. Forgotten memories will be listed here.
              </div>
            ) : (
              tombstones.map(renderTombstone)
            )
          ) : tab === "usermodel" ? (
            userModel.length === 0 ? (
              <div className="workspace-empty">
                No user model traits yet. Facts saved to your profile build the
                model automatically with confidence and evidence counts.
              </div>
            ) : (
              userModel.map(renderUserModelTrait)
            )
          ) : tab === "nudges" ? (
            nudges.length === 0 ? (
              <div className="workspace-empty">
                No pending memory nudges. Mention a preference or project in chat
                and GRID will suggest saving it here for your approval.
              </div>
            ) : (
              nudges.map((nudge) => renderNudge(nudge))
            )
          ) : filteredItems.length === 0 ? (
            <div className="workspace-empty">
              No {tab === "all" ? "" : `${layerLabel(tab).toLowerCase()} `}memories
              stored yet.
            </div>
          ) : (
            filteredItems.map(renderItem)
          )}
        </div>
      </section>
    </div>
  );
}
