import type { ContextBreakdown, ContextCompressionInfo } from "./types";

export type ContextCategoryKey =
  | "system"
  | "profile"
  | "user_model"
  | "recalled_memory"
  | "past_sessions"
  | "memory_nudges"
  | "recent_history"
  | "user_input"
  | "tool_results"
  | "other";

export interface ContextCategory {
  key: ContextCategoryKey;
  label: string;
  color: string;
}

export const CONTEXT_CATEGORIES: ContextCategory[] = [
  { key: "system", label: "System + tools", color: "#48ffa5" },
  { key: "profile", label: "Profile", color: "#2ee6c8" },
  { key: "user_model", label: "User model", color: "#7cf5d6" },
  { key: "recalled_memory", label: "Recalled memory", color: "#47e6ff" },
  { key: "past_sessions", label: "Past sessions", color: "#8fb6ff" },
  { key: "memory_nudges", label: "Nudges", color: "#c7a6ff" },
  { key: "recent_history", label: "Recent history", color: "#ffd166" },
  { key: "user_input", label: "Input", color: "#ff9f6b" },
  { key: "tool_results", label: "Tool results", color: "#ff7b8a" },
  { key: "other", label: "Other", color: "#8a9a94" },
];

export function contextCategoryTokens(
  context: ContextBreakdown | null | undefined,
  key: ContextCategoryKey,
): number {
  const value = context ? context[key] : 0;
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

export function contextTotal(context: ContextBreakdown | null | undefined): number {
  const value = context?.total_tokens;
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

export function contextLimit(context: ContextBreakdown | null | undefined): number {
  const value = context?.context_limit;
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : 0;
}

export function contextPercent(context: ContextBreakdown | null | undefined): number | null {
  if (!context) return null;
  const explicit = context.percent;
  if (typeof explicit === "number" && Number.isFinite(explicit)) return explicit;
  const total = contextTotal(context);
  const limit = contextLimit(context);
  if (limit > 0 && total > 0) return (total / limit) * 100;
  return null;
}

export function contextLevel(context: ContextBreakdown | null | undefined): "ok" | "warn" | "high" {
  const percent = contextPercent(context);
  if (percent === null) return "ok";
  if (percent >= 85) return "high";
  if (percent >= 60) return "warn";
  return "ok";
}

export function formatTokens(value: number): string {
  const tokens = Number(value || 0);
  if (tokens >= 1000000) return `${(tokens / 1000000).toFixed(1)}M`;
  if (tokens >= 10000) return `${(tokens / 1000).toFixed(1)}k`;
  return tokens.toLocaleString();
}

export function contextChipLabel(context: ContextBreakdown | null | undefined): string {
  if (!context) return "CTX —";
  const total = contextTotal(context);
  if (!total) return "CTX —";
  const percent = contextPercent(context);
  const limit = contextLimit(context);
  if (percent !== null && limit > 0) {
    return `CTX ${Math.round(percent)}% · ${formatTokens(total)}/${formatTokens(limit)}`;
  }
  return `CTX ${formatTokens(total)} tok`;
}

export function compressionLabel(info: ContextCompressionInfo | null | undefined): string {
  if (!info || !Object.keys(info).length) return "Compression: not measured";
  if (!info.enabled) return "Compression: off (life.compress_context=false)";
  if (!info.installed) return "Compression: Headroom not installed";
  if (info.compressed) {
    const before = Number(info.before_tokens || 0);
    const after = Number(info.after_tokens || 0);
    const saved = Math.max(0, before - after);
    return `Compression: Headroom saved ${saved.toLocaleString()} tok (${before.toLocaleString()} → ${after.toLocaleString()})`;
  }
  return "Compression: Headroom enabled, nothing compressed";
}
