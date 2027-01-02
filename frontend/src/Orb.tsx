import { useEffect, useRef } from "react";
import { mountOrb, type OrbState } from "./orbRenderer";
import { useLevelStyle, type AudioLevel } from "./audioLevel";
export type VoiceState = "idle" | "listening" | "thinking" | "speaking";

export default function Orb({
  state,
  small = false,
  live = false,
  level,
  reduced = false,
  paused = false,
}: {
  state: OrbState;
  reduced?: boolean;
  small?: boolean;
  live?: boolean;
  level: AudioLevel;
  paused?: boolean;  // Out of sight: nothing is drawn until it is shown again.
}) {
  const scene = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<ReturnType<typeof mountOrb>>(undefined);
  const input = useRef({ state, reduced, paused });
  useLevelStyle(scene, level, paused);

  useEffect(() => {
    if (!canvas.current || small) return;
    const orb = mountOrb(canvas.current, () => ({ ...input.current, level: level.value }));
    renderer.current = orb;
    return () => orb?.dispose();
  }, [small, level]);

  useEffect(() => {
    input.current = { state, reduced, paused };
    renderer.current?.update();
  }, [state, reduced, paused]);

  return (
    <div
      ref={scene}
      className={`orb-scene ${small ? "orb-small" : ""}`}
      data-state={state}
      data-live={live}
      aria-hidden="true"
    >
      {/* The orb's light falling on its surroundings; it follows the state colour and the real level. */}
      <div className="orb-light" aria-hidden="true" />
      <canvas ref={canvas} className="orb-canvas" hidden={small} />
      {/* Drawn only until WebGL is ready, or instead of it when WebGL is unavailable. */}
      <div className="orb-halo" />
      <div className="orb-orbit orbit-one" />
      <div className="orb-orbit orbit-two" />
      <div className="orb-orbit orbit-three" />
      <div className="orb-sphere">
        <div className="orb-current" />
        <div className="orb-current current-two" />
        <div className="orb-core" />
        <div className="orb-shine" />
      </div>
    </div>
  );
}
