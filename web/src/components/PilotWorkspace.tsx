import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  Eye,
  History,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Square,
  Timer,
  Undo2,
  X,
} from "lucide-react";
import {
  ApiError,
  createPilotSession,
  getPilotAudit,
  getPilotSession,
  getPilotSessions,
  pilotAction,
} from "../api";
import type {
  PilotAction,
  PilotApproval,
  PilotAuditEvent,
  PilotSession,
  PilotSessionSummary,
} from "../types";

const DEFAULT_ACTIONS = JSON.stringify(
  [
    { kind: "observe" },
    { kind: "wait", params: { seconds: 1 } },
  ],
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

function countdownRemaining(approval: PilotApproval, nowMs: number): number {
  if (approval.status !== "countdown") return 0;
  return Math.max(0, (approval.execute_after || 0) - nowMs / 1000);
}

function actionCountdownRemaining(action: PilotAction, nowMs: number): number {
  if (action.approval.status !== "countdown") return 0;
  return Math.max(0, (action.approval.execute_after || 0) - nowMs / 1000);
}

function riskClass(risk: string): string {
  if (risk === "sensitive") return "danger";
  if (risk === "input") return "warn";
  return "muted";
}

export function PilotWorkspace({ onAuthLost }: { onAuthLost: () => void }) {
  const [sessions, setSessions] = useState<PilotSessionSummary[]>([]);
  const [driverAvailable, setDriverAvailable] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<PilotSession | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [approvalNotes, setApprovalNotes] = useState("");
  const [audit, setAudit] = useState<PilotAuditEvent[]>([]);
  const [showAudit, setShowAudit] = useState(false);
  const [auditLoading, setAuditLoading] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [form, setForm] = useState({
    title: "",
    goal: "",
    actionsText: DEFAULT_ACTIONS,
    live: false,
  });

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

  const loadDetail = useCallback(
    async (id: string, silent = false) => {
      if (!id) {
        setDetail(null);
        return;
      }
      if (!silent) setLoadingDetail(true);
      try {
        const data = await getPilotSession(id);
        setDetail(data);
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        if (exc instanceof ApiError && exc.status === 404) {
          setDetail(null);
          setSelectedId("");
          return;
        }
        if (!silent) fail(exc, "Could not load Pilot session");
      } finally {
        if (!silent) setLoadingDetail(false);
      }
    },
    [fail, onAuthLost],
  );

  const refreshList = useCallback(
    async (silent = false) => {
      if (!silent) setLoadingList(true);
      try {
        const data = await getPilotSessions();
        setSessions(data.sessions || []);
        setDriverAvailable(Boolean(data.driver_available));
        setSelectedId((current) => current || data.sessions?.[0]?.id || "");
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        if (!silent) fail(exc, "Could not load Pilot sessions");
      } finally {
        if (!silent) setLoadingList(false);
      }
    },
    [fail, onAuthLost],
  );

  useEffect(() => {
    void refreshList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (selectedId) void loadDetail(selectedId);
    else setDetail(null);
    setAudit([]);
    setShowAudit(false);
    setApprovalNotes("");
  }, [selectedId, loadDetail]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden) setNowMs(Date.now());
    }, 250);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!selectedId || document.hidden) return;
    const timer = window.setInterval(() => {
      void loadDetail(selectedId, true);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selectedId, loadDetail]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 7000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  async function createPlan(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    let actions: unknown;
    try {
      actions = JSON.parse(form.actionsText);
    } catch (exc) {
      setError(
        `Actions JSON is invalid: ${exc instanceof Error ? exc.message : "parse error"}`,
      );
      return;
    }
    if (!Array.isArray(actions) || actions.length === 0) {
      setError("Actions must be a non-empty JSON list.");
      return;
    }
    setBusy("create");
    setError("");
    try {
      const res = await createPilotSession({
        title: form.title.trim() || "Pilot plan",
        goal: form.goal.trim(),
        actions,
        dry_run: !form.live,
        driver: form.live ? "local" : "none",
      });
      setForm({
        title: "",
        goal: "",
        actionsText: DEFAULT_ACTIONS,
        live: false,
      });
      setShowForm(false);
      setSelectedId(res.session.id);
      setNotice(
        res.session.dry_run
          ? "Dry-run plan created. Nothing can touch the desktop until a human approves live execution."
          : "Live plan created. Every action still needs human approval; sensitive actions get a 3-second cancel window.",
      );
      await refreshList();
    } catch (exc) {
      fail(exc, "Could not create Pilot plan");
    } finally {
      setBusy("");
    }
  }

  async function runAction(
    label: string,
    body: Record<string, unknown>,
  ) {
    if (!detail || busy) return;
    setBusy(label);
    setError("");
    try {
      const res = await pilotAction(detail.id, body);
      const message =
        typeof res.message === "string" && res.message
          ? res.message
          : typeof res.status === "string"
            ? `${label}: ${res.status}`
            : `${label} completed.`;
      const warnings = Array.isArray(res.warnings)
        ? (res.warnings as unknown[]).map(String).join(" ")
        : "";
      setNotice(warnings ? `${message} ${warnings}` : message);
      await loadDetail(detail.id, true);
      await refreshList(true);
      if (showAudit) await loadAudit(detail.id);
    } catch (exc) {
      fail(exc, `Pilot ${label} failed`);
    } finally {
      setBusy("");
    }
  }

  async function loadAudit(id: string) {
    setAuditLoading(true);
    try {
      const res = await getPilotAudit(id);
      setAudit(res.events || []);
    } catch (exc) {
      fail(exc, "Could not load audit log");
    } finally {
      setAuditLoading(false);
    }
  }

  async function toggleAudit() {
    if (!detail) return;
    if (showAudit) {
      setShowAudit(false);
      return;
    }
    setShowAudit(true);
    await loadAudit(detail.id);
  }

  const hasCountdown = useMemo(() => {
    if (!detail) return false;
    return (
      detail.approvals.some((item) => item.status === "countdown") ||
      detail.actions.some((item) => item.approval.status === "countdown")
    );
  }, [detail]);

  const canRequestAny = useMemo(() => {
    if (!detail || detail.stopped || detail.paused) return false;
    return detail.actions.some(
      (action) =>
        !["requested", "approved", "countdown"].includes(action.approval.status) &&
        !["executed", "dry_run", "undone"].includes(action.execution.status),
    );
  }, [detail]);

  const isEmpty = !loadingList && sessions.length === 0;

  return (
    <div className="workspace-view workflow-workspace pilot-workspace">
      <section className="workflow-hero">
        <div>
          <span className="eyebrow">APPROVAL-FIRST PILOT MODE // DRY-RUN DEFAULT</span>
          <h1>Pilot Mode</h1>
          <p>
            Review a redacted action plan, approve or deny each request as a human,
            cancel during the 3-second window for sensitive actions, and stop instantly.
          </p>
        </div>
        <div className="workflow-hero-meta">
          <span className="workflow-badge">
            <ShieldCheck size={12} /> {sessions.length} session{sessions.length === 1 ? "" : "s"}
          </span>
          <span className={`workflow-badge ${driverAvailable ? "" : "muted"}`}>
            {driverAvailable ? "Local driver available" : "No live driver (dry-run safe)"}
          </span>
        </div>
      </section>

      {error ? (
        <div className="workspace-alert error" role="alert">
          <X size={15} />
          <div>
            <strong>Pilot error</strong>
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
          <Check size={15} />
          <div>
            <strong>Pilot update</strong>
            <span>{notice}</span>
          </div>
        </div>
      ) : null}

      <div className="workflow-layout">
        <aside className="workflow-pane panel workflow-list-pane">
          <header className="workflow-pane-head">
            <div>
              <span className="eyebrow">PILOT SESSIONS</span>
              <strong>{sessions.length} total</strong>
            </div>
            <div className="workflow-head-actions">
              <button
                type="button"
                className="primary-btn small"
                onClick={() => {
                  setShowForm(true);
                  setError("");
                }}
              >
                <Plus size={13} /> New plan
              </button>
              <button
                type="button"
                className="icon-btn small"
                title="Refresh Pilot sessions"
                aria-label="Refresh Pilot sessions"
                onClick={() => {
                  void refreshList();
                  if (selectedId) void loadDetail(selectedId);
                }}
              >
                <RefreshCw size={13} className={loadingList ? "spin" : ""} />
              </button>
            </div>
          </header>

          <div className="workflow-list">
            {loadingList && !sessions.length ? (
              <div className="workspace-empty">Loading Pilot sessions...</div>
            ) : sessions.length === 0 ? (
              <div className="workspace-empty">
                No Pilot sessions yet. Create a dry-run plan to preview how it works.
              </div>
            ) : (
              sessions.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`workflow-list-row ${selectedId === item.id ? "active" : ""}`}
                  onClick={() => {
                    setSelectedId(item.id);
                    setShowForm(false);
                    setError("");
                  }}
                >
                  <span className="workflow-list-title">
                    <ShieldCheck size={13} /> {item.title || "Untitled plan"}
                  </span>
                  <span className="workflow-list-sub">
                    {item.status} · {item.dry_run ? "dry-run" : "live"} ·{" "}
                    {formatWhen(item.updated_at || item.created_at)}
                  </span>
                </button>
              ))
            )}
          </div>
        </aside>

        <section className="workflow-pane panel workflow-detail-pane">
          {showForm ? (
            <form className="workflow-form" onSubmit={(event) => void createPlan(event)}>
              <header className="workflow-detail-head">
                <div>
                  <span className="eyebrow">NEW PILOT PLAN</span>
                  <h2>Describe the actions for review</h2>
                </div>
                <button
                  type="button"
                  className="icon-btn small"
                  onClick={() => setShowForm(false)}
                  aria-label="Close new plan form"
                >
                  <X size={14} />
                </button>
              </header>
              <div className="workflow-form-grid">
                <label>
                  <span>TITLE</span>
                  <input
                    id="pilot-title"
                    className="text-input"
                    value={form.title}
                    placeholder="Review staging form"
                    onChange={(event) =>
                      setForm((prev) => ({ ...prev, title: event.target.value }))
                    }
                  />
                </label>
                <label>
                  <span>GOAL</span>
                  <input
                    id="pilot-goal"
                    className="text-input"
                    value={form.goal}
                    placeholder="Observe the browser window and fill the draft form"
                    onChange={(event) =>
                      setForm((prev) => ({ ...prev, goal: event.target.value }))
                    }
                  />
                </label>
              </div>
              <label className="workflow-transcript-label">
                <span>ACTIONS JSON</span>
                <textarea
                  id="pilot-actions"
                  className="text-area workflow-transcript"
                  rows={10}
                  value={form.actionsText}
                  onChange={(event) =>
                    setForm((prev) => ({ ...prev, actionsText: event.target.value }))
                  }
                />
              </label>
              <div className="workflow-form-actions">
                <label className="workflow-check">
                  <input
                    type="checkbox"
                    checked={form.live}
                    onChange={(event) =>
                      setForm((prev) => ({ ...prev, live: event.target.checked }))
                    }
                  />
                  <span>
                    Live mode (local driver; every action still needs human approval)
                  </span>
                </label>
                <span className="workflow-hint">
                  Credential-like values and blocked apps are refused. Screenshots stay
                  local with PII redaction.
                </span>
              </div>
              <div className="workflow-form-actions end">
                <button
                  type="button"
                  className="ghost-btn small"
                  onClick={() => setShowForm(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="primary-btn small"
                  disabled={busy === "create"}
                >
                  <ShieldAlert size={13} />
                  {busy === "create" ? "Creating..." : "Create plan"}
                </button>
              </div>
            </form>
          ) : loadingDetail && !detail ? (
            <div className="workspace-empty">Loading Pilot session...</div>
          ) : !detail ? (
            <div className="workflow-detail-empty">
              <ShieldCheck size={28} />
              <h2>{isEmpty ? "Start with a dry-run plan" : "No Pilot session selected"}</h2>
              <p>
                Pilot Mode never approves its own actions. Create a plan to preview
                exactly what would happen, then decide as a human.
              </p>
            </div>
          ) : (
            <div className="pilot-detail">
              <header className="workflow-detail-head">
                <div>
                  <span className="eyebrow">PILOT SESSION // {detail.id}</span>
                  <h2>{detail.title || "Untitled plan"}</h2>
                  <div className="workflow-meta-chips">
                    <span className={`workflow-chip status-${detail.status}`}>
                      {detail.status}
                    </span>
                    <span className="workflow-chip">
                      {detail.dry_run ? "DRY-RUN" : "LIVE"}
                    </span>
                    <span className="workflow-chip">driver: {detail.driver}</span>
                    {detail.paused ? (
                      <span className="workflow-chip warn">PAUSED</span>
                    ) : null}
                    {detail.stopped ? (
                      <span className="workflow-chip danger">STOPPED</span>
                    ) : null}
                    <span>expires {formatWhen(detail.expires_at)}</span>
                  </div>
                  {detail.goal ? <p className="pilot-goal">{detail.goal}</p> : null}
                  {detail.halted_reason ? (
                    <p className="pilot-halted">
                      <AlertTriangle size={13} /> {detail.halted_reason}
                    </p>
                  ) : null}
                </div>
                <div className="pilot-controls">
                  <button
                    type="button"
                    className="ghost-btn small danger pilot-stop"
                    disabled={busy !== "" || detail.stopped}
                    onClick={() => void runAction("stop", { action: "stop" })}
                    title="Emergency stop: cancels approvals and countdowns"
                  >
                    <Square size={13} /> Stop
                  </button>
                  <button
                    type="button"
                    className="ghost-btn small"
                    disabled={busy !== "" || detail.stopped}
                    onClick={() =>
                      void runAction(
                        detail.paused ? "resume" : "pause",
                        { action: detail.paused ? "resume" : "pause" },
                      )
                    }
                  >
                    {detail.paused ? <Play size={13} /> : <Pause size={13} />}
                    {detail.paused ? "Resume" : "Pause"}
                  </button>
                  <button
                    type="button"
                    className="ghost-btn small"
                    disabled={busy !== ""}
                    onClick={() => void runAction("preview", { action: "preview" })}
                  >
                    <Eye size={13} /> Preview
                  </button>
                  <button
                    type="button"
                    className="primary-btn small"
                    disabled={busy !== "" || detail.stopped || detail.paused}
                    onClick={() => void runAction("run", { action: "run" })}
                  >
                    <Play size={13} />
                    {busy === "run"
                      ? "Running..."
                      : detail.dry_run
                        ? "Simulate run"
                        : "Run approved"}
                  </button>
                  <button
                    type="button"
                    className="ghost-btn small"
                    disabled={busy !== ""}
                    onClick={() => void runAction("undo", { action: "undo" })}
                    title="Best-effort undo of the last executed action"
                  >
                    <Undo2 size={13} /> Undo last
                  </button>
                  <button
                    type="button"
                    className={`ghost-btn small ${showAudit ? "active" : ""}`}
                    disabled={busy !== ""}
                    onClick={() => void toggleAudit()}
                  >
                    <History size={13} /> {showAudit ? "Hide audit" : "Audit"}
                  </button>
                </div>
              </header>

              <div className="pilot-stats">
                <span>actions {detail.counts.actions}</span>
                <span>awaiting {detail.counts.awaiting_approval}</span>
                <span>executed {detail.counts.executed}</span>
                <span>dry-run {detail.counts.dry_run}</span>
                <span>cancelled {detail.counts.cancelled}</span>
              </div>

              <section className="workflow-section">
                <header className="workflow-section-head">
                  <h3>
                    <ShieldCheck size={14} /> Approvals ({detail.approvals.length})
                  </h3>
                  <button
                    type="button"
                    className="ghost-btn tiny"
                    disabled={busy !== "" || !canRequestAny}
                    onClick={() =>
                      void runAction("request sequence", {
                        action: "request",
                        sequence: true,
                        notes: approvalNotes.trim(),
                      })
                    }
                  >
                    Request sequence approval
                  </button>
                </header>
                <div className="pilot-notes-row">
                  <input
                    className="text-input"
                    placeholder="Optional note for approve / deny / request"
                    value={approvalNotes}
                    onChange={(event) => setApprovalNotes(event.target.value)}
                    aria-label="Approval note"
                  />
                </div>
                {detail.approvals.length === 0 ? (
                  <div className="workspace-empty compact">
                    No approval requests yet. Ask for approval on an action below, or
                    request the whole sequence. Agents cannot approve Pilot actions.
                  </div>
                ) : (
                  <div className="pilot-approval-list">
                    {detail.approvals.map((approval) => {
                      const remaining = countdownRemaining(approval, nowMs);
                      const pending = approval.status === "requested";
                      const active = ["requested", "approved", "countdown"].includes(
                        approval.status,
                      );
                      return (
                        <article
                          key={approval.id}
                          className={`pilot-approval-card status-${approval.status}`}
                        >
                          <header>
                            <span className="pilot-approval-id">{approval.id}</span>
                            <span className={`workflow-chip status-${approval.status}`}>
                              {approval.status}
                            </span>
                            <span className="workflow-chip">
                              {approval.scope} · {approval.action_ids.join(", ")}
                            </span>
                          </header>
                          {approval.status === "countdown" ? (
                            <div className="pilot-countdown" role="timer">
                              <Timer size={14} />
                              <div className="pilot-countdown-track">
                                <span
                                  style={{
                                    width: `${Math.min(
                                      100,
                                      (remaining /
                                        Math.max(1, approval.cancel_seconds || 3)) *
                                        100,
                                    )}%`,
                                  }}
                                />
                              </div>
                              <strong>
                                {remaining > 0
                                  ? `Cancel window ${remaining.toFixed(1)}s`
                                  : "Ready to run"}
                              </strong>
                            </div>
                          ) : null}
                          {approval.notes ? (
                            <p className="pilot-approval-notes">{approval.notes}</p>
                          ) : null}
                          {approval.approved_by ? (
                            <p className="workflow-hint">
                              approved by {approval.approved_by} at{" "}
                              {formatWhen(approval.approved_at)}
                            </p>
                          ) : null}
                          <div className="pilot-approval-actions">
                            {pending ? (
                              <>
                                <button
                                  type="button"
                                  className="primary-btn tiny"
                                  disabled={busy !== ""}
                                  onClick={() =>
                                    void runAction("approve", {
                                      action: "approve",
                                      approval_id: approval.id,
                                      approver: "user",
                                      notes: approvalNotes.trim(),
                                    })
                                  }
                                >
                                  <Check size={12} /> Approve
                                </button>
                                <button
                                  type="button"
                                  className="ghost-btn tiny danger"
                                  disabled={busy !== ""}
                                  onClick={() =>
                                    void runAction("deny", {
                                      action: "deny",
                                      approval_id: approval.id,
                                      approver: "user",
                                      notes: approvalNotes.trim(),
                                    })
                                  }
                                >
                                  Deny
                                </button>
                              </>
                            ) : null}
                            {active ? (
                              <button
                                type="button"
                                className="ghost-btn tiny danger"
                                disabled={busy !== ""}
                                onClick={() =>
                                  void runAction("cancel", {
                                    action: "cancel",
                                    approval_id: approval.id,
                                    reason: "cancelled from client",
                                  })
                                }
                              >
                                {approval.status === "countdown"
                                  ? "Cancel countdown"
                                  : "Cancel approval"}
                              </button>
                            ) : null}
                          </div>
                        </article>
                      );
                    })}
                  </div>
                )}
                {hasCountdown ? (
                  <div className="pilot-countdown-banner" role="status">
                    <Timer size={14} /> Sensitive actions wait for the cancel window to
                    finish before they can run.
                  </div>
                ) : null}
              </section>

              <section className="workflow-section">
                <header className="workflow-section-head">
                  <h3>
                    <ShieldAlert size={14} /> Actions ({detail.actions.length})
                  </h3>
                  <span className="workflow-hint">
                    Dry-run simulates; live execution needs approval first.
                  </span>
                </header>
                <div className="pilot-action-list">
                  {detail.actions.map((action) => {
                    const remaining = actionCountdownRemaining(action, nowMs);
                    const canRequest =
                      !detail.stopped &&
                      !detail.paused &&
                      !["requested", "approved", "countdown"].includes(
                        action.approval.status,
                      ) &&
                      !["executed", "dry_run", "undone"].includes(
                        action.execution.status,
                      );
                    return (
                      <article key={action.id} className="pilot-action-card">
                        <header>
                          <span className="pilot-action-id">{action.id}</span>
                          <span className="pilot-action-kind">{action.kind}</span>
                          <span className={`workflow-chip ${riskClass(action.risk)}`}>
                            {action.risk}
                          </span>
                          {action.requires_countdown ? (
                            <span className="workflow-chip warn">
                              <Timer size={11} /> 3s cancel
                            </span>
                          ) : null}
                          <span
                            className={`workflow-chip status-${action.approval.status}`}
                          >
                            approval: {action.approval.status}
                          </span>
                          <span
                            className={`workflow-chip status-${action.execution.status}`}
                          >
                            execution: {action.execution.status}
                          </span>
                        </header>
                        <p className="pilot-action-desc">{action.description}</p>
                        {action.approval.status === "countdown" ? (
                          <p className="workflow-hint">
                            Cancel window: {remaining.toFixed(1)}s
                          </p>
                        ) : null}
                        {action.execution.undo_available ? (
                          <p className="workflow-hint">
                            Undo available
                            {action.execution.undo_at
                              ? ` (${formatWhen(action.execution.undo_at)})`
                              : ""}
                          </p>
                        ) : null}
                        <div className="pilot-action-actions">
                          {canRequest ? (
                            <button
                              type="button"
                              className="ghost-btn tiny"
                              disabled={busy !== ""}
                              onClick={() =>
                                void runAction(`request ${action.id}`, {
                                  action: "request",
                                  action_id: action.id,
                                  notes: approvalNotes.trim(),
                                })
                              }
                            >
                              Request approval
                            </button>
                          ) : null}
                        </div>
                      </article>
                    );
                  })}
                </div>
              </section>

              {showAudit ? (
                <section className="workflow-section">
                  <header className="workflow-section-head">
                    <h3>
                      <History size={14} /> Audit log ({audit.length})
                    </h3>
                    <button
                      type="button"
                      className="ghost-btn tiny"
                      onClick={() => void loadAudit(detail.id)}
                    >
                      <RefreshCw size={11} className={auditLoading ? "spin" : ""} />
                      Refresh
                    </button>
                  </header>
                  {auditLoading && !audit.length ? (
                    <div className="workspace-empty compact">Loading audit...</div>
                  ) : audit.length === 0 ? (
                    <div className="workspace-empty compact">No audit events yet.</div>
                  ) : (
                    <div className="pilot-audit-list">
                      {audit.map((entry, index) => (
                        <div
                          key={`${entry.ts || entry.at || index}-${entry.event}`}
                          className="pilot-audit-row"
                        >
                          <span className="pilot-audit-time">
                            {formatWhen(entry.ts || entry.at)}
                          </span>
                          <span className="pilot-audit-event">{entry.event}</span>
                          <span className="pilot-audit-actor">
                            {entry.actor || "system"}
                          </span>
                          <span className="pilot-audit-detail">
                            {Object.keys(entry.detail || {}).length
                              ? JSON.stringify(entry.detail)
                              : ""}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
