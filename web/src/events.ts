import type {
  ActivityCounts,
  ApprovalItem,
  ArtifactItem,
  AssistantItem,
  ChatItem,
  ContextBreakdown,
  GridEvent,
  NoteItem,
  SessionState,
  ThreadDetail,
  ToolItem,
  UiItem,
  UserAttachment,
  UserItem,
} from "./types";

let counter = 0;
function uid(prefix = "id"): string {
  counter += 1;
  return `${prefix}-${Date.now().toString(36)}-${counter}`;
}

export function emptySession(): SessionState {
  return {
    items: [],
    currentAssistantId: null,
    activityId: null,
    status: "Ready",
    running: false,
    errorFlag: false,
    totalTokens: 0,
    runCount: 0,
    lastLatency: 0,
    lastTokens: 0,
    model: "",
    lastContext: null,
  };
}

export type SessionAction =
  | { type: "reset" }
  | { type: "load"; items: ChatItem[] }
  | { type: "start_run"; text: string; attachments?: UserAttachment[] }
  | { type: "event"; event: GridEvent }
  | { type: "approval_resolved"; approvalId: string; decision: string }
  | { type: "note"; text: string; tone?: NoteItem["tone"] }
  | { type: "tool_result"; name: string; input: string; result: string; approved?: boolean }
  | { type: "command"; text: string; output: string }
  | { type: "stop"; reason?: string; keepRunning?: boolean }
  | { type: "set_running"; running: boolean; status?: string }
  | { type: "set_model"; model: string };

function toolKind(name: string): keyof Omit<ActivityCounts, "running" | "thoughts"> {
  const n = name.toLowerCase();
  if (n === "run_command" || n === "run_code") return "commands";
  if (
    ["write_file", "delete_file", "create_directory", "save_skill", "delete_skill", "memory_add"].includes(n)
  ) {
    return "edits";
  }
  if (
    [
      "read_file", "document_read", "file_search", "list_directory", "get_cwd",
      "ref_read", "skill_read", "skill_search", "list_skills", "memory_recall",
      "memory_status", "db_query", "db_analytics",
    ].includes(n)
  ) {
    return "reads";
  }
  return "tools";
}

function activityIndex(items: ChatItem[]): number {
  for (let i = items.length - 1; i >= 0; i -= 1) {
    if (items[i].kind === "activity") return i;
  }
  return -1;
}

function insertDuringRun(items: ChatItem[], item: ChatItem): ChatItem[] {
  const idx = activityIndex(items);
  if (idx >= 0) {
    return [...items.slice(0, idx), item, ...items.slice(idx)];
  }
  return [...items, item];
}

function recordTool(items: ChatItem[], name: string): ChatItem[] {
  const idx = activityIndex(items);
  if (idx < 0) return items;
  const current = items[idx];
  if (current.kind !== "activity") return items;
  const kind = toolKind(name);
  const nextCounts: ActivityCounts = {
    ...current.counts,
    thoughts: current.counts.thoughts + 1,
    [kind]: current.counts[kind] + 1,
  };
  const next = [...items];
  next[idx] = { ...current, counts: nextCounts };
  return next;
}

function finishActivity(
  items: ChatItem[],
  activityId: string | null,
): { items: ChatItem[]; activityId: string | null } {
  if (!activityId) return { items, activityId };
  const idx = items.findIndex((item) => item.kind === "activity" && item.id === activityId);
  if (idx < 0) return { items, activityId: null };
  const item = items[idx];
  if (item.kind !== "activity") return { items, activityId };
  const total =
    item.counts.commands + item.counts.edits + item.counts.reads + item.counts.tools;
  if (total === 0) {
    return {
      items: [...items.slice(0, idx), ...items.slice(idx + 1)],
      activityId: null,
    };
  }
  if (!item.counts.running) return { items, activityId };
  const next = [...items];
  next[idx] = { ...item, counts: { ...item.counts, running: false } };
  return { items: next, activityId };
}

function parseMaybeJson(value: unknown): unknown {
  if (typeof value !== "string") return value;
  const trimmed = value.trim();
  if (!trimmed) return value;
  try {
    return JSON.parse(trimmed);
  } catch {
    return value;
  }
}

function ensureAssistant(
  items: ChatItem[],
  messageId: string,
): { items: ChatItem[]; index: number } {
  const existing = items.findIndex(
    (item) => item.kind === "assistant" && item.id === messageId,
  );
  if (existing >= 0) return { items, index: existing };
  const assistant: AssistantItem = {
    kind: "assistant",
    id: messageId,
    text: "",
    at: Date.now(),
  };
  const nextItems = [...items, assistant];
  return { items: nextItems, index: nextItems.length - 1 };
}

