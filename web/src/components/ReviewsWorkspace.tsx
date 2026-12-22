import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  Check,
  CheckCircle2,
  ClipboardCheck,
  Code2,
  Eye,
  FileCode2,
  FileText,
  GitPullRequest,
  Layers,
  MessageSquare,
  Plus,
  RefreshCw,
  ShieldAlert,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  ApiError,
  createDesignReview,
  createFleetSession,
  designReviewAction,
  fleetAction,
  fleetScreenshotUrl,
  getDesignReview,
  getDesignReviews,
  getFleetSession,
  getFleetSessions,
} from "../api";
import type {
  DesignComment,
  DesignDecision,
  DesignSession,
  DesignSummary,
  DesignVariant,
  FleetDoctor,
  FleetSession,
  FleetSummary,
} from "../types";

type ReviewTab = "design" | "fleet";

const SAMPLE_VARIANTS = JSON.stringify(
  {
    variants: [
      {
        name: "Compact hero",
        description: "Tighter headline with one primary action.",
        notes: "Use in chat-first layout.",
        html:
          "<!doctype html><html><body style=\"font-family:system-ui;background:#0c0c0e;color:#f5f5f7;padding:24px\"><h1>Compact hero</h1><p>One focused action.</p><button>Start</button></body></html>",
      },
      {
        name: "Bold hero",
        description: "Larger statement copy.",
        notes: "Better for landing pages.",
        html:
          "<!doctype html><html><body style=\"font-family:system-ui;background:#141416;color:#f5f5f7;padding:24px\"><h1 style=\"font-size:40px\">Bold hero</h1><p>Say it with confidence.</p></body></html>",
      },
    ],
  },
  null,
  2,
);

function formatWhen(value?: string): string {
  if (!value) return "";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value.slice(0, 19).replace("T", " ");
  return parsed.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function shortSha(value?: string): string {
  if (!value) return "";
  return value.slice(0, 12);
}

function DesignVariantCard({
  variant,
  selected,
  locked,
  busy,
  comments,
  commentDraft,
  onSelect,
  onCommentDraft,
  onComment,
}: {
  variant: DesignVariant;
  selected: boolean;
  locked: boolean;
  busy: boolean;
  comments: Array<{ id: string; author: string; text: string; created_at: string }>;
  commentDraft: string;
  onSelect: () => void;
  onCommentDraft: (value: string) => void;
  onComment: () => void;
}) {
  return (
    <article className={`design-variant-card ${selected ? "selected" : ""}`}>
      <header className="design-variant-head">
        <button
          type="button"
          className={`design-select-btn ${selected ? "selected" : ""}`}
          onClick={onSelect}
          disabled={locked}
          aria-pressed={selected}
          title={locked ? "Review is already approved" : "Select this variant"}
        >
          <span className="design-radio">{selected ? <Check size={12} /> : null}</span>
          <span>
            <strong>{variant.name}</strong>
            <small>
              {variant.id} · rev {variant.revision}
            </small>
          </span>
        </button>
        {selected ? <span className="workflow-chip">SELECTED</span> : null}
      </header>
      {variant.description ? (
        <p className="design-variant-desc">{variant.description}</p>
      ) : null}
      {variant.notes ? <p className="design-variant-notes">{variant.notes}</p> : null}
      <iframe
        className="design-preview-frame"
        title={`${variant.name} preview`}
        srcDoc={variant.html}
        sandbox=""
        referrerPolicy="no-referrer"
        loading="lazy"
      />
      <div className="design-comments">
        {comments.length ? (
          comments.map((comment) => (
            <div key={comment.id} className="design-comment">
              <span className="design-comment-meta">
                {comment.author} · {formatWhen(comment.created_at)}
              </span>
              <p>{comment.text}</p>
            </div>
          ))
        ) : (
          <span className="workflow-hint">No comments on this variant yet.</span>
        )}
      </div>
      {!locked ? (
        <div className="design-comment-form">
          <input
            className="text-input"
            placeholder="Leave a comment on this variant..."
            value={commentDraft}
            onChange={(event) => onCommentDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                onComment();
              }
            }}
          />
          <button
            type="button"
            className="ghost-btn tiny"
            disabled={busy || !commentDraft.trim()}
            onClick={onComment}
          >
            <MessageSquare size={12} /> Comment
          </button>
        </div>
      ) : null}
    </article>
  );
}

