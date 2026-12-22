export type Workspace =
  | "chat"
  | "life"
  | "dna"
  | "canvas"
  | "meetings"
  | "pilot"
  | "reviews"
  | "memory"
  | "settings";

export type CanvasNodeType =
  | "note"
  | "thread"
  | "artifact"
  | "rea"
  | "dna"
  | "subagent"
  | "ref";

export type CanvasColor = "green" | "cyan" | "amber" | "violet" | "rose";

export interface CanvasNode {
  id: string;
  type: CanvasNodeType;
  x: number;
  y: number;
  w?: number;
  h?: number;
  title: string;
  text: string;
  color: CanvasColor;
  ref: string;
  meta: Record<string, unknown>;
  created_at?: number;
  order?: number;
}

export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}

export interface CanvasDocument {
  version?: number;
  nodes: CanvasNode[];
  viewport: CanvasViewport;
  updated_at?: string;
}

export type AttachmentKind =
  | "text"
  | "image"
  | "video"
  | "audio"
  | "document"
  | "file";

export interface PendingAttachment {
  id: string;
  name: string;
  kind: AttachmentKind;
  mime: string;
  size: number;
  path?: string;
  text?: string;
  previewUrl?: string;
}

export interface UserAttachment {
  name: string;
  kind: AttachmentKind;
  size?: number;
}

export interface UploadedFile {
  name: string;
  stored_name: string;
  path: string;
  relative_path: string;
  size: number;
  mime: string;
  kind: AttachmentKind;
}

export interface SttStatus {
  ok?: boolean;
  enabled?: boolean;
  engine?: string;
  available: boolean;
  backend?: string;
  model?: string;
  language?: string;
  install_hint?: string;
}

export interface SubagentRun {
  id: string;
  role: string;
  task: string;
  status: string;
  tool_calls?: unknown[];
  result: string;
  duration_ms: number;
  depth?: number;
  created_at: string;
}

export interface ReaReportSummary {
  id: string;
  target: string;
  host: string;
  generated_at: string;
  backend: string;
  authorization: string;
  counts: Record<string, unknown>;
  report_path: string;
  screenshot_path?: string;
}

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
  attachments?: UserAttachment[];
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

export interface ContextCompressionInfo {
  enabled?: boolean;
  installed?: boolean;
  compressed?: boolean;
  before_tokens?: number;
  after_tokens?: number;
}

export interface ContextBreakdown {
  system?: number;
  profile?: number;
  user_model?: number;
  recalled_memory?: number;
  past_sessions?: number;
  memory_nudges?: number;
  recent_history?: number;
  user_input?: number;
  tool_results?: number;
  other?: number;
  total_tokens?: number;
  context_limit?: number | null;
  percent?: number | null;
  compression?: ContextCompressionInfo;
}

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
  lastContext: ContextBreakdown | null;
}

export interface AgentRunSummary {
  runId: string;
  threadId: string;
  status: string;
  active?: boolean;
  prompt?: string;
  displayPrompt?: string;
  steering_count?: number;
  pending_approvals?: ApprovalItem[];
  seq?: number;
  result?: string;
  error?: string;
  created_at?: number;
  updated_at?: number;
}

