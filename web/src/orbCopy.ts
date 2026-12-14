import type { OrbState } from "./types";

export const STATE_COPY: Record<
  OrbState,
  { eyebrow: string; title: string; sub: string }
> = {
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
