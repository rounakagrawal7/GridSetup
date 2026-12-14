import { Component, useEffect, useMemo, useRef, type ReactNode } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { OrbState } from "../types";

interface Palette {
  a: string;
  b: string;
  c: string;
  intensity: number;
  speed: number;
}

const PALETTES: Record<OrbState, Palette> = {
  idle: { a: "#36ffa8", b: "#20c9ff", c: "#7dffe0", intensity: 1.0, speed: 0.35 },
  thinking: { a: "#42ffbe", b: "#4ed8ff", c: "#b7ffef", intensity: 1.3, speed: 1.15 },
  tool: { a: "#41ffd3", b: "#5a7dff", c: "#9effff", intensity: 1.48, speed: 1.85 },
  approval: { a: "#ffbe55", b: "#ff743d", c: "#ffe0a6", intensity: 1.34, speed: 0.95 },
  speaking: { a: "#52ffe0", b: "#b7fff1", c: "#e2fff9", intensity: 1.55, speed: 1.5 },
  error: { a: "#ff5675", b: "#ff9a5c", c: "#ffc7cf", intensity: 1.18, speed: 0.6 },
};

const VERTEX_SHADER = `
uniform float uTime;
uniform float uPulse;
varying vec3 vNormal;
varying vec3 vPos;
void main() {
  vec3 p = position;
  float wave = sin(p.x * 4.4 + uTime * 1.7) *
               sin(p.y * 5.1 - uTime * 1.3) *
               sin(p.z * 4.7 + uTime * 1.1);
  float wave2 = sin(p.x * 9.0 - uTime * 2.3) *
                cos(p.y * 8.0 + uTime * 1.9);
  p += normal * wave * (0.05 + uPulse * 0.035);
  p += normal * wave2 * (0.012 + uPulse * 0.01);
  vNormal = normalize(normalMatrix * normal);
  vPos = p;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
}
`;

const FRAGMENT_SHADER = `
uniform vec3 uColorA;
uniform vec3 uColorB;
uniform vec3 uColorC;
uniform float uTime;
uniform float uIntensity;
varying vec3 vNormal;
varying vec3 vPos;
void main() {
  float fres = pow(1.0 - abs(vNormal.z), 2.0);
  float band = 0.5 + 0.5 * sin(vPos.y * 5.4 + uTime * 1.5 + vPos.x * 1.7);
  float veins = pow(0.5 + 0.5 * sin(vPos.x * 7.0 + uTime * 1.1) * sin(vPos.z * 6.0 - uTime * 0.9), 3.0);
  vec3 base = mix(uColorA, uColorB, band);
  vec3 col = base * (0.3 + fres * 1.8 + band * 0.4) * uIntensity;
  col += uColorC * veins * (0.45 + fres * 0.8) * uIntensity;
  gl_FragColor = vec4(col, 0.96);
}
`;

function makeGlowTexture(): THREE.CanvasTexture | null {
  try {
    const size = 256;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    const gradient = ctx.createRadialGradient(
      size / 2, size / 2, 0,
      size / 2, size / 2, size / 2,
    );
    gradient.addColorStop(0, "rgba(255,255,255,0.95)");
    gradient.addColorStop(0.18, "rgba(255,255,255,0.65)");
    gradient.addColorStop(0.45, "rgba(255,255,255,0.18)");
    gradient.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
    const texture = new THREE.CanvasTexture(canvas);
    texture.needsUpdate = true;
    return texture;
  } catch {
    return null;
  }
}