export interface GridEvent {
  type?: string;
  seq?: number;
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
  key_optional?: boolean;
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

export interface SecurityNetworkPolicy {
  mode: string;
  allow: string[];
  deny: string[];
  allow_loopback?: boolean;
  allow_private?: boolean;
}

export interface SecuritySandboxPolicy {
  mode: string;
  backend?: string;
  image?: string;
  network?: string;
  memory?: string;
  cpus?: string;
  pids_limit?: number;
  pull?: boolean;
  user?: string;
}

export interface SecurityStatus {
  ok?: boolean;
  network: SecurityNetworkPolicy;
  sandbox: SecuritySandboxPolicy;
  docker_available: boolean;
  effective_sandbox: string;
  trusted_local: boolean;
  preset?: string;
}

export interface ApiKeyInfo {
  key: string;
  description: string;
  set: boolean;
}

export interface MemoryProvenance {
  source_kind?: string;
  source_session?: string;
  turn_start?: number;
  turn_end?: number;
  evidence_ref?: string;
  origin_model?: string;
  confidence?: number;
  status?: string;
  [key: string]: unknown;
}

export interface MemoryItem {
  layer: string;
  item_id: string;
  text: string;
  title?: string;
  body?: string;
  keywords?: string;
  session_id?: string;
  turn?: number;
  turn_start?: number;
  turn_end?: number;
  created_at?: string;
  provenance?: MemoryProvenance;
  tool_name?: string;
  target?: string;
  ref_path?: string;
}

export interface MemoryCounts {
  atoms?: number;
  scenarios?: number;
  refs?: number;
  tombstones?: number;
  embeddings?: number;
  [key: string]: number | undefined;
}

export interface MemoryTombstone {
  layer: string;
  content_hash: string;
  preview: string;
  reason: string;
  created_at?: string;
}

export interface UserModelTrait {
  dimension: string;
  label: string;
  text: string;
  confidence: number;
  evidence: number;
}

export interface MemoryNudge {
  id: string;
  text: string;
  created_at?: string;
  status?: string;
}

export interface MemoryInfo {
  ok: boolean;
  items: MemoryItem[];
  counts: MemoryCounts;
  tombstones: MemoryTombstone[];
  user_model?: UserModelTrait[];
  nudges?: MemoryNudge[];
  error?: string;
}

export interface MemorySearchResult extends MemoryItem {
  keyword_score?: number;
  semantic_score?: number;
  score?: number;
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

export interface UpdateDownloaded {
  name: string;
  size: number;
  sha256: string;
  digest_verified: boolean;
  version?: string;
}

export interface UpdateAsset {
  name?: string;
  size?: number;
  url?: string;
  digest?: string;
}

export interface UpdateStatus {
  ok: boolean;
  enabled?: boolean;
  current: string;
  latest?: string;
  tag?: string;
  update_available?: boolean;
  url?: string;
  notes?: string;
  published_at?: string;
  repo?: string;
  error?: string;
  checked_at?: number;
  asset?: UpdateAsset | null;
  downloaded?: UpdateDownloaded | null;
}

export interface GatewayChannelStatus {
  enabled: boolean;
  configured: boolean;
  can_send: boolean;
  can_receive: boolean;
  details?: Record<string, unknown>;
}

export interface GatewayStatus {
  ok: boolean;
  channels: Record<string, GatewayChannelStatus>;
  send_channels: string[];
  receive_channels: string[];
  channel_schema?: Record<string, unknown>;
  durability?: {
    persistent: boolean;
    processed_inbound: number;
    matrix_resume_token: boolean;
    telegram_offset: number;
  };
  channel?: string;
  message?: string;
}

export interface ScheduledJob {
  id: string;
  prompt: string;
  channel: string;
  recipient: string;
  when: string;
  kind: string;
  time?: string;
  weekday?: number | null;
  every_seconds?: number;
  next_run: number;
  label: string;
  enabled: boolean;
  completed: boolean;
  created_at: number;
  source?: string;
  runs: number;
  last_run: number;
  last_result: string;
  last_error: string;
}

export interface SchedulerStatus {
  ok: boolean;
  running: boolean;
  count: number;
  enabled: number;
  next_run: number;
  error: string;
}

export interface ScheduleListResult {
  ok: boolean;
  schedules: ScheduledJob[];
  status: SchedulerStatus;
  send_channels: string[];
}

export interface MeetingAttribution {
  id?: string;
  text: string;
  speaker?: string;
  timestamp?: string;
  owner?: string;
  due?: string;
  status?: string;
  life_commitment_id?: string;
  [key: string]: unknown;
}

export interface MeetingSummary {
  id: string;
  title: string;
  created_at?: string;
  summary?: string;
  participants?: string[];
  decisions?: number;
  actions?: number;
  open_actions?: number;
  snippet?: string;
}

export interface MeetingRecord {
  id: string;
  title: string;
  created_at?: string;
  started_at?: string;
  ended_at?: string;
  duration_seconds?: number | null;
  source?: string;
  participants?: string[];
  tags?: string[];
  summary?: string;
  key_points?: string[];
  decisions?: MeetingAttribution[];
  action_items?: MeetingAttribution[];
  follow_ups?: MeetingAttribution[];
  risks?: MeetingAttribution[];
  quotes?: MeetingAttribution[];
  segments?: Array<{ timestamp?: string; speaker?: string; text?: string }>;
  transcript?: string;
  linked?: {
    life_commitment_ids?: string[];
    life_goal_id?: string;
  };
  [key: string]: unknown;
}

export interface PilotApprovalState {
  status: string;
  approval_id: string;
  requested_at: string;
  requested_by: string;
  approved_at: string;
  approved_by: string;
  execute_after: number;
  cancel_seconds: number;
  notes: string;
}

export interface PilotExecution {
  status: string;
  dry_run: boolean;
  at: string;
  result: Record<string, unknown>;
  undo_available: boolean;
  undo_at: string;
}

export interface PilotAction {
  id: string;
  kind: string;
  description: string;
  risk: string;
  requires_countdown: boolean;
  approval: PilotApprovalState;
  execution: PilotExecution;
}

export interface PilotApproval {
  id: string;
  scope: string;
  action_ids: string[];
  status: string;
  requested_at: string;
  requested_by: string;
  approved_at: string;
  approved_by: string;
  execute_after: number;
  cancel_seconds: number;
  countdown_required: boolean;
  notes: string;
  summary: unknown[];
}

export interface PilotSessionSummary {
  id: string;
  title: string;
  status: string;
  dry_run: boolean;
  created_at: string;
  updated_at: string;
  expires_at: string;
}

export interface PilotSession {
  ok?: boolean;
  id: string;
  title: string;
  goal: string;
  status: string;
  paused: boolean;
  stopped: boolean;
  dry_run: boolean;
  driver: string;
  created_at: string;
  updated_at: string;
  expires_at: string;
  ttl_days: number;
  blocked_apps: string[];
  halted_reason: string;
  actions: PilotAction[];
  approvals: PilotApproval[];
  counts: {
    actions: number;
    executed: number;
    dry_run: number;
    cancelled: number;
    awaiting_approval: number;
  };
}

export interface PilotAuditEvent {
  ts?: string;
  at?: string;
  event: string;
  actor?: string;
  approval_id?: string;
  action_id?: string;
  detail?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface DesignVariant {
  id: string;
  name: string;
  description: string;
  notes: string;
  html: string;
  revision: number;
  created_at: string;
  updated_at: string;
}

export interface DesignComment {
  id: string;
  variant_id: string;
  author: string;
  text: string;
  created_at: string;
}

export interface DesignHistoryEntry {
  kind: string;
  at: string;
  actor: string;
  detail: string;
}

export interface DesignDecision {
  version: number;
  session_id: string;
  title: string;
  brief: string;
  context: string;
  selected_variant: string;
  selected: {
    id: string;
    name: string;
    description: string;
    notes: string;
    html: string;
    html_sha256: string;
    revision: number;
  };
  notes: string;
  comments: DesignComment[];
  approved_at: string;
  approved_by: string;
}

export interface DesignSession {
  version: number;
  id: string;
  title: string;
  brief: string;
  context: string;
  status: string;
  created_at: string;
  updated_at: string;
  selected_variant: string;
  variants: DesignVariant[];
  comments: DesignComment[];
  history: DesignHistoryEntry[];
  decision_file?: string;
  approved_at?: string;
}

export interface DesignSummary {
  id: string;
  title: string;
  status: string;
  created_at: string;
  updated_at: string;
  variants: number;
  comments: number;
  selected_variant: string;
}

export interface FleetApproval {
  status: string;
  approver?: string;
  approved_at?: string;
  notes?: string;
  diff_sha256?: string;
}

export interface FleetCardTests {
  command?: string[];
  command_text?: string;
  exit_code?: number;
  passed?: boolean;
  timed_out?: boolean;
  output?: string;
}

export interface FleetScreenshot {
  file: string;
  name: string;
  caption?: string;
  bytes?: number;
  added_at?: string;
}

export interface FleetCard {
  version?: number;
  session_id?: string;
  title?: string;
  agent?: string;
  generated_at?: string;
  worktree?: string;
  base_commit?: string;
  changed_files?: string[];
  diff_stat?: string;
  diff?: string;
  diff_chars?: number;
  diff_sha256?: string;
  tests?: FleetCardTests | null;
  test_passed?: boolean;
  screenshots?: FleetScreenshot[];
}

export interface FleetSession {
  version?: number;
  id: string;
  title: string;
  agent: string;
  prompt?: string;
  repo_root?: string;
  base_ref?: string;
  base_commit?: string;
  worktree?: string;
  status: string;
  created_at?: string;
  updated_at?: string;
  approval: FleetApproval;
  review?: {
    card?: FleetCard | null;
    tests?: FleetCardTests | null;
    screenshots?: FleetScreenshot[];
    captured_at?: string;
  };
  apply?: {
    applied_at?: string;
    patch?: string;
    files?: string[];
  };
  audit?: Array<{
    ts: string;
    event: string;
    actor: string;
    detail: Record<string, unknown>;
  }>;
}

export interface FleetSummary {
  id: string;
  title: string;
  agent: string;
  status: string;
  approval: string;
  changed_files: number;
  tests_passed: boolean | null;
  created_at: string;
  updated_at: string;
}

export interface FleetDoctor {
  ok: boolean;
  git?: string;
  repo_root?: string;
  fleets_root?: string;
  sessions?: number;
  local_only?: boolean;
  note?: string;
}
