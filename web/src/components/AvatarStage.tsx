import { useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useLoader, useThree } from "@react-three/fiber";
import * as THREE from "three";
import { GLTFLoader, type GLTF } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import * as SkeletonUtils from "three/examples/jsm/utils/SkeletonUtils.js";
import type { OrbState } from "../types";

const MODEL_URL = "/models/grid_avatar.glb";

const CLIP_FOR_STATE: Record<OrbState, string> = {
  idle: "Idle",
  thinking: "Thinking",
  tool: "Tool",
  approval: "Approval",
  speaking: "Speaking",
  error: "Error",
};

function makeGlowTexture(): THREE.CanvasTexture | null {
  try {
    const size = 256;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    const gradient = ctx.createRadialGradient(
      size / 2,
      size / 2,
      0,
      size / 2,
      size / 2,
      size / 2,
    );
    gradient.addColorStop(0, "rgba(255,255,255,0.95)");
    gradient.addColorStop(0.16, "rgba(255,255,255,0.62)");
    gradient.addColorStop(0.42, "rgba(255,255,255,0.18)");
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

function CameraRig({
  variant,
  reducedMotion,
}: {
  variant: "deck" | "full";
  reducedMotion: boolean;
}) {
  const { camera, size } = useThree();
  const base = useRef(new THREE.Vector3(0, 1.3, 2.5));
  const look = useRef(new THREE.Vector3(0, 0.9, 0));

  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera;
    const aspect = size.width / Math.max(1, size.height);
    cam.near = 0.05;
    cam.far = 40;
    cam.fov = 30;
    if (variant === "full") {
      const needHeight = Math.max(2.26, 2.02 / Math.max(0.35, aspect));
      const dist = needHeight / 2 / Math.tan(THREE.MathUtils.degToRad(cam.fov / 2));
      base.current.set(0, 1.04, dist);
      look.current.set(0, 0.86, 0);
    } else {
      base.current.set(0.2, 1.4, 1.94);
      look.current.set(0, 1.34, 0);
    }
    cam.position.copy(base.current);
    cam.lookAt(look.current);
    cam.updateProjectionMatrix();
  }, [camera, size.width, size.height, variant]);

  useFrame(({ clock, pointer }, delta) => {
    if (reducedMotion) return;
    const elapsed = clock.elapsedTime;
    const t = Math.min(1, delta * 1.6);
    const orbit = variant === "full" ? 0.16 : 0.045;
    const targetX =
      base.current.x +
      Math.sin(elapsed * 0.21) * orbit +
      pointer.x * (variant === "full" ? 0.22 : 0.06);
    const targetY =
      base.current.y +
      Math.sin(elapsed * 0.17 + 0.8) * (variant === "full" ? 0.055 : 0.02) +
      pointer.y * (variant === "full" ? 0.08 : 0.025);
    const targetZ =
      base.current.z + Math.cos(elapsed * 0.15) * orbit * 0.55;
    camera.position.x += (targetX - camera.position.x) * t;
    camera.position.y += (targetY - camera.position.y) * t;
    camera.position.z += (targetZ - camera.position.z) * t;
    camera.lookAt(look.current);
  });

  return null;
}

