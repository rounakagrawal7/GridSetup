import { motion } from "motion/react";
import {
  AudioLines,
  BrainCircuit,
  Cpu,
  Maximize2,
  Play,
  Radio,
  Settings2,
  Square,
  Volume2,
} from "lucide-react";
import type {
  HealthInfo,
  ModelInfo,
  OrbState,
  ProviderInfo,
} from "../types";
import type { SpeechController } from "../speech";
import { STATE_COPY } from "../orbCopy";
import { AvatarCore } from "./AvatarCore";

export function OrbDeck({
  orbState,
  status,
  health,
  modelInfo,
  providerInfo,
  speech,
  onOpenVoice,
  onOpenProvider,
  onExpand,
  reducedMotion,
  toolCount,
  previewState,
  onCyclePreview,
  speakingLevel = 0,
}: {
  orbState: OrbState;
  status: string;
  health: HealthInfo | null;
  modelInfo: ModelInfo | null;
  providerInfo: ProviderInfo | null;
  speech: SpeechController;
  onOpenVoice: () => void;
  onOpenProvider: () => void;
  onExpand: () => void;
  reducedMotion: boolean;
  toolCount?: number;
  previewState: OrbState | null;
  onCyclePreview: () => void;
  speakingLevel?: number;
}) {
  const copy = STATE_COPY[orbState];
  const backend =
    providerInfo?.provider || modelInfo?.backend || health?.backend || "";
  const isLocal = ["ollama", "lm_studio", "magnitude"].includes(backend);
  const providerName =
    providerInfo?.providers?.find((item) => item.id === backend)?.name ||
    (backend
      ? backend.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
      : "Unknown");
  const model = modelInfo?.model || providerInfo?.model || health?.model || "unknown";

  return (
    <section className={`orb-deck state-${orbState}`}>
      <div className="orb-deck-scan" />
      <button
        type="button"
        className="orb-wrap"
        onClick={onExpand}
        title="Open fullscreen core (F)"
        aria-label="Open fullscreen GRID core"
      >
        <AvatarCore
          state={orbState}
          reducedMotion={reducedMotion}
          variant="deck"
          speakingLevel={speakingLevel}
        />
        <span className="orb-hud-tag tag-a">
          <Cpu size={10} /> {isLocal ? "LOCAL CORE" : "CLOUD CORE"}
        </span>
        <span className="orb-hud-tag tag-b">
          {previewState ? "ANIM PREVIEW" : `${toolCount ?? 0} TOOLS`}
        </span>
        <span className="orb-hud-tag tag-c">{health?.threads ?? 0} THREADS</span>
        <span className="orb-expand-chip" aria-hidden="true">
          <Maximize2 size={10} /> FULL
        </span>
        <div className="orb-readout">
          <span className="orb-readout-dot" />
          AVATAR {orbState.toUpperCase()}
        </div>
      </button>
      <motion.div
        className="orb-copy"
        key={orbState}
        initial={{ opacity: 0, y: 10, filter: "blur(6px)" }}
        animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
        transition={{ duration: 0.38, ease: "easeOut" }}
      >
        <div className="eyebrow">{copy.eyebrow}</div>
        <h1>{copy.title}</h1>
        <p>{copy.sub}</p>
        <div className="orb-status-line">
          <span className="status-glyph">▸</span>
          <span>{status}</span>
        </div>
        <div className={`wave-bars ${orbState}`} aria-hidden="true">
          {Array.from({ length: 40 }).map((_, index) => (
            <i key={index} style={{ animationDelay: `${(index % 13) * -0.07}s` }} />
          ))}
        </div>
      </motion.div>
      <div className="orb-side">
        <button
          type="button"
          className={`brain-chip ${isLocal ? "local" : "cloud"}`}
          onClick={onOpenProvider}
          title="Change provider and model"
        >
          <BrainCircuit size={15} />
          <div>
            <span>
              {providerName.toUpperCase()} // {isLocal ? "LOCAL" : "CLOUD"}
            </span>
            <strong>{model}</strong>
          </div>
        </button>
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
            className={`icon-btn preview-toggle ${previewState ? "active" : ""}`}
            onClick={onCyclePreview}
            aria-label="Cycle avatar animation preview"
            title={
              previewState
                ? `Preview: ${previewState} — click for next`
                : "Live state — click to preview animations"
            }
          >
            <Play size={14} />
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
          <Volume2 size={14} />
          <span>{speech.effectiveLabel}</span>
        </div>
        <div className="orb-side-stats">
          <span>
            <AudioLines size={12} /> {speech.settings.mode.toUpperCase()}
          </span>
          <span>{health?.protocol ? `PROTOCOL ${health.protocol}` : "PROTOCOL 1.0"}</span>
        </div>
      </div>
    </section>
  );
}
