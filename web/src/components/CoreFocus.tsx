import { motion } from "motion/react";
import {
  AudioLines,
  BrainCircuit,
  Cpu,
  Minimize2,
  Radio,
  Settings2,
  Square,
  Volume2,
} from "lucide-react";
import type { HealthInfo, ModelInfo, OrbState } from "../types";
import type { SpeechController } from "../speech";
import { STATE_COPY } from "../orbCopy";
import { OrbCore } from "./OrbCore";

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
}) {
  if (!open) return null;
  const copy = STATE_COPY[orbState];
  const backend = modelInfo?.backend || health?.backend || "";
  const isLocal = ["ollama", "lm_studio"].includes(backend);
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
        <OrbCore state={orbState} reducedMotion={reducedMotion} fullscreen />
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
            <span>REACTOR CORE // IMMERSIVE</span>
          </div>
        </div>
        <div className="focus-top-right">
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
        MOVE POINTER TO STEER CORE <b>//</b> F OR ESC TO EXIT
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

        <div className="focus-side">
          <div className={`brain-chip ${isLocal ? "local" : "cloud"}`}>
            <BrainCircuit size={16} />
            <div>
              <span>{isLocal ? "LOCAL BRAIN" : "CLOUD BRAIN"}</span>
              <strong>{model}</strong>
            </div>
          </div>
          <div className="focus-side-row">
            <button
              type="button"
              className={`voice-pill ${speech.settings.autoSpeak ? "on" : ""}`}
              onClick={() =>
                speech.updateSettings({ autoSpeak: !speech.settings.autoSpeak })
              }
              title="Toggle auto-speak for final briefings"
            >
              <Radio size={13} />
              AUTO-SPEAK {speech.settings.autoSpeak ? "ON" : "OFF"}
            </button>
            <button
              type="button"
              className="icon-btn"
              onClick={onOpenVoice}
              aria-label="Voice settings"
              title="Voice settings"
            >
              <Settings2 size={16} />
            </button>
            {speech.speaking ? (
              <button
                type="button"
                className="icon-btn danger"
                onClick={speech.stop}
                aria-label="Stop speaking"
                title="Stop speaking"
              >
                <Square size={14} />
              </button>
            ) : null}
          </div>
          <div className="focus-voice-line">
            <Volume2 size={14} />
            <span>{speech.effectiveLabel}</span>
          </div>
          <div className="focus-side-stats">
            <span>
              <AudioLines size={12} /> {speech.settings.mode.toUpperCase()}
            </span>
            <span>
              <Cpu size={12} /> {isLocal ? "ON-DEVICE" : "REMOTE"}
            </span>
          </div>
        </div>
      </footer>
    </div>
  );
}
