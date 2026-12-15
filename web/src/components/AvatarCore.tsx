import {
  Component,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from "react";
import { Canvas, useFrame, useLoader, useThree } from "@react-three/fiber";
import * as THREE from "three";
import { GLTFLoader, type GLTF } from "three/examples/jsm/loaders/GLTFLoader.js";
import * as SkeletonUtils from "three/examples/jsm/utils/SkeletonUtils.js";
import type { OrbState } from "../types";
import { OrbCore } from "./OrbCore";

const MODEL_URL = "/models/grid_avatar.glb";

const CLIP_FOR_STATE: Record<OrbState, string> = {
  idle: "Idle",
  thinking: "Thinking",
  tool: "Tool",
  approval: "Approval",
  speaking: "Speaking",
  error: "Error",
};

function CameraRig({ variant }: { variant: "deck" | "full" }) {
  const { camera, size } = useThree();

  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera;
    const aspect = size.width / Math.max(1, size.height);
    cam.near = 0.05;
    cam.far = 40;
    cam.fov = 30;
    if (variant === "full") {
      const needHeight = Math.max(2.26, 2.02 / Math.max(0.35, aspect));
      const dist = needHeight / 2 / Math.tan(THREE.MathUtils.degToRad(cam.fov / 2));
      cam.position.set(0, 1.04, dist);
      cam.lookAt(0, 0.86, 0);
    } else {
      cam.position.set(0.2, 1.4, 1.94);
      cam.lookAt(0, 1.34, 0);
    }
    cam.updateProjectionMatrix();
  }, [camera, size.width, size.height, variant]);

  return null;
}

function ReactorDais() {
  const ticks = useMemo(() => {
    const result: Array<{ x: number; z: number; yaw: number }> = [];
    for (let i = 0; i < 16; i += 1) {
      const angle = (i / 16) * Math.PI * 2;
      result.push({
        x: Math.cos(angle) * 0.735,
        z: Math.sin(angle) * 0.735,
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

function AvatarScene({
  state,
  variant,
  reducedMotion,
}: {
  state: OrbState;
  variant: "deck" | "full";
  reducedMotion: boolean;
}) {
  const gltf = useLoader(GLTFLoader, MODEL_URL) as unknown as GLTF;
  const group = useRef<THREE.Group>(null);
  const mixerRef = useRef<THREE.AnimationMixer | null>(null);
  const actionsRef = useRef<Record<string, THREE.AnimationAction>>({});
  const currentRef = useRef<THREE.AnimationAction | null>(null);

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
    if (mixerRef.current && !reducedMotion) {
      mixerRef.current.update(delta);
    }
    if (group.current) {
      const targetY = reducedMotion
        ? 0
        : frameState.pointer.x * (variant === "full" ? 0.1 : 0.07);
      group.current.rotation.y +=
        (targetY - group.current.rotation.y) * Math.min(1, delta * 2.8);
    }
  });

  return (
    <>
      <CameraRig variant={variant} />
      <ambientLight intensity={0.55} color="#effff8" />
      <hemisphereLight args={["#d9fff2", "#06120e", 0.5]} />
      <directionalLight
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
        position={[0.3, 1.6, -2.6]}
        intensity={0.75}
        color="#4dffab"
      />
      <group ref={group} position={[0, -0.1, 0]}>
        <primitive object={scene} />
      </group>
      {variant === "full" ? <ReactorDais /> : null}
    </>
  );
}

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
            />
          </Canvas>
        </Suspense>
      </AvatarBoundary>
    </div>
  );
}
