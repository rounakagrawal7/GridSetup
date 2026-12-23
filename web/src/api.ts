import type {
  AgentRunSummary,
  ApiKeyInfo,
  CanvasDocument,
  DesignDecision,
  DesignSession,
  DesignSummary,
  DnaDiffFile,
  DnaGeneration,
  DnaMessage,
  DnaRoom,
  GridEvent,
  HealthInfo,
  LifeAction,
  LifeActionResponse,
  LifeStatus,
  MemoryInfo,
  MemorySearchResult,
  ModelInfo,
  ProviderApplyResult,
  ProviderInfo,
  ProviderModelsResult,
  GatewayStatus,
  FleetDoctor,
  FleetSession,
  FleetSummary,
  MeetingRecord,
  MeetingSummary,
  PilotAuditEvent,
  PilotSession,
  PilotSessionSummary,
  ReaReportSummary,
  ScheduleListResult,
  SchedulerStatus,
  ScheduledJob,
  SecurityStatus,
  SttStatus,
  SubagentRun,
  ThreadDetail,
  ThreadSummary,
  ToolInfo,
  UpdateDownloaded,
  UpdateStatus,
  UploadedFile,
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

export function getProvider(): Promise<ProviderInfo> {
  return request<ProviderInfo>("/provider");
}

export function getProviderModels(
  provider: string,
  baseUrl = "",
  apiKey = "",
): Promise<ProviderModelsResult> {
  const body: Record<string, string> = { provider };
  if (baseUrl.trim()) body.base_url = baseUrl.trim();
  if (apiKey.trim()) body.api_key = apiKey.trim();
  return request<ProviderModelsResult>("/provider/models", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function setProvider(
  provider: string,
  model: string,
  baseUrl = "",
  apiKey = "",
): Promise<ProviderApplyResult> {
  const body: Record<string, string> = { provider, model };
  if (baseUrl.trim()) body.base_url = baseUrl.trim();
  if (apiKey.trim()) body.api_key = apiKey.trim();
  return request<ProviderApplyResult>("/provider", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getSecurity(): Promise<SecurityStatus> {
  return request<SecurityStatus>("/security");
}

export function setSecurityPreset(
  preset: "safe" | "trusted_local",
): Promise<SecurityStatus> {
  return request<SecurityStatus>("/security/preset", {
    method: "POST",
    body: JSON.stringify({ preset }),
  });
}

export function editSecurityNetwork(
  action: "allow" | "deny" | "remove",
  value: string,
): Promise<SecurityStatus> {
  return request<SecurityStatus>("/security/network", {
    method: "POST",
    body: JSON.stringify({ action, value }),
  });
}

export function getApiKeys(): Promise<{ ok: boolean; keys: ApiKeyInfo[] }> {
  return request("/apikeys");
}

export function setApiKey(
  key: string,
  value: string,
): Promise<{ ok: boolean; key: string; set: boolean; masked?: string; description?: string }> {
  return request("/apikey", {
    method: "POST",
    body: JSON.stringify({ key, value }),
  });
}

export function getMemory(): Promise<MemoryInfo> {
  return request<MemoryInfo>("/memory");
}

export function searchMemory(
  query: string,
  limit = 8,
): Promise<{ ok: boolean; query: string; results: MemorySearchResult[] }> {
  const params = new URLSearchParams({
    q: query,
    limit: String(Math.max(1, Math.min(limit, 20))),
  });
  return request(`/memory/search?${params.toString()}`);
}

export function addMemoryFact(
  text: string,
): Promise<{ ok: boolean; message?: string; text?: string; layer?: string }> {
  return request("/memory/add", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function updateMemoryAtom(
  itemId: string,
  text: string,
): Promise<{ ok: boolean; layer?: string; item_id?: string; text?: string }> {
  return request("/memory/update", {
    method: "POST",
    body: JSON.stringify({ layer: "atom", item_id: itemId, text }),
  });
}

export function forgetMemory(payload: {
  layer: string;
  item_id?: string;
  fact?: string;
}): Promise<{ ok: boolean; message?: string; removed?: unknown; layer?: string }> {
  return request("/memory/forget", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getCanvas(): Promise<{ ok: boolean; canvas: CanvasDocument }> {
  return request("/canvas");
}

export function saveCanvas(
  canvas: CanvasDocument,
): Promise<{ ok: boolean; canvas: CanvasDocument }> {
  return request("/canvas", {
    method: "POST",
    body: JSON.stringify({ canvas }),
  });
}

export function uploadAttachment(
  name: string,
  mime: string,
  base64Data: string,
): Promise<{ ok: boolean; file: UploadedFile }> {
  return request("/uploads", {
    method: "POST",
    body: JSON.stringify({ name, mime, data: base64Data }),
  });
}

export function getSttStatus(): Promise<SttStatus> {
  return request<SttStatus>("/stt/status");
}

export function transcribeAudio(payload: {
  audioBase64: string;
  filename?: string;
  mime?: string;
  language?: string;
}): Promise<{
  ok: boolean;
  text: string;
  backend?: string;
  model?: string;
  language?: string;
}> {
  return request("/stt/transcribe", {
    method: "POST",
    body: JSON.stringify({
      audio_base64: payload.audioBase64,
      filename: payload.filename || "dictation.webm",
      mime: payload.mime || "audio/webm",
      language: payload.language || "",
    }),
  });
}

export function getSubagents(): Promise<{
  ok: boolean;
  enabled?: boolean;
  counts?: { total: number; completed: number; failed: number };
  runs: SubagentRun[];
}> {
  return request("/subagents");
}

export function getReaReports(): Promise<{
  ok: boolean;
  reports: ReaReportSummary[];
}> {
  return request("/rea/reports");
}

export function getTools(): Promise<{ ok: boolean; count: number; tools: ToolInfo[] }> {
  return request("/tools");
}

export function getCommands(): Promise<{
  ok: boolean;
  count: number;
  commands: import("./commands").SlashCommand[];
}> {
  return request("/commands");
}

export interface PluginRecord {
  id: string;
  name: string;
  version: string;
  description: string;
  author: string;
  license: string;
  kind: string;
  entry?: string;
  tool_name?: string;
  permissions: string[];
  files?: string[];
  enabled: boolean;
  integrity_ok: boolean;
  installed_at?: string;
}

export interface PluginsResponse {
  ok: boolean;
  count: number;
  plugins: PluginRecord[];
  active_content: Array<{ id: string; name: string; files: Record<string, string> }>;
  active_tools: Array<{ id: string; tool_name: string; description: string }>;
}

export function getPlugins(): Promise<PluginsResponse> {
  return request("/plugins");
}

export function installPlugin(path: string): Promise<{ ok: boolean; plugin: PluginRecord }> {
  return request("/plugins/install", {
    method: "POST",
    body: JSON.stringify({ path }),
  });
}

export function pluginAction(
  id: string,
  action: "enable" | "disable" | "remove",
): Promise<{ ok: boolean; plugin?: PluginRecord; removed?: boolean }> {
  return request("/plugins/action", {
    method: "POST",
    body: JSON.stringify({ id, action }),
  });
}

export function runPluginTool(
  id: string,
  input: string,
): Promise<{ ok: boolean; id: string; result: string }> {
  return request("/plugins/tool/run", {
    method: "POST",
    body: JSON.stringify({ id, input }),
  });
}

export interface PluginCatalogEntry {
  id: string;
  name: string;
  kind: string;
  category?: string;
  license: string;
  description: string;
  plugin_id?: string;
  importable: boolean;
  installed: boolean;
  status: string;
  bundled?: boolean;
  local_path?: string;
  risk?: string;
  notes?: string;
  source_url?: string;
}

export function getPluginCatalog(): Promise<{
  ok: boolean;
  count: number;
  entries: PluginCatalogEntry[];
}> {
  return request("/plugins/catalog");
}

export function importPluginCatalog(id: string): Promise<{
  ok: boolean;
  plugin: PluginRecord;
  plugin_id?: string;
  note?: string;
}> {
  return request("/plugins/catalog/import", {
    method: "POST",
    body: JSON.stringify({ id }),
  });
}

export function getThreads(): Promise<{ ok: boolean; threads: ThreadSummary[] }> {
  return request("/threads");
}

export function getThread(id: string): Promise<{ ok: boolean; thread: ThreadDetail }> {
  return request(`/threads/${encodeURIComponent(id)}`);
}

export function deleteThread(
  id: string,
): Promise<{ ok: boolean; deleted: string; message: string }> {
  return request(`/threads/${encodeURIComponent(id)}`, { method: "DELETE" });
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
  displayPrompt?: string,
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
      displayPrompt: displayPrompt || prompt,
      messages: [{ id: messageId, role: "user", content: prompt }],
    }),
  });
  await consumeSseResponse(response, onEvent);
}

export async function resumeAgent(
  runId: string,
  threadId: string,
  after: number,
  onEvent: (event: GridEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_ROOT}/agent/resume`, {
    method: "POST",
    credentials: "same-origin",
    signal,
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "X-Grid-Client": "web",
    },
    body: JSON.stringify({ runId, threadId: threadId || undefined, after }),
  });
  await consumeSseResponse(response, onEvent);
}

async function consumeSseResponse(
  response: Response,
  onEvent: (event: GridEvent) => void,
): Promise<void> {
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

export interface SideChatResponse {
  ok: boolean;
  answer: string;
  question?: string;
  context_chars?: number;
}

export function askSideChat(payload: {
  question: string;
  context:
    | string
    | Array<{ role?: string; kind?: string; text?: string; content?: string; result?: string }>;
  threadId?: string;
}): Promise<SideChatResponse> {
  return request<SideChatResponse>("/agent/side", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getRuns(
  activeOnly = false,
  threadId = "",
): Promise<{ ok: boolean; runs: AgentRunSummary[] }> {
  const params = new URLSearchParams();
  if (activeOnly) params.set("active", "1");
  if (threadId) params.set("threadId", threadId);
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return request(`/agent/runs${suffix}`);
}

export function getRun(runId: string): Promise<{ ok: boolean; run: AgentRunSummary }> {
  return request(`/agent/runs/${encodeURIComponent(runId)}`);
}

export function steerAgent(
  runId: string,
  text: string,
): Promise<{ ok: boolean; runId: string; steerId: string; queued: string; pending: number }> {
  return request("/agent/steer", {
    method: "POST",
    body: JSON.stringify({ runId, text }),
  });
}

export function cancelAgent(
  runId: string,
): Promise<{ ok: boolean; runId: string; cancelled: boolean; status: string }> {
  return request("/agent/cancel", {
    method: "POST",
    body: JSON.stringify({ runId }),
  });
}

export function getLifeStatus(): Promise<LifeStatus> {
  return request<LifeStatus>("/life/status");
}

export function postLifeAction(
  action: LifeAction,
  focus = "",
): Promise<LifeActionResponse> {
  const body = action === "start" ? { focus } : {};
  return request<LifeActionResponse>(`/life/${action}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getDnaRooms(
  includeArchived = false,
): Promise<{ ok: boolean; rooms: DnaRoom[] }> {
  const suffix = includeArchived ? "?include_archived=1" : "";
  return request(`/dna/rooms${suffix}`);
}

export function createDnaRoom(
  title: string,
): Promise<{ ok: boolean; room: DnaRoom }> {
  return request("/dna/rooms", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function getDnaRoom(
  roomId: string,
  after = 0,
): Promise<{ ok: boolean; room: DnaRoom; messages: DnaMessage[] }> {
  return request(
    `/dna/rooms/${encodeURIComponent(roomId)}?after=${Math.max(0, after)}`,
  );
}

export function sendDnaMessage(
  roomId: string,
  content: string,
  sender = "user",
  kind = "chat",
): Promise<{ ok: boolean; message: DnaMessage }> {
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/messages`, {
    method: "POST",
    body: JSON.stringify({ sender, kind, content }),
  });
}

export function askDnaRoom(
  roomId: string,
  prompt: string,
): Promise<{ ok: boolean; status?: string }> {
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/ask`, {
    method: "POST",
    body: JSON.stringify({ prompt }),
  });
}

export interface DnaGapPayload {
  task: string;
  expected: string;
  actual: string;
  tool?: string;
  attempts?: number;
  evidence?: string;
  suggested_help?: string;
  wake?: boolean;
}

export function postDnaGap(
  roomId: string,
  payload: DnaGapPayload,
): Promise<Record<string, unknown>> {
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/gap`, {
    method: "POST",
    body: JSON.stringify({ ...payload, auto: false, wake: payload.wake ?? true }),
  });
}

export function proposeDnaRoom(
  roomId: string,
  prompt: string,
): Promise<{ ok: boolean; proposal_id?: string; status?: string }> {
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/propose`, {
    method: "POST",
    body: JSON.stringify({ request: prompt }),
  });
}

export function stopDnaRoom(roomId: string): Promise<{ ok: boolean; status?: string }> {
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/stop`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function archiveDnaRoom(
  roomId: string,
  archived: boolean,
): Promise<{ ok: boolean; room?: DnaRoom }> {
  const action = archived ? "archive" : "unarchive";
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/${action}`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function deleteDnaRoom(roomId: string): Promise<{ ok: boolean }> {
  return request(`/dna/rooms/${encodeURIComponent(roomId)}/delete`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function decideDnaProposal(
  proposalId: string,
  action: "approve" | "reject" | "request-changes",
  body: Record<string, unknown> = {},
): Promise<{ ok: boolean; status?: string }> {
  return request(
    `/dna/proposals/${encodeURIComponent(proposalId)}/${action}`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
}

export function getDnaDiff(
  proposalId: string,
): Promise<{ ok: boolean; files: DnaDiffFile[] }> {
  return request(`/dna/proposals/${encodeURIComponent(proposalId)}/diff`);
}

export function getDnaGenerations(): Promise<{
  ok: boolean;
  generations: DnaGeneration[];
}> {
  return request("/dna/generations");
}

export async function streamDnaRoom(
  roomId: string,
  after: number,
  handlers: {
    onRoom: (room: DnaRoom) => void;
    onMessage: (message: DnaMessage) => void;
  },
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(
    `${API_ROOT}/dna/rooms/${encodeURIComponent(roomId)}/events?after=${Math.max(0, after)}`,
    {
      credentials: "same-origin",
      signal,
      headers: { Accept: "text/event-stream" },
    },
  );
  if (!response.ok) {
    const payload = await parseJson(response);
    throw new ApiError(
      response.status,
      typeof payload.error === "string"
        ? payload.error
        : `Room stream failed (${response.status})`,
      payload,
    );
  }
  if (!response.body) {
    throw new Error("Room event stream is unavailable.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const emitBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const rawLine of block.split(/\r?\n/)) {
      const line = rawLine.trimEnd();
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim() || "message";
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (!dataLines.length) return;
    const data = dataLines.join("\n");
    try {
      const parsed = JSON.parse(data) as Record<string, unknown>;
      if (eventName === "room") {
        const room = (parsed.room || parsed) as unknown as DnaRoom;
        if (room && typeof room.id === "string") handlers.onRoom(room);
      } else if (eventName === "message") {
        const message = parsed as unknown as DnaMessage;
        if (message && typeof message.id === "number") handlers.onMessage(message);
      }
    } catch {
      // Ignore malformed keep-alive or partial frames.
    }
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let separator = buffer.indexOf("\n\n");
    while (separator >= 0) {
      emitBlock(buffer.slice(0, separator));
      buffer = buffer.slice(separator + 2);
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

export function getUpdateStatus(): Promise<UpdateStatus> {
  return request<UpdateStatus>("/update/status");
}

export function checkForUpdate(): Promise<UpdateStatus> {
  return request<UpdateStatus>("/update/check", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function downloadUpdate(): Promise<{
  ok: boolean;
  downloaded: UpdateDownloaded;
  message?: string;
}> {
  return request("/update/download", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function installUpdate(): Promise<{
  ok: boolean;
  started: boolean;
  name?: string;
  message?: string;
}> {
  return request("/update/install", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function getGatewayStatus(): Promise<GatewayStatus> {
  return request<GatewayStatus>("/gateway");
}

export function updateGatewayChannel(
  channel: string,
  fields: Record<string, unknown>,
): Promise<GatewayStatus> {
  return request<GatewayStatus>("/gateway/channel", {
    method: "POST",
    body: JSON.stringify({ channel, ...fields }),
  });
}

export function sendGatewayMessage(payload: {
  channel: string;
  text: string;
  recipient?: string;
}): Promise<{
  ok: boolean;
  channel: string;
  recipient?: string;
  messages: number;
  message?: string;
}> {
  return request("/gateway/send", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getSchedules(): Promise<ScheduleListResult> {
  return request<ScheduleListResult>("/schedules");
}

export function createSchedule(payload: {
  prompt: string;
  when: string;
  channel?: string;
  recipient?: string;
}): Promise<{
  ok: boolean;
  schedule: ScheduledJob;
  status: SchedulerStatus;
  message?: string;
}> {
  return request("/schedules", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function scheduleAction(
  id: string,
  action: "pause" | "resume" | "run" | "remove",
  wait = false,
): Promise<{
  ok: boolean;
  schedule?: ScheduledJob;
  status?: SchedulerStatus;
  queued?: boolean;
  error?: string;
}> {
  return request(`/schedules/${encodeURIComponent(id)}/${action}`, {
    method: "POST",
    body: JSON.stringify({ wait }),
  });
}

// -- Meeting Notes ---------------------------------------------------------

export function getMeetings(
  query = "",
  limit = 50,
): Promise<{ ok: boolean; meetings: MeetingSummary[]; local_only: boolean; query?: string }> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (query.trim()) params.set("q", query.trim());
  return request(`/meetings?${params.toString()}`);
}

export function createMeeting(payload: {
  title: string;
  transcript: string;
  attendees?: string[];
  tags?: string[];
  started_at?: string;
}): Promise<{ ok: boolean; meeting: MeetingRecord }> {
  return request("/meetings", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getMeeting(
  id: string,
): Promise<{ ok: boolean; meeting: MeetingRecord; markdown: string }> {
  return request(`/meetings/${encodeURIComponent(id)}`);
}

export function applyMeetingToLife(
  id: string,
  createGoal = false,
): Promise<{
  ok: boolean;
  meeting_id: string;
  commitments_created: string[];
  commitments_skipped: number;
  goal_created: string;
  commitment_ids: string[];
  goal_id: string;
}> {
  return request(`/meetings/${encodeURIComponent(id)}/life`, {
    method: "POST",
    body: JSON.stringify({ goal: createGoal }),
  });
}

export function exportMeetingCalendar(id: string): Promise<{
  ok: boolean;
  path: string;
  events: number;
  bytes: number;
  ics: string;
}> {
  return request(`/meetings/${encodeURIComponent(id)}/calendar`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

// -- Pilot Mode ------------------------------------------------------------

export function getPilotSessions(): Promise<{
  ok: boolean;
  sessions: PilotSessionSummary[];
  local_only: boolean;
  driver_available: boolean;
}> {
  return request("/pilot/sessions");
}

export function createPilotSession(payload: {
  title: string;
  goal?: string;
  actions: unknown[];
  dry_run?: boolean;
  driver?: string;
}): Promise<{ ok: boolean; session: PilotSession }> {
  return request("/pilot/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getPilotSession(
  id: string,
): Promise<PilotSession> {
  return request(`/pilot/sessions/${encodeURIComponent(id)}`);
}

export function pilotAction(
  id: string,
  body: Record<string, unknown>,
): Promise<Record<string, unknown> & { ok: boolean }> {
  return request(`/pilot/sessions/${encodeURIComponent(id)}/action`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getPilotAudit(id: string): Promise<{
  ok: boolean;
  session_id: string;
  events: PilotAuditEvent[];
}> {
  return request(`/pilot/sessions/${encodeURIComponent(id)}/audit`);
}

// -- Design Review ---------------------------------------------------------

export function getDesignReviews(limit = 30): Promise<{
  ok: boolean;
  sessions: DesignSummary[];
  local_only: boolean;
}> {
  return request(`/design-reviews?limit=${limit}`);
}

export function createDesignReview(payload: {
  title: string;
  brief?: string;
  context?: string;
  variants: unknown[];
}): Promise<{ ok: boolean; session: DesignSession }> {
  return request("/design-reviews", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getDesignReview(id: string): Promise<{
  ok: boolean;
  session: DesignSession;
  decision: DesignDecision | null;
  local_only: boolean;
}> {
  return request(`/design-reviews/${encodeURIComponent(id)}`);
}

export function designReviewAction(
  id: string,
  body: Record<string, unknown>,
): Promise<
  Record<string, unknown> & { ok: boolean; session?: DesignSession }
> {
  return request(`/design-reviews/${encodeURIComponent(id)}/action`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// -- Coding Fleet ----------------------------------------------------------

export function getFleetSessions(limit = 50): Promise<{
  ok: boolean;
  sessions: FleetSummary[];
  doctor: FleetDoctor;
  local_only: boolean;
}> {
  return request(`/fleet/sessions?limit=${limit}`);
}

export function createFleetSession(payload: {
  title: string;
  base_ref?: string;
  agent?: string;
  prompt?: string;
}): Promise<{ ok: boolean; session: FleetSession }> {
  return request("/fleet/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getFleetSession(id: string): Promise<{
  ok: boolean;
  session: FleetSession;
  card_md: string;
  local_only: boolean;
}> {
  return request(`/fleet/sessions/${encodeURIComponent(id)}`);
}

export function fleetAction(
  id: string,
  body: Record<string, unknown>,
): Promise<
  Record<string, unknown> & { ok: boolean; session?: FleetSession }
> {
  return request(`/fleet/sessions/${encodeURIComponent(id)}/action`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function fleetScreenshotUrl(sessionId: string, name: string): string {
  return `${API_ROOT}/fleet/sessions/${encodeURIComponent(sessionId)}/screenshots/${encodeURIComponent(name)}`;
}
