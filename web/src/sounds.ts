/**
 * Tiny WebAudio interface sound cues. No audio files are shipped or fetched.
 * Sounds are optional, lazily created after a user gesture, and fail silently
 * when WebAudio is unavailable (for example in headless CI browsers).
 */

export type SoundCue =
  | "send"
  | "receive"
  | "wake"
  | "error"
  | "enter"
  | "exit"
  | "toggle";

const STORAGE_KEY = "grid.sound.enabled.v1";

type AudioContextCtor = typeof AudioContext;

function audioCtor(): AudioContextCtor | null {
  const scope = window as unknown as {
    AudioContext?: AudioContextCtor;
    webkitAudioContext?: AudioContextCtor;
  };
  return scope.AudioContext || scope.webkitAudioContext || null;
}

export function loadSoundEnabled(): boolean {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === null) return true;
    return raw !== "false" && raw !== "0";
  } catch {
    return true;
  }
}

export function saveSoundEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(STORAGE_KEY, enabled ? "true" : "false");
  } catch {
    // ignore storage failures
  }
}

let context: AudioContext | null = null;

function ensureContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  const Ctor = audioCtor();
  if (!Ctor) return null;
  try {
    if (!context || context.state === "closed") {
      context = new Ctor();
    }
    if (context.state === "suspended") {
      void context.resume().catch(() => undefined);
    }
    return context;
  } catch {
    return null;
  }
}

interface Tone {
  freq: number;
  start: number;
  duration: number;
  gain: number;
  type: OscillatorType;
}

const CUES: Record<SoundCue, Tone[]> = {
  send: [
    { freq: 520, start: 0, duration: 0.08, gain: 0.045, type: "sine" },
    { freq: 780, start: 0.055, duration: 0.11, gain: 0.04, type: "sine" },
  ],
  receive: [
    { freq: 660, start: 0, duration: 0.12, gain: 0.045, type: "sine" },
    { freq: 990, start: 0.09, duration: 0.16, gain: 0.035, type: "sine" },
  ],
  wake: [
    { freq: 620, start: 0, duration: 0.09, gain: 0.05, type: "triangle" },
    { freq: 930, start: 0.09, duration: 0.18, gain: 0.045, type: "triangle" },
  ],
  error: [
    { freq: 210, start: 0, duration: 0.16, gain: 0.05, type: "sawtooth" },
    { freq: 160, start: 0.11, duration: 0.18, gain: 0.04, type: "sine" },
  ],
  enter: [
    { freq: 330, start: 0, duration: 0.16, gain: 0.04, type: "sine" },
    { freq: 495, start: 0.08, duration: 0.2, gain: 0.035, type: "sine" },
    { freq: 740, start: 0.16, duration: 0.24, gain: 0.03, type: "sine" },
  ],
  exit: [
    { freq: 620, start: 0, duration: 0.14, gain: 0.035, type: "sine" },
    { freq: 390, start: 0.08, duration: 0.2, gain: 0.03, type: "sine" },
  ],
  toggle: [{ freq: 720, start: 0, duration: 0.06, gain: 0.03, type: "sine" }],
};

export function playSound(cue: SoundCue, enabled = true): void {
  if (!enabled) return;
  const ctx = ensureContext();
  if (!ctx) return;
  try {
    const now = ctx.currentTime;
    for (const tone of CUES[cue]) {
      const oscillator = ctx.createOscillator();
      const gain = ctx.createGain();
      oscillator.type = tone.type;
      oscillator.frequency.setValueAtTime(tone.freq, now + tone.start);
      gain.gain.setValueAtTime(0.0001, now + tone.start);
      gain.gain.exponentialRampToValueAtTime(
        Math.max(0.0002, tone.gain),
        now + tone.start + 0.012,
      );
      gain.gain.exponentialRampToValueAtTime(
        0.0001,
        now + tone.start + tone.duration,
      );
      oscillator.connect(gain);
      gain.connect(ctx.destination);
      oscillator.start(now + tone.start);
      oscillator.stop(now + tone.start + tone.duration + 0.03);
    }
  } catch {
    // Audio is purely cosmetic; ignore playback failures.
  }
}
