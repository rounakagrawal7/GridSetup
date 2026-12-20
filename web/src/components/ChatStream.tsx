import { useEffect, useRef, useState } from "react";
import {
  Activity,
  AudioLines,
  Camera,
  Check,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Clipboard,
  Copy,
  Database,
  FileText,
  Globe,
  LoaderCircle,
  Monitor,
  PencilLine,
  Play,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Terminal,
  Volume2,
  Wrench,
} from "lucide-react";
import type {
  ActivityItem,
  ApprovalItem,
  ArtifactItem,
  AssistantItem,
  ChatItem,
  NoteItem,
  ToolItem,
  UiItem,
  UserItem,
} from "../types";
import { DiffView, looksLikeUnifiedDiff } from "./DiffView";
import { Markdown } from "./Markdown";
import { UiSurface } from "./UiSurface";

function formatTime(at: number): string {
  return new Date(at).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatDuration(ms?: number): string {
  if (!ms) return "";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function toolIcon(name: string) {
  const n = name.toLowerCase();
  if (n === "browser" || n.startsWith("web_") || n === "osint" || n === "http_request") {
    return <Globe size={15} />;
  }
  if (n === "voice") return <Volume2 size={15} />;
  if (n.startsWith("memory") || n.startsWith("db_") || n.startsWith("ref_")) {
    return <Database size={15} />;
  }
  if (n.startsWith("run_")) return <Terminal size={15} />;
  if (n.includes("screenshot") || n.startsWith("analyze_")) return <Camera size={15} />;
  if (n.startsWith("skill") || n === "subagent") return <Sparkles size={15} />;
  return <Wrench size={15} />;
}

function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="msg-action"
      title={label}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1400);
        } catch {
          // ignore clipboard failures
        }
      }}
    >
      {copied ? <Check size={13} /> : <Copy size={13} />}
      <span>{copied ? "Copied" : label}</span>
    </button>
  );
}

function UserBubble({ item }: { item: UserItem }) {
  return (
    <div className="message-row user-row">
      <div className="user-bubble">
        <div className="bubble-meta">
          <span>You</span>
          <span>{formatTime(item.at)}</span>
        </div>
        {item.attachments?.length ? (
          <div className="user-attachments">
            {item.attachments.map((attachment, index) => (
              <span key={`${attachment.name}-${index}`} className="user-attachment-chip">
                <FileText size={11} /> {attachment.name}
              </span>
            ))}
          </div>
        ) : null}
        <div className="user-text">{item.text}</div>
      </div>
    </div>
  );
}

function AssistantBriefing({
  item,
  speaking,
  speakingId,
  onSpeak,
  onStop,
}: {
  item: AssistantItem;
  speaking: boolean;
  speakingId: string | null;
  onSpeak: (text: string, id: string) => void;
  onStop: () => void;
}) {
  const isSpeaking = speaking && speakingId === item.id;
  return (
    <div className="message-row assistant-row">
      <article className={`briefing-card ${isSpeaking ? "speaking" : ""}`}>
        <header className="briefing-head">
          <div className="briefing-title">
            <span className="briefing-orb" />
            <span>GRID</span>
          </div>
          <div className="briefing-chips">
            {item.durationMs ? <span>{formatDuration(item.durationMs)}</span> : null}
            {item.tokens ? (
              <span>
                {item.tokens.toLocaleString()} tok{item.estimated ? "≈" : ""}
              </span>
            ) : null}
            <span>{formatTime(item.at)}</span>
          </div>
        </header>
        {item.text ? (
          <Markdown text={item.text} />
        ) : (
          <div className="typing-indicator">
            <span />
            <span />
            <span />
          </div>
        )}
        <footer className="briefing-foot">
          <div className="msg-actions">
            <button
              type="button"
              className="msg-action"
              onClick={() => (isSpeaking ? onStop() : onSpeak(item.text, item.id))}
              title={isSpeaking ? "Stop speaking" : "Speak this briefing"}
            >
              {isSpeaking ? <Square size={12} /> : <AudioLines size={13} />}
              <span>{isSpeaking ? "Stop" : "Speak"}</span>
            </button>
            <CopyButton text={item.text} label="Copy" />
          </div>
          {item.text ? (
            <span className="briefing-wordmark">GRID</span>
          ) : null}
        </footer>
      </article>
    </div>
  );
}