function addUniqueArtifact(
  items: ChatItem[],
  path: string,
  kind: string,
): ChatItem[] {
  if (!path) return items;
  const exists = items.some(
    (item) => item.kind === "artifact" && item.path === path,
  );
  if (exists) return items;
  const artifact: ArtifactItem = {
    kind: "artifact",
    id: uid("art"),
    path,
    artifactKind: kind || "file",
    at: Date.now(),
  };
  return insertDuringRun(items, artifact);
}

export function sessionReducer(
  state: SessionState,
  action: SessionAction,
): SessionState {
  switch (action.type) {
    case "reset":
      return emptySession();
    case "load":
      return {
        ...state,
        items: action.items,
        currentAssistantId: null,
        activityId: null,
        status: "Ready",
        running: false,
        errorFlag: false,
      };
    case "start_run": {
      const user: UserItem = {
        kind: "user",
        id: uid("user"),
        text: action.text,
        attachments: action.attachments?.length ? action.attachments : undefined,
        at: Date.now(),
      };
      const activityId = uid("act");
      const activity: ChatItem = {
        kind: "activity",
        id: activityId,
        counts: { commands: 0, edits: 0, reads: 0, thoughts: 0, tools: 0, running: true },
        at: Date.now(),
      };
      return {
        ...state,
        items: [...state.items, user, activity],
        activityId,
        currentAssistantId: null,
        status: "Opening channel…",
        running: true,
        errorFlag: false,
      };
    }
    case "note": {
      const note: NoteItem = {
        kind: "note",
        id: uid("note"),
        text: action.text,
        tone: action.tone || "info",
        at: Date.now(),
      };
      return { ...state, items: [...state.items, note] };
    }
    case "tool_result": {
      const tool: ToolItem = {
        kind: "tool",
        id: uid("tool"),
        name: action.name,
        args: action.input,
        result: action.result,
        done: true,
        at: Date.now(),
      };
      const items = insertDuringRun(state.items, tool);
      return { ...state, items };
    }
    case "command": {
      const user: UserItem = {
        kind: "user",
        id: uid("user"),
        text: action.text,
        at: Date.now(),
      };
      const note: NoteItem = {
        kind: "note",
        id: uid("note"),
        text: action.output || "(no output)",
        tone: "command",
        at: Date.now() + 1,
      };
      return { ...state, items: [...state.items, user, note] };
    }
    case "approval_resolved": {
      const items = state.items.map((item) =>
        item.kind === "approval" && item.approvalId === action.approvalId
          ? { ...item, resolved: true, decision: action.decision }
          : item,
      );
      const pending = items.some(
        (item) => item.kind === "approval" && !item.resolved,
      );
      return {
        ...state,
        items,
        status: pending ? "Approval required" : state.running ? "Running" : "Ready",
      };
    }
    case "stop": {
      const finished = finishActivity(state.items, state.activityId);
      const note: NoteItem | null = action.reason
        ? {
            kind: "note",
            id: uid("note"),
            text: action.reason,
            tone: "system",
            at: Date.now(),
          }
        : null;
      return {
        ...state,
        items: note ? [...finished.items, note] : finished.items,
        activityId: finished.activityId,
        running: Boolean(action.keepRunning),
        status: action.keepRunning ? state.status : "Stopped",
        currentAssistantId: null,
      };
    }
    case "set_running":
      return {
        ...state,
        running: action.running,
        status: action.status ?? state.status,
      };
    case "set_model":
      return { ...state, model: action.model };
    case "event":
      return reduceEvent(state, action.event);
    default:
      return state;
  }
}

