import { AudioLines, Radio, Square } from "lucide-react";
import type { VoiceModeController } from "../voice";
import { VoiceWaveform } from "./VoiceWaveform";

export function voicePhaseLabel(
  voice: VoiceModeController,
  voiceMode: boolean,
  wakeEnabled: boolean,
  wakePhrase: string,
  recordingPaused: boolean,
): string {
  if (voice.phase === "error") return voice.error || "Voice unavailable";
  if (voice.phase === "speaking") return "GRID is speaking";
  if (voice.phase === "thinking") return "GRID is thinking";
  if (voice.phase === "wake") return `Say “${wakePhrase || "Hey GRID"}” to start`;
  if (voice.phase === "listening") {
    if (recordingPaused) {
      return wakeEnabled && voice.awaitingCommand
        ? "Listening for your command"
        : "Listening";
    }
    if (voiceMode && !wakeEnabled) return "Listening — speak naturally";
    if (voice.awaitingCommand) return "Listening for your command";
    return `Say “${wakePhrase || "Hey GRID"}” to start`;
  }
  return "Voice mode is off";
}

export function VoiceModeBar({
  voice,
  voiceMode,
  wakeEnabled,
  wakePhrase,
  onVoiceModeChange,
  onWakeEnabledChange,
  onWakePhraseChange,
  energy,
  reducedMotion = false,
  compact = false,
}: {
  voice: VoiceModeController;
  voiceMode: boolean;
  wakeEnabled: boolean;
  wakePhrase: string;
  onVoiceModeChange: (enabled: boolean) => void;
  onWakeEnabledChange: (enabled: boolean) => void;
  onWakePhraseChange: (phrase: string) => void;
  energy: number;
  reducedMotion?: boolean;
  compact?: boolean;
}) {
  const active = voiceMode || wakeEnabled;
  const label = voicePhaseLabel(voice, voiceMode, wakeEnabled, wakePhrase, false);

  function stopAll() {
    onVoiceModeChange(false);
    onWakeEnabledChange(false);
    voice.stopVoice();
  }

  return (
    <div
      className={`voice-mode-bar ${active ? "active" : ""} ${
        compact ? "compact" : ""
      }`.trim()}
      data-phase={voice.phase}
    >
      <div className="voice-mode-controls">
        <button
          type="button"
          className={`voice-toggle voice-mode-toggle ${voiceMode ? "on" : ""}`}
          onClick={() => onVoiceModeChange(!voiceMode)}
          aria-pressed={voiceMode}
          title="Continuous voice conversation: speak, GRID replies and speaks back"
        >
          <AudioLines size={13} />
          <span>Voice mode</span>
          <em>{voiceMode ? "ON" : "OFF"}</em>
        </button>
        <button
          type="button"
          className={`voice-toggle wake-toggle ${wakeEnabled ? "on" : ""}`}
          onClick={() => onWakeEnabledChange(!wakeEnabled)}
          aria-pressed={wakeEnabled}
          title={`Hands-free wake word (${wakePhrase || "Hey GRID"})`}
        >
          <Radio size={13} />
          <span>Wake word</span>
          <em>{wakeEnabled ? "LISTENING" : "OFF"}</em>
        </button>
        {active ? (
          <button
            type="button"
            className="voice-stop-btn"
            onClick={stopAll}
            aria-label="Stop voice mode"
            title="Stop voice conversation and wake word"
          >
            <Square size={11} />
          </button>
        ) : null}
      </div>

      {active ? (
        <div className="voice-mode-panel" role="status" aria-live="polite">
          <div className="voice-mode-status">
            <span className={`voice-phase phase-${voice.phase}`}>
              <i />
              <strong>{label}</strong>
            </span>
            <span className="voice-engine-label">{voice.engineLabel}</span>
          </div>
          <VoiceWaveform
            energy={energy}
            speaking={voice.phase === "speaking"}
            active={voice.phase === "listening" || voice.phase === "wake"}
            className="voice-mode-waveform"
            reducedMotion={reducedMotion}
          />
          <div className="voice-live-row">
            <span className="voice-transcript" aria-live="polite">
              {voice.transcript
                ? voice.transcript
                : voice.lastCommand
                  ? `Last command: ${voice.lastCommand}`
                  : voice.phase === "wake"
                    ? `Wake phrase: “${wakePhrase || "Hey GRID"}”`
                    : "Listening…"}
            </span>
            <label className="wake-phrase-field">
              <span>Wake phrase</span>
              <input
                className="wake-phrase-input"
                value={wakePhrase}
                onChange={(event) =>
                  onWakePhraseChange(event.target.value.slice(0, 60))
                }
                placeholder="Hey GRID"
                aria-label="Wake phrase"
                spellCheck={false}
              />
            </label>
          </div>
          {voice.error ? (
            <div className="voice-error" role="alert">
              {voice.error}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
