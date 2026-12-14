import { Play, RefreshCw, Square, Volume2, X } from "lucide-react";

interface SpeechController {
  settings: {
    mode: "browser" | "host" | "off";
    gender: "any" | "male" | "female";
    voiceURI: string;
    rate: number;
    autoSpeak: boolean;
  };
  updateSettings: (patch: Partial<SpeechController["settings"]>) => void;
  applyHostGender: (gender: "any" | "male" | "female") => Promise<void>;
  filteredVoices: SpeechSynthesisVoice[];
  selectedVoice: SpeechSynthesisVoice | null;
  speaking: boolean;
  hostStatus: {
    engine?: string;
    effective_voice?: string;
    gender?: string;
    speaking?: boolean;
  } | null;
  refreshHostVoice: () => Promise<void>;
  effectiveLabel: string;
  speak: (text: string, id?: string) => Promise<void>;
  stop: () => void;
  error: string;
}

export function VoiceModal({
  open,
  onClose,
  speech,
}: {
  open: boolean;
  onClose: () => void;
  speech: SpeechController;
}) {
  if (!open) return null;
  const { settings, updateSettings } = speech;
  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <section
        className="modal-panel voice-panel"
        onMouseDown={(event) => event.stopPropagation()}
        role="dialog"
        aria-label="Voice settings"
      >
        <header className="modal-head">
          <div>
            <div className="eyebrow">AUDIO MATRIX</div>
            <h2>Voice output</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </header>

        <div className="voice-section">
          <div className="field-label">Output mode</div>
          <div className="segmented">
            {(
              [
                ["browser", "Device"],
                ["host", "Host"],
                ["off", "Off"],
              ] as const
            ).map(([mode, label]) => (
              <button
                type="button"
                key={mode}
                className={settings.mode === mode ? "active" : ""}
                onClick={() => {
                  updateSettings({ mode });
                  if (mode === "host") void speech.refreshHostVoice();
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <p className="field-help">
            Device uses this browser&apos;s speech engine. Host uses GRID&apos;s
            local SAPI / say / espeak voice and plays on the host machine.
          </p>
        </div>

        <div className="voice-section">
          <div className="field-label">Voice gender preference</div>
          <div className="chip-row">
            {(["any", "female", "male"] as const).map((gender) => (
              <button
                type="button"
                key={gender}
                className={`choice-chip ${settings.gender === gender ? "active" : ""}`}
                onClick={() => void speech.applyHostGender(gender)}
              >
                {gender === "any" ? "Any" : gender === "female" ? "Female" : "Male"}
              </button>
            ))}
          </div>
          <p className="field-help">
            Browser voices are matched by common voice names; host mode passes
            the preference to <code>/voice gender</code>.
          </p>
        </div>

        {settings.mode === "browser" ? (
          <div className="voice-section">
            <div className="field-label">Installed browser voices ({speech.filteredVoices.length})</div>
            <select
              className="select-input"
              value={speech.selectedVoice?.voiceURI || ""}
              onChange={(event) => updateSettings({ voiceURI: event.target.value })}
            >
              {speech.filteredVoices.map((voice) => (
                <option key={voice.voiceURI} value={voice.voiceURI}>
                  {voice.name} ({voice.lang}){voice.default ? " · default" : ""}
                </option>
              ))}
              {!speech.filteredVoices.length ? (
                <option value="">System default</option>
              ) : null}
            </select>
          </div>
        ) : settings.mode === "host" ? (
          <div className="voice-section host-voice-state">
            <div className="field-label">Host voice engine</div>
            <div className="host-voice-row">
              <div>
                <strong>{speech.hostStatus?.effective_voice || "System default"}</strong>
                <span>
                  engine: {speech.hostStatus?.engine || "unavailable"} · gender:{" "}
                  {speech.hostStatus?.gender || settings.gender}
                </span>
              </div>
              <button
                type="button"
                className="ghost-btn"
                onClick={() => void speech.refreshHostVoice()}
              >
                <RefreshCw size={14} /> Refresh
              </button>
            </div>
          </div>
        ) : null}

        <div className="voice-section">
          <div className="field-label">
            Speaking rate <span className="mono">{settings.rate.toFixed(2)}×</span>
          </div>
          <input
            type="range"
            min={0.6}
            max={1.6}
            step={0.05}
            value={settings.rate}
            onChange={(event) => updateSettings({ rate: Number(event.target.value) })}
            className="range-input"
          />
        </div>

        <label className="toggle-row">
          <input
            type="checkbox"
            checked={settings.autoSpeak}
            onChange={(event) => updateSettings({ autoSpeak: event.target.checked })}
          />
          <span>
            <strong>Auto-speak final replies</strong>
            <small>Speak each finished GRID briefing automatically.</small>
          </span>
        </label>

        <div className="voice-test-row">
          <button
            type="button"
            className="primary-btn"
            onClick={() =>
              speech.speaking
                ? speech.stop()
                : void speech.speak(
                    `GRID audio check complete. Voice mode ${settings.mode}, gender ${settings.gender}.`,
                  )
            }
          >
            {speech.speaking ? <Square size={14} /> : <Play size={14} />}
            {speech.speaking ? "Stop" : "Test voice"}
          </button>
          <span className="voice-effective">
            <Volume2 size={14} /> {speech.effectiveLabel}
          </span>
        </div>
        {speech.error ? <div className="inline-error">{speech.error}</div> : null}
      </section>
    </div>
  );
}
