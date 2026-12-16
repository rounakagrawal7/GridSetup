import { Minimize2, Volume2 } from "lucide-react";
import { motion } from "motion/react";
import type { ChatItem, HealthInfo, ModelInfo, OrbState } from "../types";
import type { SpeechController } from "../speech";
import type { VoiceModeController } from "../voice";
import { STATE_COPY } from "../orbCopy";
import { AvatarCore } from "./AvatarCore";
import { VoiceWaveform } from "./VoiceWaveform";

function lastCaption(items: ChatItem[]): { role: string; text: string } | null {
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index];
    if (item.kind === "assistant" && item.text.trim()) {
      return { role: "GRID", text: item.text.trim() };
    }
    if (item.kind === "user" && item.text.trim()) {
      return { role: "YOU", text: item.text.trim() };
    }
  }
  return null;
}

export function CinematicMode({
  open,
  orbState,
  status,
  health,
  modelInfo,
  speech,
  items,
  reducedMotion,
  energy,
  voice,
  onExit,
}: {
  open: boolean;
  orbState: OrbState;
  status: string;
  health: HealthInfo | null;
  modelInfo: ModelInfo | null;
  speech: SpeechController;
  items: ChatItem[];
  reducedMotion: boolean;
  energy: number;
  voice?: VoiceModeController | null;
  onExit: () => void;
}) {
  if (!open) return null;
  const copy = STATE_COPY[orbState];
  const caption = lastCaption(items);
  const model = modelInfo?.model || health?.model || "unknown";
  const voiceActive = Boolean(voice?.active);
  const speaking = speech.speaking || voice?.phase === "speaking";

  return (
    <div
      className={`cinematic-overlay state-${orbState}`}
      role="dialog"
      aria-modal="true"
      aria-label="GRID cinematic mode"
    >
      <div className="cinematic-bg" aria-hidden="true">
        <div className="cinematic-glow glow-a" />
        <div className="cinematic-glow glow-b" />
        <div className="cinematic-grid" />
        <div className="cinematic-horizon" />
        <div className="cinematic-ring ring-a" />
        <div className="cinematic-ring ring-b" />
        <div className="cinematic-ring ring-c" />
      </div>

      <div className="cinematic-stage">
        <AvatarCore
          state={orbState}
          reducedMotion={reducedMotion}
          variant="full"
          speakingLevel={energy}
        />
      </div>

      <div className="cinematic-vignette" aria-hidden="true" />
      <div className="cinematic-scanlines" aria-hidden="true" />
      <div className="cinematic-letterbox top" aria-hidden="true" />
      <div className="cinematic-letterbox bottom" aria-hidden="true" />

      <header className="cinematic-top">
        <div className="cinematic-brand">
          <img src="/grid-mark.svg" alt="" />
          <div>
            <strong>GRID</strong>
            <span>CINEMATIC CORE // DEMO MODE</span>
          </div>
        </div>
        <div className="cinematic-top-right">
          <span className={`cinematic-status state-${orbState}`}>
            <i /> {status}
          </span>
          <button
            type="button"
            className="cinematic-exit"
            onClick={onExit}
            title="Exit cinematic mode (Esc)"
          >
            <Minimize2 size={15} />
            <span>Exit cinematic</span>
            <kbd>Esc</kbd>
          </button>
        </div>
      </header>

      <div className="cinematic-caption">
        <motion.div
          key={orbState}
          initial={{ opacity: 0, y: 14, filter: "blur(6px)" }}
          animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
          transition={{ duration: 0.45, ease: "easeOut" }}
          className="cinematic-title"
        >
          <span className="eyebrow">{copy.eyebrow}</span>
          <h1>{copy.title}</h1>
          <p>{copy.sub}</p>
        </motion.div>

        <div className="cinematic-caption-row">
          <VoiceWaveform
            energy={energy}
            speaking={speaking}
            active={voiceActive}
            bars={54}
            className="cinematic-waveform"
            reducedMotion={reducedMotion}
          />
          <div className="cinematic-caption-text" aria-live="polite">
            {voice?.transcript ? (
              <span className="cinematic-live-voice">
                <i /> {voice.transcript}
              </span>
            ) : caption ? (
              <>
                <strong>{caption.role}</strong>
                <span>
                  {caption.text.replace(/\s+/g, " ").slice(0, 220)}
                  {caption.text.length > 220 ? "…" : ""}
                </span>
              </>
            ) : (
              <span>Ask GRID something to begin the briefing.</span>
            )}
          </div>
        </div>

        <div className="cinematic-meta">
          <span>MODEL // {model}</span>
          <span>PROTOCOL // {health?.protocol || "1.0"}</span>
          <span>
            VOICE // {speech.settings.mode.toUpperCase()}
            {speech.speaking ? " · SPEAKING" : ""}
          </span>
          <span className="cinematic-meta-volume">
            <Volume2 size={12} /> {speech.effectiveLabel}
          </span>
        </div>
      </div>
    </div>
  );
}