function OrbScene({
  state,
  reducedMotion,
}: {
  state: OrbState;
  reducedMotion: boolean;
}) {
  const palette = PALETTES[state];
  const material = useRef<THREE.ShaderMaterial>(null);
  const group = useRef<THREE.Group>(null);
  const rings = useRef<THREE.Group>(null);
  const outerRing = useRef<THREE.Group>(null);
  const particles = useRef<THREE.Points>(null);
  const core = useRef<THREE.Mesh>(null);
  const moons = useRef<THREE.Group>(null);
  const glowTexture = useMemo(() => makeGlowTexture(), []);

  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uPulse: { value: 0.3 },
      uColorA: { value: new THREE.Color(palette.a) },
      uColorB: { value: new THREE.Color(palette.b) },
      uColorC: { value: new THREE.Color(palette.c) },
      uIntensity: { value: palette.intensity },
    }),
    [],
  );

  const particleGeometry = useMemo(() => {
    const count = 360;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i += 1) {
      const radius = 1.45 + Math.pow(Math.random(), 1.6) * 1.5;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      positions[i * 3] = radius * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = radius * Math.sin(phi) * Math.sin(theta);
      positions[i * 3 + 2] = radius * Math.cos(phi);
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    return geometry;
  }, []);

  useEffect(() => {
    return () => {
      particleGeometry.dispose();
      glowTexture?.dispose();
    };
  }, [glowTexture, particleGeometry]);

  useFrame(({ clock }, delta) => {
    const elapsed = reducedMotion ? 0.7 : clock.elapsedTime;
    const speed = reducedMotion ? 0 : palette.speed;
    if (material.current) {
      const u = material.current.uniforms;
      u.uTime.value = elapsed;
      u.uPulse.value = 0.25 + 0.15 * Math.sin(elapsed * 1.9) + speed * 0.18;
      (u.uColorA.value as THREE.Color).set(palette.a);
      (u.uColorB.value as THREE.Color).set(palette.b);
      (u.uColorC.value as THREE.Color).set(palette.c);
      u.uIntensity.value =
        palette.intensity + 0.09 * Math.sin(elapsed * 2.4) + speed * 0.05;
    }
    if (group.current) {
      group.current.rotation.y = reducedMotion ? 0.35 : elapsed * 0.18;
      group.current.rotation.x = reducedMotion ? -0.1 : Math.sin(elapsed * 0.4) * 0.12;
    }
    if (rings.current) {
      rings.current.rotation.z = reducedMotion ? 0.4 : elapsed * 0.28;
      rings.current.rotation.x =
        1.12 + (reducedMotion ? 0 : Math.sin(elapsed * 0.7) * 0.14);
      rings.current.rotation.y = reducedMotion ? 0.2 : elapsed * 0.13;
    }
    if (outerRing.current) {
      outerRing.current.rotation.z = reducedMotion ? -0.2 : -elapsed * 0.13;
      outerRing.current.rotation.y = reducedMotion ? 0.1 : elapsed * 0.09;
    }
    if (particles.current) {
      particles.current.rotation.y = reducedMotion ? 0 : -elapsed * 0.08;
      particles.current.rotation.x = reducedMotion ? 0 : elapsed * 0.035;
      const pulse = 1 + (reducedMotion ? 0 : Math.sin(elapsed * 2.1) * 0.03);
      particles.current.scale.setScalar(pulse);
    }
    if (core.current) {
      const pulse = 1 + (reducedMotion ? 0 : Math.sin(elapsed * 3.1) * 0.08);
      core.current.scale.setScalar(pulse);
      core.current.rotation.y += reducedMotion ? 0 : delta * 0.45;
    }
    if (moons.current) {
      moons.current.rotation.y = reducedMotion ? 0.4 : elapsed * 0.42;
      moons.current.rotation.z = reducedMotion ? 0 : Math.sin(elapsed * 0.6) * 0.25;
    }
  });

  const moonPositions = useMemo(() => {
    const out: Array<[number, number, number]> = [];
    for (let i = 0; i < 6; i += 1) {
      const angle = (i / 6) * Math.PI * 2;
      const radius = 2.15 + (i % 2) * 0.24;
      out.push([Math.cos(angle) * radius, (i % 2 ? 0.42 : -0.3), Math.sin(angle) * radius]);
    }
    return out;
  }, []);

  return (
    <>
      {glowTexture ? (
        <sprite scale={[5.6, 5.6, 1]} position={[0, 0, -0.6]}>
          <spriteMaterial
            map={glowTexture}
            color={palette.a}
            transparent
            opacity={0.34}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            depthTest={false}
          />
        </sprite>
      ) : null}
      <group ref={group}>
        <mesh>
          <icosahedronGeometry args={[1.06, 6]} />
          <shaderMaterial
            ref={material}
            uniforms={uniforms}
            vertexShader={VERTEX_SHADER}
            fragmentShader={FRAGMENT_SHADER}
            transparent
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh scale={1.17}>
          <icosahedronGeometry args={[1.0, 3]} />
          <meshBasicMaterial
            color={palette.c}
            wireframe
            transparent
            opacity={0.22}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh ref={core} scale={0.48}>
          <icosahedronGeometry args={[0.58, 3]} />
          <meshBasicMaterial
            color={palette.c}
            transparent
            opacity={0.34}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh scale={0.16}>
          <sphereGeometry args={[1, 24, 24]} />
          <meshBasicMaterial color="#f2fff9" toneMapped={false} />
        </mesh>
        <group ref={rings}>
          <mesh rotation={[0.5, 0.2, 0]}>
            <torusGeometry args={[1.58, 0.018, 8, 180]} />
            <meshBasicMaterial
              color={palette.a}
              transparent
              opacity={0.86}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[1.5, 0.6, 0.4]}>
            <torusGeometry args={[1.9, 0.013, 8, 200, Math.PI * 1.45]} />
            <meshBasicMaterial
              color={palette.b}
              transparent
              opacity={0.72}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
        </group>
        <group ref={outerRing}>
          <mesh rotation={[1.1, 0.2, 0.8]}>
            <torusGeometry args={[2.12, 0.009, 8, 220, Math.PI * 1.1]} />
            <meshBasicMaterial
              color={palette.c}
              transparent
              opacity={0.45}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[0.2, 1.0, 0.2]}>
            <torusGeometry args={[2.34, 0.006, 8, 220, Math.PI * 0.75]} />
            <meshBasicMaterial
              color={palette.a}
              transparent
              opacity={0.34}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
        </group>
        <group ref={moons}>
          {moonPositions.map((position, index) => (
            <mesh key={index} position={position} scale={0.1 + (index % 3) * 0.018}>
              <sphereGeometry args={[1, 16, 16]} />
              <meshBasicMaterial
                color={index % 2 === 0 ? palette.b : palette.c}
                toneMapped={false}
              />
            </mesh>
          ))}
        </group>
        <points ref={particles} geometry={particleGeometry}>
          <pointsMaterial
            color={palette.c}
            size={0.035}
            sizeAttenuation
            transparent
            opacity={0.9}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </points>
      </group>
    </>
  );
}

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
}: {
  state: OrbState;
  reducedMotion?: boolean;
}) {
  const fallback = <div className={`orb-css-fallback state-${state}`} />;
  return (
    <div className={`orb-stage state-${state}`}>
      <div className={`orb-aura state-${state}`} />
      <div className="orb-grid-ring" />
      <div className="orb-grid-ring second" />
      <OrbBoundary fallback={fallback}>
        <Canvas
          dpr={[1, 1.75]}
          camera={{ position: [0, 0, 5.1], fov: 40 }}
          gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
          style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
          frameloop={reducedMotion ? "demand" : "always"}
        >
          <OrbScene state={state} reducedMotion={reducedMotion} />
        </Canvas>
      </OrbBoundary>
    </div>
  );
}
