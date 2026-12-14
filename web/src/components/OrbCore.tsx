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
  idle: { a: "#36ffa8", b: "#20c9ff", c: "#7dffe0", intensity: 0.9, speed: 0.35 },
  thinking: { a: "#42ffbe", b: "#4ed8ff", c: "#b7ffef", intensity: 1.08, speed: 1.15 },
  tool: { a: "#41ffd3", b: "#5a7dff", c: "#9effff", intensity: 1.2, speed: 1.85 },
  approval: { a: "#ffbe55", b: "#ff743d", c: "#ffe0a6", intensity: 1.04, speed: 0.95 },
  speaking: { a: "#52ffe0", b: "#b7fff1", c: "#e2fff9", intensity: 1.22, speed: 1.5 },
  error: { a: "#ff5675", b: "#ff9a5c", c: "#ffc7cf", intensity: 1.0, speed: 0.6 },
};

const BASE_Z = 5.1;
const FOV_RADIANS = (40 * Math.PI) / 180;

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
  float wave3 = sin(p.y * 13.0 + uTime * 3.1) *
                cos(p.z * 12.0 - uTime * 2.6);
  p += normal * wave * (0.055 + uPulse * 0.045);
  p += normal * wave2 * (0.015 + uPulse * 0.013);
  p += normal * wave3 * (0.006 + uPulse * 0.007);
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
  float band2 = 0.5 + 0.5 * sin(vPos.x * 8.2 - uTime * 2.0 + vPos.z * 4.1);
  float veins = pow(0.5 + 0.5 * sin(vPos.x * 7.0 + uTime * 1.1) * sin(vPos.z * 6.0 - uTime * 0.9), 3.0);
  float plasma = pow(0.5 + 0.5 * sin(vPos.y * 11.0 + uTime * 2.4 + vPos.x * 2.0), 5.0);
  vec3 base = mix(uColorA, uColorB, band * 0.72 + band2 * 0.28);
  vec3 col = base * (0.24 + fres * 1.55 + band * 0.38 + band2 * 0.15) * uIntensity;
  col += uColorC * veins * (0.42 + fres * 0.72) * uIntensity;
  col += uColorC * plasma * (0.18 + fres * 0.46) * uIntensity;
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

