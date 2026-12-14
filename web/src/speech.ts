import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getVoiceStatus, runCommand } from "./api";
import type { VoiceStatus } from "./types";

export interface VoiceSettings {
  mode: "browser" | "host" | "off";
  gender: "any" | "male" | "female";
  voiceURI: string;
  rate: number;
  autoSpeak: boolean;
}

const STORAGE_KEY = "grid.voice.settings.v1";

const DEFAULT_SETTINGS: VoiceSettings = {
  mode: "browser",
  gender: "any",
  voiceURI: "",
  rate: 1,
  autoSpeak: false,
};

const FEMALE_NAMES = new Set([
  "zira", "hazel", "susan", "samantha", "victoria", "karen", "moira",
  "tessa", "fiona", "allison", "ava", "zoe", "serena", "kate", "joelle",
  "noelle", "paulina", "monica", "amelie", "anna", "ellen", "ioana",
  "laura", "lekha", "luciana", "mariska", "melina", "milena", "yuna",
  "zosia", "sara", "alice", "kathy", "agnes", "vicki", "princess",
  "flo", "sandy", "shelley", "eva", "linda", "heather", "jenny", "aria",
  "emma", "sonia", "libby", "female", "woman",
]);

const MALE_NAMES = new Set([
  "david", "mark", "george", "ryan", "guy", "alex", "daniel", "fred",
  "tom", "aaron", "arthur", "gordon", "junior", "ralph", "albert",
  "evan", "nathan", "thomas", "oliver", "lee", "christopher", "eric",
  "roger", "steffan", "william", "james", "liam", "connor", "elliot",
  "grandpa", "eddy", "male", "man",
]);

export type VoiceGender = "male" | "female" | "any";

export function inferVoiceGender(name: string): VoiceGender {
  const tokens = new Set(
    String(name || "")
      .toLowerCase()
      .match(/[a-z]+/g) || [],
  );
  for (const token of tokens) {
    if (FEMALE_NAMES.has(token)) return "female";
    if (MALE_NAMES.has(token)) return "male";
  }
  if (/\b(female|woman|girl)\b/i.test(name)) return "female";
  if (/\b(male|man|boy)\b/i.test(name)) return "male";
  return "any";
}

function loadSettings(): VoiceSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS };
    const parsed = JSON.parse(raw) as Partial<VoiceSettings>;
    const mode =
      parsed.mode === "host" || parsed.mode === "off" ? parsed.mode : "browser";
    const gender =
      parsed.gender === "male" || parsed.gender === "female"
        ? parsed.gender
        : "any";
    return {
      mode,
      gender,
      voiceURI: typeof parsed.voiceURI === "string" ? parsed.voiceURI : "",
      rate: Math.max(0.6, Math.min(1.6, Number(parsed.rate) || 1)),
      autoSpeak: Boolean(parsed.autoSpeak),
    };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

function saveSettings(settings: VoiceSettings): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch {
    // localStorage can be blocked in private mode; voice settings stay in memory.
  }
}

