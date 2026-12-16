import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, getSttStatus, transcribeAudio } from "./api";
import type { SttStatus } from "./types";

export type VoicePhase = "idle" | "wake" | "listening" | "thinking" | "speaking" | "error";

export interface VoiceModePrefs {
  voiceMode: boolean;
  wakeEnabled: boolean;
  wakePhrase: string;
}

const PREFS_KEY = "grid.voice.mode.v1";

const DEFAULT_PREFS: VoiceModePrefs = {
  voiceMode: false,
  wakeEnabled: false,
  wakePhrase: "Hey GRID",
};

export function loadVoiceModePrefs(): VoiceModePrefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const parsed = JSON.parse(raw) as Partial<VoiceModePrefs>;
    const phrase =
      typeof parsed.wakePhrase === "string" && parsed.wakePhrase.trim()
        ? parsed.wakePhrase.trim().slice(0, 60)
        : DEFAULT_PREFS.wakePhrase;
    return {
      voiceMode: Boolean(parsed.voiceMode),
      wakeEnabled: Boolean(parsed.wakeEnabled),
      wakePhrase: phrase,
    };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function saveVoiceModePrefs(prefs: VoiceModePrefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // localStorage can be disabled; preferences stay in memory for the session.
  }
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
  confidence?: number;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  0: SpeechRecognitionAlternativeLike;
  [index: number]: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: {
    length: number;
    [index: number]: SpeechRecognitionResultLike;
  };
}

interface SpeechRecognitionErrorEventLike {
  error?: string;
  message?: string;
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function recognitionCtor(): SpeechRecognitionCtor | null {
  const scope = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return scope.SpeechRecognition || scope.webkitSpeechRecognition || null;
}

function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function matchWakePhrase(
  text: string,
  phrase: string,
): { rest: string } | null {
  const raw = String(phrase || "").trim();
  if (!raw) return null;
  const pattern = raw
    .split(/\s+/)
    .map(escapeRegex)
    .join("\\s+");
  let regex: RegExp;
  try {
    regex = new RegExp(`\\b${pattern}\\b`, "i");
  } catch {
    return null;
  }
  const match = regex.exec(text || "");
  if (!match) return null;
  const rest = String(text || "")
    .slice(match.index + match[0].length)
    .replace(/^[\s,.;:!?\-–—]+/, "")
    .trim();
  return { rest };
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result || "");
      resolve(value.includes(",") ? value.split(",", 2)[1] : value);
    };
    reader.onerror = () => reject(reader.error || new Error("Could not read audio."));
    reader.readAsDataURL(blob);
  });
}

interface VoiceModeOptions {
  voiceMode: boolean;
  wakeEnabled: boolean;
  wakePhrase: string;
  paused: boolean;
  running: boolean;
  speaking: boolean;
  onCommand: (text: string) => void;
  onWake?: () => void;
  onAuthLost: () => void;
}