function reduceEvent(state: SessionState, event: GridEvent): SessionState {
  const type = String(event.type || "");
  let items = state.items;
  let currentAssistantId = state.currentAssistantId;
  let activityId = state.activityId;
  let status = state.status;
  let running = state.running;
  let errorFlag = state.errorFlag;
  let totalTokens = state.totalTokens;
  let runCount = state.runCount;
  let lastLatency = state.lastLatency;
  let lastTokens = state.lastTokens;
  let model = state.model;
  let lastContext = state.lastContext;

  if (type === "RUN_STARTED") {
    status = "Thinking";
    running = true;
  } else if (type === "STEP_STARTED") {
    status = `Step: ${String(event.stepName || "agent")}`;
  } else if (type === "TEXT_MESSAGE_START") {
    const messageId = String(event.messageId || uid("asst"));
    const ensured = ensureAssistant(items, messageId);
    items = ensured.items;
    currentAssistantId = messageId;
  } else if (type === "TEXT_MESSAGE_CONTENT") {
    const messageId = String(event.messageId || currentAssistantId || uid("asst"));
    const delta = String(event.delta || "");
    const ensured = ensureAssistant(items, messageId);
    items = ensured.items;
    const existing = items[ensured.index];
    if (existing.kind === "assistant") {
      const next = [...items];
      next[ensured.index] = { ...existing, text: existing.text + delta };
      items = next;
    }
    currentAssistantId = messageId;
    status = "Streaming response";
  } else if (type === "TEXT_MESSAGE_END") {
    status = "Thinking";
  } else if (type === "TOOL_CALL_START") {
    const callId = String(event.toolCallId || uid("call"));
    const name = String(event.toolCallName || "tool");
    if (!items.some((item) => item.kind === "tool" && item.id === callId)) {
      const tool: ToolItem = {
        kind: "tool",
        id: callId,
        name,
        args: "",
        done: false,
        at: Date.now(),
      };
      items = insertDuringRun(items, tool);
      items = recordTool(items, name);
    }
    status = `Tool · ${name}`;
  } else if (type === "TOOL_CALL_ARGS") {
    const callId = String(event.toolCallId || "");
    const delta = String(event.delta || "");
    let parsed: Record<string, unknown> | null = null;
    try {
      const json = JSON.parse(delta);
      if (json && typeof json === "object") parsed = json as Record<string, unknown>;
    } catch {
      parsed = null;
    }
    items = items.map((item) => {
      if (item.kind !== "tool" || item.id !== callId) return item;
      if (parsed && typeof parsed.input === "string") {
        return { ...item, args: parsed.input };
      }
      return { ...item, args: item.args + delta };
    });
  } else if (type === "TOOL_CALL_RESULT") {
    const callId = String(event.toolCallId || "");
    const content = String(event.content || "");
    items = items.map((item) => {
      if (item.kind !== "tool" || item.id !== callId) return item;
      return { ...item, result: content, done: true };
    });
    status = "Reading tool result";
  } else if (type === "CUSTOM") {
    const name = String(event.name || "");
    const rawValue = event.value;
    if (name === "grid.approval_required") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const approvalId = String(value.approvalId || uid("approval"));
      if (!items.some((item) => item.kind === "approval" && item.approvalId === approvalId)) {
        const approval: ApprovalItem = {
          kind: "approval",
          id: uid("apr-item"),
          approvalId,
          tool: String(value.tool || "tool"),
          input: String(value.input || ""),
          risk: String(value.risk || "requires approval"),
          resolved: false,
          at: Date.now(),
        };
        items = insertDuringRun(items, approval);
      }
      status = "Awaiting approval";
    } else if (name === "grid.approval_resolved") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const approvalId = String(value.approvalId || "");
      const decision = String(value.decision || "resolved");
      if (approvalId) {
        items = items.map((item) =>
          item.kind === "approval" && item.approvalId === approvalId
            ? { ...item, resolved: true, decision }
            : item,
        );
        status = items.some(
          (item) => item.kind === "approval" && !item.resolved,
        )
          ? "Awaiting approval"
          : "Running";
      }
    } else if (name === "grid.steer_queued") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const text = String(value.text || "");
      const note: NoteItem = {
        kind: "note",
        id: uid("steer"),
        text: text ? `Steering queued — ${text}` : "Steering queued.",
        tone: "info",
        at: Date.now(),
      };
      items = insertDuringRun(items, note);
      status = "Steering queued";
    } else if (name === "grid.steer_applied") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const list = Array.isArray(value.items)
        ? (value.items as Array<Record<string, unknown>>)
        : [];
      const texts = list
        .map((entry) => String(entry?.text || "").trim())
        .filter(Boolean);
      const note: NoteItem = {
        kind: "note",
        id: uid("steer-applied"),
        text: texts.length
          ? `Steering applied: ${texts.join(" · ")}`
          : "Steering applied.",
        tone: "system",
        at: Date.now(),
      };
      items = insertDuringRun(items, note);
      status = "Running with steering";
    } else if (name === "grid.run_resumed") {
      status = "Resumed run";
      running = true;
    } else if (name === "grid.cancel_requested") {
      status = "Stopping…";
    } else if (name === "grid.artifact") {
      const value = (rawValue || {}) as Record<string, unknown>;
      items = addUniqueArtifact(
        items,
        String(value.path || ""),
        String(value.kind || "file"),
      );
    } else if (name === "grid.ui") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const root = parseMaybeJson(value.root);
      const toolCallId = String(value.toolCallId || "");
      const surfaceId = String(value.surfaceId || "");
      if (toolCallId) {
        items = items.map((item) =>
          item.kind === "tool" && item.id === toolCallId
            ? { ...item, uiRoot: root, surfaceId }
            : item,
        );
      } else if (root) {
        const ui: UiItem = {
          kind: "ui",
          id: uid("ui"),
          surfaceId,
          root,
          fallback: String(value.fallback || ""),
          artifactPath: String(value.artifactPath || ""),
          at: Date.now(),
        };
        items = insertDuringRun(items, ui);
      }
    } else if (name === "grid.stats") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const finished = finishActivity(items, activityId);
      items = finished.items;
      activityId = finished.activityId;
      const targetId = currentAssistantId;
      const index = items.findIndex(
        (item) =>
          item.kind === "assistant" &&
          (!targetId || item.id === targetId),
      );
      if (index >= 0) {
        const assistant = items[index];
        if (assistant.kind === "assistant") {
          const next = [...items];
          next[index] = {
            ...assistant,
            durationMs: Number(value.durationMs || 0),
            tokens: Number(value.totalTokens || 0),
            estimated: Boolean(value.estimated),
          };
          items = next;
        }
      }
      totalTokens += Number(value.totalTokens || 0);
      runCount += 1;
      lastLatency = Number(value.durationMs || 0);
      lastTokens = Number(value.totalTokens || 0);
      model = String(value.model || model);
      if (value.context && typeof value.context === "object") {
        lastContext = value.context as ContextBreakdown;
      }
    } else if (name === "grid.tool") {
      const value = (rawValue || {}) as Record<string, unknown>;
      const callId = String(value.toolCallId || "");
      const artifacts = Array.isArray(value.artifacts)
        ? (value.artifacts as unknown[]).map((entry) => String(entry))
        : [];
      if (callId && artifacts.length) {
        items = items.map((item) =>
          item.kind === "tool" && item.id === callId
            ? { ...item, artifacts }
            : item,
        );
      }
    }
  } else if (type === "ACTIVITY_SNAPSHOT") {
    const value = String(event.activityType || "");
    if (value) status = value;
  } else if (type === "RUN_FINISHED") {
    const finished = finishActivity(items, activityId);
    items = finished.items;
    activityId = finished.activityId;
    running = false;
    status = "Ready";
    currentAssistantId = null;
    errorFlag = false;
  } else if (type === "RUN_ERROR") {
    const finished = finishActivity(items, activityId);
    items = finished.items;
    activityId = finished.activityId;
    const message = String(event.message || "Run failed");
    const note: NoteItem = {
      kind: "note",
      id: uid("note"),
      text: message,
      tone: "error",
      at: Date.now(),
    };
    items = [...items, note];
    running = false;
    status = "Error";
    errorFlag = true;
    currentAssistantId = null;
  }

  return {
    ...state,
    items,
    currentAssistantId,
    activityId,
    status,
    running,
    errorFlag,
    totalTokens,
    runCount,
    lastLatency,
    lastTokens,
    model,
    lastContext,
  };
}

