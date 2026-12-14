import { Component, useEffect, useMemo, useRef, type ReactNode } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { OrbState } from "../types";

interface Palette {
  a: string;
  b: string;
  intensity: number;
  speed: number;
}

const PALETTES: Record<OrbState, Palette> = {
  idle: { a: "#36ffa8", b: "#20c9ff", intensity: 0.82, speed: 0.35 },
  thinking: { a: "#42ffbe", b: "#4ed8ff", intensity: 1.08, speed: 1.05 },
  tool: { a: "#41ffd3", b: "#528dff", intensity: 1.24, speed: 1.7 },
  approval: { a: "#ffbe55", b: "#ff743d", intensity: 1.16, speed: 0.9 },
  speaking: { a: "#52ffe0", b: "#b7fff1", intensity: 1.3, speed: 1.35 },
  error: { a: "#ff5675", b: "#ff9a5c", intensity: 1.02, speed: 0.55 },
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
  p += normal * wave * (0.035 + uPulse * 0.022);
  vNormal = normalize(normalMatrix * normal);
  vPos = p;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
}
`;

const FRAGMENT_SHADER = `
uniform vec3 uColorA;
uniform vec3 uColorB;
uniform float uTime;
uniform float uIntensity;
varying vec3 vNormal;
varying vec3 vPos;
void main() {
  float fres = pow(1.0 - abs(vNormal.z), 2.1);
  float band = 0.5 + 0.5 * sin(vPos.y * 5.4 + uTime * 1.4);
  vec3 base = mix(uColorA, uColorB, band);
  vec3 col = base * (0.22 + fres * 1.6 + band * 0.34) * uIntensity;
  gl_FragColor = vec4(col, 0.95);
}
`;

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
  const particles = useRef<THREE.Points>(null);
  const core = useRef<THREE.Mesh>(null);

  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uPulse: { value: 0.3 },
      uColorA: { value: new THREE.Color(palette.a) },
      uColorB: { value: new THREE.Color(palette.b) },
      uIntensity: { value: palette.intensity },
    }),
    [],
  );

  const particleGeometry = useMemo(() => {
    const count = 190;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i += 1) {
      const radius = 1.55 + Math.random() * 0.75;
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
    };
  }, [particleGeometry]);

  useEffect(() => {
    if (!material.current) return;
    const u = material.current.uniforms;
    (u.uColorA.value as THREE.Color).set(palette.a);
    (u.uColorB.value as THREE.Color).set(palette.b);
    u.uIntensity.value = palette.intensity;
  }, [palette]);

  useFrame(({ clock }, delta) => {
    const elapsed = reducedMotion ? 0.7 : clock.elapsedTime;
    const speed = reducedMotion ? 0 : palette.speed;
    if (material.current) {
      const u = material.current.uniforms;
      u.uTime.value = elapsed;
      u.uPulse.value = 0.25 + 0.18 * Math.sin(elapsed * 1.9) + speed * 0.16;
      u.uIntensity.value = palette.intensity + 0.05 * Math.sin(elapsed * 2.4);
    }
    if (group.current) {
      group.current.rotation.y = reducedMotion ? 0.35 : elapsed * 0.16;
      group.current.rotation.x = reducedMotion ? -0.1 : Math.sin(elapsed * 0.4) * 0.1;
    }
    if (rings.current) {
      rings.current.rotation.z = reducedMotion ? 0.4 : elapsed * 0.24;
      rings.current.rotation.x = 1.12 + (reducedMotion ? 0 : Math.sin(elapsed * 0.7) * 0.12);
      rings.current.rotation.y = reducedMotion ? 0.2 : elapsed * 0.11;
    }
    if (particles.current) {
      particles.current.rotation.y = reducedMotion ? 0 : -elapsed * 0.075;
      particles.current.rotation.x = reducedMotion ? 0 : elapsed * 0.03;
      const pulse = 1 + (reducedMotion ? 0 : Math.sin(elapsed * 2.1) * 0.025);
      particles.current.scale.setScalar(pulse);
    }
    if (core.current) {
      const pulse = 1 + (reducedMotion ? 0 : Math.sin(elapsed * 3.1) * 0.07);
      core.current.scale.setScalar(pulse);
      core.current.rotation.y += reducedMotion ? 0 : delta * 0.4;
    }
  });

  return (
    <group ref={group}>
      <mesh>
        <icosahedronGeometry args={[1.06, 5]} />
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
      <mesh scale={1.24}>
        <icosahedronGeometry args={[1.0, 2]} />
        <meshBasicMaterial
          color={palette.b}
          wireframe
          transparent
          opacity={0.14 + palette.intensity * 0.06}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      <mesh ref={core} scale={0.42}>
        <icosahedronGeometry args={[0.55, 2]} />
        <meshBasicMaterial
          color={palette.b}
          transparent
          opacity={0.22}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      <group ref={rings}>
        <mesh rotation={[0.5, 0.2, 0]}>
          <torusGeometry args={[1.56, 0.012, 8, 140]} />
          <meshBasicMaterial
            color={palette.a}
            transparent
            opacity={0.58}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh rotation={[1.5, 0.6, 0.4]}>
          <torusGeometry args={[1.86, 0.008, 8, 160, Math.PI * 1.45]} />
          <meshBasicMaterial
            color={palette.b}
            transparent
            opacity={0.42}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
        <mesh rotation={[0.8, 1.1, 0.2]}>
          <torusGeometry args={[2.08, 0.006, 8, 160, Math.PI * 1.15]} />
          <meshBasicMaterial
            color="#9dffd9"
            transparent
            opacity={0.22}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      </group>
      <points ref={particles} geometry={particleGeometry}>
        <pointsMaterial
          color={palette.b}
          size={0.022}
          sizeAttenuation
          transparent
          opacity={0.78}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </points>
    </group>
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
      <OrbBoundary fallback={fallback}>
        <Canvas
          dpr={[1, 1.6]}
          camera={{ position: [0, 0, 4.5], fov: 42 }}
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