export function cleanSpeechText(text: string): string {
  return String(text || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[#>*_~|]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 4000);
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

export function useSpeech() {
  const [settings, setSettingsState] = useState<VoiceSettings>(() => loadSettings());
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [speaking, setSpeaking] = useState(false);
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [hostStatus, setHostStatus] = useState<VoiceStatus | null>(null);
  const [error, setError] = useState("");
  const hostTimer = useRef<number | null>(null);

  const refreshHostVoice = useCallback(async () => {
    try {
      const status = await getVoiceStatus();
      setHostStatus(status);
    } catch {
      setHostStatus(null);
    }
  }, []);

  useEffect(() => {
    refreshHostVoice();
  }, [refreshHostVoice]);

  useEffect(() => {
    const synth = window.speechSynthesis;
    if (!synth) return;
    const load = () => setVoices(synth.getVoices());
    load();
    const handler = () => load();
    if (typeof synth.addEventListener === "function") {
      synth.addEventListener("voiceschanged", handler);
    } else {
      synth.onvoiceschanged = handler;
    }
    const timer = window.setTimeout(load, 450);
    return () => {
      window.clearTimeout(timer);
      if (typeof synth.removeEventListener === "function") {
        synth.removeEventListener("voiceschanged", handler);
      } else if (synth.onvoiceschanged === handler) {
        synth.onvoiceschanged = null;
      }
    };
  }, []);

  const filteredVoices = useMemo(() => {
    if (settings.gender === "any") return voices;
    const matches = voices.filter(
      (voice) => inferVoiceGender(voice.name) === settings.gender,
    );
    return matches.length ? matches : voices;
  }, [voices, settings.gender]);

  const selectedVoice = useMemo(() => {
    if (!filteredVoices.length) return null;
    return (
      filteredVoices.find((voice) => voice.voiceURI === settings.voiceURI) ||
      filteredVoices.find((voice) => voice.default) ||
      filteredVoices[0]
    );
  }, [filteredVoices, settings.voiceURI]);

  const updateSettings = useCallback((patch: Partial<VoiceSettings>) => {
    setSettingsState((previous) => {
      const next = { ...previous, ...patch };
      saveSettings(next);
      return next;
    });
  }, []);

  const applyHostGender = useCallback(
    async (gender: VoiceGender) => {
      updateSettings({ gender });
      if (settings.mode !== "host") return;
      try {
        await runCommand(`/voice gender ${gender}`);
        await refreshHostVoice();
      } catch (exc) {
        setError(exc instanceof Error ? exc.message : "Could not set host voice gender.");
      }
    },
    [refreshHostVoice, settings.mode, updateSettings],
  );

  const stop = useCallback(() => {
    try {
      window.speechSynthesis?.cancel();
    } catch {
      // ignore
    }
    if (hostTimer.current) {
      window.clearTimeout(hostTimer.current);
      hostTimer.current = null;
    }
    if (settings.mode === "host") {
      runCommand("/voice stop").catch(() => undefined);
    }
    setSpeaking(false);
    setSpeakingId(null);
  }, [settings.mode]);

  const speak = useCallback(
    async (rawText: string, id?: string) => {
      const text = cleanSpeechText(rawText);
      if (!text || settings.mode === "off") return;
      setError("");
      setSpeakingId(id || null);
      if (settings.mode === "host") {
        setSpeaking(true);
        try {
          await runCommand(`/voice speak ${text}`);
          const started = Date.now();
          for (let i = 0; i < 60; i += 1) {
            await delay(450);
            const status = await getVoiceStatus().catch(() => null);
            if (status) setHostStatus(status);
            if (!status?.speaking && Date.now() - started > 700) break;
          }
        } catch (exc) {
          setError(exc instanceof Error ? exc.message : "Host voice failed.");
        } finally {
          setSpeaking(false);
          setSpeakingId(null);
        }
        return;
      }
      const synth = window.speechSynthesis;
      if (!synth || typeof SpeechSynthesisUtterance === "undefined") {
        setError("This browser does not expose speech synthesis.");
        setSpeaking(false);
        setSpeakingId(null);
        return;
      }
      try {
        synth.cancel();
        const utterance = new SpeechSynthesisUtterance(text);
        if (selectedVoice) utterance.voice = selectedVoice;
        utterance.rate = settings.rate;
        utterance.pitch = 1;
        utterance.onstart = () => setSpeaking(true);
        utterance.onend = () => {
          setSpeaking(false);
          setSpeakingId(null);
        };
        utterance.onerror = () => {
          setSpeaking(false);
          setSpeakingId(null);
        };
        setSpeaking(true);
        synth.speak(utterance);
      } catch (exc) {
        setSpeaking(false);
        setSpeakingId(null);
        setError(exc instanceof Error ? exc.message : "Speech synthesis failed.");
      }
    },
    [selectedVoice, settings.mode, settings.rate],
  );

  const effectiveLabel = useMemo(() => {
    if (settings.mode === "off") return "Off";
    if (settings.mode === "host") {
      return hostStatus?.effective_voice
        ? `${hostStatus.effective_voice} · host`
        : `Host voice${hostStatus?.engine ? ` · ${hostStatus.engine}` : ""}`;
    }
    return selectedVoice?.name || "System default";
  }, [hostStatus, selectedVoice, settings.mode]);

  return {
    settings,
    updateSettings,
    applyHostGender,
    voices,
    filteredVoices,
    selectedVoice,
    speaking,
    speakingId,
    hostStatus,
    refreshHostVoice,
    effectiveLabel,
    speak,
    stop,
    error,
  };
}

export type SpeechController = ReturnType<typeof useSpeech>;
