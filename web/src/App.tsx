import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import {
  Activity,
  BrainCircuit,
  Database,
  GitBranch,
  Maximize2,
  Menu,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Send,
  Settings,
  Square,
  Volume2,
} from "lucide-react";
import {
  ApiError,
  getHealth,
  getModel,
  getProvider,
  getThread,
  getThreads,
  getTools,
  newRunId,
  newThreadId,
  resolveApproval,
  runCommand,
  setModel,
  streamAgent,
  webLogin,
  webLogout,
} from "./api";
import { helpText, buildSlashPalette } from "./commands";
import {
  deriveOrbState,
  emptySession,
  pendingApprovals,
  sessionReducer,
  threadToItems,
} from "./events";
import { useSpeech } from "./speech";
import type {
  GridEvent,
  HealthInfo,
  ModelInfo,
  OrbState,
  ProviderInfo,
  ThreadSummary,
  ToolInfo,
  Workspace,
} from "./types";
import { ChatStream } from "./components/ChatStream";
import { AmbientBackground } from "./components/AmbientBackground";
import { CoreFocus } from "./components/CoreFocus";
import { DnaWorkspace } from "./components/DnaWorkspace";
import { LifeWorkspace } from "./components/LifeWorkspace";
import { LoginScreen } from "./components/LoginScreen";
import { MemoryWorkspace } from "./components/MemoryWorkspace";
import { OrbDeck } from "./components/OrbDeck";
import { ProviderModal } from "./components/ProviderModal";
import { RightRail } from "./components/RightRail";
import { SettingsWorkspace } from "./components/SettingsWorkspace";
import { Sidebar } from "./components/Sidebar";
import { SlashPalette } from "./components/SlashPalette";
import { ToolDock } from "./components/ToolDock";
import { VoiceModal } from "./components/VoiceModal";

type Phase = "loading" | "login" | "ready" | "offline";

const THREAD_STORAGE_KEY = "grid.web.activeThread";
const CHROME_STORAGE_KEY = "grid.web.chromeHidden";
const WORKSPACE_STORAGE_KEY = "grid.web.workspace";
const PREVIEW_STATES: Array<OrbState | null> = [
  null,
  "idle",
  "thinking",
  "tool",
  "approval",
  "speaking",
  "error",
];

