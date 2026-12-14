import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import {
  BrainCircuit,
  Check,
  ChevronDown,
  ChevronUp,
  FileText,
  Radio,
  Send,
  Settings2,
  ShieldAlert,
  Sparkles,
  Square,
  Volume2,
  Wrench,
} from "lucide-react";
import type { PaletteState } from "../commands";
import type { SpeechController } from "../speech";
import type { ChatItem } from "../types";
import { Markdown } from "./Markdown";
import { SlashPalette } from "./SlashPalette";
import { UiSurface } from "./UiSurface";

function formatTime(at: number): string {
  return new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

const SUGGESTIONS = [
  "Run a status briefing on this machine",
  "/voice status",
  "What can you do?",
];

export function FocusConsole({
  items,
  running,
  input,
  onInputChange,
  onSubmit,
  onStop,
  onComposerKeyDown,
  palette,
  slashSelected,
  onSlashSelect,
  onSlashApply,
  onApprove,
  onDeny,
  onAlways,
  speech,
  onOpenVoice,
  isLocal,
  model,
}: {
  items: ChatItem[];
  running: boolean;
  input: string;
  onInputChange: (value: string, element?: HTMLTextAreaElement) => void;
  onSubmit: (text: string) => void;
  onStop: () => void;
  onComposerKeyDown: (event: ReactKeyboardEvent<HTMLTextAreaElement>) => void;
  palette: PaletteState | null;
  slashSelected: number;
  onSlashSelect: (index: number) => void;
  onSlashApply: (index: number) => void;
  onApprove: (id: string) => Promise<void>;
  onDeny: (id: string) => Promise<void>;
  onAlways: (id: string) => Promise<void>;
  speech: SpeechController;
  onOpenVoice: () => void;
  isLocal: boolean;
  model: string;
}) {
  const [expanded, setExpanded] = useState(true);
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [items, expanded]);

  useEffect(() => {
    if (!input && inputRef.current) {
      inputRef.current.style.height = "auto";
    }
  }, [input]);

  const visible = items.slice(-40);
  const last = visible[visible.length - 1];
  const waiting =
    running &&
    (!last ||
      last.kind === "user" ||
      last.kind === "note" ||
      last.kind === "activity" ||
      (last.kind === "assistant" && !last.text.trim()));

  return (
    <section
      className={`focus-console ${expanded ? "" : "collapsed"} ${running ? "busy" : ""}`}
      aria-label="Directive console"
    >
      {palette && palette.entries.length ? (
        <div className="fc-palette">
          <SlashPalette
            palette={palette}
            selected={Math.min(slashSelected, Math.max(0, palette.entries.length - 1))}
            onSelect={onSlashSelect}
            onApply={onSlashApply}
          />
        </div>
      ) : null}

      <header className="fc-head">
        <div className="fc-title">
          <span className="fc-live-dot" />
          <span>DIRECTIVE CONSOLE</span>
          <em>{running ? "LIVE" : "READY"}</em>
        </div>
        <div className="fc-actions">
          <button
            type="button"
            className={`fc-chip ${speech.settings.autoSpeak ? "on" : ""}`}
            onClick={() =>
              speech.updateSettings({ autoSpeak: !speech.settings.autoSpeak })
            }
            title="Toggle auto-speak for final briefings"
          >
            <Radio size={11} />
            AUTO {speech.settings.autoSpeak ? "ON" : "OFF"}
          </button>
          <button
            type="button"
            className="fc-icon-btn"
            onClick={onOpenVoice}
            aria-label="Voice settings"
            title="Voice settings"
          >
            <Settings2 size={14} />
          </button>
          {speech.speaking ? (
            <button
              type="button"
              className="fc-icon-btn danger"
              onClick={speech.stop}
              aria-label="Stop speaking"
              title="Stop speaking"
            >
              <Square size={12} />
            </button>
          ) : null}
          <button
            type="button"
            className="fc-icon-btn"
            onClick={() => setExpanded((value) => !value)}
            aria-label={expanded ? "Collapse console log" : "Expand console log"}
            title={expanded ? "Collapse log" : "Expand log"}
          >
            {expanded ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
          </button>
        </div>
      </header>

      {expanded ? (
        <div className="fc-log" ref={logRef} role="log" aria-live="polite">
          {visible.length === 0 && !waiting ? (
            <div className="fc-empty">
              <strong>Directive channel open.</strong>
              <span>
                Ask GRID without leaving the core, or type <code>/</code> for
                commands.
              </span>
              <div className="fc-suggestions">
                {SUGGESTIONS.map((prompt) => (
                  <button
                    type="button"
                    key={prompt}
                    onClick={() => onSubmit(prompt)}
                    disabled={running}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          {visible.map((item) => {
            switch (item.kind) {
              case "user":
                return (
                  <div className="fc-msg user" key={item.id}>
                    <div className="fc-msg-meta">
                      <span>YOU</span>
                      <span>{formatTime(item.at)}</span>
                    </div>
                    <p>{item.text}</p>
                  </div>
                );
              case "assistant":
                return (
                  <div className="fc-msg assistant" key={item.id}>
                    <div className="fc-msg-meta">
                      <span>GRID // BRIEFING</span>
                      {item.tokens ? <span>{item.tokens} tok</span> : null}
                    </div>
                    {item.text.trim() ? (
                      <Markdown text={item.text} />
                    ) : (
                      <div className="typing-indicator">
                        <span />
                        <span />
                        <span />
                      </div>
                    )}
                  </div>
                );
              case "tool":
                return (
                  <div
                    className={`fc-event ${item.done ? "" : "running"}`}
                    key={item.id}
                  >
                    <Wrench size={12} />
                    <strong>{item.name}</strong>
                    <span>
                      {item.args || (item.done ? "complete" : "executing…")}
                    </span>
                  </div>
                );
              case "approval":
                if (item.resolved) {
                  return (
                    <div className="fc-event" key={item.id}>
                      <Check size={12} />
                      <strong>{item.tool}</strong>
                      <span>
                        {item.decision === "deny"
                          ? "denied"
                          : item.decision === "always"
                            ? "approved for session"
                            : "approved"}
                      </span>
                    </div>
                  );
                }
                return (
                  <div className="fc-approval" key={item.id}>
                    <div className="fc-approval-head">
                      <ShieldAlert size={13} />
                      <span>APPROVAL REQUIRED</span>
                      <strong>{item.tool}</strong>
                      <span className="risk-tag">{item.risk}</span>
                    </div>
                    <code>{item.input || "(no input)"}</code>
                    <div className="fc-approval-actions">
                      <button
                        type="button"
                        className="approve-btn"
                        onClick={() => void onApprove(item.approvalId)}
                      >
                        <Check size={12} /> Approve
                      </button>
                      <button
                        type="button"
                        className="ghost-btn small"
                        onClick={() => void onAlways(item.approvalId)}
                      >
                        Always
                      </button>
                      <button
                        type="button"
                        className="deny-btn"
                        onClick={() => void onDeny(item.approvalId)}
                      >
                        Deny
                      </button>
                    </div>
                  </div>
                );
              case "artifact":
                return (
                  <div className="fc-event artifact" key={item.id}>
                    <FileText size={12} />
                    <strong>{item.artifactKind}</strong>
                    <span>{item.path.split(/[\\/]/).pop() || item.path}</span>
                  </div>
                );
              case "ui":
                return (
                  <div className="fc-ui" key={item.id}>
                    <div className="fc-event artifact">
                      <Sparkles size={12} />
                      <strong>INTERACTIVE CARD</strong>
                      <span>{item.surfaceId}</span>
                    </div>
                    <UiSurface root={item.root} fallback={item.fallback} />
                  </div>
                );
              case "note":
                return (
                  <div className={`fc-msg note ${item.tone}`} key={item.id}>
                    <div className="fc-msg-meta">
                      <span>
                        {item.tone === "command"
                          ? "HOST COMMAND"
                          : item.tone === "error"
                            ? "FAULT"
                            : item.tone === "success"
                              ? "SYSTEM"
                              : "NOTE"}
                      </span>
                    </div>
                    <pre>{item.text}</pre>
                  </div>
                );
              default:
                return null;
            }
          })}

          {waiting && last?.kind !== "assistant" ? (
            <div className="fc-msg assistant">
              <div className="fc-msg-meta">
                <span>GRID // BRIEFING</span>
              </div>
              <div className="typing-indicator">
                <span />
                <span />
                <span />
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="fc-composer">
        <span className="fc-prompt" aria-hidden="true">
          ▸
        </span>
        <textarea
          ref={inputRef}
          className="fc-input"
          rows={1}
          value={input}
          placeholder={
            running
              ? "GRID is working…"
              : "Directive for GRID… type / for commands"
          }
          aria-label="Directive for GRID"
          onChange={(event) => {
            onInputChange(event.target.value, event.currentTarget);
            const target = event.currentTarget;
            target.style.height = "auto";
            target.style.height = `${Math.min(96, target.scrollHeight)}px`;
          }}
          onKeyDown={onComposerKeyDown}
        />
        <button
          type="button"
          className={`fc-send ${running ? "stop" : ""}`}
          onClick={() => (running ? onStop() : onSubmit(input))}
          aria-label={running ? "Stop run" : "Send directive"}
          title={running ? "Stop run" : "Send directive"}
        >
          {running ? <Square size={13} /> : <Send size={14} />}
        </button>
      </div>

      {expanded ? (
        <footer className="fc-foot">
          <span>
            <BrainCircuit size={12} /> {isLocal ? "LOCAL" : "CLOUD"} · {model}
          </span>
          <span>
            <Volume2 size={12} /> {speech.effectiveLabel}
          </span>
        </footer>
      ) : null}
    </section>
  );
}
