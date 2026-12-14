import {
  AudioLines,
  BrainCircuit,
  Radio,
  Settings2,
  Square,
  Volume2,
} from "lucide-react";
import type { HealthInfo, ModelInfo, OrbState } from "../types";
import type { SpeechController } from "../speech";
import { OrbCore } from "./OrbCore";

const STATE_COPY: Record<OrbState, { eyebrow: string; title: string; sub: string }> = {
  idle: {
    eyebrow: "STANDBY // CHANNEL OPEN",
    title: "Command deck online.",
    sub: "Local-first agent core ready. Awaiting your next directive.",
  },
  thinking: {
    eyebrow: "COGNITION // ACTIVE",
    title: "Reasoning through the request.",
    sub: "Routing context, tools and memory into a response.",
  },
  tool: {
    eyebrow: "TOOL ARRAY // EXECUTING",
    title: "Running the tool chain.",
    sub: "Live telemetry is streaming into the mission feed.",
  },
  approval: {
    eyebrow: "SECURITY GATE // HOLD",
    title: "Approval requested.",
    sub: "A sensitive action is waiting for your decision.",
  },
  speaking: {
    eyebrow: "VOICE HALO // OUTPUT",
    title: "Reading the briefing aloud.",
    sub: "Audio is playing on the selected voice channel.",
  },
  error: {
    eyebrow: "FAULT // LINK DEGRADED",
    title: "Something interrupted the run.",
    sub: "Check the log below and retry when ready.",
  },
};

export function OrbDeck({
  orbState,
  status,
  health,
  modelInfo,
  speech,
  onOpenVoice,
  reducedMotion,
}: {
  orbState: OrbState;
  status: string;
  health: HealthInfo | null;
  modelInfo: ModelInfo | null;
  speech: SpeechController;
  onOpenVoice: () => void;
  reducedMotion: boolean;
}) {
  const copy = STATE_COPY[orbState];
  const backend = modelInfo?.backend || health?.backend || "";
  const isLocal = ["ollama", "lm_studio"].includes(backend);
  const model = modelInfo?.model || health?.model || "unknown";

  return (
    <section className={`orb-deck state-${orbState}`}>
      <div className="orb-wrap">
        <OrbCore state={orbState} reducedMotion={reducedMotion} />
        <div className="orb-readout">
          <span className="orb-readout-dot" />
          CORE {orbState.toUpperCase()}
        </div>
      </div>
      <div className="orb-copy">
        <div className="eyebrow">{copy.eyebrow}</div>
        <h1>{copy.title}</h1>
        <p>{copy.sub}</p>
        <div className="orb-status-line">
          <span className="status-glyph">▸</span>
          <span>{status}</span>
        </div>
        <div className={`wave-bars ${orbState}`} aria-hidden="true">
          {Array.from({ length: 32 }).map((_, index) => (
            <i key={index} style={{ animationDelay: `${(index % 11) * -0.08}s` }} />
          ))}
        </div>
      </div>
      <div className="orb-side">
        <div className={`brain-chip ${isLocal ? "local" : "cloud"}`}>
          <BrainCircuit size={14} />
          <div>
            <span>{isLocal ? "LOCAL BRAIN" : "CLOUD BRAIN"}</span>
            <strong>{model}</strong>
          </div>
        </div>
        <div className="orb-side-row">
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
        <div className="orb-voice-line">
          <Volume2 size={13} />
          <span>{speech.effectiveLabel}</span>
        </div>
        <div className="orb-side-stats">
          <span>
            <AudioLines size={12} /> {speech.settings.mode.toUpperCase()}
          </span>
          <span>{health?.threads ?? 0} threads</span>
        </div>
      </div>
    </section>
  );
}
