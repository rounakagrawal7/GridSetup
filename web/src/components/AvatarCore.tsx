import { Component, Suspense, lazy, type ReactNode } from "react";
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
}: {
  state: OrbState;
  reducedMotion?: boolean;
  variant?: "deck" | "full";
}) {
  const fallback = (
    <OrbCore
      state={state}
      reducedMotion={reducedMotion}
      fullscreen={variant === "full"}
    />
  );
  return (
    <div
      className={`avatar-core variant-${variant} state-${state}`}
      aria-hidden="true"
    >
      <div className="avatar-aura" />
      {variant === "full" ? <div className="orb-rays" /> : null}
      <AvatarBoundary fallback={fallback}>
        <Suspense fallback={fallback}>
          <LazyAvatarStage
            state={state}
            variant={variant}
            reducedMotion={reducedMotion}
          />
        </Suspense>
      </AvatarBoundary>
    </div>
  );
}
