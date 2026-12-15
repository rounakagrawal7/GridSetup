import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, getSttStatus, transcribeAudio } from "./api";
import type { SttStatus } from "./types";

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

function hostLabel(status: SttStatus | null): string {
  if (!status?.available) return "Host STT not installed";
  if (status.backend === "faster_whisper") {
    return `Host Whisper (${status.model || "base"})`;
  }
  return `Host whisper CLI (${status.model || "base"})`;
}

export function useDictation({
  onFinalTranscript,
  onAuthLost,
}: {
  onFinalTranscript: (text: string) => void;
  onAuthLost: () => void;
}) {
  const [browserSupported, setBrowserSupported] = useState(false);
  const [hostStatus, setHostStatus] = useState<SttStatus | null>(null);
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"browser" | "host" | "">("");

  const finalRef = useRef(onFinalTranscript);
  finalRef.current = onFinalTranscript;
  const authRef = useRef(onAuthLost);
  authRef.current = onAuthLost;
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const deliveredFinalRef = useRef("");
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  const refreshHostStatus = useCallback(async (): Promise<SttStatus | null> => {
    try {
      const status = await getSttStatus();
      setHostStatus(status);
      return status;
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) authRef.current();
      setHostStatus(null);
      return null;
    }
  }, []);

  const stopTracks = useCallback(() => {
    try {
      streamRef.current?.getTracks().forEach((track) => track.stop());
    } catch {
      // ignore track shutdown errors
    }
    streamRef.current = null;
  }, []);

  useEffect(() => {
    setBrowserSupported(Boolean(recognitionCtor()));
    void refreshHostStatus();
    return () => {
      const recognition = recognitionRef.current;
      recognitionRef.current = null;
      if (recognition) {
        try {
          recognition.abort();
        } catch {
          // ignore
        }
      }
      const recorder = recorderRef.current;
      recorderRef.current = null;
      if (recorder && recorder.state !== "inactive") {
        try {
          recorder.stop();
        } catch {
          // ignore
        }
      }
      stopTracks();
    };
  }, [refreshHostStatus, stopTracks]);

  const startBrowser = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) {
      setError(
        "Browser speech recognition is not supported here. Install local host STT (faster-whisper) or use Chrome/Edge.",
      );
      return;
    }
    let recognition: SpeechRecognitionLike;
    try {
      recognition = new Ctor();
    } catch (exc) {
      setError(
        exc instanceof Error ? exc.message : "Could not start browser speech recognition.",
      );
      return;
    }
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = (navigator.language || "en-US").replace("_", "-");
    deliveredFinalRef.current = "";
    recognition.onresult = (event) => {
      let finalText = "";
      let interimText = "";
      for (let index = 0; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcript = result?.[0]?.transcript || "";
        if (result.isFinal) finalText += transcript;
        else interimText += transcript;
      }
      setInterim(interimText.trim());
      const delivered = deliveredFinalRef.current;
      if (finalText && finalText !== delivered) {
        const newPart = finalText.startsWith(delivered)
          ? finalText.slice(delivered.length)
          : finalText;
        deliveredFinalRef.current = finalText;
        const clean = newPart.trim();
        if (clean) finalRef.current(clean);
      }
    };
    recognition.onerror = (event) => {
      const code = event.error || "";
      let message = event.message || "Speech recognition failed.";
      if (code === "not-allowed" || code === "service-not-allowed") {
        message = "Microphone permission denied.";
      } else if (code === "no-speech") {
        message = "No speech detected — try again.";
      } else if (code === "audio-capture") {
        message = "No microphone was found.";
      } else if (code === "network") {
        message =
          "Browser speech service is unavailable. Install local host STT (faster-whisper) for offline dictation.";
      } else if (code === "aborted") {
        message = "";
      }
      if (message) setError(message);
      setListening(false);
      setMode("");
      setInterim("");
    };
    recognition.onend = () => {
      setListening(false);
      setMode("");
      setInterim("");
      recognitionRef.current = null;
    };
    try {
      recognition.start();
      recognitionRef.current = recognition;
      setMode("browser");
      setListening(true);
      setError("");
      setInterim("");
    } catch (exc) {
      setError(
        exc instanceof Error ? exc.message : "Could not start speech recognition.",
      );
    }
  }, []);

  const transcribeBlob = useCallback(async (blob: Blob, mime: string) => {
    setTranscribing(true);
    setError("");
    try {
      const base64 = await blobToBase64(blob);
      const ext = mime.includes("mp4")
        ? "m4a"
        : mime.includes("ogg")
          ? "ogg"
          : mime.includes("wav")
            ? "wav"
            : "webm";
      const response = await transcribeAudio({
        audioBase64: base64,
        filename: `dictation.${ext}`,
        mime: mime || "audio/webm",
      });
      const text = String(response.text || "").trim();
      if (text) finalRef.current(text);
      else setError("No speech was detected in the recording.");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        authRef.current();
        return;
      }
      setError(exc instanceof Error ? exc.message : "Transcription failed.");
    } finally {
      setTranscribing(false);
    }
  }, []);

  const startHost = useCallback(
    async (status: SttStatus) => {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
        setError("This browser cannot record audio. Use Chrome/Edge.");
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const preferred = [
          "audio/webm;codecs=opus",
          "audio/webm",
          "audio/mp4",
          "audio/ogg;codecs=opus",
        ];
        let mimeType = "";
        for (const candidate of preferred) {
          try {
            if (MediaRecorder.isTypeSupported?.(candidate)) {
              mimeType = candidate;
              break;
            }
          } catch {
            // ignore isTypeSupported errors
          }
        }
        const recorder = mimeType
          ? new MediaRecorder(stream, { mimeType })
          : new MediaRecorder(stream);
        chunksRef.current = [];
        recorder.ondataavailable = (event) => {
          if (event.data && event.data.size > 0) chunksRef.current.push(event.data);
        };
        recorder.onerror = () => {
          setError("Audio recording failed.");
          setListening(false);
          setMode("");
          stopTracks();
        };
        recorder.onstop = () => {
          stopTracks();
          setListening(false);
          setMode("");
          const chunks = chunksRef.current;
          chunksRef.current = [];
          const blob = new Blob(chunks, {
            type: recorder.mimeType || mimeType || "audio/webm",
          });
          if (!blob.size) {
            setError("No audio was recorded.");
            return;
          }
          void transcribeBlob(blob, recorder.mimeType || mimeType || "audio/webm");
        };
        recorderRef.current = recorder;
        streamRef.current = stream;
        recorder.start();
        setMode("host");
        setListening(true);
        setError("");
        setInterim("");
        void status;
      } catch (exc) {
        stopTracks();
        const name = exc instanceof DOMException ? exc.name : "";
        if (name === "NotAllowedError" || name === "SecurityError") {
          setError("Microphone permission denied.");
        } else if (name === "NotFoundError") {
          setError("No microphone was found.");
        } else {
          setError(
            exc instanceof Error ? exc.message : "Could not start microphone recording.",
          );
        }
      }
    },
    [stopTracks, transcribeBlob],
  );

  const start = useCallback(async () => {
    if (listening || transcribing) return;
    setError("");
    const status = hostStatus || (await refreshHostStatus());
    if (status?.available) {
      await startHost(status);
      return;
    }
    if (recognitionCtor()) {
      startBrowser();
      return;
    }
    setError(
      status?.install_hint ||
        "Speech recognition is not available. Use Chrome/Edge for browser dictation or install local host STT (faster-whisper).",
    );
  }, [hostStatus, listening, refreshHostStatus, startBrowser, startHost, transcribing]);

  const stop = useCallback(() => {
    const recognition = recognitionRef.current;
    if (recognition) {
      try {
        recognition.stop();
      } catch {
        // ignore
      }
      setListening(false);
      setMode("");
    }
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch {
        setError("Could not stop the recording.");
      }
    }
  }, []);

  const engineLabel = useMemo(() => {
    if (mode === "host") return hostLabel(hostStatus);
    if (mode === "browser") return "Browser speech recognition";
    if (hostStatus?.available) return hostLabel(hostStatus);
    if (browserSupported) return "Browser dictation ready";
    return hostStatus ? "Dictation unavailable" : "Checking dictation…";
  }, [browserSupported, hostStatus, mode]);

  return {
    browserSupported,
    hostStatus,
    listening,
    transcribing,
    interim,
    error,
    mode,
    engineLabel,
    start,
    stop,
    clearError: () => setError(""),
    refreshHostStatus,
  };
}

export type DictationController = ReturnType<typeof useDictation>;
