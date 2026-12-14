import { useEffect, useRef } from "react";

interface Particle {
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  size: number;
  hue: number;
  alpha: number;
  twinkle: number;
}

export function AmbientBackground({
  reducedMotion = false,
}: {
  reducedMotion?: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let width = 0;
    let height = 0;
    let dpr = 1;
    let raf = 0;
    let last = performance.now();
    const particles: Particle[] = [];

    function resize() {
      if (!canvas) return;
      dpr = Math.min(2, window.devicePixelRatio || 1);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx?.setTransform(dpr, 0, 0, dpr, 0, 0);
      const desired = Math.max(70, Math.min(170, Math.floor((width * height) / 12000)));
      if (particles.length > desired) particles.length = desired;
      while (particles.length < desired) {
        particles.push({
          x: Math.random() * width,
          y: Math.random() * height,
          z: 0.25 + Math.random() * 0.9,
          vx: (Math.random() - 0.5) * 0.09,
          vy: (Math.random() - 0.5) * 0.09,
          size: 0.6 + Math.random() * 1.5,
          hue: Math.random() > 0.42 ? 158 : 188,
          alpha: 0.16 + Math.random() * 0.45,
          twinkle: Math.random() * Math.PI * 2,
        });
      }
    }

    function draw(now: number) {
      if (!ctx) return;
      const delta = Math.min(0.05, (now - last) / 1000);
      last = now;
      ctx.clearRect(0, 0, width, height);
      // Soft drifting connection web among nearby particles.
      ctx.lineWidth = 0.5;
      for (let i = 0; i < particles.length; i += 1) {
        const a = particles[i];
        if (!reducedMotion) {
          a.x += a.vx * delta * 10;
          a.y += a.vy * delta * 10;
          if (a.x < -10) a.x = width + 10;
          if (a.x > width + 10) a.x = -10;
          if (a.y < -10) a.y = height + 10;
          if (a.y > height + 10) a.y = -10;
        }
      }
      for (let i = 0; i < particles.length; i += 1) {
        const a = particles[i];
        for (let j = i + 1; j < particles.length; j += 1) {
          const b = particles[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const dist2 = dx * dx + dy * dy;
          if (dist2 < 12 * 12) {
            const alpha = (1 - Math.sqrt(dist2) / 12) * 0.055;
            ctx.strokeStyle = `hsla(165, 95%, 65%, ${alpha})`;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
      }
      for (const a of particles) {
        const twinkle = reducedMotion
          ? 1
          : 0.72 + 0.28 * Math.sin(now * 0.0012 + a.twinkle);
        const radius = a.size * a.z * (0.85 + twinkle * 0.25);
        const glow = ctx.createRadialGradient(a.x, a.y, 0, a.x, a.y, radius * 6);
        glow.addColorStop(0, `hsla(${a.hue}, 100%, 82%, ${a.alpha * twinkle})`);
        glow.addColorStop(0.35, `hsla(${a.hue}, 100%, 65%, ${a.alpha * 0.32 * twinkle})`);
        glow.addColorStop(1, "hsla(165, 100%, 60%, 0)");
        ctx.fillStyle = glow;
        ctx.beginPath();
        ctx.arc(a.x, a.y, radius * 6, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = `hsla(${a.hue}, 100%, 88%, ${a.alpha * 1.15 * twinkle})`;
        ctx.beginPath();
        ctx.arc(a.x, a.y, radius, 0, Math.PI * 2);
        ctx.fill();
      }
      const sweep = reducedMotion ? 0.6 : now * 0.00005;
      const sweepGradient = ctx.createConicGradient(sweep, width * 0.5, height * 0.36);
      sweepGradient.addColorStop(0, "rgba(71,230,255,0)");
      sweepGradient.addColorStop(0.12, "rgba(71,230,255,0.035)");
      sweepGradient.addColorStop(0.25, "rgba(72,255,165,0)");
      ctx.fillStyle = sweepGradient;
      ctx.fillRect(0, 0, width, height);
      if (!reducedMotion) raf = requestAnimationFrame(draw);
    }

    resize();
    if (reducedMotion) {
      draw(performance.now());
    } else {
      raf = requestAnimationFrame(draw);
    }
    window.addEventListener("resize", resize);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, [reducedMotion]);

  return <canvas ref={canvasRef} className="ambient-canvas" aria-hidden="true" />;
}
