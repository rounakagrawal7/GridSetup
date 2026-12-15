import { useState } from "react";
import { Check, Copy, GitCompare, ShieldAlert, Wrench } from "lucide-react";
import type { DnaDiffFile, DnaMessage } from "../types";

function metaString(meta: Record<string, unknown> | undefined, key: string): string {
  const value = meta?.[key];
  return typeof value === "string" ? value : "";
}

function metaNumber(meta: Record<string, unknown> | undefined, key: string): number {
  const value = meta?.[key];
  return typeof value === "number" ? value : Number(value) || 0;
}

function metaList(meta: Record<string, unknown> | undefined, key: string): string[] {
  const value = meta?.[key];
  if (!Array.isArray(value)) return [];
  return value.map((item) => String(item)).filter(Boolean);
}

function metaComplete(meta: Record<string, unknown> | undefined, fallback: boolean): boolean {
  if (meta && typeof meta.complete === "boolean") return meta.complete;
  return fallback;
}

function formatTime(value: string): string {
  if (!value) return "";
  const match = value.match(/T(\d{2}:\d{2})/);
  return match ? match[1] : value.slice(-8, -3) || value;
}

function DiffBlock({ text }: { text: string }) {
  const lines = text.split("\n");
  const shown = lines.slice(0, 600);
  return (
    <pre className="dna-diff-code">
      {shown.map((line, index) => {
        const cls = line.startsWith("+++") || line.startsWith("---")
          ? "diff-meta"
          : line.startsWith("@@")
            ? "diff-hunk"
            : line.startsWith("+")
              ? "diff-add"
              : line.startsWith("-")
                ? "diff-del"
                : "diff-plain";
        return (
          <span key={index} className={cls}>
            {line || " "}
            {"\n"}
          </span>
        );
      })}
      {lines.length > shown.length ? `… ${lines.length - shown.length} more lines\n` : ""}
    </pre>
  );
}

