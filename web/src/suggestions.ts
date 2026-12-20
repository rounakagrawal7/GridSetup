import { pendingApprovals } from "./events";
import type { ChatItem } from "./types";

const ERROR_RE = /\b(?:error|failed|exception|traceback|blocked|denied|timed out)\b/i;
const TEST_RE = /\b(?:tests?|pytest|unittest|spec|verification)\b/i;
const FILE_RE = /\b[\w./\\-]+\.(?:py|ts|tsx|js|jsx|json|md|kt|java|css|html|sh|ps1|yml|yaml)\b/i;
const DIFF_RE = /```diff|^diff --git |^@@ /m;

export function suggestNextPrompt(
  items: ChatItem[],
  input: string,
  running: boolean,
  hasAttachments: boolean,
  paletteOpen: boolean,
): string {
  if (running || input.trim() || hasAttachments || paletteOpen) return "";
  if (pendingApprovals(items).length > 0) return "";

  let lastAssistantIndex = -1;
  for (let index = items.length - 1; index >= 0; index -= 1) {
    if (items[index].kind === "assistant") {
      lastAssistantIndex = index;
      break;
    }
  }
  if (lastAssistantIndex < 0) return "";
  const afterAssistant = items.slice(lastAssistantIndex + 1);
  if (
    afterAssistant.some(
      (item) => item.kind === "user" || item.kind === "approval",
    )
  ) {
    return "";
  }
  const assistant = items[lastAssistantIndex];
  if (assistant.kind !== "assistant") return "";
  const text = String(assistant.text || "").trim();
  const lastTool = [...afterAssistant]
    .reverse()
    .find((item) => item.kind === "tool" && item.result);
  const haystack = `${text}\n${lastTool?.kind === "tool" ? lastTool.result : ""}`;
  if (!text && !lastTool) return "";

  if (ERROR_RE.test(haystack)) {
    return "Fix the error above and explain the cause";
  }
  if (DIFF_RE.test(haystack)) {
    return "Review this diff and summarize the key changes";
  }
  if (TEST_RE.test(haystack)) {
    return "Run the tests and report the results";
  }
  if (FILE_RE.test(haystack)) {
    return "Review the changes and list any follow-ups";
  }
  if (lastTool) {
    return "Explain the key findings from the tool output above";
  }
  return "Summarize the key findings and suggest the next step";
}
