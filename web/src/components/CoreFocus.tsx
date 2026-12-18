import { motion } from "motion/react";
import { Minimize2, Play } from "lucide-react";
import type {
  KeyboardEvent as ReactKeyboardEvent,
  ReactNode,
} from "react";
import type { PaletteState } from "../commands";
import type { HealthInfo, ModelInfo, OrbState, ChatItem } from "../types";
import type { SpeechController } from "../speech";
import { STATE_COPY } from "../orbCopy";
import { AvatarCore } from "./AvatarCore";
import { FocusConsole } from "./FocusConsole";

export function CoreFocus({
  open,
  orbState,
  status,
  health,
  modelInfo,
  speech,
  onOpenVoice,
  onExit,
  reducedMotion,
  toolCount,
  previewState,
  onCyclePreview,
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
  speakingLevel = 0,
  voiceBar = null,
}: {
  open: boolean;
  orbState: OrbState;
  status: string;
  health: HealthInfo | null;
  modelInfo: ModelInfo | null;
  speech: SpeechController;
  onOpenVoice: () => void;
  onExit: () => void;
  reducedMotion: boolean;
  toolCount?: number;
  previewState: OrbState | null;
  onCyclePreview: () => void;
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
  speakingLevel?: number;
  voiceBar?: ReactNode;
}) {
  if (!open) return null;
  const copy = STATE_COPY[orbState];
  const backend = modelInfo?.backend || health?.backend || "";
  const isLocal = ["ollama", "lm_studio", "magnitude"].includes(backend);
  const model = modelInfo?.model || health?.model || "unknown";
  const statusTone = orbState === "error" ? "error" : orbState === "approval" ? "warn" : "live";

  return (
    <div
      className={`core-focus state-${orbState}`}
      role="dialog"
      aria-modal="true"
      aria-label="GRID reactor core fullscreen"
    >
      <div className="focus-bg" aria-hidden="true">
        <div className="focus-glow glow-a" />
        <div className="focus-glow glow-b" />
        <div className="focus-glow glow-c" />
        <div className="focus-grid" />
        <div className="focus-horizon" />
        <div className="focus-orbit orbit-a" />
        <div className="focus-orbit orbit-b" />
        <div className="focus-orbit orbit-c" />
      </div>

      <div className="focus-stage">
        <AvatarCore
          state={orbState}
          reducedMotion={reducedMotion}
          variant="full"
          speakingLevel={speakingLevel}
        />
      </div>

      <div className="focus-vignette" aria-hidden="true" />
      <div className="focus-scanlines" aria-hidden="true" />
      <div className="focus-sweep" aria-hidden="true" />
      <span className="focus-corner tl" aria-hidden="true" />
      <span className="focus-corner tr" aria-hidden="true" />
      <span className="focus-corner bl" aria-hidden="true" />
      <span className="focus-corner br" aria-hidden="true" />

      <header className="focus-top">
        <div className="focus-brand">
          <img src="/grid-mark.svg" alt="" />
          <div>
            <strong>GRID</strong>
            <span>GRID AVATAR // IMMERSIVE</span>
          </div>
        </div>
        <div className="focus-top-right">
          <button
            type="button"
            className={`focus-exit focus-preview ${previewState ? "active" : ""}`}
            onClick={onCyclePreview}
            title={
              previewState
                ? `Preview: ${previewState} — click for next`
                : "Live state — click to preview animations"
            }
          >
            <Play size={14} />
            <span>{previewState ? `Preview: ${previewState}` : "Preview anim"}</span>
          </button>
          <span className={`focus-status ${statusTone}`}>
            <i /> {status}
          </span>
          <button
            type="button"
            className="focus-exit"
            onClick={onExit}
            title="Return to deck (Esc)"
          >
            <Minimize2 size={15} />
            <span>Return to deck</span>
            <kbd>Esc</kbd>
          </button>
        </div>
      </header>

      <div className="focus-hint" aria-hidden="true">
        MOVE POINTER TO STEER AVATAR <b>//</b> CHAT BELOW <b>//</b> ESC TO EXIT
      </div>

      <aside className="focus-telemetry" aria-hidden="true">
        <div>
          <span>CORE STATE</span>
          <strong>{orbState.toUpperCase()}</strong>
        </div>
        <div>
          <span>PROTOCOL</span>
          <strong>{health?.protocol || "1.0"}</strong>
        </div>
        <div>
          <span>TOOL ARRAY</span>
          <strong>{toolCount ?? 0} ONLINE</strong>
        </div>
        <div>
          <span>THREADS</span>
          <strong>{health?.threads ?? 0} LOGGED</strong>
        </div>
        <div>
          <span>VOICE LINK</span>
          <strong>{speech.settings.mode.toUpperCase()}</strong>
        </div>
      </aside>

      <footer className="focus-bottom">
        {voiceBar ? <div className="focus-voice-slot">{voiceBar}</div> : null}
        <motion.div
          className="focus-copy"
          key={orbState}
          initial={{ opacity: 0, y: 18, filter: "blur(8px)" }}
          animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
          transition={{ duration: 0.45, ease: "easeOut" }}
        >
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1>{copy.title}</h1>
          <p>{copy.sub}</p>
          <div className="focus-status-line">
            <span className="status-glyph">▸</span>
            <span>{status}</span>
          </div>
          <div className={`wave-bars focus-wave ${orbState}`} aria-hidden="true">
            {Array.from({ length: 48 }).map((_, index) => (
              <i key={index} style={{ animationDelay: `${(index % 15) * -0.065}s` }} />
            ))}
          </div>
        </motion.div>

        <FocusConsole
          items={items}
          running={running}
          input={input}
          onInputChange={onInputChange}
          onSubmit={onSubmit}
          onStop={onStop}
          onComposerKeyDown={onComposerKeyDown}
          palette={palette}
          slashSelected={slashSelected}
          onSlashSelect={onSlashSelect}
          onSlashApply={onSlashApply}
          onApprove={onApprove}
          onDeny={onDeny}
          onAlways={onAlways}
          speech={speech}
          onOpenVoice={onOpenVoice}
          isLocal={isLocal}
          model={model}
        />
      </footer>
    </div>
  );
}