function readStoredThread(): string {
  try {
    return localStorage.getItem(THREAD_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

function storeActiveThread(id: string): void {
  try {
    localStorage.setItem(THREAD_STORAGE_KEY, id);
  } catch {
    // ignore storage failures
  }
}

function readChromeHidden(): boolean {
  try {
    return localStorage.getItem(CHROME_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function storeChromeHidden(hidden: boolean): void {
  try {
    localStorage.setItem(CHROME_STORAGE_KEY, hidden ? "1" : "0");
  } catch {
    // ignore storage failures
  }
}

function readStoredWorkspace(): Workspace {
  try {
    const value = localStorage.getItem(WORKSPACE_STORAGE_KEY);
    if (
      value === "life" ||
      value === "dna" ||
      value === "memory" ||
      value === "settings" ||
      value === "chat"
    ) {
      return value;
    }
  } catch {
    // ignore storage failures
  }
  return "chat";
}

function storeWorkspace(workspace: Workspace): void {
  try {
    localStorage.setItem(WORKSPACE_STORAGE_KEY, workspace);
  } catch {
    // ignore storage failures
  }
}

export default function App() {
  const [phase, setPhase] = useState<Phase>("loading");
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [modelInfo, setModelInfo] = useState<ModelInfo | null>(null);
  const [providerInfo, setProviderInfo] = useState<ProviderInfo | null>(null);
  const [providerOpen, setProviderOpen] = useState(false);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string>("");
  const [session, dispatch] = useReducer(sessionReducer, undefined, emptySession);
  const [input, setInput] = useState("");
  const [slashDismissed, setSlashDismissed] = useState(false);
  const [slashSelected, setSlashSelected] = useState(0);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [coreFocus, setCoreFocus] = useState(false);
  const [workspace, setWorkspace] = useState<Workspace>(readStoredWorkspace);
  const [previewState, setPreviewState] = useState<OrbState | null>(null);
  const [chromeHidden, setChromeHidden] = useState(readChromeHidden);
  const [loginError, setLoginError] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const speech = useSpeech();

  useEffect(() => {
    const media = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (!media) return;
    setReducedMotion(media.matches);
    const handler = (event: MediaQueryListEvent) => setReducedMotion(event.matches);
    media.addEventListener?.("change", handler);
    return () => media.removeEventListener?.("change", handler);
  }, []);

  const refreshThreads = useCallback(async () => {
    try {
      const response = await getThreads();
      setThreads(response.threads || []);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
      }
    }
  }, []);

  const refreshTools = useCallback(async () => {
    try {
      const response = await getTools();
      setTools(response.tools || []);
    } catch {
      // tool dock degrades to empty until host returns
    }
  }, []);

  const bootstrap = useCallback(async () => {
    setPhase("loading");
    setLoginError("");
    try {
      const healthInfo = await getHealth();
      setHealth(healthInfo);
      const [modelRes, providerRes, toolsRes, threadsRes] = await Promise.all([
        getModel().catch(() => null),
        getProvider().catch(() => null),
        getTools().catch(() => null),
        getThreads().catch(() => null),
      ]);
      if (modelRes) setModelInfo(modelRes);
      if (providerRes) setProviderInfo(providerRes);
      if (toolsRes) setTools(toolsRes.tools || []);
      const threadList = threadsRes?.threads || [];
      setThreads(threadList);
      let nextId = readStoredThread() || newThreadId();
      let loaded = false;
      if (nextId && threadList.some((thread) => thread.id === nextId)) {
        try {
          const detail = await getThread(nextId);
          dispatch({ type: "load", items: threadToItems(detail.thread) });
          loaded = true;
        } catch {
          loaded = false;
        }
      }
      if (!loaded) {
        dispatch({ type: "reset" });
        nextId = nextId || newThreadId();
      }
      setActiveThreadId(nextId);
      storeActiveThread(nextId);
      await speech.refreshHostVoice();
      setPhase("ready");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
      } else {
        setPhase("offline");
      }
    }
  }, [speech]);

  useEffect(() => {
    void bootstrap();
    // Run once on load; bootstrap intentionally captures initial callbacks.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    storeWorkspace(workspace);
  }, [workspace]);

  const handleAuthLost = useCallback(() => {
    abortRef.current?.abort();
    setCoreFocus(false);
    setPhase("login");
  }, []);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (phase !== "ready") return;
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && coreFocus && !voiceOpen && !providerOpen) {
        event.preventDefault();
        setCoreFocus(false);
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        abortRef.current?.abort();
        dispatch({ type: "reset" });
        const id = newThreadId();
        setActiveThreadId(id);
        storeActiveThread(id);
        setInput("");
        setSidebarOpen(false);
        setCoreFocus(false);
        setWorkspace("chat");
        return;
      }
      const target = event.target as HTMLElement | null;
      const typing =
        target !== null &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (
        !typing &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        event.key.toLowerCase() === "f" &&
        workspace === "chat"
      ) {
        event.preventDefault();
        setSidebarOpen(false);
        setCoreFocus((value) => !value);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [phase, coreFocus, voiceOpen, workspace, providerOpen]);

  async function handleLogin(code: string) {
    setLoginBusy(true);
    setLoginError("");
    try {
      await webLogin(code);
      await bootstrap();
    } catch (exc) {
      setLoginError(exc instanceof Error ? exc.message : "Pairing failed.");
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleLogout() {
    abortRef.current?.abort();
    try {
      await webLogout();
    } catch {
      // Clearing local state is still safe if the session already expired.
    }
    speech.stop();
    dispatch({ type: "reset" });
    setHealth(null);
    setModelInfo(null);
    setProviderInfo(null);
    setTools([]);
    setThreads([]);
    setVoiceOpen(false);
    setProviderOpen(false);
    setCoreFocus(false);
    setSidebarOpen(false);
    setPhase("login");
  }

  function toggleChromeHidden() {
    setSidebarOpen(false);
    setChromeHidden((value) => {
      const next = !value;
      storeChromeHidden(next);
      return next;
    });
  }

  function openCoreFocus() {
    setSidebarOpen(false);
    setCoreFocus(true);
  }

  function switchWorkspace(next: Workspace) {
    setSidebarOpen(false);
    setCoreFocus(false);
    setWorkspace(next);
  }

  function newThread() {
    abortRef.current?.abort();
    dispatch({ type: "reset" });
    const id = newThreadId();
    setActiveThreadId(id);
    storeActiveThread(id);
    setInput("");
    setSidebarOpen(false);
    setWorkspace("chat");
  }

  async function openThread(id: string) {
    setWorkspace("chat");
    if (id === activeThreadId) {
      setSidebarOpen(false);
      return;
    }
    abortRef.current?.abort();
    try {
      const detail = await getThread(id);
      dispatch({ type: "load", items: threadToItems(detail.thread) });
      setActiveThreadId(id);
      storeActiveThread(id);
      setSidebarOpen(false);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
        return;
      }
      dispatch({
        type: "note",
        text: exc instanceof Error ? exc.message : "Could not open thread.",
        tone: "error",
      });
    }
  }

  async function handleModelChange(model: string) {
    try {
      await setModel(model);
      const info = await getModel();
      setModelInfo(info);
      setProviderInfo((previous) =>
        previous ? { ...previous, model: info.model } : previous,
      );
      setHealth((previous) =>
        previous ? { ...previous, model: info.model, backend: info.backend } : previous,
      );
      dispatch({ type: "note", text: `Brain switched to ${info.model}.`, tone: "success" });
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
        return;
      }
      dispatch({
        type: "note",
        text: exc instanceof Error ? exc.message : "Could not switch model.",
        tone: "error",
      });
    }
  }

  async function handleProviderApplied(message: string) {
    setProviderOpen(false);
    const [modelRes, providerRes] = await Promise.all([
      getModel().catch(() => null),
      getProvider().catch(() => null),
    ]);
    if (modelRes) {
      setModelInfo(modelRes);
      setHealth((previous) =>
        previous
          ? { ...previous, model: modelRes.model, backend: modelRes.backend }
          : previous,
      );
    }
    if (providerRes) setProviderInfo(providerRes);
    dispatch({ type: "note", text: message || "Brain updated.", tone: "success" });
  }

  async function handleApproval(
    approvalId: string,
    decision: "approve" | "deny" | "always",
  ) {
    try {
      await resolveApproval(approvalId, decision);
      dispatch({ type: "approval_resolved", approvalId, decision });
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
        return;
      }
      dispatch({
        type: "note",
        text: exc instanceof Error ? exc.message : "Approval failed.",
        tone: "error",
      });
    }
  }

  function handleToolResult(name: string, toolInput: string, result: string) {
    dispatch({ type: "tool_result", name, input: toolInput, result });
  }

  async function submitRaw(raw: string) {
    const text = raw.trim();
    if (!text || session.running) return;
    setPreviewState(null);
    const direct = text.toLowerCase();
    if (
      direct === "/life" ||
      direct === "/dna" ||
      direct === "/memory" ||
      direct === "/settings"
    ) {
      setInput("");
      setSlashDismissed(false);
      setSlashSelected(0);
      switchWorkspace(direct.slice(1) as Workspace);
      return;
    }
    setInput("");
    setSlashDismissed(false);
    setSlashSelected(0);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    if (text.startsWith("/")) {
      const name = text.split(/\s+/, 1)[0].toLowerCase();
      if (name === "/new") {
        newThread();
        return;
      }
      if (name === "/clear") {
        dispatch({ type: "reset" });
        return;
      }
      if (name === "/help") {
        dispatch({ type: "note", text: helpText(), tone: "system" });
        return;
      }
      try {
        const response = await runCommand(text);
        dispatch({
          type: "command",
          text,
          output: response.output || "(no output)",
        });
        if (name === "/voice") await speech.refreshHostVoice();
        if (name === "/tools") await refreshTools();
        await refreshThreads();
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          setPhase("login");
          return;
        }
        dispatch({
          type: "note",
          text: exc instanceof Error ? exc.message : "Command failed.",
          tone: "error",
        });
      }
      return;
    }

    const controller = new AbortController();
    abortRef.current = controller;
    dispatch({ type: "start_run", text });
    let finalText = "";
    let completed = false;
    const onEvent = (event: GridEvent) => {
      dispatch({ type: "event", event });
      if (event.type === "TEXT_MESSAGE_CONTENT") {
        finalText += String(event.delta || "");
      }
      if (event.type === "RUN_FINISHED") completed = true;
    };
    try {
      await streamAgent(
        text,
        activeThreadId,
        newRunId(),
        onEvent,
        controller.signal,
      );
      if (!completed) {
        dispatch({
          type: "stop",
          reason: "Connection closed before the run finished.",
        });
      }
    } catch (exc) {
      if (exc instanceof DOMException && exc.name === "AbortError") {
        dispatch({ type: "stop", reason: "Run stopped." });
      } else if (exc instanceof ApiError && exc.status === 401) {
        dispatch({ type: "stop" });
        setPhase("login");
      } else {
        dispatch({
          type: "stop",
          reason: exc instanceof Error ? exc.message : "Run failed.",
        });
      }
    } finally {
      abortRef.current = null;
      if (completed && finalText && speech.settings.autoSpeak) {
        void speech.speak(finalText);
      }
      await refreshThreads();
    }
  }

  function stopRun() {
    if (abortRef.current) {
      abortRef.current.abort();
    } else {
      dispatch({ type: "stop", reason: "Run stopped." });
    }
  }

  const palette = useMemo(
    () => (slashDismissed ? null : buildSlashPalette(input)),
    [input, slashDismissed],
  );
  const liveOrbState = deriveOrbState(session, speech.speaking);
  const orbState = previewState ?? liveOrbState;

  function cyclePreviewState() {
    setPreviewState((current) => {
      const index = PREVIEW_STATES.indexOf(current);
      return PREVIEW_STATES[(index + 1) % PREVIEW_STATES.length];
    });
  }
  const approvals = pendingApprovals(session.items);
  const activeThreadTitle =
    threads.find((thread) => thread.id === activeThreadId)?.title || "New briefing";

  function applySuggestion(index: number) {
    if (!palette || !palette.entries[index]) return;
    const entry = palette.entries[index];
    setInput(entry.insertText);
    setSlashSelected(0);
  }

  function updateComposerInput(value: string, element?: HTMLTextAreaElement) {
    setInput(value);
    setSlashSelected(0);
    setSlashDismissed(false);
    if (element) {
      element.style.height = "auto";
      element.style.height = `${Math.min(180, element.scrollHeight)}px`;
    }
  }

  function handleComposerKeyDown(
    event: React.KeyboardEvent<HTMLTextAreaElement>,
  ) {
    const directInput = input.trim().toLowerCase();
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      (directInput === "/life" ||
        directInput === "/dna" ||
        directInput === "/memory" ||
        directInput === "/settings")
    ) {
      event.preventDefault();
      void submitRaw(input);
      return;
    }
    if (palette && palette.entries.length) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setSlashSelected((value) => (value + 1) % palette.entries.length);
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setSlashSelected((value) =>
          (value - 1 + palette.entries.length) % palette.entries.length,
        );
        return;
      }
      if (event.key === "Tab") {
        event.preventDefault();
        applySuggestion(slashSelected);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        setSlashDismissed(true);
        return;
      }
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        const entry = palette.entries[Math.min(slashSelected, palette.entries.length - 1)];
        const exact =
          entry.executeText &&
          input.trim().toLowerCase() === entry.executeText.toLowerCase();
        if (exact && entry.executeText) {
          void submitRaw(entry.executeText);
        } else {
          applySuggestion(slashSelected);
        }
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitRaw(input);
    }
  }

  if (phase === "loading") {
    return (
      <div className="boot-screen">
        <AmbientBackground reducedMotion={reducedMotion} />
        <div className="login-grid" />
        <div className="login-nebula nebula-one" />
        <div className="boot-core">
          <div className="boot-ring" />
          <img src="/grid-mark.svg" alt="" />
        </div>
        <span className="eyebrow">GRID // COMMAND DECK</span>
        <h1>Establishing local link…</h1>
        <p>Checking host health, memory and tool array.</p>
      </div>
    );
  }

  if (phase === "login" || phase === "offline") {
    return (
      <LoginScreen
        onLogin={handleLogin}
        error={phase === "offline" ? "" : loginError}
        busy={loginBusy}
        hostOffline={phase === "offline"}
        onRetryHealth={() => void bootstrap()}
        reducedMotion={reducedMotion}
      />
    );
  }

  return (
    <div className="app-backdrop">
      <AmbientBackground reducedMotion={reducedMotion} />
      <div className="bg-aurora aurora-a" />
      <div className="bg-aurora aurora-b" />
      <div className="bg-aurora aurora-c" />
      <div className="bg-grid" />
      <div className="bg-horizon" />
      <div
        className={`app-shell ${chromeHidden ? "chrome-hidden" : ""} ${
          workspace !== "chat" ? "workspace-mode" : ""
        }`}
      >
        {sidebarOpen ? (
          <button
            type="button"
            className="mobile-backdrop"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close menu"
          />
        ) : null}
        <Sidebar
          health={health}
          modelInfo={modelInfo}
          providerInfo={providerInfo}
          threads={threads}
          activeThreadId={activeThreadId}
          onNewThread={newThread}
          onOpenThread={(id) => void openThread(id)}
          onRefreshThreads={() => void refreshThreads()}
          onModelChange={(model) => void handleModelChange(model)}
          onOpenProvider={() => setProviderOpen(true)}
          onLogout={() => void handleLogout()}
          speech={speech}
          onOpenVoice={() => setVoiceOpen(true)}
          workspace={workspace}
          onWorkspaceChange={switchWorkspace}
          open={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
        />

        <main className="main-panel panel">
          <header className="topbar">
            <button
              type="button"
              className="icon-btn mobile-only menu-trigger"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>
            <div className="topbar-title">
              <span className="eyebrow">
                {workspace === "chat"
                  ? "THREAD // ACTIVE"
                  : `WORKSPACE // ${workspace.toUpperCase()}`}
              </span>
              <strong>
                {workspace === "chat"
                  ? activeThreadTitle
                  : workspace === "life"
                    ? "Autonomous life loop"
                    : workspace === "dna"
                      ? "DNA evolution bus"
                      : workspace === "memory"
                        ? "Layered memory"
                        : "Host settings"}
              </strong>
            </div>
            <nav className="workspace-nav" aria-label="Workspaces">
              <button
                type="button"
                className={`workspace-tab ${workspace === "chat" ? "active" : ""}`}
                aria-current={workspace === "chat" ? "page" : undefined}
                onClick={() => switchWorkspace("chat")}
                title="Chat workspace"
              >
                <MessageSquare size={13} />
                <span>Chat</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "life" ? "active" : ""}`}
                aria-current={workspace === "life" ? "page" : undefined}
                onClick={() => switchWorkspace("life")}
                title="GRID Life workspace"
              >
                <Activity size={13} />
                <span>Life</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "dna" ? "active" : ""}`}
                aria-current={workspace === "dna" ? "page" : undefined}
                onClick={() => switchWorkspace("dna")}
                title="DNA workspace"
              >
                <GitBranch size={13} />
                <span>DNA</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "memory" ? "active" : ""}`}
                aria-current={workspace === "memory" ? "page" : undefined}
                onClick={() => switchWorkspace("memory")}
                title="Memory browser"
              >
                <Database size={13} />
                <span>Memory</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "settings" ? "active" : ""}`}
                aria-current={workspace === "settings" ? "page" : undefined}
                onClick={() => switchWorkspace("settings")}
                title="Host settings"
              >
                <Settings size={13} />
                <span>Settings</span>
              </button>
            </nav>
            <div className="topbar-right">
              {workspace === "chat" ? (
                <>
                  <span
                    className={`status-pill ${
                      session.running ? "running" : session.errorFlag ? "error" : "ready"
                    }`}
                  >
                    <i />
                    {session.status}
                  </span>
                  {session.running ? (
                    <button type="button" className="ghost-btn stop-run" onClick={stopRun}>
                      <Square size={12} /> Stop run
                    </button>
                  ) : null}
                </>
              ) : null}
              <button
                type="button"
                className={`icon-btn topbar-toggle ${chromeHidden ? "active" : ""}`}
                onClick={toggleChromeHidden}
                title={chromeHidden ? "Show sidebars" : "Hide sidebars"}
                aria-label={chromeHidden ? "Show sidebars" : "Hide sidebars"}
                aria-pressed={chromeHidden}
              >
                {chromeHidden ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
              </button>
              {workspace === "chat" ? (
                <button
                  type="button"
                  className="ghost-btn core-launch-btn"
                  onClick={openCoreFocus}
                  title="Fullscreen core (F)"
                >
                  <Maximize2 size={13} />
                  <span>Core</span>
                </button>
              ) : null}
            </div>
          </header>

          {workspace === "chat" ? (
            <>
              <OrbDeck
                orbState={orbState}
                status={session.status}
                health={health}
                modelInfo={modelInfo}
                providerInfo={providerInfo}
                speech={speech}
                onOpenVoice={() => setVoiceOpen(true)}
                onOpenProvider={() => setProviderOpen(true)}
                onExpand={openCoreFocus}
                reducedMotion={reducedMotion}
                toolCount={tools.length}
                previewState={previewState}
                onCyclePreview={cyclePreviewState}
              />

              <ChatStream
                items={session.items}
                speaking={speech.speaking}
                speakingId={speech.speakingId}
                onSpeak={(text, id) => void speech.speak(text, id)}
                onStopSpeaking={speech.stop}
                onApprove={(id) => handleApproval(id, "approve")}
                onDeny={(id) => handleApproval(id, "deny")}
                onAlways={(id) => handleApproval(id, "always")}
                onPrompt={(text) => void submitRaw(text)}
              />

              <div className="composer-area">
                {palette ? (
                  <SlashPalette
                    palette={palette}
                    selected={Math.min(slashSelected, Math.max(0, palette.entries.length - 1))}
                    onSelect={setSlashSelected}
                    onApply={applySuggestion}
                  />
                ) : null}
                <div className="composer-shell">
                  <div className="composer-prompt-glyph">▸</div>
                  <textarea
                    ref={textareaRef}
                    className="composer-input"
                    rows={2}
                    placeholder={
                      session.running
                        ? "GRID is working…"
                        : "Directive for GRID… type / for commands"
                    }
                    value={input}
                    onChange={(event) =>
                      updateComposerInput(event.target.value, event.currentTarget)
                    }
                    onKeyDown={handleComposerKeyDown}
                  />
                  <button
                    type="button"
                    className={`send-btn ${session.running ? "stop" : ""}`}
                    onClick={() => (session.running ? stopRun() : void submitRaw(input))}
                    aria-label={session.running ? "Stop run" : "Send directive"}
                    title={session.running ? "Stop run" : "Send directive"}
                  >
                    {session.running ? <Square size={16} /> : <Send size={17} />}
                  </button>
                </div>
                <div className="composer-meta">
                  <span>
                    <kbd>/</kbd> commands · <kbd>Shift</kbd>+<kbd>Enter</kbd> newline ·{" "}
                    <kbd>⌘K</kbd> new thread · <kbd>F</kbd> core
                  </span>
                  <span className="composer-voice-hint">
                    <Volume2 size={12} /> {speech.effectiveLabel}
                  </span>
                </div>
                <ToolDock tools={tools} onResult={handleToolResult} />
              </div>
            </>
          ) : workspace === "life" ? (
            <LifeWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "dna" ? (
            <DnaWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "memory" ? (
            <MemoryWorkspace onAuthLost={handleAuthLost} />
          ) : (
            <SettingsWorkspace
              health={health}
              modelInfo={modelInfo}
              providerInfo={providerInfo}
              speech={speech}
              onOpenProvider={() => setProviderOpen(true)}
              onOpenVoice={() => setVoiceOpen(true)}
              onAuthLost={handleAuthLost}
            />
          )}
        </main>

        {workspace === "chat" ? (
          <RightRail
            state={session}
            orbState={orbState}
            approvals={approvals}
            onApprove={(id) => handleApproval(id, "approve")}
            onDeny={(id) => handleApproval(id, "deny")}
            onAlways={(id) => handleApproval(id, "always")}
          />
        ) : null}

      </div>

      {workspace === "chat" ? (
        <CoreFocus
          open={coreFocus}
          orbState={orbState}
          status={session.status}
          health={health}
          modelInfo={modelInfo}
          speech={speech}
          onOpenVoice={() => setVoiceOpen(true)}
          onExit={() => setCoreFocus(false)}
          reducedMotion={reducedMotion}
          toolCount={tools.length}
          previewState={previewState}
          onCyclePreview={cyclePreviewState}
          items={session.items}
          running={session.running}
          input={input}
          onInputChange={updateComposerInput}
          onSubmit={(text) => void submitRaw(text)}
          onStop={stopRun}
          onComposerKeyDown={handleComposerKeyDown}
          palette={palette}
          slashSelected={slashSelected}
          onSlashSelect={setSlashSelected}
          onSlashApply={applySuggestion}
          onApprove={(id) => handleApproval(id, "approve")}
          onDeny={(id) => handleApproval(id, "deny")}
          onAlways={(id) => handleApproval(id, "always")}
        />
      ) : null}
      <VoiceModal open={voiceOpen} onClose={() => setVoiceOpen(false)} speech={speech} />
      {providerOpen ? (
        <ProviderModal
          info={providerInfo}
          currentModels={modelInfo?.models || []}
          onClose={() => setProviderOpen(false)}
          onApplied={handleProviderApplied}
          onAuthLost={handleAuthLost}
        />
      ) : null}
    </div>
  );
}
