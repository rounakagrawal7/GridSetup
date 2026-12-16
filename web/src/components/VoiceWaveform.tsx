import { useEffect, useMemo, useRef, useState } from "react";

function computeBars(
  count: number,
  tick: number,
  energy: number,
  active: boolean,
  speaking: boolean,
): number[] {
  const bars: number[] = [];
  const drive = speaking
    ? 0.45 + energy * 0.55
    : active
      ? Math.max(0.12, energy * 1.2)
      : 0.06;
  for (let index = 0; index < count; index += 1) {
    const centerBias = 1 - Math.abs(index - (count - 1) / 2) / (count / 2);
    const phase = tick * (speaking ? 6.4 : 3.2) + index * 0.47;
    const wobble =
      0.5 +
      0.5 *
        Math.sin(phase + Math.sin(tick * 1.7 + index * 0.19) * 1.4) *
        Math.cos(phase * 0.63 + index * 0.31);
    const base = active || speaking ? 0.12 : 0.07;
    const height =
      base +
      (centerBias * 0.55 + 0.45) *
        wobble *
        drive *
        (0.55 + 0.45 * Math.abs(Math.sin(index * 0.73 + tick * 2.1)));
    bars.push(Math.max(0.06, Math.min(1, height)));
  }
  return bars;
}

export function VoiceWaveform({
  energy,
  speaking,
  active,
  bars = 32,
  className = "",
  reducedMotion = false,
}: {
  energy: number;
  speaking: boolean;
  active: boolean;
  bars?: number;
  className?: string;
  reducedMotion?: boolean;
}) {
  const [heights, setHeights] = useState<number[]>(() =>
    computeBars(bars, 0, 0, active, speaking),
  );
  const energyRef = useRef(energy);
  energyRef.current = energy;
  const activeRef = useRef(active);
  activeRef.current = active;
  const speakingRef = useRef(speaking);
  speakingRef.current = speaking;

  useEffect(() => {
    if (reducedMotion) {
      setHeights(computeBars(bars, 0, energy, active, speaking));
      return;
    }
    if (!active && !speaking && energy < 0.02) {
      setHeights(computeBars(bars, 0, 0, false, false));
      return;
    }
    let tick = 0;
    const update = () => {
      tick += 0.16;
      setHeights(
        computeBars(
          bars,
          tick,
          energyRef.current,
          activeRef.current,
          speakingRef.current,
        ),
      );
    };
    update();
    const timer = window.setInterval(update, 75);
    return () => window.clearInterval(timer);
  }, [active, bars, energy, reducedMotion, speaking]);

  const keys = useMemo(
    () => Array.from({ length: bars }, (_, index) => index),
    [bars],
  );

  return (
    <div
      className={`voice-waveform ${active || speaking ? "live" : ""} ${
        speaking ? "speaking" : ""
      } ${className}`.trim()}
      aria-hidden="true"
      data-energy={energy.toFixed(2)}
    >
      {keys.map((index) => (
        <i
          key={index}
          style={{ height: `${Math.round((heights[index] || 0.08) * 100)}%` }}
        />
      ))}
    </div>
  );
}