export function ReviewsWorkspace({ onAuthLost }: { onAuthLost: () => void }) {
  const [tab, setTab] = useState<ReviewTab>("design");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // -- Design review state ------------------------------------------------
  const [designList, setDesignList] = useState<DesignSummary[]>([]);
  const [designSelectedId, setDesignSelectedId] = useState("");
  const [designDetail, setDesignDetail] = useState<DesignSession | null>(null);
  const [designDecision, setDesignDecision] = useState<DesignDecision | null>(null);
  const [designLoadingList, setDesignLoadingList] = useState(true);
  const [designLoadingDetail, setDesignLoadingDetail] = useState(false);
  const [showDesignForm, setShowDesignForm] = useState(false);
  const [designForm, setDesignForm] = useState({
    title: "",
    brief: "",
    variantsText: SAMPLE_VARIANTS,
  });
  const [selectedVariantId, setSelectedVariantId] = useState("");
  const [commentDrafts, setCommentDrafts] = useState<Record<string, string>>({});
  const [designNotes, setDesignNotes] = useState("");
  const designFileRef = useRef<HTMLInputElement>(null);

  // -- Coding fleet state -------------------------------------------------
  const [fleetList, setFleetList] = useState<FleetSummary[]>([]);
  const [fleetDoctor, setFleetDoctor] = useState<FleetDoctor | null>(null);
  const [fleetSelectedId, setFleetSelectedId] = useState("");
  const [fleetDetail, setFleetDetail] = useState<FleetSession | null>(null);
  const [fleetLoadingList, setFleetLoadingList] = useState(false);
  const [fleetLoadingDetail, setFleetLoadingDetail] = useState(false);
  const [fleetLoaded, setFleetLoaded] = useState(false);
  const [showFleetForm, setShowFleetForm] = useState(false);
  const [fleetForm, setFleetForm] = useState({
    title: "",
    agent: "opencode",
    prompt: "",
    base_ref: "HEAD",
  });
  const [testCommand, setTestCommand] = useState("");
  const [fleetNote, setFleetNote] = useState("");
  const [armedApply, setArmedApply] = useState(false);
  const [armedCleanup, setArmedCleanup] = useState(false);

  const fail = useCallback(
    (exc: unknown, prefix: string) => {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`${prefix}: ${exc instanceof Error ? exc.message : "request failed"}`);
    },
    [onAuthLost],
  );

  // -- Design loaders -----------------------------------------------------
  const loadDesignDetail = useCallback(
    async (id: string, resetSelection = false) => {
      if (!id) {
        setDesignDetail(null);
        setDesignDecision(null);
        return;
      }
      setDesignLoadingDetail(true);
      try {
        const data = await getDesignReview(id);
        setDesignDetail(data.session);
        setDesignDecision(data.decision || null);
        setSelectedVariantId((current) => {
          if (!resetSelection && data.session.variants.some((v) => v.id === current)) {
            return current;
          }
          return (
            data.session.selected_variant ||
            data.session.variants[0]?.id ||
            ""
          );
        });
        setDesignNotes("");
        setCommentDrafts({});
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        if (exc instanceof ApiError && exc.status === 404) {
          setDesignDetail(null);
          setDesignDecision(null);
          setDesignSelectedId("");
          return;
        }
        fail(exc, "Could not load design review");
      } finally {
        setDesignLoadingDetail(false);
      }
    },
    [fail, onAuthLost],
  );

  const refreshDesignList = useCallback(async () => {
    setDesignLoadingList(true);
    try {
      const data = await getDesignReviews();
      setDesignList(data.sessions || []);
      setDesignSelectedId((current) => current || data.sessions?.[0]?.id || "");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      fail(exc, "Could not load design reviews");
    } finally {
      setDesignLoadingList(false);
    }
  }, [fail, onAuthLost]);

  useEffect(() => {
    if (tab === "design" && !designList.length && designLoadingList) {
      void refreshDesignList();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  useEffect(() => {
    if (designSelectedId) void loadDesignDetail(designSelectedId, true);
    else {
      setDesignDetail(null);
      setDesignDecision(null);
    }
  }, [designSelectedId, loadDesignDetail]);

  // -- Fleet loaders ------------------------------------------------------
  const loadFleetDetail = useCallback(
    async (id: string, silent = false) => {
      if (!id) {
        setFleetDetail(null);
        return;
      }
      if (!silent) setFleetLoadingDetail(true);
      try {
        const data = await getFleetSession(id);
        setFleetDetail(data.session);
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        if (exc instanceof ApiError && exc.status === 404) {
          setFleetDetail(null);
          setFleetSelectedId("");
          return;
        }
        if (!silent) fail(exc, "Could not load fleet session");
      } finally {
        if (!silent) setFleetLoadingDetail(false);
      }
    },
    [fail, onAuthLost],
  );

  const refreshFleetList = useCallback(async () => {
    setFleetLoadingList(true);
    try {
      const data = await getFleetSessions();
      setFleetList(data.sessions || []);
      setFleetDoctor(data.doctor || null);
      setFleetLoaded(true);
      setFleetSelectedId((current) => current || data.sessions?.[0]?.id || "");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      fail(exc, "Could not load coding fleet sessions");
    } finally {
      setFleetLoadingList(false);
    }
  }, [fail, onAuthLost]);

  useEffect(() => {
    if (tab === "fleet" && !fleetLoaded && !fleetLoadingList) {
      void refreshFleetList();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  useEffect(() => {
    if (fleetSelectedId) void loadFleetDetail(fleetSelectedId);
    else setFleetDetail(null);
    setArmedApply(false);
    setArmedCleanup(false);
    setFleetNote("");
  }, [fleetSelectedId, loadFleetDetail]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 6000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  async function designAct(
    label: string,
    body: Record<string, unknown>,
  ) {
    if (!designDetail || busy) return;
    setBusy(label);
    setError("");
    try {
      await designReviewAction(designDetail.id, body);
      await loadDesignDetail(designDetail.id, false);
      await refreshDesignList();
    } catch (exc) {
      fail(exc, `Design review ${label} failed`);
    } finally {
      setBusy("");
    }
  }

  async function createDesignSession(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(designForm.variantsText);
    } catch (exc) {
      setError(
        `Variants JSON is invalid: ${exc instanceof Error ? exc.message : "parse error"}`,
      );
      return;
    }
    const variants = Array.isArray(parsed)
      ? parsed
      : parsed && typeof parsed === "object" && Array.isArray((parsed as { variants?: unknown }).variants)
        ? (parsed as { variants: unknown[] }).variants
        : null;
    if (!variants) {
      setError("Variants JSON must be a list or an object with a variants list.");
      return;
    }
    setBusy("create-design");
    setError("");
    try {
      const res = await createDesignReview({
        title: designForm.title.trim() || "Design review",
        brief: designForm.brief.trim(),
        variants,
      });
      setDesignForm({
        title: "",
        brief: "",
        variantsText: SAMPLE_VARIANTS,
      });
      setShowDesignForm(false);
      setDesignSelectedId(res.session.id);
      await refreshDesignList();
      setNotice("Design review created. Compare the sandboxed previews and approve one.");
    } catch (exc) {
      fail(exc, "Could not create design review");
    } finally {
      setBusy("");
    }
  }

  async function importVariantsFile(file: File | undefined) {
    if (!file) return;
    if (file.size > 1_500_000) {
      setError("Variants file is too large (max 1.5 MB).");
      return;
    }
    try {
      const text = await file.text();
      setDesignForm((prev) => ({
        ...prev,
        variantsText: text,
        title: prev.title.trim() || file.name.replace(/\.[^.]+$/, ""),
      }));
    } catch (exc) {
      setError(
        `Could not read variants file: ${exc instanceof Error ? exc.message : "read failed"}`,
      );
    }
  }

  async function addDesignComment(variantId: string) {
    const text = (commentDrafts[variantId] || "").trim();
    if (!text || busy) return;
    setBusy(`comment-${variantId}`);
    setError("");
    try {
      await designReviewAction(designDetail!.id, {
        action: "comment",
        variant_id: variantId,
        text,
      });
      setCommentDrafts((prev) => ({ ...prev, [variantId]: "" }));
      await loadDesignDetail(designDetail!.id, false);
    } catch (exc) {
      fail(exc, "Could not add comment");
    } finally {
      setBusy("");
    }
  }

  async function approveDesignVariant() {
    if (!designDetail || !selectedVariantId || busy) return;
    setBusy("approve-design");
    setError("");
    try {
      const res = await designReviewAction(designDetail.id, {
        action: "approve",
        variant_id: selectedVariantId,
        notes: designNotes.trim(),
      });
      await loadDesignDetail(designDetail.id, false);
      await refreshDesignList();
      const decision = res.decision as DesignDecision | undefined;
      setNotice(
        `Approved ${decision?.selected?.name || selectedVariantId}. decision.json written and review locked.`,
      );
    } catch (exc) {
      fail(exc, "Could not approve design variant");
    } finally {
      setBusy("");
    }
  }

  // -- Fleet actions ------------------------------------------------------
  const fleetAct = useCallback(
    async (label: string, body: Record<string, unknown>) => {
      if (!fleetSelectedId || busy) return false;
      setBusy(label);
      setError("");
      try {
        const res = await fleetAction(fleetSelectedId, body);
        await loadFleetDetail(fleetSelectedId, true);
        await refreshFleetList();
        if (typeof res.message === "string" && res.message) {
          setNotice(res.message);
        }
        return true;
      } catch (exc) {
        fail(exc, `Fleet ${label} failed`);
        return false;
      } finally {
        setBusy("");
      }
    },
    [busy, fail, fleetSelectedId, loadFleetDetail, refreshFleetList],
  );

  async function createFleet(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!fleetForm.title.trim()) {
      setError("Fleet session title is required.");
      return;
    }
    setBusy("create-fleet");
    setError("");
    try {
      const res = await createFleetSession({
        title: fleetForm.title.trim(),
        agent: fleetForm.agent.trim() || "opencode",
        prompt: fleetForm.prompt.trim(),
        base_ref: fleetForm.base_ref.trim() || "HEAD",
      });
      setFleetForm({ title: "", agent: "opencode", prompt: "", base_ref: "HEAD" });
      setShowFleetForm(false);
      setFleetSelectedId(res.session.id);
      await refreshFleetList();
      setNotice(
        `Created worktree session ${res.session.id}. Work there with your coding agent, then capture a card.`,
      );
    } catch (exc) {
      fail(exc, "Could not create fleet session");
    } finally {
      setBusy("");
    }
  }

  async function captureFleetCard() {
    const ok = await fleetAct("card", {
      action: "card",
      test_command: testCommand.trim() || undefined,
    });
    if (ok) setNotice("Review card captured. Approve only if the diff and tests look right.");
  }

  async function confirmApplyFleet() {
    const ok = await fleetAct("apply", { action: "apply", confirm: true });
    setArmedApply(false);
    if (ok) {
      setNotice(
        "Approved diff applied to the main working tree with git apply --index. Review and commit manually.",
      );
    }
  }

  async function confirmCleanupFleet() {
    const ok = await fleetAct("cleanup", { action: "cleanup", confirm: true });
    setArmedCleanup(false);
    if (ok) {
      setFleetSelectedId("");
      setFleetDetail(null);
      setNotice("Fleet session and worktree removed.");
    }
  }

  const designCommentsByVariant = useMemo(() => {
    const map: Record<string, DesignComment[]> = {};
    for (const comment of designDetail?.comments || []) {
      if (!map[comment.variant_id]) map[comment.variant_id] = [];
      map[comment.variant_id].push(comment);
    }
    return map;
  }, [designDetail]);

  const fleetCard = fleetDetail?.review?.card || null;
  const fleetCardPassed = Boolean(fleetCard?.test_passed);
  const fleetApprovalStatus = fleetDetail?.approval?.status || "pending";

  return (
    <div className="workspace-view workflow-workspace reviews-workspace">
      <section className="workflow-hero">
        <div>
          <span className="eyebrow">HUMAN REVIEW CARDS // DESIGN + CODE</span>
          <h1>Reviews</h1>
          <p>
            Compare sandboxed design variants or inspect isolated coding-fleet diffs.
            Approvals are explicit, local and fail closed.
          </p>
        </div>
        <div className="workflow-hero-meta">
          <div className="workflow-tabs" role="tablist" aria-label="Review type">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "design"}
              className={`workflow-tab ${tab === "design" ? "active" : ""}`}
              onClick={() => setTab("design")}
            >
              <Layers size={13} /> Design Review
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "fleet"}
              className={`workflow-tab ${tab === "fleet" ? "active" : ""}`}
              onClick={() => setTab("fleet")}
            >
              <GitPullRequest size={13} /> Coding Fleet
            </button>
          </div>
          <span className="workflow-badge muted">
            {tab === "design"
              ? `${designList.length} design review${designList.length === 1 ? "" : "s"}`
              : `${fleetList.length} fleet session${fleetList.length === 1 ? "" : "s"}`}
          </span>
        </div>
      </section>

      {error ? (
        <div className="workspace-alert error" role="alert">
          <X size={15} />
          <div>
            <strong>Review error</strong>
            <span>{error}</span>
          </div>
          <button
            type="button"
            className="ghost-btn tiny"
            onClick={() => setError("")}
          >
            Dismiss
          </button>
        </div>
      ) : null}
      {notice ? (
        <div className="workspace-alert success" role="status">
          <CheckCircle2 size={15} />
          <div>
            <strong>Done</strong>
            <span>{notice}</span>
          </div>
        </div>
      ) : null}

      {tab === "design" ? (
        <div className="workflow-layout">
          <aside className="workflow-pane panel workflow-list-pane">
            <header className="workflow-pane-head">
              <div>
                <span className="eyebrow">DESIGN REVIEWS</span>
                <strong>{designList.length} session{designList.length === 1 ? "" : "s"}</strong>
              </div>
              <div className="workflow-head-actions">
                <button
                  type="button"
                  className="primary-btn small"
                  onClick={() => {
                    setShowDesignForm(true);
                    setError("");
                  }}
                >
                  <Plus size={13} /> New review
                </button>
                <button
                  type="button"
                  className="icon-btn small"
                  title="Refresh design reviews"
                  aria-label="Refresh design reviews"
                  onClick={() => {
                    void refreshDesignList();
                    if (designSelectedId) void loadDesignDetail(designSelectedId, false);
                  }}
                >
                  <RefreshCw size={13} className={designLoadingList ? "spin" : ""} />
                </button>
              </div>
            </header>
            <div className="workflow-list">
              {designLoadingList && !designList.length ? (
                <div className="workspace-empty">Loading design reviews...</div>
              ) : designList.length === 0 ? (
                <div className="workspace-empty">
                  No design reviews yet. Create one from 2-6 HTML variants.
                </div>
              ) : (
                designList.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`workflow-list-row ${
                      designSelectedId === item.id ? "active" : ""
                    }`}
                    onClick={() => {
                      setDesignSelectedId(item.id);
                      setShowDesignForm(false);
                      setError("");
                    }}
                  >
                    <span className="workflow-list-title">
                      <Layers size={13} /> {item.title || "Untitled review"}
                    </span>
                    <span className="workflow-list-sub">
                      {item.status} · {item.variants} variant{item.variants === 1 ? "" : "s"} ·{" "}
                      {item.comments} comment{item.comments === 1 ? "" : "s"}
                    </span>
                    <span className="workflow-list-snippet">
                      {formatWhen(item.updated_at || item.created_at)}
                      {item.selected_variant ? ` · selected ${item.selected_variant}` : ""}
                    </span>
                  </button>
                ))
              )}
            </div>
          </aside>

          <section className="workflow-pane panel workflow-detail-pane">
            {showDesignForm ? (
              <form
                className="workflow-form"
                onSubmit={(event) => void createDesignSession(event)}
              >
                <header className="workflow-detail-head">
                  <div>
                    <span className="eyebrow">NEW DESIGN REVIEW</span>
                    <h2>Provide 2-6 HTML variants</h2>
                  </div>
                  <button
                    type="button"
                    className="icon-btn small"
                    onClick={() => setShowDesignForm(false)}
                    aria-label="Close design review form"
                  >
                    <X size={14} />
                  </button>
                </header>
                <div className="workflow-form-grid">
                  <label>
                    <span>TITLE</span>
                    <input
                      id="design-title"
                      className="text-input"
                      value={designForm.title}
                      placeholder="Landing hero"
                      onChange={(event) =>
                        setDesignForm((prev) => ({ ...prev, title: event.target.value }))
                      }
                    />
                  </label>
                  <label>
                    <span>BRIEF</span>
                    <input
                      id="design-brief"
                      className="text-input"
                      value={designForm.brief}
                      placeholder="Two directions for the new hero"
                      onChange={(event) =>
                        setDesignForm((prev) => ({ ...prev, brief: event.target.value }))
                      }
                    />
                  </label>
                </div>
                <div className="workflow-form-actions">
                  <input
                    ref={designFileRef}
                    type="file"
                    accept=".json,application/json"
                    hidden
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      event.target.value = "";
                      void importVariantsFile(file);
                    }}
                  />
                  <button
                    type="button"
                    className="ghost-btn small"
                    onClick={() => designFileRef.current?.click()}
                  >
                    <FileCode2 size={13} /> Import variants JSON
                  </button>
                  <span className="workflow-hint">
                    Previews run in a fully sandboxed iframe: no scripts, network or same-origin access.
                  </span>
                </div>
                <label className="workflow-transcript-label">
                  <span>VARIANTS JSON</span>
                  <textarea
                    id="design-variants"
                    className="text-area workflow-transcript"
                    rows={12}
                    value={designForm.variantsText}
                    onChange={(event) =>
                      setDesignForm((prev) => ({
                        ...prev,
                        variantsText: event.target.value,
                      }))
                    }
                  />
                </label>
                <div className="workflow-form-actions end">
                  <button
                    type="button"
                    className="ghost-btn small"
                    onClick={() => setShowDesignForm(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    className="primary-btn small"
                    disabled={busy === "create-design"}
                  >
                    <ClipboardCheck size={13} />
                    {busy === "create-design" ? "Creating..." : "Create review"}
                  </button>
                </div>
              </form>
            ) : designLoadingDetail && !designDetail ? (
              <div className="workspace-empty">Loading design review...</div>
            ) : !designDetail ? (
              <div className="workflow-detail-empty">
                <Layers size={28} />
                <h2>No design review selected</h2>
                <p>
                  Create a review with HTML variants to compare them side by side.
                  Approval writes decision.json and locks the session.
                </p>
              </div>
            ) : (
              <div className="design-detail">
                <header className="workflow-detail-head">
                  <div>
                    <span className="eyebrow">DESIGN REVIEW // {designDetail.id}</span>
                    <h2>{designDetail.title}</h2>
                    <div className="workflow-meta-chips">
                      <span className={`workflow-chip status-${designDetail.status}`}>
                        {designDetail.status}
                      </span>
                      <span>
                        {designDetail.variants.length} variant
                        {designDetail.variants.length === 1 ? "" : "s"}
                      </span>
                      <span>updated {formatWhen(designDetail.updated_at)}</span>
                    </div>
                    {designDetail.brief ? (
                      <p className="design-brief">{designDetail.brief}</p>
                    ) : null}
                    {designDetail.context ? (
                      <p className="workflow-hint">{designDetail.context}</p>
                    ) : null}
                  </div>
                </header>

                {designDetail.status === "approved" ? (
                  <div className="design-decision-banner">
                    <CheckCircle2 size={16} />
                    <div>
                      <strong>
                        Approved: {designDecision?.selected?.name || designDetail.selected_variant}
                      </strong>
                      <span>
                        by {designDecision?.approved_by || "user"} at{" "}
                        {formatWhen(designDecision?.approved_at)} · decision.json written
                        {designDecision?.notes ? ` · ${designDecision.notes}` : ""}
                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="design-approval-bar">
                    <div className="design-approval-target">
                      <span className="eyebrow">SELECTED VARIANT</span>
                      <strong>
                        {designDetail.variants.find((v) => v.id === selectedVariantId)
                          ?.name || "Choose a variant above"}
                      </strong>
                    </div>
                    <input
                      className="text-input"
                      placeholder="Optional approval notes"
                      value={designNotes}
                      onChange={(event) => setDesignNotes(event.target.value)}
                      aria-label="Design approval notes"
                    />
                    <button
                      type="button"
                      className="primary-btn small"
                      disabled={!selectedVariantId || busy === "approve-design"}
                      onClick={() => void approveDesignVariant()}
                    >
                      <Check size={13} />
                      {busy === "approve-design" ? "Approving..." : "Approve selected"}
                    </button>
                  </div>
                )}

                <div className="design-variant-grid">
                  {designDetail.variants.map((variant) => (
                    <DesignVariantCard
                      key={variant.id}
                      variant={variant}
                      selected={selectedVariantId === variant.id}
                      locked={designDetail.status !== "open"}
                      busy={busy === `comment-${variant.id}`}
                      comments={designCommentsByVariant[variant.id] || []}
                      commentDraft={commentDrafts[variant.id] || ""}
                      onSelect={() => setSelectedVariantId(variant.id)}
                      onCommentDraft={(value) =>
                        setCommentDrafts((prev) => ({ ...prev, [variant.id]: value }))
                      }
                      onComment={() => void addDesignComment(variant.id)}
                    />
                  ))}
                </div>
              </div>
            )}
          </section>
        </div>
      ) : (
        <div className="workflow-layout">
          <aside className="workflow-pane panel workflow-list-pane">
            <header className="workflow-pane-head">
              <div>
                <span className="eyebrow">CODING FLEET</span>
                <strong>{fleetList.length} worktree session{fleetList.length === 1 ? "" : "s"}</strong>
              </div>
              <div className="workflow-head-actions">
                <button
                  type="button"
                  className="primary-btn small"
                  onClick={() => {
                    setShowFleetForm(true);
                    setError("");
                  }}
                >
                  <Plus size={13} /> New session
                </button>
                <button
                  type="button"
                  className="icon-btn small"
                  title="Refresh fleet sessions"
                  aria-label="Refresh fleet sessions"
                  onClick={() => {
                    void refreshFleetList();
                    if (fleetSelectedId) void loadFleetDetail(fleetSelectedId, false);
                  }}
                >
                  <RefreshCw size={13} className={fleetLoadingList ? "spin" : ""} />
                </button>
              </div>
            </header>
            {fleetDoctor ? (
              <div className="fleet-doctor-line">
                <Code2 size={12} /> git: {fleetDoctor.ok ? "ready" : "missing"} ·{" "}
                {fleetDoctor.repo_root || "repository"} · local only
              </div>
            ) : null}
            <div className="workflow-list">
              {fleetLoadingList && !fleetList.length ? (
                <div className="workspace-empty">Loading fleet sessions...</div>
              ) : fleetList.length === 0 ? (
                <div className="workspace-empty">
                  No coding-fleet sessions yet. Create one to get an isolated git worktree.
                </div>
              ) : (
                fleetList.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`workflow-list-row ${
                      fleetSelectedId === item.id ? "active" : ""
                    }`}
                    onClick={() => {
                      setFleetSelectedId(item.id);
                      setShowFleetForm(false);
                      setError("");
                    }}
                  >
                    <span className="workflow-list-title">
                      <GitPullRequest size={13} /> {item.title || "Untitled session"}
                    </span>
                    <span className="workflow-list-sub">
                      {item.status} · approval {item.approval} · files {item.changed_files} ·
                      tests {item.tests_passed === true ? "pass" : item.tests_passed === false ? "fail" : "none"}
                    </span>
                    <span className="workflow-list-snippet">
                      {item.agent} · {formatWhen(item.updated_at || item.created_at)}
                    </span>
                  </button>
                ))
              )}
            </div>
          </aside>

          <section className="workflow-pane panel workflow-detail-pane">
            {showFleetForm ? (
              <form className="workflow-form" onSubmit={(event) => void createFleet(event)}>
                <header className="workflow-detail-head">
                  <div>
                    <span className="eyebrow">NEW FLEET SESSION</span>
                    <h2>Create an isolated git worktree</h2>
                  </div>
                  <button
                    type="button"
                    className="icon-btn small"
                    onClick={() => setShowFleetForm(false)}
                    aria-label="Close fleet form"
                  >
                    <X size={14} />
                  </button>
                </header>
                <div className="workflow-form-grid">
                  <label>
                    <span>TITLE</span>
                    <input
                      id="fleet-title"
                      className="text-input"
                      value={fleetForm.title}
                      placeholder="Fix cache invalidation"
                      onChange={(event) =>
                        setFleetForm((prev) => ({ ...prev, title: event.target.value }))
                      }
                    />
                  </label>
                  <label>
                    <span>AGENT</span>
                    <input
                      id="fleet-agent"
                      className="text-input"
                      value={fleetForm.agent}
                      placeholder="opencode"
                      onChange={(event) =>
                        setFleetForm((prev) => ({ ...prev, agent: event.target.value }))
                      }
                    />
                  </label>
                  <label>
                    <span>BASE REF</span>
                    <input
                      id="fleet-base"
                      className="text-input"
                      value={fleetForm.base_ref}
                      placeholder="HEAD"
                      onChange={(event) =>
                        setFleetForm((prev) => ({ ...prev, base_ref: event.target.value }))
                      }
                    />
                  </label>
                </div>
                <label className="workflow-transcript-label">
                  <span>HANDOFF PROMPT</span>
                  <textarea
                    id="fleet-prompt"
                    className="text-area workflow-transcript"
                    rows={6}
                    value={fleetForm.prompt}
                    placeholder="What should the coding agent do in this worktree?"
                    onChange={(event) =>
                      setFleetForm((prev) => ({ ...prev, prompt: event.target.value }))
                    }
                  />
                </label>
                <div className="workflow-form-actions end">
                  <button
                    type="button"
                    className="ghost-btn small"
                    onClick={() => setShowFleetForm(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    className="primary-btn small"
                    disabled={busy === "create-fleet"}
                  >
                    <GitPullRequest size={13} />
                    {busy === "create-fleet" ? "Creating..." : "Create worktree session"}
                  </button>
                </div>
              </form>
            ) : fleetLoadingDetail && !fleetDetail ? (
              <div className="workspace-empty">Loading fleet session...</div>
            ) : !fleetDetail ? (
              <div className="workflow-detail-empty">
                <GitPullRequest size={28} />
                <h2>No fleet session selected</h2>
                <p>
                  GRID does not launch another coding agent. It creates a detached
                  worktree per session, then gives you one review card and a gated apply.
                </p>
              </div>
            ) : (
              <div className="fleet-detail">
                <header className="workflow-detail-head">
                  <div>
                    <span className="eyebrow">FLEET SESSION // {fleetDetail.id}</span>
                    <h2>{fleetDetail.title}</h2>
                    <div className="workflow-meta-chips">
                      <span className={`workflow-chip status-${fleetDetail.status}`}>
                        {fleetDetail.status}
                      </span>
                      <span className={`workflow-chip status-${fleetApprovalStatus}`}>
                        approval: {fleetApprovalStatus}
                      </span>
                      <span className="workflow-chip">{fleetDetail.agent}</span>
                      {fleetCard ? (
                        <span className={`workflow-chip ${fleetCardPassed ? "" : "danger"}`}>
                          tests: {fleetCardPassed ? "pass" : "fail/none"}
                        </span>
                      ) : null}
                      <span>base {shortSha(fleetDetail.base_commit)}</span>
                    </div>
                    {fleetDetail.worktree ? (
                      <p className="workflow-hint fleet-worktree">
                        worktree: {fleetDetail.worktree}
                      </p>
                    ) : null}
                  </div>
                  <div className="pilot-controls">
                    <button
                      type="button"
                      className="ghost-btn small danger pilot-stop"
                      disabled={busy !== "" || fleetDetail.status === "stopped"}
                      onClick={() => void fleetAct("stop", { action: "stop", reason: "stopped from client" })}
                    >
                      <Square size={13} /> Stop
                    </button>
                    <button
                      type="button"
                      className="ghost-btn small"
                      disabled={busy !== "" || fleetDetail.status === "stopped"}
                      onClick={() => void captureFleetCard()}
                    >
                      <RefreshCw size={13} className={busy === "card" ? "spin" : ""} />
                      {busy === "card" ? "Capturing..." : "Capture card"}
                    </button>
                  </div>
                </header>

                {fleetDetail.status !== "stopped" ? (
                  <div className="fleet-review-controls">
                    <input
                      className="text-input"
                      placeholder="Test command (e.g. python -m unittest), optional"
                      value={testCommand}
                      onChange={(event) => setTestCommand(event.target.value)}
                      aria-label="Fleet test command"
                    />
                    <span className="workflow-hint">
                      Capture refreshes changed files, bounded diff, tests and screenshots. New material resets approval.
                    </span>
                  </div>
                ) : null}

                {fleetCard ? (
                  <div className="fleet-approval-bar">
                    <div className="fleet-approval-target">
                      <span className="eyebrow">HUMAN DECISION</span>
                      <strong>
                        {fleetCard.changed_files?.length || 0} changed file
                        {(fleetCard.changed_files?.length || 0) === 1 ? "" : "s"} ·
                        tests {fleetCardPassed ? "passed" : "not passing"}
                      </strong>
                    </div>
                    <input
                      className="text-input"
                      placeholder="Optional review note"
                      value={fleetNote}
                      onChange={(event) => setFleetNote(event.target.value)}
                      aria-label="Fleet review note"
                    />
                    {fleetDetail.status !== "stopped" ? (
                      <div className="fleet-decision-buttons">
                        <button
                          type="button"
                          className="primary-btn small"
                          disabled={
                            busy !== "" ||
                            !fleetCardPassed ||
                            fleetApprovalStatus === "approved" ||
                            fleetDetail.status === "applied"
                          }
                          onClick={() =>
                            void fleetAct("approve", {
                              action: "approve",
                              approver: "user",
                              notes: fleetNote.trim(),
                            })
                          }
                        >
                          <Check size={13} /> Approve
                        </button>
                        <button
                          type="button"
                          className="ghost-btn small"
                          disabled={busy !== "" || fleetDetail.status === "applied"}
                          onClick={() =>
                            void fleetAct("deny", {
                              action: "deny",
                              approver: "user",
                              notes: fleetNote.trim(),
                            })
                          }
                        >
                          Deny
                        </button>
                        {armedApply ? (
                          <>
                            <button
                              type="button"
                              className="ghost-btn small danger"
                              disabled={busy !== ""}
                              onClick={() => void confirmApplyFleet()}
                            >
                              Confirm apply to main tree
                            </button>
                            <button
                              type="button"
                              className="ghost-btn small"
                              onClick={() => setArmedApply(false)}
                            >
                              Cancel
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            className="ghost-btn small"
                            disabled={
                              busy !== "" ||
                              fleetApprovalStatus !== "approved" ||
                              fleetDetail.status === "applied"
                            }
                            onClick={() => setArmedApply(true)}
                            title="Requires a clean main tree at the same base commit"
                          >
                            Apply approved diff
                          </button>
                        )}
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <div className="fleet-card-empty">
                    <FileText size={14} /> No review card yet. Work in the worktree,
                    then click "Capture card" with an optional test command.
                  </div>
                )}

                {fleetDetail.status === "applied" ? (
                  <div className="design-decision-banner">
                    <CheckCircle2 size={16} />
                    <div>
                      <strong>Applied to the main working tree</strong>
                      <span>
                        at {formatWhen(fleetDetail.apply?.applied_at)} · staged for your
                        review and commit
                      </span>
                    </div>
                  </div>
                ) : null}

                {fleetCard ? (
                  <div className="fleet-card-sections">
                    <section className="workflow-section">
                      <header className="workflow-section-head">
                        <h3>
                          <FileText size={14} /> Changed files (
                          {fleetCard.changed_files?.length || 0})
                        </h3>
                        <span className="workflow-hint">
                          diff sha256: {shortSha(fleetCard.diff_sha256)}
                        </span>
                      </header>
                      {fleetCard.changed_files?.length ? (
                        <ul className="fleet-files">
                          {fleetCard.changed_files.map((path) => (
                            <li key={path}>
                              <FileCode2 size={12} /> {path}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <div className="workspace-empty compact">No changed files.</div>
                      )}
                      {fleetCard.diff_stat ? (
                        <pre className="fleet-pre fleet-stat">{fleetCard.diff_stat}</pre>
                      ) : null}
                    </section>

                    <section className="workflow-section">
                      <header className="workflow-section-head">
                        <h3>
                          <ShieldAlert size={14} /> Tests
                        </h3>
                        <span
                          className={`workflow-chip ${
                            fleetCardPassed ? "" : "danger"
                          }`}
                        >
                          {fleetCardPassed ? "PASSED" : "NOT PASSING"}
                        </span>
                      </header>
                      {fleetCard.tests ? (
                        <>
                          <div className="workflow-hint">
                            {fleetCard.tests.command_text || "(no command)"} → exit{" "}
                            {fleetCard.tests.exit_code}
                          </div>
                          <pre className="fleet-pre fleet-test-output">
                            {fleetCard.tests.output || "(no output)"}
                          </pre>
                        </>
                      ) : (
                        <div className="workspace-empty compact">
                          No test command was run for this card. Approval is refused
                          until a passing test result is captured.
                        </div>
                      )}
                    </section>

                    {fleetCard.screenshots?.length ? (
                      <section className="workflow-section">
                        <header className="workflow-section-head">
                          <h3>
                            <Eye size={14} /> Screenshots (
                            {fleetCard.screenshots.length})
                          </h3>
                        </header>
                        <div className="fleet-screenshots">
                          {fleetCard.screenshots.map((shot) => (
                            <figure key={shot.file}>
                              <img
                                src={fleetScreenshotUrl(fleetDetail.id, shot.name)}
                                alt={shot.caption || shot.name}
                                loading="lazy"
                              />
                              <figcaption>
                                {shot.caption || shot.name}
                              </figcaption>
                            </figure>
                          ))}
                        </div>
                      </section>
                    ) : null}

                    <section className="workflow-section">
                      <header className="workflow-section-head">
                        <h3>
                          <Code2 size={14} /> Diff (bounded)
                        </h3>
                        <span className="workflow-hint">
                          {fleetCard.changed_files?.length || 0} file(s)
                        </span>
                      </header>
                      <pre className="fleet-pre fleet-diff">
                        {fleetCard.diff || "(empty diff)"}
                      </pre>
                    </section>
                  </div>
                ) : null}

                {fleetDetail.status !== "applied" ? (
                  <div className="fleet-cleanup-row">
                    {armedCleanup ? (
                      <>
                        <button
                          type="button"
                          className="ghost-btn small danger"
                          disabled={busy !== ""}
                          onClick={() => void confirmCleanupFleet()}
                        >
                          <Trash2 size={12} /> Confirm remove session + worktree
                        </button>
                        <button
                          type="button"
                          className="ghost-btn small"
                          onClick={() => setArmedCleanup(false)}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="ghost-btn small"
                        disabled={busy !== "" || fleetDetail.status === "stopped"}
                        onClick={() => setArmedCleanup(true)}
                      >
                        <Trash2 size={12} /> Clean up session
                      </button>
                    )}
                  </div>
                ) : null}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
