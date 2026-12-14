import type {
  GridEvent,
  HealthInfo,
  ModelInfo,
  ThreadDetail,
  ThreadSummary,
  ToolInfo,
  VoiceStatus,
} from "./types";

const API_ROOT = "/api/v1";

export class ApiError extends Error {
  status: number;
  payload: Record<string, unknown>;

  constructor(status: number, message: string, payload: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

async function parseJson(response: Response): Promise<Record<string, unknown>> {
  try {
    const value = await response.json();
    return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_ROOT}${path}`, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  const payload = await parseJson(response);
  if (!response.ok) {
    const message =
      typeof payload.error === "string"
        ? payload.error
        : `Request failed (${response.status})`;
    throw new ApiError(response.status, message, payload);
  }
  return payload as T;
}

export function getHealth(): Promise<HealthInfo> {
  return request<HealthInfo>("/health");
}

export function getModel(): Promise<ModelInfo> {
  return request<ModelInfo>("/model");
}

export function setModel(model: string): Promise<{ ok: boolean; model: string }> {
  return request("/model", {
    method: "POST",
    body: JSON.stringify({ model }),
  });
}

export function getTools(): Promise<{ ok: boolean; count: number; tools: ToolInfo[] }> {
  return request("/tools");
}

export function getThreads(): Promise<{ ok: boolean; threads: ThreadSummary[] }> {
  return request("/threads");
}

export function getThread(id: string): Promise<{ ok: boolean; thread: ThreadDetail }> {
  return request(`/threads/${encodeURIComponent(id)}`);
}

export function runCommand(command: string): Promise<{ ok: boolean; output: string; command?: string }> {
  return request("/command", {
    method: "POST",
    body: JSON.stringify({ command }),
  });
}

export function resolveApproval(
  id: string,
  decision: "approve" | "deny" | "always",
): Promise<{ ok: boolean; approvalId: string; decision: string }> {
  return request(`/approvals/${encodeURIComponent(id)}`, {
    method: "POST",
    body: JSON.stringify({ decision }),
  });
}

export interface ToolRunResult {
  status: number;
  ok: boolean;
  approval_required?: boolean;
  risk?: string;
  error?: string;
  result?: string;
  name?: string;
}

export async function runTool(
  name: string,
  input: string,
  approve = false,
): Promise<ToolRunResult> {
  const response = await fetch(`${API_ROOT}/tools/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ name, input, approve }),
  });
  const payload = await parseJson(response);
  return {
    status: response.status,
    ok: Boolean(payload.ok) && response.ok,
    approval_required: Boolean(payload.approval_required),
    risk: typeof payload.risk === "string" ? payload.risk : undefined,
    error: typeof payload.error === "string" ? payload.error : undefined,
    result: typeof payload.result === "string" ? payload.result : undefined,
    name: typeof payload.name === "string" ? payload.name : undefined,
  };
}

export function getVoiceStatus(): Promise<VoiceStatus> {
  return request("/voice");
}

export async function webLogin(code: string): Promise<{ ok: boolean; expires_in: number }> {
  return request("/web/session", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function webLogout(): Promise<{ ok: boolean }> {
  return request("/web/logout", { method: "POST" });
}

export async function streamAgent(
  prompt: string,
  threadId: string,
  runId: string,
  onEvent: (event: GridEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const messageId = `msg-${crypto.randomUUID()}`;
  const response = await fetch(`${API_ROOT}/agent`, {
    method: "POST",
    credentials: "same-origin",
    signal,
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "X-Grid-Client": "web",
    },
    body: JSON.stringify({
      threadId,
      runId,
      messages: [{ id: messageId, role: "user", content: prompt }],
    }),
  });
  if (!response.ok) {
    const payload = await parseJson(response);
    const message =
      typeof payload.error === "string"
        ? payload.error
        : `Run failed (${response.status})`;
    throw new ApiError(response.status, message, payload);
  }
  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const emitBlock = (block: string) => {
    for (const line of block.split(/\r?\n/)) {
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (!data) continue;
      try {
        const event = JSON.parse(data) as GridEvent;
        onEvent(event);
      } catch {
        // Ignore malformed keep-alive or partial event frames.
      }
    }
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let separator = buffer.indexOf("\n\n");
    while (separator >= 0) {
      const block = buffer.slice(0, separator);
      buffer = buffer.slice(separator + 2);
      emitBlock(block);
      separator = buffer.indexOf("\n\n");
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) emitBlock(buffer);
}

export function newThreadId(): string {
  return `thr-${crypto.randomUUID()}`;
}

export function newRunId(): string {
  return `run-${crypto.randomUUID()}`;
}