export function threadToItems(thread: ThreadDetail): ChatItem[] {
  const items: ChatItem[] = [];
  const base = Date.now() - (thread.messages.length || 1) * 1000;
  thread.messages.forEach((message, index) => {
    const role = String(message.role || "");
    const at = base + index * 1000;
    const content = String(message.content || "");
    if (role === "user") {
      items.push({
        kind: "user",
        id: uid("user"),
        text: content,
        at,
      });
    } else if (role === "assistant") {
      if (!content.trim()) return;
      items.push({
        kind: "assistant",
        id: String(message.id || uid("asst")),
        text: content,
        at,
      });
    } else if (role === "tool") {
      const ui = parseMaybeJson(message.ui);
      items.push({
        kind: "tool",
        id: String(message.id || uid("call")),
        name: String(message.name || "tool"),
        args: String(message.args || ""),
        result: content,
        done: true,
        uiRoot: typeof ui === "object" && ui ? ui : undefined,
        surfaceId: String(message.surfaceId || ""),
        at,
      });
    } else if (content) {
      items.push({
        kind: "note",
        id: uid("note"),
        text: content,
        tone: "system",
        at,
      });
    }
  });
  return items;
}

export function pendingApprovals(items: ChatItem[]): ApprovalItem[] {
  return items.filter(
    (item): item is ApprovalItem => item.kind === "approval" && !item.resolved,
  );
}

export function currentTool(items: ChatItem[]): ToolItem | null {
  for (let i = items.length - 1; i >= 0; i -= 1) {
    const item = items[i];
    if (item.kind === "tool" && !item.done) return item;
  }
  return null;
}

export function deriveOrbState(
  state: SessionState,
  speaking: boolean,
): import("./types").OrbState {
  if (pendingApprovals(state.items).length > 0) return "approval";
  if (currentTool(state.items)) return "tool";
  if (state.running) return "thinking";
  if (speaking) return "speaking";
  if (state.errorFlag) return "error";
  return "idle";
}