function ReactorDais() {
  const ticks = useMemo(() => {
    const result: Array<{ x: number; z: number; yaw: number }> = [];
    for (let i = 0; i < 24; i += 1) {
      const angle = (i / 24) * Math.PI * 2;
      result.push({
        x: Math.cos(angle) * 0.735,
        z: Math.sin(angle) * 0.735,
        yaw: -angle,
      });
    }
    return result;
  }, []);
  const spokes = useMemo(() => {
    const result: Array<{ x: number; z: number; yaw: number }> = [];
    for (let i = 0; i < 8; i += 1) {
      const angle = (i / 8) * Math.PI * 2;
      result.push({
        x: Math.cos(angle) * 1.16,
        z: Math.sin(angle) * 1.16,
        yaw: -angle,
      });
    }
    return result;
  }, []);

  return (
    <group>
      <mesh position={[0, -0.055, 0]}>
        <cylinderGeometry args={[0.96, 0.99, 0.11, 64]} />
        <meshStandardMaterial color="#09110f" metalness={0.72} roughness={0.34} />
      </mesh>
      <mesh position={[0, 0.001, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <circleGeometry args={[0.86, 64]} />
        <meshStandardMaterial color="#0b1715" metalness={0.6} roughness={0.4} />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.004, 0]}>
        <torusGeometry args={[0.8, 0.0065, 8, 96]} />
        <meshBasicMaterial color="#4dffab" toneMapped={false} />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.005, 0]}>
        <torusGeometry args={[0.69, 0.0075, 8, 96]} />
        <meshBasicMaterial color="#4be8ff" toneMapped={false} />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, -0.025, 0]}>
        <torusGeometry args={[0.9, 0.008, 8, 96]} />
        <meshBasicMaterial color="#4be8ff" toneMapped={false} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.075, 0]}>
        <torusGeometry args={[1.26, 0.008, 8, 128]} />
        <meshBasicMaterial
          color="#4dffab"
          transparent
          opacity={0.42}
          toneMapped={false}
        />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, -0.078, 0]}>
        <torusGeometry args={[1.44, 0.005, 8, 128]} />
        <meshBasicMaterial
          color="#4be8ff"
          transparent
          opacity={0.28}
          toneMapped={false}
        />
      </mesh>
      {spokes.map((spoke, index) => (
        <mesh
          key={`spoke-${index}`}
          position={[spoke.x, -0.082, spoke.z]}
          rotation={[0, spoke.yaw, 0]}
        >
          <boxGeometry args={[0.42, 0.003, 0.014]} />
          <meshBasicMaterial
            color={index % 2 === 0 ? "#4be8ff" : "#4dffab"}
            transparent
            opacity={0.3}
            toneMapped={false}
          />
        </mesh>
      ))}
      {ticks.map((tick, index) => (
        <mesh
          key={index}
          position={[tick.x, 0.006, tick.z]}
          rotation={[0, tick.yaw, 0]}
        >
          <boxGeometry args={[0.07, 0.004, 0.012]} />
          <meshBasicMaterial
            color={index % 2 === 0 ? "#4be8ff" : "#4dffab"}
            toneMapped={false}
          />
        </mesh>
      ))}
    </group>
  );
}

