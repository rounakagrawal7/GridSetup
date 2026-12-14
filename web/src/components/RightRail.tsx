import { useState } from "react";
import {
  Activity,
  Check,
  ChevronRight,
  Copy,
  FileText,
  ShieldAlert,
  ShieldCheck,
  Wrench,
  X,
} from "lucide-react";
import type {
  ApprovalItem,
  ArtifactItem,
  ChatItem,
  OrbState,
  SessionState,
} from "../types";
import { currentTool } from "../events";

function formatDuration(ms: number): string {
  if (!ms) return "—";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function formatPath(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function CopyPath({ path }: { path: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="icon-btn small"
      title="Copy path"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(path);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1400);
        } catch {
          // ignore
        }
      }}
    >
      {copied ? <Check size={12} /> : <Copy size={12} />}
    </button>
  );
}

export function RightRail({
  state,
  orbState,
  approvals,
  onApprove,
  onDeny,
  onAlways,
}: {
  state: SessionState;
  orbState: OrbState;
  approvals: ApprovalItem[];
  onApprove: (id: string) => Promise<void>;
  onDeny: (id: string) => Promise<void>;
  onAlways: (id: string) => Promise<void>;
}) {
  const activeTool = currentTool(state.items);
  const artifacts = state.items.filter(
    (item): item is ArtifactItem => item.kind === "artifact",
  );
  const tools = state.items.filter(
    (item): item is Extract<ChatItem, { kind: "tool" }> => item.kind === "tool",
  );
  const recentTools = tools.slice(-5).reverse();
  const lastActivity = [...state.items]
    .reverse()
    .find((item): item is Extract<ChatItem, { kind: "activity" }> => item.kind === "activity");
  const counts = lastActivity?.counts;

  return (
    <aside className="right-rail panel">
      <div className="rail-head">
        <div>
          <span className="eyebrow">LIVE TELEMETRY</span>
          <h2>Mission feed</h2>
        </div>
        <span className={`rail-live ${state.running ? "pulse" : ""}`}>
          <Activity size={13} /> {state.running ? "LIVE" : "IDLE"}
        </span>
      </div>

      <section className="rail-card signal-card">
        <div className="rail-card-head">
          <span>SIGNAL</span>
          <span className="mono muted">{orbState.toUpperCase()}</span>
        </div>
        <div className="signal-status">{state.status}</div>
        {activeTool ? (
          <div className="active-tool">
            <Wrench size={14} className="spin-slow" />
            <div>
              <strong>{activeTool.name}</strong>
              <span>{activeTool.args || "working…"}</span>
            </div>
            <ChevronRight size={14} />
          </div>
        ) : (
          <div className="signal-idle-line">
            <span className="wave-bars mini">
              {Array.from({ length: 14 }).map((_, index) => (
                <i key={index} />
              ))}
            </span>
            <span>{state.running ? "Processing request" : "Awaiting next directive"}</span>
          </div>
        )}
        <div className="signal-counts">
          <span>cmds <b>{counts?.commands ?? 0}</b></span>
          <span>edits <b>{counts?.edits ?? 0}</b></span>
          <span>reads <b>{counts?.reads ?? 0}</b></span>
          <span>tools <b>{counts?.tools ?? 0}</b></span>
        </div>
      </section>

      <section className="rail-card">
        <div className="rail-card-head">
          <span>APPROVALS</span>
          <span className={`count-pill ${approvals.length ? "amber" : ""}`}>
            {approvals.length}
          </span>
        </div>
        {approvals.length === 0 ? (
          <div className="rail-empty">
            <ShieldCheck size={15} /> No pending approvals
          </div>
        ) : (
          <div className="rail-approvals">
            {approvals.map((approval) => (
              <div className="rail-approval" key={approval.approvalId}>
                <div className="rail-approval-head">
                  <ShieldAlert size={14} />
                  <strong>{approval.tool}</strong>
                  <span className="risk-tag">{approval.risk}</span>
                </div>
                <code>{approval.input || "(no input)"}</code>
                <div className="approval-actions">
                  <button
                    type="button"
                    className="approve-btn"
                    onClick={() => void onApprove(approval.approvalId)}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="deny-btn"
                    onClick={() => void onDeny(approval.approvalId)}
                  >
                    Deny
                  </button>
                  <button
                    type="button"
                    className="ghost-btn small"
                    onClick={() => void onAlways(approval.approvalId)}
                  >
                    Always
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rail-card">
        <div className="rail-card-head">
          <span>TOOL TRACE</span>
          <span className="mono muted">{tools.length}</span>
        </div>
        {recentTools.length === 0 ? (
          <div className="rail-empty">
            <Wrench size={15} /> Tools used in this run appear here
          </div>
        ) : (
          <div className="tool-trace">
            {recentTools.map((tool) => (
              <div className={`trace-row ${tool.done ? "done" : "running"}`} key={tool.id}>
                <span className="trace-dot" />
                <div>
                  <strong>{tool.name}</strong>
                  <span>{tool.args || (tool.done ? "completed" : "executing…")}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rail-card">
        <div className="rail-card-head">
          <span>ARTIFACTS</span>
          <span className={`count-pill ${artifacts.length ? "green" : ""}`}>
            {artifacts.length}
          </span>
        </div>
        {artifacts.length === 0 ? (
          <div className="rail-empty">
            <FileText size={15} /> No artifacts yet
          </div>
        ) : (
          <div className="rail-artifacts">
            {artifacts.slice(-5).reverse().map((artifact) => (
              <div className="rail-artifact" key={artifact.id}>
                <FileText size={14} />
                <div>
                  <strong>{formatPath(artifact.path)}</strong>
                  <span>{artifact.artifactKind}</span>
                </div>
                <CopyPath path={artifact.path} />
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rail-card session-card">
        <div className="rail-card-head">
          <span>SESSION</span>
          <span className="mono muted">RUNS {state.runCount}</span>
        </div>
        <div className="session-grid">
          <div>
            <span>Tokens</span>
            <strong>{state.totalTokens.toLocaleString()}</strong>
          </div>
          <div>
            <span>Last run</span>
            <strong>{formatDuration(state.lastLatency)}</strong>
          </div>
          <div>
            <span>Last tokens</span>
            <strong>{state.lastTokens || "—"}</strong>
          </div>
        </div>
      </section>
    </aside>
  );
}
