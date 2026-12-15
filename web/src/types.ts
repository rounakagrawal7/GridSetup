export type Workspace = "chat" | "life" | "dna";

export type OrbState =
  | "idle"
  | "thinking"
  | "tool"
  | "approval"
  | "speaking"
  | "error";

export interface ActivityCounts {
  commands: number;
  edits: number;
  reads: number;
  thoughts: number;
  tools: number;
  running: boolean;
}

export interface UserItem {
  kind: "user";
  id: string;
  text: string;
  at: number;
}

export interface AssistantItem {
  kind: "assistant";
  id: string;
  text: string;
  durationMs?: number;
  tokens?: number;
  estimated?: boolean;
  at: number;
}

export interface ToolItem {
  kind: "tool";
  id: string;
  name: string;
  args: string;
  result?: string;
  done: boolean;
  uiRoot?: unknown;
  surfaceId?: string;
  artifacts?: string[];
  at: number;
}

export interface ApprovalItem {
  kind: "approval";
  id: string;
  approvalId: string;
  tool: string;
  input: string;
  risk: string;
  resolved: boolean;
  decision?: string;
  at: number;
}

export interface ArtifactItem {
  kind: "artifact";
  id: string;
  path: string;
  artifactKind: string;
  at: number;
}

export interface ActivityItem {
  kind: "activity";
  id: string;
  counts: ActivityCounts;
  at: number;
}

export interface UiItem {
  kind: "ui";
  id: string;
  surfaceId: string;
  root: unknown;
  fallback: string;
  artifactPath?: string;
  at: number;
}

export interface NoteItem {
  kind: "note";
  id: string;
  text: string;
  tone: "info" | "error" | "success" | "command" | "system";
  at: number;
}

export type ChatItem =
  | UserItem
  | AssistantItem
  | ToolItem
  | ApprovalItem
  | ArtifactItem
  | ActivityItem
  | UiItem
  | NoteItem;

export interface SessionState {
  items: ChatItem[];
  currentAssistantId: string | null;
  activityId: string | null;
  status: string;
  running: boolean;
  errorFlag: boolean;
  totalTokens: number;
  runCount: number;
  lastLatency: number;
  lastTokens: number;
  model: string;
}

export interface GridEvent {
  type?: string;
  [key: string]: unknown;
}

export interface HealthInfo {
  ok: boolean;
  name?: string;
  pid?: number;
  protocol?: string;
  model?: string;
  backend?: string;
  threads?: number;
  rea_reports?: number;
  runtime?: string;
}

export interface ModelInfo {
  ok: boolean;
  model: string;
  backend: string;
  models: string[];
}

export interface ProviderOption {
  id: string;
  name: string;
  description: string;
  default_url: string;
  needs_key: boolean;
  available: boolean;
  key_set: boolean;
}

export interface ProviderInfo {
  ok: boolean;
  provider: string;
  model: string;
  base_url: string;
  providers: ProviderOption[];
}

export interface ProviderModelsResult {
  ok: boolean;
  provider: string;
  base_url: string;
  models: string[];
}

export interface ProviderApplyResult {
  ok: boolean;
  provider: string;
  model: string;
  base_url: string;
  message?: string;
}

export interface ToolInfo {
  name: string;
  description: string;
  input_desc: string;
  enabled: boolean;
  subcommands: Array<{
    name: string;
    description: string;
    template?: string | null;
  }>;
}

export interface ThreadSummary {
  id: string;
  title: string;
  updated_at: string;
  message_count: number;
}

export interface ThreadDetail {
  id: string;
  title: string;
  updated_at: string;
  messages: Array<Record<string, unknown>>;
}

export interface LifeStatus {
  ok?: boolean;
  running: boolean;
  paused: boolean;
  status: string;
  started_at?: string;
  goal?: string;
  events?: string[];
  status_text?: string;
  goals_text?: string;
  diary_text?: string;
  error?: string;
}

export interface LifeActionResponse {
  ok: boolean;
  status?: string;
  paused?: boolean;
  started_at?: string;
  message?: string;
  error?: string;
}

export type LifeAction = "start" | "pause" | "resume" | "stop";

export interface DnaRoom {
  id: string;
  title: string;
  status: string;
  generation: number;
  created_at?: string;
  updated_at: string;
  message_count: number;
  last_message?: string;
  archived: boolean;
  turns: number;
  tokens: number;
  turn_budget: number;
  token_budget: number;
}

export interface DnaMessage {
  id: number;
  timestamp: string;
  sender: string;
  kind: string;
  content: string;
  meta?: Record<string, unknown>;
}

export interface DnaGeneration {
  generation: number;
  name: string;
  kind: string;
  created_at?: string;
  approver?: string;
  proposal_id?: string;
  room_id?: string;
  verification_ok?: boolean;
  tests_ok?: boolean;
  rolled_back?: boolean;
  parent?: string;
}

export interface DnaDiffFile {
  path: string;
  new?: boolean;
  diff: string;
}

export interface VoiceStatus {
  ok?: boolean;
  enabled?: boolean;
  engine?: string;
  effective_voice?: string;
  gender?: string;
  speaking?: boolean;
  voices?: Array<{
    name: string;
    culture?: string;
    gender?: string;
    age?: string;
  }>;
  policy?: Record<string, unknown>;
}