export function useVoiceMode({
  voiceMode,
  wakeEnabled,
  wakePhrase,
  paused,
  running,
  speaking,
  onCommand,
  onWake,
  onAuthLost,
}: VoiceModeOptions) {
  const [browserSupported, setBrowserSupported] = useState(false);
  const [hostStatus, setHostStatus] = useState<SttStatus | null>(null);
  const [mode, setMode] = useState<"browser" | "host" | "">("");
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [awaitingCommand, setAwaitingCommand] = useState(false);
  const [error, setError] = useState("");
  const [lastCommand, setLastCommand] = useState("");

  const enabled = voiceMode || wakeEnabled;
  const active = enabled && !paused;

  const voiceModeRef = useRef(voiceMode);
  const wakeEnabledRef = useRef(wakeEnabled);
  const wakePhraseRef = useRef(wakePhrase);
  const pausedRef = useRef(paused);
  const activeRef = useRef(active);
  const onCommandRef = useRef(onCommand);
  const onWakeRef = useRef(onWake);
  const onAuthLostRef = useRef(onAuthLost);
  const awaitingCommandRef = useRef(false);
  const bufferRef = useRef("");
  const interimRef = useRef("");
  const deliveredFinalRef = useRef("");
  const silenceTimerRef = useRef<number | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const hostCleanupRef = useRef<(() => void) | null>(null);

  voiceModeRef.current = voiceMode;
  wakeEnabledRef.current = wakeEnabled;
  wakePhraseRef.current = wakePhrase;
  pausedRef.current = paused;
  activeRef.current = active;
  onCommandRef.current = onCommand;
  onWakeRef.current = onWake;
  onAuthLostRef.current = onAuthLost;

  useEffect(() => {
    setBrowserSupported(Boolean(recognitionCtor()));
    let cancelled = false;
    getSttStatus()
      .then((status) => {
        if (!cancelled) setHostStatus(status);
      })
      .catch(() => {
        if (!cancelled) setHostStatus(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const clearSilenceTimer = useCallback(() => {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }, []);

  const triggerCommand = useCallback((raw: string) => {
    const text = raw.trim();
    if (!text) return;
    setLastCommand(text);
    setTranscript("");
    setError("");
    onCommandRef.current(text);
  }, []);

  const handleHostTranscript = useCallback(
    (raw: string) => {
      const clean = raw.trim();
      if (!clean) return;
      if (wakeEnabledRef.current && !awaitingCommandRef.current) {
        const wake = matchWakePhrase(clean, wakePhraseRef.current);
        if (!wake) return;
        onWakeRef.current?.();
        if (wake.rest) {
          awaitingCommandRef.current = false;
          setAwaitingCommand(false);
          triggerCommand(wake.rest);
        } else {
          awaitingCommandRef.current = true;
          setAwaitingCommand(true);
          setTranscript("");
        }
        return;
      }
      awaitingCommandRef.current = false;
      setAwaitingCommand(false);
      triggerCommand(clean);
    },
    [triggerCommand],
  );

  const flushUtteranceRef = useRef<() => void>(() => undefined);
  flushUtteranceRef.current = () => {
    const text = bufferRef.current.trim();
    bufferRef.current = "";
    interimRef.current = "";
    setTranscript("");
    if (!text) return;
    if (wakeEnabledRef.current && !awaitingCommandRef.current) {
      return;
    }
    awaitingCommandRef.current = false;
    setAwaitingCommand(false);
    triggerCommand(text);
  };

  const scheduleFlush = useCallback(() => {
    clearSilenceTimer();
    silenceTimerRef.current = window.setTimeout(() => {
      silenceTimerRef.current = null;
      flushUtteranceRef.current();
    }, 1050);
  }, [clearSilenceTimer]);

  const inspectWakeBuffer = useCallback(() => {
    if (!wakeEnabledRef.current || awaitingCommandRef.current) return;
    const wake = matchWakePhrase(bufferRef.current, wakePhraseRef.current);
    if (!wake) return;
    bufferRef.current = wake.rest;
    awaitingCommandRef.current = true;
    setAwaitingCommand(true);
    onWakeRef.current?.();
  }, []);

  // Clear the utterance buffer when wake mode / phrase changes without
  // restarting the browser recognition session.
  useEffect(() => {
    bufferRef.current = "";
    interimRef.current = "";
    awaitingCommandRef.current = false;
    setAwaitingCommand(false);
    setTranscript("");
  }, [wakeEnabled, wakePhrase]);

  // Main listener lifecycle: browser SpeechRecognition when available, else
  // host Whisper fallback using short recorded chunks.
  useEffect(() => {
    if (!active) {
      clearSilenceTimer();
      bufferRef.current = "";
      interimRef.current = "";
      deliveredFinalRef.current = "";
      awaitingCommandRef.current = false;
      setAwaitingCommand(false);
      setTranscript("");
      setListening(false);
      if (!enabled) {
        setError("");
        setMode("");
      }
      return;
    }

    const Ctor = recognitionCtor();
    if (Ctor) {
      let disposed = false;
      let recognition: SpeechRecognitionLike | null = null;
      let restartTimer: number | null = null;

      const handleResult = (event: SpeechRecognitionEventLike) => {
        let finalText = "";
        let interimText = "";
        for (let index = 0; index < event.results.length; index += 1) {
          const result = event.results[index];
          const text = result?.[0]?.transcript || "";
          if (result.isFinal) finalText += text;
          else interimText += text;
        }
        const delivered = deliveredFinalRef.current;
        if (finalText && finalText !== delivered) {
          const delta = finalText.startsWith(delivered)
            ? finalText.slice(delivered.length)
            : finalText;
          deliveredFinalRef.current = finalText;
          const clean = delta.trim();
          if (clean) {
            bufferRef.current = [bufferRef.current, clean]
              .filter(Boolean)
              .join(" ");
          }
          inspectWakeBuffer();
        }
        interimRef.current = interimText.trim();
        const displayText = [bufferRef.current, interimRef.current]
          .filter(Boolean)
          .join(" ")
          .trim();
        setTranscript(displayText);
        scheduleFlush();
      };

      const startRecognition = () => {
        if (disposed || !activeRef.current || recognition) return;
        let rec: SpeechRecognitionLike;
        try {
          rec = new Ctor();
        } catch (exc) {
          setError(
            exc instanceof Error
              ? exc.message
              : "Could not start voice recognition.",
          );
          return;
        }
        rec.continuous = true;
        rec.interimResults = true;
        rec.lang = (navigator.language || "en-US").replace("_", "-");
        rec.onresult = handleResult;
        rec.onerror = (event) => {
          const code = event.error || "";
          let message = "";
          if (code === "not-allowed" || code === "service-not-allowed") {
            message = "Microphone permission denied.";
          } else if (code === "audio-capture") {
            message = "No microphone was found.";
          } else if (code === "network") {
            message =
              "Browser speech service is unavailable. Voice mode falls back to local host STT when installed.";
          }
          if (message) setError(message);
        };
        rec.onend = () => {
          if (recognition === rec) recognitionRef.current = null;
          recognition = null;
          setListening(false);
          if (!disposed && activeRef.current) {
            restartTimer = window.setTimeout(() => {
              restartTimer = null;
              startRecognition();
            }, 320);
          }
        };
        try {
          rec.start();
          recognition = rec;
          recognitionRef.current = rec;
          deliveredFinalRef.current = "";
          setMode("browser");
          setListening(true);
          setError("");
        } catch (exc) {
          setError(
            exc instanceof Error
              ? exc.message
              : "Could not start voice recognition.",
          );
        }
      };

      startRecognition();
      return () => {
        disposed = true;
        clearSilenceTimer();
        if (restartTimer !== null) window.clearTimeout(restartTimer);
        const current = recognitionRef.current;
        recognitionRef.current = null;
        recognition = null;
        if (current) {
          try {
            current.abort();
          } catch {
            // ignore abort errors
          }
        }
        setListening(false);
        bufferRef.current = "";
        interimRef.current = "";
        deliveredFinalRef.current = "";
      };
    }

    // Host STT fallback: record short chunks, transcribe through the host.
    let disposed = false;
    let stopped = false;
    let stream: MediaStream | null = null;
    let recorder: MediaRecorder | null = null;
    let stopChunkTimer: number | null = null;
    let nextChunkTimer: number | null = null;

    const cleanupHost = () => {
      stopped = true;
      if (stopChunkTimer !== null) window.clearTimeout(stopChunkTimer);
      if (nextChunkTimer !== null) window.clearTimeout(nextChunkTimer);
      stopChunkTimer = null;
      nextChunkTimer = null;
      try {
        if (recorder && recorder.state !== "inactive") recorder.stop();
      } catch {
        // ignore recorder shutdown errors
      }
      recorder = null;
      try {
        stream?.getTracks().forEach((track) => track.stop());
      } catch {
        // ignore track shutdown errors
      }
      stream = null;
    };

    const runHostLoop = async () => {
      const status = await getSttStatus().catch(() => null);
      if (disposed) return;
      setHostStatus(status);
      if (!status?.available) {
        setError(
          status?.install_hint ||
            "Voice mode needs Chrome/Edge speech recognition or local host STT (faster-whisper).",
        );
        setMode("");
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
        setError("This browser cannot record audio for host voice mode.");
        return;
      }
      let media: MediaStream;
      try {
        media = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (exc) {
        if (disposed) return;
        const name = exc instanceof DOMException ? exc.name : "";
        setError(
          name === "NotAllowedError"
            ? "Microphone permission denied."
            : exc instanceof Error
              ? exc.message
              : "Could not open the microphone.",
        );
        return;
      }
      if (disposed) {
        media.getTracks().forEach((track) => track.stop());
        return;
      }
      stream = media;
      hostCleanupRef.current = cleanupHost;
      setMode("host");
      setListening(true);
      setError("");

      const recordChunk = () => {
        if (stopped || disposed || !activeRef.current || !stream) return;
        let chunks: Blob[] = [];
        const mimeCandidates = [
          "audio/webm;codecs=opus",
          "audio/webm",
          "audio/mp4",
          "audio/ogg;codecs=opus",
        ];
        let mimeType = "";
        for (const candidate of mimeCandidates) {
          try {
            if (MediaRecorder.isTypeSupported?.(candidate)) {
              mimeType = candidate;
              break;
            }
          } catch {
            // ignore
          }
        }
        let current: MediaRecorder;
        try {
          current = mimeType
            ? new MediaRecorder(stream, { mimeType })
            : new MediaRecorder(stream);
        } catch {
          nextChunkTimer = window.setTimeout(recordChunk, 1200);
          return;
        }
        recorder = current;
        chunks = [];
        current.ondataavailable = (event) => {
          if (event.data && event.data.size > 0) chunks.push(event.data);
        };
        current.onerror = () => {
          if (!stopped) setError("Host voice recording failed.");
        };
        current.onstop = async () => {
          if (stopped || disposed) return;
          const blob = new Blob(chunks, {
            type: current.mimeType || mimeType || "audio/webm",
          });
          if (blob.size) {
            try {
              const base64 = await blobToBase64(blob);
              const ext = (current.mimeType || mimeType).includes("mp4")
                ? "m4a"
                : (current.mimeType || mimeType).includes("ogg")
                  ? "ogg"
                  : "webm";
              const response = await transcribeAudio({
                audioBase64: base64,
                filename: `voice-chunk.${ext}`,
                mime: current.mimeType || mimeType || "audio/webm",
              });
              if (!stopped && activeRef.current) {
                handleHostTranscript(String(response.text || ""));
              }
            } catch (exc) {
              if (exc instanceof ApiError && exc.status === 401) {
                onAuthLostRef.current();
                return;
              }
              if (!stopped) {
                setError(
                  exc instanceof Error
                    ? exc.message
                    : "Host transcription failed.",
                );
              }
            }
          }
          if (!stopped && !disposed && activeRef.current) {
            nextChunkTimer = window.setTimeout(recordChunk, 250);
          }
        };
        try {
          current.start();
          stopChunkTimer = window.setTimeout(() => {
            stopChunkTimer = null;
            if (!stopped && current.state !== "inactive") {
              try {
                current.stop();
              } catch {
                // ignore
              }
            }
          }, 4200);
        } catch {
          nextChunkTimer = window.setTimeout(recordChunk, 1200);
        }
      };

      recordChunk();
    };

    void runHostLoop().catch((exc) => {
      if (!disposed) {
        setError(exc instanceof Error ? exc.message : "Host voice mode failed.");
      }
    });

    return () => {
      disposed = true;
      cleanupHost();
      hostCleanupRef.current = null;
      clearSilenceTimer();
      bufferRef.current = "";
      interimRef.current = "";
      deliveredFinalRef.current = "";
      setListening(false);
    };
  }, [
    active,
    enabled,
    clearSilenceTimer,
    handleHostTranscript,
    inspectWakeBuffer,
    scheduleFlush,
  ]);

  const stopVoice = useCallback(() => {
    bufferRef.current = "";
    interimRef.current = "";
    awaitingCommandRef.current = false;
    setAwaitingCommand(false);
    setTranscript("");
    setError("");
  }, []);

  const phase: VoicePhase = useMemo(() => {
    if (!enabled) return "idle";
    if (speaking) return "speaking";
    if (running) return "thinking";
    if (error && !listening) return "error";
    if (wakeEnabled && !awaitingCommand) return "wake";
    return "listening";
  }, [enabled, speaking, running, error, listening, wakeEnabled, awaitingCommand]);

  const engineLabel = useMemo(() => {
    if (mode === "browser") return "Browser speech recognition";
    if (mode === "host") {
      return hostStatus?.backend === "faster_whisper"
        ? `Host Whisper (${hostStatus.model || "base"}) · chunked`
        : "Host STT · chunked";
    }
    if (browserSupported) return "Browser speech recognition";
    if (hostStatus?.available) return "Local host STT ready";
    return "Voice mode";
  }, [browserSupported, hostStatus, mode]);

  return {
    active,
    enabled,
    browserSupported,
    hostStatus,
    mode,
    listening,
    transcript,
    awaitingCommand,
    error,
    lastCommand,
    phase,
    engineLabel,
    stopVoice,
    clearError: () => setError(""),
  };
}

export type VoiceModeController = ReturnType<typeof useVoiceMode>;

/**
 * Produce a smooth 0..1 voice energy value for waveform bars and avatar
 * lip-sync/speaking reactions. Uses the live microphone while listening, a
 * synthetic speech pulse while GRID is speaking, or 0 when idle.
 */
export function useVoiceEnergy(enabled: boolean, speaking: boolean): number {
  const [level, setLevel] = useState(0);
  const smoothedRef = useRef(0);

  useEffect(() => {
    if (!enabled && !speaking) {
      smoothedRef.current = 0;
      setLevel(0);
      return;
    }
    let disposed = false;
    let stream: MediaStream | null = null;
    let context: AudioContext | null = null;
    let timer: number | null = null;

    const cleanup = () => {
      if (timer !== null) window.clearInterval(timer);
      timer = null;
      try {
        stream?.getTracks().forEach((track) => track.stop());
      } catch {
        // ignore
      }
      stream = null;
      try {
        if (context && context.state !== "closed") void context.close();
      } catch {
        // ignore
      }
      context = null;
    };

    if (speaking) {
      const started = performance.now();
      timer = window.setInterval(() => {
        if (disposed) return;
        const t = (performance.now() - started) / 1000;
        const pulse =
          0.32 +
          0.3 * Math.abs(Math.sin(t * 8.6)) +
          0.18 * Math.abs(Math.sin(t * 19.5 + 0.7)) +
          0.1 * Math.abs(Math.sin(t * 4.2));
        const next = Math.max(0, Math.min(1, pulse));
        smoothedRef.current = smoothedRef.current * 0.35 + next * 0.65;
        setLevel(Number(smoothedRef.current.toFixed(3)));
      }, 70);
      return () => {
        disposed = true;
        cleanup();
      };
    }

    let cancelled = false;
    const startMic = async () => {
      if (!navigator.mediaDevices?.getUserMedia) return;
      try {
        const media = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (cancelled || disposed) {
          media.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = media;
        const scope = window as unknown as {
          AudioContext?: typeof AudioContext;
          webkitAudioContext?: typeof AudioContext;
        };
        const AudioCtor = scope.AudioContext || scope.webkitAudioContext;
        if (!AudioCtor) return;
        context = new AudioCtor();
        const source = context.createMediaStreamSource(media);
        const analyser = context.createAnalyser();
        analyser.fftSize = 512;
        analyser.smoothingTimeConstant = 0.55;
        source.connect(analyser);
        const data = new Uint8Array(analyser.fftSize);
        timer = window.setInterval(() => {
          if (disposed) return;
          analyser.getByteTimeDomainData(data);
          let sum = 0;
          for (let index = 0; index < data.length; index += 1) {
            const centered = (data[index] - 128) / 128;
            sum += centered * centered;
          }
          const rms = Math.sqrt(sum / data.length);
          const next = Math.min(1, rms * 5.2);
          smoothedRef.current = smoothedRef.current * 0.55 + next * 0.45;
          setLevel(Number(smoothedRef.current.toFixed(3)));
        }, 75);
      } catch {
        // Permission denied or no microphone: waveform falls back to CSS.
      }
    };
    void startMic();
    return () => {
      disposed = true;
      cancelled = true;
      cleanup();
    };
  }, [enabled, speaking]);

  return level;
}
