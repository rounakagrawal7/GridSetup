import { Component, Suspense, lazy, type ReactNode } from "react";
import type { OrbState } from "../types";

// The WebGL scene (three.js + @react-three/fiber) is loaded on demand so the
// initial Command Deck bundle stays small and the login shell paints fast.
const LazyOrbStage = lazy(() => import("./OrbStage"));

class OrbBoundary extends Component<
  { children: ReactNode; fallback: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(): void {
    // WebGL can be unavailable in remote sessions; the CSS core remains.
  }

  render() {
    if (this.state.failed) return this.props.fallback;
    return this.props.children;
  }
}

export function OrbCore({
  state,
  reducedMotion = false,
  fullscreen = false,
}: {
  state: OrbState;
  reducedMotion?: boolean;
  fullscreen?: boolean;
}) {
  const fallback = <div className={`orb-css-fallback state-${state}`} />;
  return (
    <div className={`orb-stage state-${state} ${fullscreen ? "is-fullscreen" : ""}`}>
      <div className={`orb-aura state-${state}`} />
      <div className={`orb-rays state-${state}`} aria-hidden="true" />
      <div className="orb-grid-ring" />
      <div className="orb-grid-ring second" />
      <OrbBoundary fallback={fallback}>
        <Suspense fallback={fallback}>
          <LazyOrbStage
            state={state}
            reducedMotion={reducedMotion}
            fullscreen={fullscreen}
          />
        </Suspense>
      </OrbBoundary>
    </div>
  );
}