function makeDustTexture(): THREE.CanvasTexture | null {
  try {
    const size = 64;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    const half = size / 2;
    const gradient = ctx.createRadialGradient(half, half, 0, half, half, half);
    gradient.addColorStop(0, "rgba(255,255,255,1)");
    gradient.addColorStop(0.28, "rgba(255,255,255,0.85)");
    gradient.addColorStop(0.6, "rgba(255,255,255,0.24)");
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
  fullscreen,
}: {
  state: OrbState;
  reducedMotion: boolean;
  fullscreen: boolean;
}) {
  const palette = PALETTES[state];
  const material = useRef<THREE.ShaderMaterial>(null);
  const group = useRef<THREE.Group>(null);
  const rings = useRef<THREE.Group>(null);
  const outerRing = useRef<THREE.Group>(null);
  const gyroRing = useRef<THREE.Group>(null);
  const particles = useRef<THREE.Points>(null);
  const sparks = useRef<THREE.Points>(null);
  const core = useRef<THREE.Mesh>(null);
  const coreCage = useRef<THREE.Mesh>(null);
  const shell = useRef<THREE.Mesh>(null);
  const moons = useRef<THREE.Group>(null);
  const outerGlow = useRef<THREE.SpriteMaterial>(null);
  const innerGlow = useRef<THREE.SpriteMaterial>(null);
  const glowTexture = useMemo(() => makeGlowTexture(), []);
  const dustTexture = useMemo(() => makeDustTexture(), []);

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
    const count = fullscreen ? 760 : 400;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i += 1) {
      const radius = 1.42 + Math.pow(Math.random(), 1.55) * (fullscreen ? 2.0 : 1.65);
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      positions[i * 3] = radius * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = radius * Math.sin(phi) * Math.sin(theta);
      positions[i * 3 + 2] = radius * Math.cos(phi);
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    return geometry;
  }, [fullscreen]);

  const sparkGeometry = useMemo(() => {
    const count = fullscreen ? 180 : 90;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i += 1) {
      const radius = 1.15 + Math.pow(Math.random(), 1.9) * 2.2;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      positions[i * 3] = radius * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = radius * Math.sin(phi) * Math.sin(theta) * 0.7;
      positions[i * 3 + 2] = radius * Math.cos(phi);
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    return geometry;
  }, [fullscreen]);

  useEffect(() => {
    return () => {
      particleGeometry.dispose();
      sparkGeometry.dispose();
      glowTexture?.dispose();
      dustTexture?.dispose();
    };
  }, [glowTexture, dustTexture, particleGeometry, sparkGeometry]);

  useFrame(({ clock, camera, pointer, size }, delta) => {
    const elapsed = reducedMotion ? 0.7 : clock.elapsedTime;
    const speed = reducedMotion ? 0 : palette.speed;
    const boost = fullscreen ? 1.28 : 1;
    const motion = reducedMotion ? 0 : 1;

    // Camera: fit the full reactor on screen in immersive mode and follow the pointer.
    const aspect = size.width / Math.max(1, size.height);
    const fitWidth = aspect < 0.9 ? 2.7 : 5.1;
    const visibleHeight = Math.max(3.42, fitWidth / Math.max(aspect, 0.35));
    const targetZ = fullscreen
      ? visibleHeight / (2 * Math.tan(FOV_RADIANS / 2))
      : BASE_Z;
    const follow = Math.min(1, delta * 3);
    camera.position.z += (targetZ - camera.position.z) * follow;
    const targetX = (reducedMotion ? 0 : pointer.x) * (fullscreen ? 0.46 : 0.2);
    const targetY = (reducedMotion ? 0 : pointer.y) * (fullscreen ? 0.32 : 0.14);
    camera.position.x += (targetX - camera.position.x) * follow;
    camera.position.y += (targetY - camera.position.y) * follow;
    const lookY = fullscreen ? (aspect < 0.9 ? -0.45 : -0.18) : 0;
    camera.lookAt(0, lookY, 0);

    if (material.current) {
      const u = material.current.uniforms;
      u.uTime.value = elapsed;
      u.uPulse.value = 0.25 + 0.16 * Math.sin(elapsed * 2.0) + speed * 0.2;
      (u.uColorA.value as THREE.Color).set(palette.a);
      (u.uColorB.value as THREE.Color).set(palette.b);
      (u.uColorC.value as THREE.Color).set(palette.c);
      u.uIntensity.value =
        palette.intensity + 0.1 * Math.sin(elapsed * 2.6) + speed * 0.06;
    }

    if (outerGlow.current) {
      outerGlow.current.opacity =
        0.23 + 0.07 * Math.sin(elapsed * 1.7) + speed * 0.02;
    }
    if (innerGlow.current) {
      innerGlow.current.opacity =
        0.25 + 0.09 * Math.sin(elapsed * 2.9 + 0.6) + speed * 0.025;
    }

    if (group.current) {
      group.current.rotation.y =
        (reducedMotion ? 0.35 : elapsed * 0.2 * boost + Math.sin(elapsed * 0.7) * 0.06);
      group.current.rotation.x =
        reducedMotion ? -0.1 : Math.sin(elapsed * 0.42) * 0.16;
      group.current.rotation.z =
        reducedMotion ? 0 : Math.sin(elapsed * 0.31) * 0.055;
    }
    if (rings.current) {
      rings.current.rotation.z = reducedMotion ? 0.4 : elapsed * 0.34 * boost;
      rings.current.rotation.x =
        1.12 + (reducedMotion ? 0 : Math.sin(elapsed * 0.78) * 0.18);
      rings.current.rotation.y = reducedMotion ? 0.2 : elapsed * 0.17 * boost;
    }
    if (outerRing.current) {
      outerRing.current.rotation.z = reducedMotion ? -0.2 : -elapsed * 0.16 * boost;
      outerRing.current.rotation.y = reducedMotion ? 0.1 : elapsed * 0.11 * boost;
      outerRing.current.rotation.x =
        0.55 + (reducedMotion ? 0 : Math.cos(elapsed * 0.52) * 0.22);
    }
    if (gyroRing.current) {
      gyroRing.current.rotation.y = reducedMotion ? 0.15 : elapsed * 0.23 * boost;
      gyroRing.current.rotation.z =
        Math.PI / 2 + (reducedMotion ? 0 : Math.sin(elapsed * 0.49) * 0.22);
      gyroRing.current.rotation.x =
        0.3 + (reducedMotion ? 0 : Math.cos(elapsed * 0.37) * 0.18);
    }
    if (particles.current) {
      particles.current.rotation.y = reducedMotion ? 0 : -elapsed * 0.095 * boost;
      particles.current.rotation.x = reducedMotion ? 0 : elapsed * 0.05 * boost;
      const pulse = 1 + motion * Math.sin(elapsed * 2.2) * 0.035;
      particles.current.scale.setScalar(pulse);
    }
    if (sparks.current) {
      sparks.current.rotation.y = reducedMotion ? 0 : elapsed * 0.26 * boost;
      sparks.current.rotation.x = reducedMotion ? 0 : -elapsed * 0.11 * boost;
      sparks.current.rotation.z = reducedMotion ? 0 : elapsed * 0.07 * boost;
    }
    if (core.current) {
      const pulse =
        1 + motion * Math.sin(elapsed * (2.6 + speed * 1.4)) * (0.075 + speed * 0.025);
      core.current.scale.setScalar(pulse);
      core.current.rotation.y += motion * delta * 0.5 * boost;
    }
    if (coreCage.current) {
      coreCage.current.rotation.y -= motion * delta * 0.42 * boost;
      coreCage.current.rotation.x += motion * delta * 0.28 * boost;
      const pulse = 1 + motion * Math.sin(elapsed * 2.2 + 0.8) * 0.06;
      coreCage.current.scale.setScalar(pulse);
    }
    if (shell.current) {
      shell.current.rotation.y -= motion * delta * 0.16 * boost;
      shell.current.rotation.z += motion * delta * 0.1 * boost;
      const pulse = 1.24 + motion * Math.sin(elapsed * 1.35) * 0.055 + speed * 0.018;
      shell.current.scale.setScalar(pulse);
    }
    if (moons.current) {
      moons.current.rotation.y =
        reducedMotion ? 0.4 : elapsed * (0.38 + speed * 0.12) * boost;
      moons.current.rotation.z = reducedMotion ? 0 : Math.sin(elapsed * 0.55) * 0.28;
      moons.current.rotation.x = reducedMotion ? 0 : Math.cos(elapsed * 0.4) * 0.15;
    }
  });

  const moonPositions = useMemo(() => {
    const out: Array<[number, number, number, number]> = [];
    const count = 8;
    for (let i = 0; i < count; i += 1) {
      const angle = (i / count) * Math.PI * 2;
      const radius = 2.12 + (i % 3) * 0.2;
      const elevation = [-0.34, 0.42, 0.12, -0.52, 0.3, -0.18, 0.55, -0.08][i];
      out.push([
        Math.cos(angle) * radius,
        elevation,
        Math.sin(angle) * radius,
        0.085 + (i % 3) * 0.022,
      ]);
    }
    return out;
  }, []);

  return (
    <>
      {glowTexture ? (
        <>
          <sprite scale={[5.8, 5.8, 1]} position={[0, 0, -0.7]}>
            <spriteMaterial
              ref={outerGlow}
              map={glowTexture}
              color={palette.a}
              transparent
              opacity={0.26}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
              depthTest={false}
            />
          </sprite>
          <sprite scale={[2.7, 2.7, 1]} position={[0, 0, 0.2]}>
            <spriteMaterial
              ref={innerGlow}
              map={glowTexture}
              color={palette.c}
              transparent
              opacity={0.3}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
              depthTest={false}
            />
          </sprite>
        </>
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
        <mesh ref={shell} scale={1.24}>
          <icosahedronGeometry args={[1.0, 2]} />
          <meshBasicMaterial
            color={palette.b}
            wireframe
            transparent
            opacity={0.075}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh scale={1.14}>
          <icosahedronGeometry args={[1.0, 3]} />
          <meshBasicMaterial
            color={palette.b}
            wireframe
            transparent
            opacity={0.14}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh ref={core} scale={0.48}>
          <icosahedronGeometry args={[0.58, 3]} />
          <meshBasicMaterial
            color={palette.c}
            transparent
            opacity={0.28}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh ref={coreCage} scale={0.72}>
          <icosahedronGeometry args={[0.62, 1]} />
          <meshBasicMaterial
            color={palette.a}
            wireframe
            transparent
            opacity={0.2}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh scale={0.16}>
          <sphereGeometry args={[1, 24, 24]} />
          <meshBasicMaterial color="#f4fffb" toneMapped={false} />
        </mesh>

        <group ref={rings}>
          <mesh rotation={[0.5, 0.2, 0]}>
            <torusGeometry args={[1.58, 0.018, 8, 180]} />
            <meshBasicMaterial
              color={palette.a}
              transparent
              opacity={0.88}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[1.5, 0.6, 0.4]}>
            <torusGeometry args={[1.9, 0.013, 8, 200, Math.PI * 1.45]} />
            <meshBasicMaterial
              color={palette.b}
              transparent
              opacity={0.74}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[2.1, 1.1, 0.6]}>
            <torusGeometry args={[1.74, 0.01, 8, 180, Math.PI * 0.8]} />
            <meshBasicMaterial
              color={palette.c}
              transparent
              opacity={0.62}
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
              opacity={0.5}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[0.2, 1.0, 0.2]}>
            <torusGeometry args={[2.34, 0.006, 8, 220, Math.PI * 0.75]} />
            <meshBasicMaterial
              color={palette.a}
              transparent
              opacity={0.38}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[1.8, 0.9, 1.4]}>
            <torusGeometry args={[2.48, 0.005, 8, 220, Math.PI * 0.45]} />
            <meshBasicMaterial
              color={palette.b}
              transparent
              opacity={0.32}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
        </group>

        <group ref={gyroRing}>
          <mesh rotation={[Math.PI / 2, 0.15, 0.3]}>
            <torusGeometry args={[2.0, 0.007, 8, 200, Math.PI * 1.2]} />
            <meshBasicMaterial
              color={palette.b}
              transparent
              opacity={0.46}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh rotation={[1.35, 0.8, 0.1]}>
            <torusGeometry args={[2.25, 0.006, 8, 200, Math.PI * 0.65]} />
            <meshBasicMaterial
              color={palette.c}
              transparent
              opacity={0.36}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
        </group>

        <group ref={moons}>
          {moonPositions.map(([x, y, z, scale], index) => (
            <mesh key={index} position={[x, y, z]} scale={scale}>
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
            map={dustTexture ?? undefined}
            color={palette.c}
            size={fullscreen ? 0.034 : 0.058}
            sizeAttenuation
            transparent
            alphaTest={0.02}
            opacity={0.82}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </points>
        <points ref={sparks} geometry={sparkGeometry}>
          <pointsMaterial
            map={dustTexture ?? undefined}
            color={palette.a}
            size={fullscreen ? 0.056 : 0.082}
            sizeAttenuation
            transparent
            alphaTest={0.02}
            opacity={0.8}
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
        <Canvas
          dpr={[1, fullscreen ? 1.85 : 1.75]}
          camera={{ position: [0, 0, BASE_Z], fov: 40 }}
          gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
          style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
          frameloop={reducedMotion ? "demand" : "always"}
        >
          <OrbScene state={state} reducedMotion={reducedMotion} fullscreen={fullscreen} />
        </Canvas>
      </OrbBoundary>
    </div>
  );
}