function ToolCard({ item }: { item: ToolItem }) {
  const [open, setOpen] = useState(() => Boolean(item.uiRoot));
  const running = !item.done;
  return (
    <div className="message-row assistant-row">
      <section className={`tool-card ${running ? "running" : "done"}`}>
        <header className="tool-head">
          <div className="tool-title">
            <span className="tool-icon">{toolIcon(item.name)}</span>
            <div>
              <strong>{item.name}</strong>
              <span className="tool-state">
                {running ? (
                  <>
                    <LoaderCircle size={12} className="spin" /> Running
                  </>
                ) : (
                  <>
                    <Check size={12} /> Done
                  </>
                )}
              </span>
            </div>
          </div>
          <button
            type="button"
            className="icon-btn small"
            onClick={() => setOpen((value) => !value)}
            aria-label="Toggle tool output"
          >
            {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </button>
        </header>
        {item.args ? (
          <div className="tool-args">
            <span>INPUT</span>
            <code>{item.args}</code>
          </div>
        ) : null}
        {open ? (
          <div className="tool-body">
            {item.uiRoot ? (
              <UiSurface root={item.uiRoot} fallback={item.result || ""} />
            ) : null}
            {item.result ? (
              <details open={!item.uiRoot && (item.result.length < 900 || item.result.startsWith("Error"))}>
                <summary>Output · {item.result.length.toLocaleString()} chars</summary>
                {looksLikeUnifiedDiff(item.result) ? (
                  <DiffView text={item.result} />
                ) : (
                  <pre>{item.result}</pre>
                )}
              </details>
            ) : running ? (
              <div className="tool-scanline" />
            ) : null}
          </div>
        ) : null}
        {item.artifacts?.length ? (
          <div className="tool-artifacts-inline">
            {item.artifacts.map((path) => (
              <span key={path}>
                <FileText size={12} /> {path.split(/[\\/]/).pop()}
              </span>
            ))}
          </div>
        ) : null}
      </section>
    </div>
  );
}

function ApprovalCard({
  item,
  onApprove,
  onDeny,
  onAlways,
}: {
  item: ApprovalItem;
  onApprove: (id: string) => Promise<void>;
  onDeny: (id: string) => Promise<void>;
  onAlways: (id: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  async function decide(action: (id: string) => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await action(item.approvalId);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="message-row assistant-row">
      <section className={`approval-card ${item.resolved ? "resolved" : "pending"}`}>
        <header className="approval-head">
          <span className="approval-icon">
            <ShieldAlert size={17} />
          </span>
          <div>
            <span className="eyebrow">SECURITY GATE // {item.resolved ? "RESOLVED" : "APPROVAL REQUIRED"}</span>
            <strong>{item.tool}</strong>
          </div>
          <span className="risk-tag">{item.risk}</span>
        </header>
        <code className="approval-input">{item.input || "(no input)"}</code>
        {item.resolved ? (
          <div className={`approval-decision ${item.decision === "deny" ? "deny" : "approve"}`}>
            {item.decision === "deny" ? "Denied" : item.decision === "always" ? "Approved for session" : "Approved"}
          </div>
        ) : (
          <div className="approval-actions">
            <button
              type="button"
              className="approve-btn"
              disabled={busy}
              onClick={() => void decide(onApprove)}
            >
              <Check size={14} /> Approve
            </button>
            <button
              type="button"
              className="ghost-btn small"
              disabled={busy}
              onClick={() => void decide(onAlways)}
            >
              Always allow {item.tool}
            </button>
            <button
              type="button"
              className="deny-btn"
              disabled={busy}
              onClick={() => void decide(onDeny)}
            >
              Deny
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function ArtifactCard({ item }: { item: ArtifactItem }) {
  const name = item.path.split(/[\\/]/).pop() || item.path;
  return (
    <div className="message-row assistant-row">
      <div className="artifact-card">
        <span className="artifact-icon">
          {item.artifactKind.includes("audio") ? (
            <Volume2 size={17} />
          ) : item.artifactKind.includes("screenshot") ? (
            <Camera size={17} />
          ) : (
            <FileText size={17} />
          )}
        </span>
        <div className="artifact-body">
          <span className="eyebrow">ARTIFACT // {item.artifactKind.replace(/_/g, " ").toUpperCase()}</span>
          <strong>{name}</strong>
          <code>{item.path}</code>
        </div>
        <CopyButton text={item.path} label="Copy path" />
      </div>
    </div>
  );
}

function ActivityRow({ item }: { item: ActivityItem }) {
  const c = item.counts;
  return (
    <div className="message-row assistant-row">
      <div className={`activity-row ${c.running ? "running" : ""}`}>
        <div className="activity-title">
          <Activity size={13} />
          <span>{c.running ? "RUNNING" : "RUN SUMMARY"}</span>
        </div>
        <div className="activity-pills">
          {c.commands ? (
            <span>
              <Terminal size={12} /> {c.commands} command{c.commands > 1 ? "s" : ""}
            </span>
          ) : null}
          {c.edits ? (
            <span>
              <PencilLine size={12} /> {c.edits} edit{c.edits > 1 ? "s" : ""}
            </span>
          ) : null}
          {c.reads ? (
            <span>
              <Clipboard size={12} /> {c.reads} read{c.reads > 1 ? "s" : ""}
            </span>
          ) : null}
          {c.tools ? (
            <span>
              <Wrench size={12} /> {c.tools} tool{c.tools > 1 ? "s" : ""}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function NoteRow({ item }: { item: NoteItem }) {
  const toneClass = `tone-${item.tone}`;
  return (
    <div className="message-row assistant-row">
      <div className={`note-row ${toneClass}`}>
        {item.tone === "error" ? <CircleAlert size={14} /> : <ChevronRight size={14} />}
        <span>{item.text}</span>
      </div>
    </div>
  );
}

function UiCard({ item }: { item: UiItem }) {
  return (
    <div className="message-row assistant-row">
      <div className="ui-item-card">
        <UiSurface root={item.root} fallback={item.fallback} />
      </div>
    </div>
  );
}

export function ChatStream({
  items,
  onApprove,
  onDeny,
  onAlways,
  onSpeak,
  onStopSpeaking,
  speaking,
  speakingId,
  onPrompt,
}: {
  items: ChatItem[];
  onApprove: (id: string) => Promise<void>;
  onDeny: (id: string) => Promise<void>;
  onAlways: (id: string) => Promise<void>;
  onSpeak: (text: string, id?: string) => void;
  onStopSpeaking: () => void;
  speaking: boolean;
  speakingId: string | null;
  onPrompt?: (text: string) => void;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);

  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    if (stickRef.current) {
      node.scrollTop = node.scrollHeight;
    }
  }, [items]);

  if (!items.length) {
    const missions = [
      {
        icon: <Monitor size={18} />,
        tag: "System",
        title: "Status briefing",
        hint: "Summarize this machine's status",
        prompt:
          "Use the system_info tool to give me a brief status summary of this machine.",
        tone: "green",
      },
      {
        icon: <Globe size={18} />,
        tag: "Browser",
        title: "Inspect local web app",
        hint: "Open http://127.0.0.1:8771/",
        prompt:
          "Use the browser tool to open http://127.0.0.1:8771/ and describe what is on the page.",
        tone: "cyan",
      },
      {
        icon: <Search size={18} />,
        tag: "Research",
        title: "Search and summarize",
        hint: "Search the web and cite sources",
        prompt:
          "Use web_search to find recent news about local AI agents and summarize the sources.",
        tone: "violet",
      },
      {
        icon: <Volume2 size={18} />,
        tag: "Voice",
        title: "Test audio output",
        hint: "Speak a short test phrase",
        prompt:
          "Use the voice tool with input: speak GRID audio test complete.",
        tone: "amber",
      },
    ];
    return (
      <div className="chat-stream empty" ref={scrollRef}>
        <div className="empty-briefing">
          <div className="empty-eyebrow">
            <span className="empty-line" />
            <span>Ready when you are</span>
            <span className="empty-line" />
          </div>
          <h3>What can I help with?</h3>
          <p>
            Ask a question, hand over a task, or type <code>/</code> for
            commands.
          </p>
          <div className="mission-grid">
            {missions.map((mission) => (
              <button
                type="button"
                key={mission.tag}
                className={`mission-card tone-${mission.tone}`}
                onClick={() => onPrompt?.(mission.prompt)}
              >
                <span className="mission-icon">{mission.icon}</span>
                <span className="mission-copy">
                  <span className="mission-tag">{mission.tag}</span>
                  <strong>{mission.title}</strong>
                  <small>{mission.hint}</small>
                </span>
                <ChevronRight size={15} className="mission-arrow" />
              </button>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      className="chat-stream"
      ref={scrollRef}
      onScroll={(event) => {
        const node = event.currentTarget;
        stickRef.current =
          node.scrollHeight - node.scrollTop - node.clientHeight < 90;
      }}
    >
      {items.map((item) => {
        switch (item.kind) {
          case "user":
            return <UserBubble item={item} key={item.id} />;
          case "assistant":
            return (
              <AssistantBriefing
                item={item}
                key={item.id}
                speaking={speaking}
                speakingId={speakingId}
                onSpeak={(text, id) => onSpeak(text, id)}
                onStop={onStopSpeaking}
              />
            );
          case "tool":
            return <ToolCard item={item} key={item.id} />;
          case "approval":
            return (
              <ApprovalCard
                item={item}
                key={item.id}
                onApprove={onApprove}
                onDeny={onDeny}
                onAlways={onAlways}
              />
            );
          case "artifact":
            return <ArtifactCard item={item} key={item.id} />;
          case "activity":
            return <ActivityRow item={item} key={item.id} />;
          case "ui":
            return <UiCard item={item} key={item.id} />;
          case "note":
            return <NoteRow item={item} key={item.id} />;
          default:
            return null;
        }
      })}
    </div>
  );
}
