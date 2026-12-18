import { useState } from "react";
import {
  Activity,
  AudioLines,
  BrainCircuit,
  Check,
  ChevronDown,
  Cloud,
  Cpu,
  Database,
  GitBranch,
  Layers,
  LogOut,
  MessageSquare,
  Plus,
  RefreshCw,
  Settings,
  Settings2,
  Square,
  X,
} from "lucide-react";
import type {
  HealthInfo,
  ModelInfo,
  ProviderInfo,
  ThreadSummary,
  Workspace,
} from "../types";
import type { SpeechController } from "../speech";

function formatTime(value: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 16);
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  if (sameDay) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

export function Sidebar({
  health,
  modelInfo,
  threads,
  activeThreadId,
  onNewThread,
  onOpenThread,
  onRefreshThreads,
  onModelChange,
  onOpenProvider,
  providerInfo,
  onLogout,
  speech,
  onOpenVoice,
  workspace,
  onWorkspaceChange,
  open,
  onClose,
}: {
  health: HealthInfo | null;
  modelInfo: ModelInfo | null;
  providerInfo: ProviderInfo | null;
  threads: ThreadSummary[];
  activeThreadId: string;
  onNewThread: () => void;
  onOpenThread: (id: string) => void;
  onRefreshThreads: () => void;
  onModelChange: (model: string) => void;
  onOpenProvider: () => void;
  onLogout: () => void;
  speech: SpeechController;
  onOpenVoice: () => void;
  workspace: Workspace;
  onWorkspaceChange: (workspace: Workspace) => void;
  open: boolean;
  onClose: () => void;
}) {
  const [switching, setSwitching] = useState(false);
  const backend =
    providerInfo?.provider || modelInfo?.backend || health?.backend || "";
  const isLocal = ["ollama", "lm_studio", "magnitude"].includes(backend);
  const providerName =
    providerInfo?.providers?.find((item) => item.id === backend)?.name ||
    (backend
      ? backend.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
      : "Unknown");
  const models = modelInfo?.models?.length
    ? modelInfo.models
    : modelInfo?.model
      ? [modelInfo.model]
      : [];
  const model = modelInfo?.model || providerInfo?.model || health?.model || "unknown";

  async function changeModel(next: string) {
    if (!next || next === model) return;
    setSwitching(true);
    try {
      await onModelChange(next);
    } finally {
      setSwitching(false);
    }
  }

  return (
    <aside className={`sidebar panel ${open ? "mobile-open" : ""}`}>
      <div className="brand">
        <img src="/grid-mark.svg" alt="" className="brand-mark" />
        <div className="brand-text">
          <span className="brand-name">GRID</span>
          <span className="brand-sub">COMMAND DECK // LOCAL</span>
        </div>
        <button
          type="button"
          className="icon-btn mobile-only"
          onClick={onClose}
          aria-label="Close menu"
        >
          <X size={18} />
        </button>
      </div>

      <div className="host-chip">
        <span className={`status-dot ${health?.ok ? "online" : "offline"}`} />
        <div>
          <strong>{health?.ok ? "HOST LINK ACTIVE" : "HOST OFFLINE"}</strong>
          <span>
            {health?.runtime || "GRID API"} · protocol {health?.protocol || "1.0"}
          </span>
        </div>
      </div>

      <nav className="sidebar-workspaces" aria-label="Workspaces">
        <button
          type="button"
          className={`sidebar-workspace-btn ${workspace === "chat" ? "active" : ""}`}
          onClick={() => onWorkspaceChange("chat")}
        >
          <MessageSquare size={14} />
          <span>Chat</span>
        </button>
        <button
          type="button"
          className={`sidebar-workspace-btn ${workspace === "life" ? "active" : ""}`}
          onClick={() => onWorkspaceChange("life")}
        >
          <Activity size={14} />
          <span>Life</span>
        </button>
        <button
          type="button"
          className={`sidebar-workspace-btn ${workspace === "dna" ? "active" : ""}`}
          onClick={() => onWorkspaceChange("dna")}
        >
          <GitBranch size={14} />
          <span>DNA</span>
        </button>
        <button
          type="button"
          className={`sidebar-workspace-btn ${workspace === "canvas" ? "active" : ""}`}
          onClick={() => onWorkspaceChange("canvas")}
        >
          <Layers size={14} />
          <span>Canvas</span>
        </button>
        <button
          type="button"
          className={`sidebar-workspace-btn ${workspace === "memory" ? "active" : ""}`}
          onClick={() => onWorkspaceChange("memory")}
        >
          <Database size={14} />
          <span>Memory</span>
        </button>
        <button
          type="button"
          className={`sidebar-workspace-btn ${workspace === "settings" ? "active" : ""}`}
          onClick={() => onWorkspaceChange("settings")}
        >
          <Settings size={14} />
          <span>Settings</span>
        </button>
      </nav>

      <button type="button" className="new-thread-btn" onClick={onNewThread}>
        <Plus size={16} />
        <span>New briefing</span>
        <kbd>⌘K</kbd>
      </button>

      <div className="section-bar">
        <span className="section-label">THREADS // {threads.length}</span>
        <button
          type="button"
          className="icon-btn small"
          onClick={onRefreshThreads}
          aria-label="Refresh threads"
        >
          <RefreshCw size={13} />
        </button>
      </div>

      <div className="thread-list">
        {threads.length === 0 ? (
          <div className="thread-empty">
            No saved briefings yet. Start a thread and GRID will log the mission here.
          </div>
        ) : (
          threads.map((thread) => (
            <button
              type="button"
              key={thread.id}
              className={`thread-item ${thread.id === activeThreadId ? "active" : ""}`}
              onClick={() => {
                onOpenThread(thread.id);
                onClose();
              }}
            >
              <span className="thread-indicator" />
              <span className="thread-body">
                <span className="thread-title">
                  {thread.title || "Untitled briefing"}
                </span>
                <span className="thread-meta">
                  {thread.message_count} messages · {formatTime(thread.updated_at)}
                </span>
              </span>
            </button>
          ))
        )}
      </div>

      <div className="sidebar-foot">
        <div className="brain-card">
          <div className="brain-head">
            <span className="eyebrow">
              <BrainCircuit size={13} />
              BRAIN // {isLocal ? "LOCAL" : backend ? backend.toUpperCase() : "LINK"}
            </span>
            <span className={`local-badge ${isLocal ? "local" : "cloud"}`}>
              {isLocal ? "ON-DEVICE" : "REMOTE"}
            </span>
          </div>
          <button
            type="button"
            className={`provider-select-btn ${isLocal ? "local" : "cloud"}`}
            onClick={onOpenProvider}
            title="Change provider and model"
            aria-label="Change provider and model"
          >
            {isLocal ? <Cpu size={14} /> : <Cloud size={14} />}
            <span>
              <small>PROVIDER // SWITCH</small>
              <strong>{providerName}</strong>
            </span>
            <ChevronDown size={13} className="provider-select-caret" />
          </button>
          <div className="model-name">{model}</div>
          <div className="model-switch-row">
            <select
              className="select-input compact"
              value={model}
              disabled={switching || !models.length}
              onChange={(event) => void changeModel(event.target.value)}
            >
              {models.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
            {switching ? <span className="mini-status">switching…</span> : null}
          </div>
        </div>

        <div className="voice-mini-card">
          <div className="brain-head">
            <span className="eyebrow">
              <AudioLines size={13} />
              VOICE OUTPUT
            </span>
            <button
              type="button"
              className="icon-btn small"
              onClick={onOpenVoice}
              aria-label="Voice settings"
            >
              <Settings2 size={14} />
            </button>
          </div>
          <div className="voice-mini-main">
            <span className="voice-mini-label">{speech.effectiveLabel}</span>
            {speech.speaking ? (
              <button
                type="button"
                className="icon-btn small danger"
                onClick={speech.stop}
                aria-label="Stop speech"
              >
                <Square size={12} />
              </button>
            ) : null}
          </div>
          <button
            type="button"
            className={`toggle-inline ${speech.settings.autoSpeak ? "on" : ""}`}
            onClick={() =>
              speech.updateSettings({ autoSpeak: !speech.settings.autoSpeak })
            }
          >
            <span className="toggle-dot">
              {speech.settings.autoSpeak ? <Check size={11} /> : null}
            </span>
            Auto-speak replies
          </button>
        </div>

        <button type="button" className="logout-btn" onClick={onLogout}>
          <LogOut size={14} />
          Unlink browser
        </button>
      </div>
    </aside>
  );
}
