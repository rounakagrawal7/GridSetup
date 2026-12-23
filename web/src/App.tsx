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
  Bell,
  BellRing,
  BrainCircuit,
  CalendarClock,
  ClipboardCheck,
  Database,
  FileText,
  Film,
  GitBranch,
  Image as ImageIcon,
  Layers,
  Maximize2,
  Menu,
  MessageCircleQuestion,
  MessageSquare,
  Mic,
  MousePointerClick,
  Music,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  Play,
  RefreshCw,
  Send,
  Settings,
  Sparkles,
  Square,
  Volume2,
  X,
} from "lucide-react";
import {
  ApiError,
  cancelAgent,
  deleteThread as deleteThreadApi,
  getCommands,
  getHealth,
  getModel,
  getProvider,
  getRuns,
  getThread,
  getThreads,
  getTools,
  newRunId,
  newThreadId,
  resolveApproval,
  resumeAgent,
  runCommand,
  setModel,
  steerAgent,
  streamAgent,
  uploadAttachment,
  webLogin,
  webLogout,
} from "./api";
import { helpText, buildSlashPalette, mergeSlashCommands, SLASH_COMMANDS, WEB_CLIENT_COMMANDS, type SlashCommand } from "./commands";
import { contextChipLabel, contextLevel } from "./context";
import { useDictation } from "./dictation";
import {
  deriveOrbState,
  emptySession,
  pendingApprovals,
  sessionReducer,
  threadToItems,
} from "./events";
import {
  loadNotificationsEnabled,
  notificationsSupported,
  notifyGridEvent,
  requestNotificationsEnabled,
  saveNotificationsEnabled,
} from "./notifications";
import { suggestNextPrompt } from "./suggestions";
import { loadSoundEnabled, playSound, saveSoundEnabled, type SoundCue } from "./sounds";
import { useSpeech } from "./speech";
import {
  loadVoiceModePrefs,
  saveVoiceModePrefs,
  useVoiceEnergy,
  useVoiceMode,
  type VoiceModePrefs,
} from "./voice";
import type {
  AgentRunSummary,
  AttachmentKind,
  ChatItem,
  GridEvent,
  HealthInfo,
  ModelInfo,
  OrbState,
  PendingAttachment,
  ProviderInfo,
  ThreadSummary,
  ToolInfo,
  UserAttachment,
  Workspace,
} from "./types";
import { ChatStream } from "./components/ChatStream";
import { AmbientBackground } from "./components/AmbientBackground";
import { CanvasWorkspace } from "./components/CanvasWorkspace";
import { CinematicMode } from "./components/CinematicMode";
import { CoreFocus } from "./components/CoreFocus";
import { DnaWorkspace } from "./components/DnaWorkspace";
import { LifeWorkspace } from "./components/LifeWorkspace";
import { LoginScreen } from "./components/LoginScreen";
import { MeetingsWorkspace } from "./components/MeetingsWorkspace";
import { MemoryWorkspace } from "./components/MemoryWorkspace";
import { OrbDeck } from "./components/OrbDeck";
import { PilotWorkspace } from "./components/PilotWorkspace";
import { ProviderModal } from "./components/ProviderModal";
import { ReviewsWorkspace } from "./components/ReviewsWorkspace";
import { RightRail } from "./components/RightRail";
import { SettingsWorkspace } from "./components/SettingsWorkspace";
import { SideChat } from "./components/SideChat";
import { Sidebar } from "./components/Sidebar";
import { SlashPalette } from "./components/SlashPalette";
import { ToolDock } from "./components/ToolDock";
import { VoiceModeBar } from "./components/VoiceModeBar";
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

function isAbortError(value: unknown): boolean {
  return (
    (value instanceof DOMException && value.name === "AbortError") ||
    (value instanceof Error && value.name === "AbortError")
  );
}

function waitWithAbort(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, Math.max(0, ms));
    function onAbort() {
      window.clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    signal.addEventListener("abort", onAbort, { once: true });
  });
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
      value === "canvas" ||
      value === "meetings" ||
      value === "pilot" ||
      value === "reviews" ||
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

const TEXT_EXTENSIONS = new Set([
  "txt", "md", "markdown", "json", "csv", "tsv", "log", "py", "js", "jsx",
  "ts", "tsx", "css", "html", "htm", "xml", "yaml", "yml", "toml", "ini",
  "cfg", "sh", "ps1", "bat", "sql", "c", "cpp", "h", "java", "kt", "go",
  "rs", "rb", "php", "env", "gitignore",
]);

function isTextFile(file: File): boolean {
  if (file.type.startsWith("text/")) return true;
  if (
    ["application/json", "application/xml", "application/javascript", "application/x-yaml"].includes(
      file.type,
    )
  ) {
    return true;
  }
  const ext = file.name.toLowerCase().split(".").pop() || "";
  return TEXT_EXTENSIONS.has(ext);
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("Could not read file."));
    reader.readAsDataURL(file);
  });
}

