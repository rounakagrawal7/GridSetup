import type { GridEvent } from "./types";

const STORAGE_KEY = "grid.web.notifications";

export function notificationsSupported(): boolean {
  return typeof window !== "undefined" && "Notification" in window;
}

export function loadNotificationsEnabled(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function saveNotificationsEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(STORAGE_KEY, enabled ? "1" : "0");
  } catch {
    // storage may be disabled; preference simply won't persist
  }
}

export async function requestNotificationsEnabled(): Promise<boolean> {
  if (!notificationsSupported()) return false;
  try {
    let permission = window.Notification.permission;
    if (permission !== "granted") {
      permission = await window.Notification.requestPermission();
    }
    const enabled = permission === "granted";
    saveNotificationsEnabled(enabled);
    return enabled;
  } catch {
    saveNotificationsEnabled(false);
    return false;
  }
}

function eventPayload(event: GridEvent): Record<string, unknown> {
  return event.value && typeof event.value === "object"
    ? (event.value as Record<string, unknown>)
    : {};
}

export function notifyGridEvent(
  event: GridEvent,
  options: { finalText?: string; threadTitle?: string } = {},
): boolean {
  if (
    !loadNotificationsEnabled() ||
    !notificationsSupported() ||
    window.Notification.permission !== "granted" ||
    !document.hidden
  ) {
    return false;
  }
  let title = "";
  let body = "";
  let tag = "";
  if (event.type === "CUSTOM" && event.name === "grid.approval_required") {
    const value = eventPayload(event);
    title = "GRID needs approval";
    body = `${String(value.tool || "tool")} · ${String(value.risk || "requires approval")}`;
    tag = `grid-approval-${String(value.approvalId || "pending")}`;
  } else if (event.type === "RUN_FINISHED") {
    title = "GRID finished";
    body =
      String(options.finalText || "").trim().slice(0, 180) ||
      (options.threadTitle ? `${options.threadTitle} run completed.` : "Run completed.");
    tag = "grid-run-finished";
  } else if (event.type === "RUN_ERROR") {
    title = "GRID run failed";
    body = String(event.message || "Run failed").slice(0, 180);
    tag = "grid-run-error";
  } else {
    return false;
  }
  try {
    const notification = new window.Notification(title, {
      body,
      tag,
      icon: "/grid-mark.svg",
    });
    notification.onclick = () => {
      try {
        window.focus();
      } catch {
        // focus can be denied when the tab is backgrounded
      }
      notification.close();
    };
    return true;
  } catch {
    return false;
  }
}