function EnergyReactor({
  energy,
  reducedMotion,
}: {
  energy: number;
  reducedMotion: boolean;
}) {
  const energyRef = useRef(energy);
  energyRef.current = energy;
  const ringsRef = useRef<THREE.Group>(null);
  const haloRef = useRef<THREE.Group>(null);
  const particlesRef = useRef<THREE.Points>(null);
  const beamsRef = useRef<THREE.Group>(null);
  const glowRef = useRef<THREE.Sprite>(null);
  const glowTexture = useMemo(() => makeGlowTexture(), []);

  const particleGeometry = useMemo(() => {
    const count = 180;
    const positions = new Float32Array(count * 3);
    for (let index = 0; index < count; index += 1) {
      const radius = 1.5 + Math.pow(Math.random(), 1.4) * 2.1;
      const theta = Math.random() * Math.PI * 2;
      const y = Math.random() * 2.9 - 0.15;
      positions[index * 3] = Math.cos(theta) * radius;
      positions[index * 3 + 1] = y;
      positions[index * 3 + 2] = Math.sin(theta) * radius;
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

  const moons = useMemo(
    () =>
      Array.from({ length: 7 }, (_, index) => {
        const angle = (index / 7) * Math.PI * 2;
        return {
          angle,
          radius: 1.42 + (index % 3) * 0.16,
          y: 0.72 + (index % 4) * 0.28,
          speed: 0.28 + (index % 3) * 0.12,
        };
      }),
    [],
  );

  useFrame(({ clock }, delta) => {
    if (reducedMotion) return;
    const elapsed = clock.elapsedTime;
    const e = energyRef.current;
    const step = Math.min(0.05, delta);
    if (ringsRef.current) {
      ringsRef.current.rotation.y += step * (0.28 + e * 1.5);
      ringsRef.current.rotation.x =
        Math.sin(elapsed * 0.24) * 0.16;
      ringsRef.current.children.forEach((child, index) => {
        child.rotation.z += step * (index % 2 === 0 ? 0.24 : -0.18) * (1 + e);
      });
    }
    if (haloRef.current) {
      haloRef.current.rotation.y -= step * (0.45 + e * 1.2);
      haloRef.current.children.forEach((child, index) => {
        const meta = moons[index % moons.length];
        child.position.y =
          meta.y + Math.sin(elapsed * (1.1 + index * 0.2) + index) * 0.12;
      });
    }
    if (particlesRef.current) {
      particlesRef.current.rotation.y += step * (0.05 + e * 0.3);
      const material = particlesRef.current
        .material as THREE.PointsMaterial;
      material.opacity = 0.45 + e * 0.4;
      material.size = 0.032 + e * 0.018;
    }
    if (beamsRef.current) {
      beamsRef.current.rotation.y += step * 0.09;
      beamsRef.current.children.forEach((child, index) => {
        const material = (child as THREE.Mesh)
          .material as THREE.MeshBasicMaterial;
        material.opacity =
          0.035 +
          e * 0.075 +
          Math.sin(elapsed * 1.4 + index * 1.7) * 0.018;
      });
    }
    if (glowRef.current) {
      const material = glowRef.current.material as THREE.SpriteMaterial;
      material.opacity = 0.32 + e * 0.4;
      const scale = 2.5 + Math.sin(elapsed * 1.8) * 0.14 + e * 0.75;
      glowRef.current.scale.set(scale, scale, 1);
    }
  });

  return (
    <group>
      <group ref={ringsRef} position={[0, 1.02, 0]}>
        <mesh rotation={[Math.PI / 2, 0, 0]}>
          <torusGeometry args={[1.55, 0.011, 8, 128, Math.PI * 1.7]} />
          <meshBasicMaterial
            color="#4dffab"
            transparent
            opacity={0.7}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </mesh>
        <mesh rotation={[Math.PI / 2.35, 0.32, 0.2]}>
          <torusGeometry args={[1.86, 0.008, 8, 128, Math.PI * 1.25]} />
          <meshBasicMaterial
            color="#4be8ff"
            transparent
            opacity={0.55}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </mesh>
        <mesh rotation={[Math.PI / 1.8, -0.45, 0.5]}>
          <torusGeometry args={[2.16, 0.006, 8, 128, Math.PI * 0.9]} />
          <meshBasicMaterial
            color="#a995ff"
            transparent
            opacity={0.42}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </mesh>
      </group>

      <group ref={haloRef} position={[0, 0, 0]}>
        {moons.map((moon, index) => (
          <mesh
            key={index}
            position={[
              Math.cos(moon.angle) * moon.radius,
              moon.y,
              Math.sin(moon.angle) * moon.radius,
            ]}
          >
            <sphereGeometry args={[0.026 + (index % 2) * 0.012, 12, 12]} />
            <meshBasicMaterial
              color={index % 2 === 0 ? "#9dffd8" : "#7de9ff"}
              transparent
              opacity={0.9}
              toneMapped={false}
            />
          </mesh>
        ))}
      </group>

      {glowTexture ? (
        <sprite ref={glowRef} position={[0, 1.02, -0.15]} scale={[2.5, 2.5, 1]}>
          <spriteMaterial
            map={glowTexture}
            color="#5fffc0"
            transparent
            opacity={0.4}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </sprite>
      ) : null}

      <group ref={beamsRef} position={[0, 0, 0]}>
        {[0, 1, 2, 3, 4, 5].map((index) => {
          const angle = (index / 6) * Math.PI * 2;
          const radius = 1.78;
          return (
            <mesh
              key={index}
              position={[
                Math.cos(angle) * radius,
                2.45,
                Math.sin(angle) * radius,
              ]}
              rotation={[0.16 * Math.sin(angle), 0, 0.14 * Math.cos(angle)]}
            >
              <coneGeometry args={[0.34, 4.4, 18, 1, true]} />
              <meshBasicMaterial
                color={index % 2 === 0 ? "#4dffab" : "#4be8ff"}
                transparent
                opacity={0.05}
                blending={THREE.AdditiveBlending}
                depthWrite={false}
                side={THREE.DoubleSide}
                toneMapped={false}
              />
            </mesh>
          );
        })}
      </group>

      <points ref={particlesRef} geometry={particleGeometry}>
        <pointsMaterial
          map={glowTexture ?? undefined}
          color="#9dffd8"
          size={0.04}
          sizeAttenuation
          transparent
          alphaTest={0.01}
          opacity={0.55}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
          toneMapped={false}
        />
      </points>
    </group>
  );
}

function AvatarScene({
  state,
  variant,
  reducedMotion,
  speakingLevel,
}: {
  state: OrbState;
  variant: "deck" | "full";
  reducedMotion: boolean;
  speakingLevel: number;
}) {
  const gltf = useLoader(GLTFLoader, MODEL_URL, (loader) => {
    (loader as GLTFLoader).setMeshoptDecoder(MeshoptDecoder);
  }) as unknown as GLTF;
  const group = useRef<THREE.Group>(null);
  const mixerRef = useRef<THREE.AnimationMixer | null>(null);
  const actionsRef = useRef<Record<string, THREE.AnimationAction>>({});
  const currentRef = useRef<THREE.AnimationAction | null>(null);
  const energyRef = useRef(speakingLevel);
  energyRef.current = speakingLevel;
  const keyLightRef = useRef<THREE.DirectionalLight>(null);
  const rimLightRef = useRef<THREE.DirectionalLight>(null);
  const coreLightRef = useRef<THREE.PointLight>(null);

  const { scene, clips } = useMemo(() => {
    const cloned = SkeletonUtils.clone(gltf.scene) as THREE.Group;
    const map: Record<string, THREE.AnimationClip> = {};
    for (const clip of gltf.animations) {
      map[clip.name] = clip;
    }
    cloned.traverse((child) => {
      const mesh = child as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.frustumCulled = false;
        const materials = Array.isArray(mesh.material)
          ? mesh.material
          : [mesh.material];
        for (const material of materials) {
          if (!material) continue;
          material.side = THREE.FrontSide;
          const std = material as THREE.MeshStandardMaterial;
          if ("envMapIntensity" in std) std.envMapIntensity = 0.7;
        }
      }
    });
    return { scene: cloned, clips: map };
  }, [gltf]);

  useEffect(() => {
    const mixer = new THREE.AnimationMixer(scene);
    mixerRef.current = mixer;
    const actions: Record<string, THREE.AnimationAction> = {};
    for (const name of Object.keys(clips)) {
      const action = mixer.clipAction(clips[name]);
      action.setLoop(THREE.LoopRepeat, Infinity);
      action.enabled = true;
      actions[name] = action;
    }
    actionsRef.current = actions;
    currentRef.current = null;
    return () => {
      mixer.stopAllAction();
      mixer.uncacheRoot(scene);
      mixerRef.current = null;
      actionsRef.current = {};
      currentRef.current = null;
    };
  }, [scene, clips]);

  useEffect(() => {
    const actions = actionsRef.current;
    const nextName = CLIP_FOR_STATE[state] || "Idle";
    const next = actions[nextName] || actions.Idle;
    if (!next) return;
    const previous = currentRef.current;
    if (previous === next && next.isRunning()) return;
    next.reset();
    next.enabled = true;
    next.setEffectiveTimeScale(1);
    next.setEffectiveWeight(1);
    next.play();
    if (previous && previous !== next) {
      previous.fadeOut(0.38);
      next.fadeIn(0.38);
    }
    currentRef.current = next;
  }, [state, scene, clips]);

  useFrame((frameState, delta) => {
    const energy = Math.max(0, Math.min(1, energyRef.current));
    if (mixerRef.current && !reducedMotion) {
      mixerRef.current.update(delta * (1 + energy * 0.22));
    }
    if (group.current) {
      const targetY = reducedMotion
        ? 0
        : frameState.pointer.x * (variant === "full" ? 0.1 : 0.07);
      group.current.rotation.y +=
        (targetY - group.current.rotation.y) * Math.min(1, delta * 2.8);
      const targetScale = 1 + energy * (variant === "full" ? 0.048 : 0.022);
      const currentScale = group.current.scale.x;
      const nextScale =
        currentScale + (targetScale - currentScale) * Math.min(1, delta * 5);
      group.current.scale.setScalar(nextScale);
      const baseY = -0.1;
      const bob = reducedMotion
        ? 0
        : Math.sin(frameState.clock.elapsedTime * 2.1) *
          (0.005 + energy * 0.014);
      group.current.position.y +=
        (baseY + bob - group.current.position.y) * Math.min(1, delta * 4);
    }
    if (keyLightRef.current) {
      keyLightRef.current.intensity = 2.05 + energy * 0.55;
    }
    if (rimLightRef.current) {
      rimLightRef.current.intensity = 0.42 + energy * 0.55;
    }
    if (coreLightRef.current) {
      coreLightRef.current.intensity =
        0.55 + energy * 1.2 + Math.sin(frameState.clock.elapsedTime * 1.9) * 0.08;
    }
  });

  return (
    <>
      <CameraRig variant={variant} reducedMotion={reducedMotion} />
      <ambientLight intensity={0.52} color="#effff8" />
      <hemisphereLight args={["#d9fff2", "#06120e", 0.5]} />
      <directionalLight
        ref={keyLightRef}
        position={[-1.8, 2.8, 2.8]}
        intensity={2.1}
        color="#fff0dc"
      />
      <directionalLight
        position={[2.3, 1.9, 1.7]}
        intensity={0.38}
        color="#8fe6ff"
      />
      <directionalLight
        ref={rimLightRef}
        position={[0.3, 1.6, -2.6]}
        intensity={0.75}
        color="#4dffab"
      />
      <pointLight
        ref={coreLightRef}
        position={[0, 0.9, 0.9]}
        intensity={0.6}
        distance={3.4}
        color="#66ffd0"
      />
      <group ref={group} position={[0, -0.1, 0]}>
        <primitive object={scene} />
      </group>
      {variant === "full" ? (
        <>
          <ReactorDais />
          <EnergyReactor energy={speakingLevel} reducedMotion={reducedMotion} />
        </>
      ) : null}
    </>
  );
}

export default function AvatarStage({
  state,
  variant = "deck",
  reducedMotion = false,
  speakingLevel = 0,
}: {
  state: OrbState;
  variant?: "deck" | "full";
  reducedMotion?: boolean;
  speakingLevel?: number;
}) {
  return (
    <Canvas
      dpr={[1, variant === "full" ? 1.75 : 1.5]}
      gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
      camera={{ position: [0, 1.3, 2.5], fov: 30 }}
      style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
      frameloop={reducedMotion ? "demand" : "always"}
    >
      <AvatarScene
        state={state}
        variant={variant}
        reducedMotion={reducedMotion}
        speakingLevel={speakingLevel}
      />
    </Canvas>
  );
}