export function DnaMessageCard({
  message,
  canDecide,
  diff,
  diffLoading,
  busy,
  changesOpen,
  changesNotes,
  onChangesNotesChange,
  onOpenChanges,
  onCancelChanges,
  onSubmitChanges,
  onDecision,
  onLoadDiff,
  onAskGap,
}: {
  message: DnaMessage;
  canDecide: boolean;
  diff?: DnaDiffFile[];
  diffLoading: boolean;
  busy: boolean;
  changesOpen: boolean;
  changesNotes: string;
  onChangesNotesChange: (value: string) => void;
  onOpenChanges: (proposalId: string) => void;
  onCancelChanges: () => void;
  onSubmitChanges: (proposalId: string) => void;
  onDecision: (proposalId: string, approve: boolean) => void;
  onLoadDiff: (proposalId: string) => void;
  onAskGap: (message: DnaMessage) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const meta = message.meta;
  const proposalId = metaString(meta, "proposal_id");
  const proposalKind = metaString(meta, "kind") || "skill";
  const proposalFiles = metaNumber(meta, "files");
  const proposalFileList = metaList(meta, "file_list");
  const proposalPreview = metaString(meta, "preview");
  const proposalTestsOutput = metaString(meta, "tests_output");
  const proposalErrors = metaList(meta, "errors");
  const proposalAttempts = metaNumber(meta, "attempts") || 1;
  const proposalRepaired = proposalAttempts > 1;
  const testsRan = Boolean(meta?.tests_ran);
  const testsOk = Boolean(meta?.tests_ok);
  const proposalTests = !testsRan ? "none" : testsOk ? "pass" : "fail";

  const gapTask = metaString(meta, "task") || metaString(meta, "trigger");
  const gapExpected = metaString(meta, "expected");
  const gapActual = metaString(meta, "actual") || metaString(meta, "evidence");
  const gapTool = metaString(meta, "tool");
  const gapSuggested =
    metaString(meta, "suggested_help") || metaString(meta, "request");
  const gapCorrelation = metaString(meta, "correlation");
  const gapAuto = Boolean(meta?.auto);
  const gapAttempts = metaNumber(meta, "attempts");
  const gapComplete = metaComplete(
    meta,
    Boolean(gapExpected && gapActual && gapSuggested),
  );

  async function copy() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      // clipboard unavailable
    }
  }

  const isProposal = message.kind === "proposal" && Boolean(proposalId);
  const isGap = message.kind === "gap";

  return (
    <div
      className={`dna-message sender-${message.sender} kind-${message.kind}`}
      data-message-id={message.id}
    >
      <div className="dna-message-bubble">
        <header className="dna-message-head">
          <span className="dna-sender">{message.sender.toUpperCase()}</span>
          {message.kind !== "chat" ? (
            <span className="dna-kind">{message.kind.toUpperCase()}</span>
          ) : null}
          <span className="dna-time">{formatTime(message.timestamp)}</span>
          <button
            type="button"
            className="icon-btn small dna-copy"
            onClick={() => void copy()}
            title="Copy message"
            aria-label="Copy message"
          >
            {copied ? <Check size={11} /> : <Copy size={11} />}
          </button>
        </header>
        <div className="dna-message-content">{message.content}</div>

        {isGap ? (
          <div className="dna-gap">
            <div className="dna-subline">
              <span className={`dna-gap-status ${gapComplete ? "ok" : "warn"}`}>
                gap {gapCorrelation || "—"} ·{" "}
                {gapComplete ? "complete" : "incomplete"}
                {gapAuto ? " · auto" : ""}
              </span>
              {gapComplete && gapCorrelation ? (
                <button
                  type="button"
                  className="ghost-btn small warn"
                  disabled={busy}
                  onClick={() => onAskGap(message)}
                >
                  <Wrench size={11} /> Ask OpenCode
                </button>
              ) : null}
            </div>
            {gapTask || gapExpected || gapActual || gapSuggested ? (
              <div className="dna-gap-grid">
                {gapTask ? (
                  <div>
                    <span>task</span>
                    <p>{gapTask}</p>
                  </div>
                ) : null}
                {gapExpected ? (
                  <div>
                    <span>expected</span>
                    <p>{gapExpected}</p>
                  </div>
                ) : null}
                {gapActual ? (
                  <div>
                    <span>actual</span>
                    <p>{gapActual}</p>
                  </div>
                ) : null}
                {gapSuggested ? (
                  <div>
                    <span>suggested help</span>
                    <p>{gapSuggested}</p>
                  </div>
                ) : null}
                {gapTool || gapAttempts ? (
                  <div className="dna-gap-foot">
                    {gapTool ? <span>tool: {gapTool}</span> : null}
                    {gapAttempts ? <span>attempts: {gapAttempts}</span> : null}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}

        {isProposal ? (
          <div className="dna-proposal">
            <div className="dna-subline">
              <span className="dna-proposal-meta">
                {proposalKind} · {proposalFiles} files · tests {proposalTests}
                {proposalRepaired ? " · repaired" : ""}
              </span>
              <button
                type="button"
                className="ghost-btn small"
                onClick={() => setExpanded((value) => !value)}
              >
                {expanded ? "Hide" : "Details"}
              </button>
            </div>

            {canDecide ? (
              <div className="dna-proposal-actions">
                <button
                  type="button"
                  className="ghost-btn small warn"
                  disabled={busy || changesOpen}
                  onClick={() => onOpenChanges(proposalId)}
                >
                  Request changes
                </button>
                <button
                  type="button"
                  className="primary-btn small"
                  disabled={busy}
                  onClick={() => onDecision(proposalId, true)}
                >
                  Approve
                </button>
                <button
                  type="button"
                  className="ghost-btn small danger"
                  disabled={busy}
                  onClick={() => onDecision(proposalId, false)}
                >
                  Reject
                </button>
              </div>
            ) : (
              <div className="dna-reviewed">
                <ShieldAlert size={12} /> Reviewed
              </div>
            )}

            {changesOpen ? (
              <div className="dna-changes-box">
                <label htmlFor={`changes-${proposalId}`}>
                  Changes requested for {proposalId}
                </label>
                <textarea
                  id={`changes-${proposalId}`}
                  className="text-area"
                  rows={2}
                  placeholder="What should OpenCode change before this is approved?"
                  value={changesNotes}
                  onChange={(event) => onChangesNotesChange(event.target.value)}
                />
                <div className="dna-proposal-actions">
                  <button
                    type="button"
                    className="ghost-btn small"
                    disabled={busy}
                    onClick={onCancelChanges}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="primary-btn small"
                    disabled={busy}
                    onClick={() => onSubmitChanges(proposalId)}
                  >
                    Submit changes
                  </button>
                </div>
              </div>
            ) : null}

            {expanded ? (
              <div className="dna-proposal-details">
                {proposalFileList.length ? (
                  <div className="dna-detail-block">
                    <span className="dna-detail-label">Files</span>
                    <ul className="dna-file-list">
                      {proposalFileList.map((file) => (
                        <li key={file}>{file}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {proposalErrors.length ? (
                  <div className="dna-detail-block">
                    <span className="dna-detail-label">Validation errors</span>
                    <pre className="dna-code-block error">
                      {proposalErrors.join("\n")}
                    </pre>
                  </div>
                ) : null}
                {proposalPreview ? (
                  <div className="dna-detail-block">
                    <span className="dna-detail-label">SKILL.md</span>
                    <pre className="dna-code-block">{proposalPreview}</pre>
                  </div>
                ) : null}
                {proposalTestsOutput ? (
                  <div className="dna-detail-block">
                    <span className="dna-detail-label">Test output</span>
                    <pre className="dna-code-block muted">
                      {proposalTestsOutput}
                    </pre>
                  </div>
                ) : null}
                {proposalRepaired ? (
                  <div className="dna-repaired">
                    Repaired after validation ({proposalAttempts} attempts)
                  </div>
                ) : null}
                <div className="dna-detail-block">
                  <span className="dna-detail-label">
                    <GitCompare size={11} /> Diff
                  </span>
                  {diff ? (
                    diff.length ? (
                      diff.map((file) => (
                        <div key={file.path} className="dna-diff-file">
                          <div className="dna-diff-path">
                            {file.new ? "NEW" : "MODIFIED"} {file.path}
                          </div>
                          <DiffBlock text={file.diff} />
                        </div>
                      ))
                    ) : (
                      <div className="workspace-empty compact">No file changes.</div>
                    )
                  ) : (
                    <button
                      type="button"
                      className="ghost-btn small"
                      disabled={diffLoading}
                      onClick={() => onLoadDiff(proposalId)}
                    >
                      {diffLoading ? "Loading diff…" : "Load file diff"}
                    </button>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
