import type { OrbState } from "./types";

export const STATE_COPY: Record<
  OrbState,
  { eyebrow: string; title: string; sub: string }
> = {
  idle: {
    eyebrow: "Ready",
    title: "GRID is ready.",
    sub: "Ask a question, hand over a task, or start from a suggestion below.",
  },
  thinking: {
    eyebrow: "Thinking",
    title: "Working through it.",
    sub: "Bringing together context, tools and memory.",
  },
  tool: {
    eyebrow: "Using tools",
    title: "Running a task.",
    sub: "Progress and results appear in the conversation.",
  },
  approval: {
    eyebrow: "Needs approval",
    title: "Your decision, please.",
    sub: "A sensitive action is paused until you approve or deny it.",
  },
  speaking: {
    eyebrow: "Speaking",
    title: "Reading the reply aloud.",
    sub: "Audio is playing on the selected voice.",
  },
  error: {
    eyebrow: "Interrupted",
    title: "Something went wrong.",
    sub: "Check the details in the conversation and try again.",
  },
};
