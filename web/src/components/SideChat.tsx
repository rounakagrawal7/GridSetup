import { useEffect, useRef, useState } from "react";
import { ArrowUp, MessageCircleQuestion, X } from "lucide-react";
import { ApiError, askSideChat } from "../api";
import type { ChatItem } from "../types";

interface SideMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
}

function buildContext(items: ChatItem[]): Array<{ role: string; text: string }> {
  const rows: Array<{ role: string; text: string }> = [];
  for (const item of items.slice(-40)) {
    let role = "";
    let text = "";
    if (item.kind === "user") {
      role = "user";
      text = item.text || "";
    } else if (item.kind === "assistant") {
      role = "assistant";
      text = item.text || "";
    } else if (item.kind === "tool") {
      role = `tool:${item.name}`;
      text = item.result || item.args || "";
    } else if (item.kind === "note") {
      role = "note";
      text = item.text || "";
    }
    if (!text.trim()) continue;
    rows.push({ role, text: text.trim().slice(0, 2400) });
  }
  return rows;
}

export function SideChat({
  open,
  items,
  threadTitle,
  running,
  onClose,
  onAuthLost,
}: {
  open: boolean;
  items: ChatItem[];
  threadTitle: string;
  running: boolean;
  onClose: () => void;
  onAuthLost: () => void;
}) {
  const [messages, setMessages] = useState<SideMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy]);

  if (!open) return null;

  async function submit() {
    const text = question.trim();
    if (!text || busy) return;
    setBusy(true);
    setError("");
    setQuestion("");
    const userMessage: SideMessage = {
      id: `side-u-${Date.now()}`,
      role: "user",
      text,
    };
    setMessages((current) => [...current, userMessage]);
    try {
      const response = await askSideChat({
        question: text,
        context: buildContext(items),
      });
      setMessages((current) => [
        ...current,
        {
          id: `side-a-${Date.now()}`,
          role: "assistant",
          text: response.answer || "(no answer)",
        },
      ]);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(exc instanceof Error ? exc.message : "Side chat failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <aside className="side-chat-panel" aria-label="Side chat about this thread">
      <header className="side-chat-head">
        <div>
          <span className="eyebrow">
            <MessageCircleQuestion size={12} /> SIDE CHAT // EPHEMERAL
          </span>
          <strong>{threadTitle || "Current thread"}</strong>
        </div>
        <button
          type="button"
          className="icon-btn small"
          onClick={onClose}
          aria-label="Close side chat"
          title="Close side chat"
        >
          <X size={14} />
        </button>
      </header>
      <p className="side-chat-note">
        Ask about this thread without interrupting {running ? "the active run" : "the conversation"}.
        Context only — no tools, files or memory are changed.
      </p>
      <div className="side-chat-messages" aria-live="polite">
        {messages.length === 0 ? (
          <div className="side-chat-empty">
            <MessageCircleQuestion size={22} />
            <span>Try “What changed so far?” or “What is still open?”</span>
          </div>
        ) : null}
        {messages.map((message) => (
          <div
            key={message.id}
            className={`side-chat-message ${message.role}`}
          >
            <span className="side-chat-role">
              {message.role === "user" ? "YOU" : "GRID // SIDE"}
            </span>
            <p>{message.text}</p>
          </div>
        ))}
        {busy ? (
          <div className="side-chat-message assistant pending">
            <span className="side-chat-role">GRID // SIDE</span>
            <p>Thinking about the thread…</p>
          </div>
        ) : null}
        <div ref={bottomRef} />
      </div>
      {error ? (
        <div className="side-chat-error" role="alert">
          {error}
        </div>
      ) : null}
      <div className="side-chat-composer">
        <textarea
          ref={inputRef}
          className="side-chat-input"
          rows={2}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Ask about this thread…"
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void submit();
            }
          }}
        />
        <button
          type="button"
          className="send-btn"
          onClick={() => void submit()}
          disabled={busy || !question.trim()}
          aria-label="Ask side chat"
          title="Ask side chat"
        >
          <ArrowUp size={15} />
        </button>
      </div>
    </aside>
  );
}