function formatBytes(size: number): string {
  if (!Number.isFinite(size) || size <= 0) return "";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function attachmentIcon(kind: AttachmentKind) {
  if (kind === "image") return <ImageIcon size={14} />;
  if (kind === "video") return <Film size={14} />;
  if (kind === "audio") return <Music size={14} />;
  return <FileText size={14} />;
}

function defaultAttachmentPrompt(attachments: PendingAttachment[]): string {
  if (attachments.some((item) => item.kind === "image")) {
    return "Analyze the attached image.";
  }
  if (attachments.some((item) => item.kind === "video")) {
    return "Analyze the attached video.";
  }
  if (attachments.some((item) => item.kind === "text")) {
    return "Summarize the attached file.";
  }
  if (attachments.some((item) => item.kind === "document")) {
    return "Read and summarize the attached document.";
  }
  return "Inspect the attached files.";
}

function buildWirePrompt(text: string, attachments: PendingAttachment[]): string {
  const base = text.trim() || defaultAttachmentPrompt(attachments);
  if (!attachments.length) return base;
  const blocks = attachments.map((item) => {
    if (item.kind === "text") {
      return `[Attached file: ${item.name}]\n---\n${item.text || ""}\n---`;
    }
    if (item.kind === "image") {
      return `[Attached image: ${item.path || item.name}]\nUse analyze_image on the attached path if needed.`;
    }
    if (item.kind === "video") {
      return `[Attached video: ${item.path || item.name}]\nUse video_analyze on the attached path if needed.`;
    }
    if (item.kind === "document") {
      return `[Attached document: ${item.path || item.name}]\nUse document_read on the attached path if needed.`;
    }
    if (item.kind === "audio") {
      return `[Attached audio: ${item.path || item.name}]`;
    }
    return `[Attached file: ${item.path || item.name}]`;
  });
  return `${blocks.join("\n\n")}\n\n${base}`;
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
  const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
  const [attachBusy, setAttachBusy] = useState(0);
  const [attachError, setAttachError] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [commands, setCommands] = useState<SlashCommand[]>(() =>
    mergeSlashCommands(SLASH_COMMANDS, WEB_CLIENT_COMMANDS),
  );
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string>("");
  const [session, dispatch] = useReducer(sessionReducer, undefined, emptySession);
  const [input, setInput] = useState("");
  const [slashDismissed, setSlashDismissed] = useState(false);
  const [slashSelected, setSlashSelected] = useState(0);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sideChatOpen, setSideChatOpen] = useState(false);
  const [notificationsEnabled, setNotificationsEnabled] = useState(
    loadNotificationsEnabled,
  );
  const notifySupported = useMemo(() => notificationsSupported(), []);
  const [coreFocus, setCoreFocus] = useState(false);
  const [workspace, setWorkspace] = useState<Workspace>(readStoredWorkspace);
  const [previewState, setPreviewState] = useState<OrbState | null>(null);
  const [chromeHidden, setChromeHidden] = useState(readChromeHidden);
  const [loginError, setLoginError] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [voicePrefs, setVoicePrefs] = useState<VoiceModePrefs>(loadVoiceModePrefs);
  const [soundEnabled, setSoundEnabled] = useState(loadSoundEnabled);
  const [cinematic, setCinematic] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const activeRunRef = useRef<{
    runId: string;
    threadId: string;
    after: number;
  } | null>(null);
  const [reconnectState, setReconnectState] = useState<{
    runId: string;
    threadId: string;
    attempt: number;
  } | null>(null);
  const [attachableRun, setAttachableRun] = useState<AgentRunSummary | null>(
    null,
  );
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dragDepthRef = useRef(0);
  const attachmentsRef = useRef<PendingAttachment[]>([]);
  attachmentsRef.current = attachments;
  const speech = useSpeech();
  const soundRef = useRef(soundEnabled);
  soundRef.current = soundEnabled;
  const playCue = useCallback((cue: SoundCue) => {
    playSound(cue, soundRef.current);
  }, []);
  const voicePrefsRef = useRef(voicePrefs);
  voicePrefsRef.current = voicePrefs;
  const voiceActiveRef = useRef(false);
  voiceActiveRef.current =
    phase === "ready" && (voicePrefs.voiceMode || voicePrefs.wakeEnabled);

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
      const [modelRes, providerRes, toolsRes, threadsRes, runsRes, commandsRes] = await Promise.all([
        getModel().catch(() => null),
        getProvider().catch(() => null),
        getTools().catch(() => null),
        getThreads().catch(() => null),
        getRuns(true).catch(() => null),
        getCommands().catch(() => null),
      ]);
      if (modelRes) setModelInfo(modelRes);
      if (providerRes) setProviderInfo(providerRes);
      if (toolsRes) setTools(toolsRes.tools || []);
      if (commandsRes?.commands?.length) {
        setCommands(mergeSlashCommands(commandsRes.commands, WEB_CLIENT_COMMANDS));
      }
      const threadList = threadsRes?.threads || [];
      setThreads(threadList);
      let nextId = readStoredThread() || newThreadId();
      const activeRuns = runsRes?.runs || [];
      let activeForThread = activeRuns.find(
        (run) => String(run.threadId || "") === nextId,
      );
      if (
        !activeForThread &&
        activeRuns.length > 0 &&
        !threadList.some((thread) => thread.id === nextId)
      ) {
        activeForThread = activeRuns[0];
      }
      let loaded = false;
      if (activeForThread) {
        nextId = String(activeForThread.threadId || nextId);
        setActiveThreadId(nextId);
        storeActiveThread(nextId);
        let activePrior: ChatItem[] | undefined;
        if (threadList.some((thread) => thread.id === nextId)) {
          try {
            const detail = await getThread(nextId);
            activePrior = threadToItems(detail.thread);
          } catch {
            activePrior = [];
          }
        } else {
          activePrior = [];
        }
        await speech.refreshHostVoice();
        setPhase("ready");
        void attachRun(activeForThread, activePrior);
        return;
      }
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
      setAttachableRun(activeRuns[0] || null);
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
    if (phase !== "login" || loginBusy) return;
    const params = new URLSearchParams(window.location.search);
    const code = (params.get("pair") || "").replace(/\D/g, "").slice(0, 6);
    if (code.length !== 6) return;
    const clean = new URL(window.location.href);
    clean.searchParams.delete("pair");
    window.history.replaceState(
      {},
      "",
      clean.pathname + clean.search + clean.hash,
    );
    void handleLogin(code);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, loginBusy]);

  useEffect(() => {
    if (phase !== "ready" || session.running || activeRunRef.current) return;
    let disposed = false;
    const refreshActive = async () => {
      if (disposed || activeRunRef.current) return;
      try {
        const result = await getRuns(true);
        if (disposed || activeRunRef.current) return;
        setAttachableRun((result.runs || [])[0] || null);
      } catch {
        // active-run polling is best-effort
      }
    };
    void refreshActive();
    const timer = window.setInterval(() => {
      if (!document.hidden) void refreshActive();
    }, 5000);
    return () => {
      disposed = true;
      window.clearInterval(timer);
    };
  }, [phase, session.running, activeThreadId]);

  useEffect(() => {
    storeWorkspace(workspace);
  }, [workspace]);

  const handleAuthLost = useCallback(() => {
    abortRef.current?.abort();
    setCoreFocus(false);
    setPhase("login");
  }, []);

  const appendDictation = useCallback((text: string) => {
    const clean = text.trim();
    if (!clean) return;
    setInput((previous) => {
      const base = previous.trimEnd();
      return base ? `${base} ${clean}` : clean;
    });
    setSlashDismissed(false);
    setSlashSelected(0);
  }, []);

  const dictation = useDictation({
    onFinalTranscript: appendDictation,
    onAuthLost: handleAuthLost,
  });

  const voiceModeActive = phase === "ready" && voicePrefs.voiceMode;
  const wakeActive = phase === "ready" && voicePrefs.wakeEnabled;
  const voice = useVoiceMode({
    voiceMode: voiceModeActive,
    wakeEnabled: wakeActive,
    wakePhrase: voicePrefs.wakePhrase,
    paused: session.running || speech.speaking,
    running: session.running,
    speaking: speech.speaking,
    onCommand: (text) => {
      void submitRaw(text);
    },
    onWake: () => playCue("wake"),
    onAuthLost: handleAuthLost,
  });
  const voiceEnergy = useVoiceEnergy(voice.active, speech.speaking);

  function updateVoicePrefs(patch: Partial<VoiceModePrefs>) {
    setVoicePrefs((previous) => {
      const next = { ...previous, ...patch };
      saveVoiceModePrefs(next);
      return next;
    });
  }

  function changeVoiceMode(enabled: boolean) {
    if (enabled) dictation.stop();
    updateVoicePrefs({ voiceMode: enabled });
    playCue(enabled ? "toggle" : "exit");
  }

  function changeWakeEnabled(enabled: boolean) {
    if (enabled) dictation.stop();
    updateVoicePrefs({ wakeEnabled: enabled });
    playCue(enabled ? "toggle" : "exit");
  }

  function changeWakePhrase(phrase: string) {
    updateVoicePrefs({ wakePhrase: phrase });
  }

  function toggleSound() {
    setSoundEnabled((value) => {
      const next = !value;
      saveSoundEnabled(next);
      if (next) playSound("toggle", true);
      return next;
    });
  }

  async function toggleNotifications() {
    if (!notifySupported) return;
    if (notificationsEnabled) {
      saveNotificationsEnabled(false);
      setNotificationsEnabled(false);
      playCue("toggle");
      return;
    }
    const enabled = await requestNotificationsEnabled();
    setNotificationsEnabled(enabled);
    if (enabled) {
      playCue("toggle");
    } else {
      dispatch({
        type: "note",
        text: "Browser notifications were not enabled (permission denied or unavailable).",
        tone: "error",
      });
    }
  }

  function acceptGhostSuggestion() {
    if (!ghostSuggestion) return;
    setInput(ghostSuggestion);
    setSlashDismissed(false);
    setSlashSelected(0);
    textareaRef.current?.focus();
  }

  function openCinematic() {
    setSidebarOpen(false);
    setCoreFocus(false);
    setVoiceOpen(false);
    setProviderOpen(false);
    setCinematic(true);
    playCue("enter");
  }

  function closeCinematic() {
    setCinematic(false);
    playCue("exit");
  }

  useEffect(() => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(180, element.scrollHeight)}px`;
  }, [input]);

  useEffect(
    () => () => {
      for (const item of attachmentsRef.current) {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
      }
    },
    [],
  );

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (phase !== "ready") return;
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && cinematic && !voiceOpen && !providerOpen) {
        event.preventDefault();
        closeCinematic();
        return;
      }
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
        setCinematic(false);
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
        workspace === "chat" &&
        !cinematic
      ) {
        event.preventDefault();
        setSidebarOpen(false);
        setCoreFocus((value) => !value);
      }
      if (
        !typing &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        event.key.toLowerCase() === "c" &&
        workspace === "chat" &&
        !cinematic
      ) {
        event.preventDefault();
        openCinematic();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [phase, coreFocus, voiceOpen, workspace, providerOpen, cinematic]);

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
    dictation.stop();
    updateVoicePrefs({ voiceMode: false, wakeEnabled: false });
    clearAttachments();
    setInput("");
    dispatch({ type: "reset" });
    setHealth(null);
    setModelInfo(null);
    setProviderInfo(null);
    setTools([]);
    setThreads([]);
    setVoiceOpen(false);
    setProviderOpen(false);
    setCoreFocus(false);
    setCinematic(false);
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
    setCinematic(false);
    setCoreFocus(true);
  }

  function switchWorkspace(next: Workspace) {
    setSidebarOpen(false);
    setCoreFocus(false);
    setCinematic(false);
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

  async function deleteThread(id: string) {
    if (session.running && id === activeThreadId) {
      dispatch({
        type: "note",
        text: "Stop the current response before deleting this chat.",
        tone: "error",
      });
      return;
    }
    try {
      await deleteThreadApi(id);
      setThreads((current) => current.filter((thread) => thread.id !== id));
      if (id === activeThreadId) {
        abortRef.current?.abort();
        dispatch({ type: "reset" });
        const nextId = newThreadId();
        setActiveThreadId(nextId);
        storeActiveThread(nextId);
        setSidebarOpen(false);
      }
      dispatch({
        type: "note",
        text: "Chat deleted. Memory, profile and persona were not changed.",
        tone: "success",
      });
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
        return;
      }
      dispatch({
        type: "note",
        text: exc instanceof Error ? exc.message : "Could not delete chat.",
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

  function revokeAttachment(item: PendingAttachment) {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
  }

  function removeAttachment(id: string) {
    setAttachments((previous) => {
      const found = previous.find((item) => item.id === id);
      if (found) revokeAttachment(found);
      return previous.filter((item) => item.id !== id);
    });
  }

  function clearAttachments() {
    setAttachments((previous) => {
      for (const item of previous) revokeAttachment(item);
      return [];
    });
    setAttachError("");
    setDragActive(false);
  }

  async function addFiles(fileList: File[]) {
    if (!fileList.length) return;
    setAttachError("");
    let capacity = Math.max(0, 5 - attachments.length - attachBusy);
    if (capacity <= 0) {
      setAttachError("You can attach up to 5 files per message.");
      return;
    }
    for (const file of fileList) {
      if (capacity <= 0) {
        setAttachError("Only 5 attachments are allowed per message.");
        break;
      }
      if (file.size > 15_000_000) {
        setAttachError(`${file.name} is too large (max 15 MB).`);
        continue;
      }
      capacity -= 1;
      if (isTextFile(file)) {
        try {
          const rawText = await file.text();
          const text =
            rawText.length > 60_000
              ? `${rawText.slice(0, 60_000)}\n[attachment truncated]`
              : rawText;
          setAttachments((previous) => [
            ...previous,
            {
              id: crypto.randomUUID(),
              name: file.name,
              kind: "text",
              mime: file.type || "text/plain",
              size: file.size,
              text,
            },
          ]);
        } catch {
          setAttachError(`Could not read ${file.name}.`);
        }
        continue;
      }
      setAttachBusy((count) => count + 1);
      try {
        const dataUrl = await readFileAsDataUrl(file);
        const base64 = dataUrl.includes(",") ? dataUrl.split(",", 2)[1] : dataUrl;
        const response = await uploadAttachment(
          file.name,
          file.type || "application/octet-stream",
          base64,
        );
        const uploaded = response.file;
        const previewUrl =
          uploaded.kind === "image" ? URL.createObjectURL(file) : undefined;
        setAttachments((previous) => [
          ...previous,
          {
            id: crypto.randomUUID(),
            name: uploaded.name,
            kind: uploaded.kind,
            mime: uploaded.mime,
            size: uploaded.size,
            path: uploaded.path,
            previewUrl,
          },
        ]);
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          setPhase("login");
          return;
        }
        setAttachError(
          exc instanceof Error ? exc.message : `Could not upload ${file.name}.`,
        );
      } finally {
        setAttachBusy((count) => Math.max(0, count - 1));
      }
    }
  }

  async function attachRun(run: AgentRunSummary, preloaded?: ChatItem[]) {
    const runId = String(run.runId || "");
    const threadId = String(run.threadId || "");
    if (!runId || !threadId || activeRunRef.current) return;
    setAttachableRun(null);
    const controller = new AbortController();
    abortRef.current = controller;
    let priorItems: ChatItem[] = [];
    if (preloaded) {
      priorItems = preloaded;
    } else if (threads.some((thread) => thread.id === threadId)) {
      try {
        const detail = await getThread(threadId);
        priorItems = threadToItems(detail.thread);
      } catch {
        priorItems = [];
      }
    }
    setActiveThreadId(threadId);
    storeActiveThread(threadId);
    dispatch({ type: "load", items: priorItems });
    dispatch({
      type: "start_run",
      text: String(run.displayPrompt || run.prompt || "Resumed run"),
    });
    activeRunRef.current = { runId, threadId, after: 0 };
    setReconnectState({ runId, threadId, attempt: 0 });
    dispatch({ type: "set_running", running: true, status: "Reconnecting…" });
    let lastSeq = 0;
    let completed = false;
    let attempts = 0;
    let finalText = "";
    const onEvent = (event: GridEvent) => {
      const seq = Number(event.seq || 0);
      if (seq > lastSeq) {
        lastSeq = seq;
        if (activeRunRef.current?.runId === runId) {
          activeRunRef.current.after = lastSeq;
        }
      }
      setReconnectState((current) => (current ? null : current));
      dispatch({ type: "event", event });
      if (event.type === "TEXT_MESSAGE_CONTENT") {
        finalText += String(event.delta || "");
      }
      if (event.type === "RUN_FINISHED" || event.type === "RUN_ERROR") {
        completed = true;
      }
      notifyGridEvent(event, { finalText });
    };
    try {
      while (!completed && !controller.signal.aborted) {
        try {
          attempts += 1;
          if (attempts > 1) {
            setReconnectState({ runId, threadId, attempt: attempts });
            dispatch({
              type: "set_running",
              running: true,
              status: "Reconnecting…",
            });
            await waitWithAbort(Math.min(2000, 500 * attempts), controller.signal);
          }
          await resumeAgent(runId, threadId, lastSeq, onEvent, controller.signal);
          if (!completed) {
            throw new Error("Connection closed before the run finished.");
          }
        } catch (exc) {
          if (isAbortError(exc) || controller.signal.aborted) {
            dispatch({ type: "stop", reason: "Run stopped." });
            break;
          }
          if (exc instanceof ApiError && exc.status === 401) {
            dispatch({ type: "stop" });
            setPhase("login");
            break;
          }
          if (
            exc instanceof ApiError &&
            (exc.status === 404 || exc.status === 409)
          ) {
            dispatch({
              type: "stop",
              reason: exc.message || "That run is no longer available.",
            });
            break;
          }
          if (attempts >= 8) {
            playCue("error");
            dispatch({
              type: "stop",
              reason:
                exc instanceof Error
                  ? `Connection lost: ${exc.message}`
                  : "Connection lost.",
            });
            break;
          }
          setReconnectState({ runId, threadId, attempt: attempts + 1 });
        }
      }
    } finally {
      if (activeRunRef.current?.runId === runId) {
        activeRunRef.current = null;
      }
      abortRef.current = null;
      setReconnectState(null);
      await refreshThreads();
    }
  }

  async function steerActiveRun(text: string) {
    const info = activeRunRef.current;
    const clean = text.trim();
    if (!info?.runId || !clean) return;
    setInput("");
    setSlashDismissed(false);
    setSlashSelected(0);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    try {
      await steerAgent(info.runId, clean);
      playCue("send");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setPhase("login");
        return;
      }
      if (exc instanceof ApiError && (exc.status === 404 || exc.status === 409)) {
        dispatch({
          type: "note",
          text: "That run finished before the steering arrived. Send it again as a new message.",
          tone: "error",
        });
        return;
      }
      setInput(clean);
      dispatch({
        type: "note",
        text: `Could not queue steering: ${exc instanceof Error ? exc.message : "request failed"}`,
        tone: "error",
      });
    }
  }

  async function submitRaw(raw: string) {
    let text = raw.trim();
    const readyAttachments = attachments;
    if ((!text && !readyAttachments.length) || attachBusy > 0) return;
    if (
      text &&
      !text.startsWith("/") &&
      !readyAttachments.length &&
      activeRunRef.current?.runId
    ) {
      await steerActiveRun(text);
      return;
    }
    if (session.running) return;
    setPreviewState(null);
    const direct = text.toLowerCase();
    if (
      direct === "/life" ||
      direct === "/dna" ||
      direct === "/memory" ||
      direct === "/settings" ||
      direct === "/canvas" ||
      direct === "/meetings" ||
      direct === "/pilot" ||
      direct === "/reviews"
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
        dispatch({ type: "note", text: helpText(commands), tone: "system" });
        return;
      }
      const catalogEntry = commands.find(
        (item) => item.name.toLowerCase() === name,
      );
      if (catalogEntry?.source === "tool") {
        // Tool-only slash commands run through the agent so normal approvals
        // and the deferred tool catalog still apply.
        text = text.slice(1).trimStart();
      } else {
        try {
          const response = await runCommand(text);
          dispatch({
            type: "command",
            text,
            output: response.output || "(no output)",
          });
          if (name === "/voice") await speech.refreshHostVoice();
          if (name === "/tools") await refreshTools();
          if (voiceActiveRef.current && response.output) {
            void speech.speak(response.output);
          }
          await refreshThreads();
        } catch (exc) {
          if (exc instanceof ApiError && exc.status === 401) {
            setPhase("login");
            return;
          }
          playCue("error");
          dispatch({
            type: "note",
            text: exc instanceof Error ? exc.message : "Command failed.",
            tone: "error",
          });
        }
        return;
      }
    }

    const displayText = text || defaultAttachmentPrompt(readyAttachments);
    const wireText = buildWirePrompt(displayText, readyAttachments);
    const userAttachments: UserAttachment[] = readyAttachments.map((item) => ({
      name: item.name,
      kind: item.kind,
      size: item.size,
    }));
    if (readyAttachments.length) clearAttachments();
    playCue("send");

    const controller = new AbortController();
    abortRef.current = controller;
    const runId = newRunId();
    const threadId = activeThreadId;
    activeRunRef.current = { runId, threadId, after: 0 };
    setReconnectState(null);
    setAttachableRun(null);
    dispatch({ type: "start_run", text: displayText, attachments: userAttachments });
    let finalText = "";
    let completed = false;
    let lastSeq = 0;
    let attempts = 0;
    let streamStarted = false;
    const onEvent = (event: GridEvent) => {
      const seq = Number(event.seq || 0);
      if (seq > lastSeq) {
        lastSeq = seq;
        if (activeRunRef.current?.runId === runId) {
          activeRunRef.current.after = lastSeq;
        }
      }
      setReconnectState((current) => (current ? null : current));
      dispatch({ type: "event", event });
      if (event.type === "TEXT_MESSAGE_CONTENT") {
        finalText += String(event.delta || "");
      }
      if (event.type === "RUN_FINISHED" || event.type === "RUN_ERROR") {
        completed = true;
      }
      notifyGridEvent(event, { finalText });
    };
    try {
      while (!completed && !controller.signal.aborted) {
        try {
          if (!streamStarted) {
            streamStarted = true;
            await streamAgent(
              wireText,
              threadId,
              runId,
              onEvent,
              controller.signal,
              displayText,
            );
          } else {
            await resumeAgent(
              runId,
              threadId,
              lastSeq,
              onEvent,
              controller.signal,
            );
          }
          if (!completed) {
            throw new Error("Connection closed before the run finished.");
          }
        } catch (exc) {
          if (isAbortError(exc) || controller.signal.aborted) {
            dispatch({ type: "stop", reason: "Run stopped." });
            break;
          }
          if (exc instanceof ApiError && exc.status === 401) {
            dispatch({ type: "stop" });
            setPhase("login");
            break;
          }
          if (
            exc instanceof ApiError &&
            (exc.status === 404 || exc.status === 409)
          ) {
            dispatch({
              type: "stop",
              reason: exc.message || "Run failed.",
            });
            break;
          }
          attempts += 1;
          if (attempts > 8) {
            playCue("error");
            dispatch({
              type: "stop",
              reason:
                exc instanceof Error
                  ? `Connection lost: ${exc.message}`
                  : "Connection lost.",
            });
            break;
          }
          setReconnectState({ runId, threadId, attempt: attempts });
          dispatch({
            type: "set_running",
            running: true,
            status: "Reconnecting…",
          });
          try {
            await waitWithAbort(
              Math.min(2000, 500 * attempts),
              controller.signal,
            );
          } catch (abortExc) {
            if (isAbortError(abortExc)) {
              dispatch({ type: "stop", reason: "Run stopped." });
              break;
            }
            throw abortExc;
          }
        }
      }
    } finally {
      abortRef.current = null;
      if (activeRunRef.current?.runId === runId) {
        activeRunRef.current = null;
      }
      setReconnectState(null);
      if (completed && finalText) {
        playCue("receive");
        if (speech.settings.autoSpeak || voiceActiveRef.current) {
          void speech.speak(finalText);
        }
      }
      await refreshThreads();
    }
  }

  function stopRun() {
    const info = activeRunRef.current;
    if (info?.runId) {
      void cancelAgent(info.runId).catch(() => undefined);
    }
    if (abortRef.current) {
      abortRef.current.abort();
    } else {
      dispatch({ type: "stop", reason: "Run stopped." });
    }
  }

  const palette = useMemo(
    () => (slashDismissed ? null : buildSlashPalette(input, commands)),
    [input, slashDismissed, commands],
  );
  const ghostSuggestion = useMemo(
    () =>
      suggestNextPrompt(
        session.items,
        input,
        session.running,
        attachments.length > 0,
        palette !== null,
      ),
    [session.items, input, session.running, attachments.length, palette],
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
    threads.find((thread) => thread.id === activeThreadId)?.title || "New chat";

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
        directInput === "/canvas" ||
        directInput === "/memory" ||
        directInput === "/settings")
    ) {
      event.preventDefault();
      void submitRaw(input);
      return;
    }
    if (
      event.key === "Tab" &&
      !event.shiftKey &&
      ghostSuggestion &&
      !input.trim()
    ) {
      event.preventDefault();
      acceptGhostSuggestion();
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

  function renderVoiceBar(compact = false) {
    return (
      <VoiceModeBar
        voice={voice}
        voiceMode={voicePrefs.voiceMode}
        wakeEnabled={voicePrefs.wakeEnabled}
        wakePhrase={voicePrefs.wakePhrase}
        onVoiceModeChange={changeVoiceMode}
        onWakeEnabledChange={changeWakeEnabled}
        onWakePhraseChange={changeWakePhrase}
        energy={voiceEnergy}
        reducedMotion={reducedMotion}
        compact={compact}
      />
    );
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
          onDeleteThread={(id) => void deleteThread(id)}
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
                  ? "Chat"
                  : `${workspace.charAt(0).toUpperCase()}${workspace.slice(1)}`}
              </span>
              <strong>
                {workspace === "chat"
                  ? activeThreadTitle
                  : workspace === "life"
                    ? "Autonomous life"
                    : workspace === "dna"
                      ? "DNA evolution"
                      : workspace === "canvas"
                        ? "Canvas"
                        : workspace === "meetings"
                          ? "Meeting notes"
                          : workspace === "pilot"
                            ? "Pilot mode"
                            : workspace === "reviews"
                              ? "Design & fleet review"
                              : workspace === "memory"
                                ? "Memory"
                                : "Settings"}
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
                className={`workspace-tab ${workspace === "canvas" ? "active" : ""}`}
                aria-current={workspace === "canvas" ? "page" : undefined}
                onClick={() => switchWorkspace("canvas")}
                title="Workspace canvas"
              >
                <Layers size={13} />
                <span>Canvas</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "meetings" ? "active" : ""}`}
                aria-current={workspace === "meetings" ? "page" : undefined}
                onClick={() => switchWorkspace("meetings")}
                title="Meeting Notes workspace"
              >
                <CalendarClock size={13} />
                <span>Meetings</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "pilot" ? "active" : ""}`}
                aria-current={workspace === "pilot" ? "page" : undefined}
                onClick={() => switchWorkspace("pilot")}
                title="Pilot Mode approvals"
              >
                <MousePointerClick size={13} />
                <span>Pilot</span>
              </button>
              <button
                type="button"
                className={`workspace-tab ${workspace === "reviews" ? "active" : ""}`}
                aria-current={workspace === "reviews" ? "page" : undefined}
                onClick={() => switchWorkspace("reviews")}
                title="Design Review and Coding Fleet review cards"
              >
                <ClipboardCheck size={13} />
                <span>Reviews</span>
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
              {notifySupported ? (
                <button
                  type="button"
                  className={`icon-btn topbar-toggle notify-toggle ${
                    notificationsEnabled ? "active" : ""
                  }`}
                  onClick={() => void toggleNotifications()}
                  title={
                    notificationsEnabled
                      ? "Browser notifications are on for approvals and finished runs"
                      : "Enable browser notifications for approvals and finished runs"
                  }
                  aria-label={
                    notificationsEnabled
                      ? "Disable browser notifications"
                      : "Enable browser notifications"
                  }
                  aria-pressed={notificationsEnabled}
                >
                  {notificationsEnabled ? <BellRing size={16} /> : <Bell size={16} />}
                </button>
              ) : null}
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
                <>
                  <button
                    type="button"
                    className={`ghost-btn side-chat-launch ${
                      sideChatOpen ? "active" : ""
                    }`}
                    onClick={() => setSideChatOpen((value) => !value)}
                    title="Ask about this thread without interrupting it"
                    aria-pressed={sideChatOpen}
                  >
                    <MessageCircleQuestion size={13} />
                    <span>Side chat</span>
                  </button>
                  <button
                    type="button"
                    className="ghost-btn cinematic-launch-btn"
                    onClick={openCinematic}
                    title="Ambient presentation mode (C)"
                  >
                    <Film size={13} />
                    <span>Ambient</span>
                  </button>
                  <button
                    type="button"
                    className="ghost-btn core-launch-btn"
                    onClick={openCoreFocus}
                    title="Open fullscreen avatar (F)"
                  >
                    <Maximize2 size={13} />
                    <span>Avatar</span>
                  </button>
                </>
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
                speakingLevel={voiceEnergy}
              />

              {reconnectState ? (
                <div className="reconnect-banner" role="status">
                  <RefreshCw size={15} className="spin" />
                  <div>
                    <strong>Connection lost — reconnecting to run</strong>
                    <span className="mono">
                      {reconnectState.runId} · attempt {reconnectState.attempt + 1}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="ghost-btn small"
                    onClick={stopRun}
                  >
                    Stop run
                  </button>
                </div>
              ) : null}
              {attachableRun && !reconnectState && !session.running ? (
                <div className="reconnect-banner attach-banner" role="status">
                  <Play size={15} />
                  <div>
                    <strong>Active run on the host</strong>
                    <span>
                      {String(
                        attachableRun.displayPrompt ||
                          attachableRun.prompt ||
                          attachableRun.threadId ||
                          "Durable run",
                      ).slice(0, 120)}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="primary-btn small"
                    onClick={() => void attachRun(attachableRun)}
                  >
                    Attach
                  </button>
                </div>
              ) : null}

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

              <div
                className={`composer-area ${dragActive ? "drag-active" : ""}`}
                onDragEnter={(event) => {
                  if (!event.dataTransfer.types.includes("Files")) return;
                  event.preventDefault();
                  dragDepthRef.current += 1;
                  setDragActive(true);
                }}
                onDragOver={(event) => {
                  if (!event.dataTransfer.types.includes("Files")) return;
                  event.preventDefault();
                  event.dataTransfer.dropEffect = "copy";
                }}
                onDragLeave={(event) => {
                  if (!event.dataTransfer.types.includes("Files")) return;
                  dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
                  if (dragDepthRef.current === 0) setDragActive(false);
                }}
                onDrop={(event) => {
                  const files = Array.from(event.dataTransfer.files || []);
                  if (!files.length) return;
                  event.preventDefault();
                  dragDepthRef.current = 0;
                  setDragActive(false);
                  void addFiles(files);
                }}
              >
                {dragActive ? (
                  <div className="composer-drop-overlay">
                    <Paperclip size={16} /> Drop files, images or media to attach
                  </div>
                ) : null}

                {attachments.length || attachBusy > 0 ? (
                  <div className="composer-attachments">
                    {attachments.map((item) => (
                      <span
                        key={item.id}
                        className={`composer-attachment kind-${item.kind}`}
                      >
                        {item.previewUrl ? (
                          <img
                            src={item.previewUrl}
                            alt=""
                            className="composer-attachment-thumb"
                          />
                        ) : (
                          <span className="composer-attachment-icon">
                            {attachmentIcon(item.kind)}
                          </span>
                        )}
                        <span
                          className="composer-attachment-name"
                          title={item.path || item.name}
                        >
                          {item.name}
                        </span>
                        <span className="composer-attachment-size mono">
                          {formatBytes(item.size)}
                        </span>
                        <button
                          type="button"
                          onClick={() => removeAttachment(item.id)}
                          aria-label={`Remove ${item.name}`}
                          title="Remove attachment"
                        >
                          <X size={11} />
                        </button>
                      </span>
                    ))}
                    {attachBusy > 0 ? (
                      <span className="composer-attachment uploading">
                        <RefreshCw size={11} className="spin" /> Uploading {attachBusy}…
                      </span>
                    ) : null}
                  </div>
                ) : null}

                {attachError ? (
                  <div className="composer-attach-error" role="alert">
                    <span>{attachError}</span>
                    <button
                      type="button"
                      className="icon-btn small"
                      onClick={() => setAttachError("")}
                      aria-label="Dismiss attachment error"
                    >
                      <X size={11} />
                    </button>
                  </div>
                ) : null}

                {dictation.listening ||
                dictation.transcribing ||
                dictation.interim ||
                dictation.error ? (
                  <div
                    className={`dictation-bar ${
                      dictation.listening ? "listening" : ""
                    } ${dictation.error ? "error" : ""}`}
                  >
                    <span
                      className={`dictation-dot ${dictation.listening ? "on" : ""}`}
                    />
                    {dictation.transcribing ? (
                      <span>Transcribing audio on the host…</span>
                    ) : dictation.listening ? (
                      <span>Listening · {dictation.engineLabel}</span>
                    ) : null}
                    {dictation.interim ? (
                      <span className="dictation-interim">“{dictation.interim}”</span>
                    ) : null}
                    {dictation.error ? (
                      <span className="dictation-error-text">{dictation.error}</span>
                    ) : null}
                    {dictation.listening ? (
                      <button
                        type="button"
                        className="ghost-btn tiny danger"
                        onClick={dictation.stop}
                      >
                        Stop
                      </button>
                    ) : null}
                    {!dictation.listening && dictation.error ? (
                      <button
                        type="button"
                        className="icon-btn small"
                        onClick={dictation.clearError}
                        aria-label="Dismiss dictation error"
                      >
                        <X size={11} />
                      </button>
                    ) : null}
                  </div>
                ) : null}

                {palette ? (
                  <SlashPalette
                    palette={palette}
                    selected={Math.min(slashSelected, Math.max(0, palette.entries.length - 1))}
                    onSelect={setSlashSelected}
                    onApply={applySuggestion}
                  />
                ) : null}
                {!coreFocus ? renderVoiceBar() : null}
                {ghostSuggestion ? (
                  <div className="ghost-suggestion" role="status">
                    <Sparkles size={12} />
                    <span>Next prompt:</span>
                    <button
                      type="button"
                      className="ghost-suggestion-btn"
                      onClick={acceptGhostSuggestion}
                      title="Insert suggestion (Tab)"
                    >
                      {ghostSuggestion}
                    </button>
                    <kbd>Tab</kbd>
                  </div>
                ) : null}
                <div className="composer-shell">
                  <button
                    type="button"
                    className="composer-tool-btn composer-attach-btn"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={session.running || attachBusy > 0}
                    title="Attach files, images or media"
                    aria-label="Attach files or media"
                  >
                    <Paperclip size={16} />
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    hidden
                    onChange={(event) => {
                      const files = Array.from(event.target.files || []);
                      event.target.value = "";
                      void addFiles(files);
                    }}
                  />
                  <div className="composer-prompt-glyph">▸</div>
                  <textarea
                    ref={textareaRef}
                    className="composer-input"
                    rows={2}
                    placeholder={
                      session.running
                        ? "Steer the run — press Enter to send"
                        : "Message GRID…"
                    }
                    value={input}
                    onChange={(event) =>
                      updateComposerInput(event.target.value, event.currentTarget)
                    }
                    onKeyDown={handleComposerKeyDown}
                    onPaste={(event) => {
                      const files = Array.from(event.clipboardData.files || []);
                      if (files.length) {
                        event.preventDefault();
                        void addFiles(files);
                      }
                    }}
                  />
                  <button
                    type="button"
                    className={`composer-tool-btn composer-mic-btn ${
                      dictation.listening ? "recording" : ""
                    } ${dictation.transcribing ? "busy" : ""}`}
                    onClick={() =>
                      dictation.listening
                        ? dictation.stop()
                        : void dictation.start()
                    }
                    disabled={session.running || dictation.transcribing}
                    title={
                      dictation.listening
                        ? "Stop dictation"
                        : `Voice dictation — ${dictation.engineLabel}`
                    }
                    aria-label={
                      dictation.listening
                        ? "Stop voice dictation"
                        : "Start voice dictation"
                    }
                    aria-pressed={dictation.listening}
                  >
                    {dictation.transcribing ? (
                      <RefreshCw size={15} className="spin" />
                    ) : (
                      <Mic size={16} />
                    )}
                  </button>
                  <button
                    type="button"
                    className={`send-btn ${session.running ? "stop" : ""}`}
                    onClick={() => (session.running ? stopRun() : void submitRaw(input))}
                    aria-label={session.running ? "Stop run" : "Send message"}
                    title={session.running ? "Stop run" : "Send message"}
                  >
                    {session.running ? <Square size={16} /> : <Send size={17} />}
                  </button>
                </div>
                <div className="composer-meta">
                  <span>
                    {session.running ? (
                      <>
                        <kbd>Enter</kbd> steers active run ·{" "}
                        <kbd>Shift</kbd>+<kbd>Enter</kbd> newline
                      </>
                    ) : (
                      <>
                        <kbd>/</kbd> commands · <kbd>Shift</kbd>+<kbd>Enter</kbd> newline ·{" "}
                        attach / mic · <kbd>F</kbd> core
                      </>
                    )}
                  </span>
                  <span className="composer-meta-right">
                    {session.lastContext && Number(session.lastContext.total_tokens || 0) > 0 ? (
                      <span
                        className={`composer-context-chip level-${contextLevel(session.lastContext)}`}
                        title="Estimated context window usage from the last turn — see the CONTEXT card in Mission feed for the full category breakdown."
                      >
                        {contextChipLabel(session.lastContext)}
                      </span>
                    ) : null}
                    <span className="composer-voice-hint">
                      <Volume2 size={12} /> {speech.effectiveLabel}
                    </span>
                  </span>
                </div>
                <ToolDock tools={tools} onResult={handleToolResult} />
              </div>
            </>
          ) : workspace === "life" ? (
            <LifeWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "dna" ? (
            <DnaWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "canvas" ? (
            <CanvasWorkspace
              session={session}
              threads={threads}
              onOpenThread={(id) => void openThread(id)}
              onAuthLost={handleAuthLost}
            />
          ) : workspace === "meetings" ? (
            <MeetingsWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "pilot" ? (
            <PilotWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "reviews" ? (
            <ReviewsWorkspace onAuthLost={handleAuthLost} />
          ) : workspace === "memory" ? (
            <MemoryWorkspace onAuthLost={handleAuthLost} />
          ) : (
            <SettingsWorkspace
              health={health}
              modelInfo={modelInfo}
              providerInfo={providerInfo}
              speech={speech}
              sttStatus={dictation.hostStatus}
              browserDictation={dictation.browserSupported}
              onOpenProvider={() => setProviderOpen(true)}
              onOpenVoice={() => setVoiceOpen(true)}
              onAuthLost={handleAuthLost}
            />
          )}
          {workspace === "chat" ? (
            <SideChat
              open={sideChatOpen}
              items={session.items}
              threadTitle={activeThreadTitle}
              running={session.running}
              onClose={() => setSideChatOpen(false)}
              onAuthLost={handleAuthLost}
            />
          ) : null}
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
          speakingLevel={voiceEnergy}
          voiceBar={coreFocus ? renderVoiceBar(true) : null}
        />
      ) : null}
      <CinematicMode
        open={cinematic}
        orbState={orbState}
        status={session.status}
        health={health}
        modelInfo={modelInfo}
        speech={speech}
        items={session.items}
        reducedMotion={reducedMotion}
        energy={voiceEnergy}
        voice={voice}
        onExit={closeCinematic}
      />
      <VoiceModal
        open={voiceOpen}
        onClose={() => setVoiceOpen(false)}
        speech={speech}
        soundEnabled={soundEnabled}
        onToggleSound={toggleSound}
        voiceMode={voicePrefs.voiceMode}
        wakeEnabled={voicePrefs.wakeEnabled}
        wakePhrase={voicePrefs.wakePhrase}
        onVoiceModeChange={changeVoiceMode}
        onWakeEnabledChange={changeWakeEnabled}
        onWakePhraseChange={changeWakePhrase}
        voice={voice}
      />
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
