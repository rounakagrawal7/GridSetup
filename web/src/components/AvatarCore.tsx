import {
  Component,
  Suspense,
  lazy,
  type CSSProperties,
  type ReactNode,
} from "react";
import type { OrbState } from "../types";
import { OrbCore } from "./OrbCore";

// The character scene (three.js + R3F + GLTFLoader) is loaded on demand so the
// initial Command Deck bundle stays small; the orb is shown while it loads.
const LazyAvatarStage = lazy(() => import("./AvatarStage"));

class AvatarBoundary extends Component<
  { children: ReactNode; fallback: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(): void {
    // If the avatar bundle cannot load, the animated core remains as fallback.
  }

  render() {
    if (this.state.failed) return this.props.fallback;
    return this.props.children;
  }
}

export function AvatarCore({
  state,
  reducedMotion = false,
  variant = "deck",
  speakingLevel = 0,
}: {
  state: OrbState;
  reducedMotion?: boolean;
  variant?: "deck" | "full";
  speakingLevel?: number;
}) {
  const energy = Math.max(0, Math.min(1, speakingLevel));
  const fallback = (
    <OrbCore
      state={state}
      reducedMotion={reducedMotion}
      fullscreen={variant === "full"}
    />
  );
  return (
    <div
      className={`avatar-core variant-${variant} state-${state} ${
        energy > 0.05 ? "voice-reactive" : ""
      }`}
      aria-hidden="true"
      style={{ "--voice-energy": energy.toFixed(3) } as CSSProperties}
    >
      <div className="avatar-aura" />
      {variant === "full" ? <div className="orb-rays" /> : null}
      <AvatarBoundary fallback={fallback}>
        <Suspense fallback={fallback}>
          <LazyAvatarStage
            state={state}
            variant={variant}
            reducedMotion={reducedMotion}
            speakingLevel={energy}
          />
        </Suspense>
      </AvatarBoundary>
    </div>
  );
}
