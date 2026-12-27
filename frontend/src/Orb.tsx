import { useEffect, useRef, type CSSProperties } from "react";
import { mountOrb, type OrbState } from "./orbRenderer";
export type VoiceState = "idle" | "listening" | "thinking" | "speaking";

export default function Orb({
  state,
  small = false,
  live = false,
  level = 0,
  reduced = false,
}: {
  state: OrbState;
  reduced?: boolean;
  small?: boolean;
  live?: boolean;
  level?: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<ReturnType<typeof mountOrb>>(undefined);
  const input = useRef({ state, level, reduced });

  useEffect(() => {
    if (!canvas.current || small) return;
    const orb = mountOrb(canvas.current, () => input.current);
    renderer.current = orb;
    return () => orb?.dispose();
  }, [small]);

  useEffect(() => {
    input.current = { state, level, reduced };
  }, [state, level, reduced]);

  useEffect(() => {
    renderer.current?.update();
  }, [state, reduced]);

  return (
    <div
      className={`orb-scene ${small ? "orb-small" : ""}`}
      data-state={state}
      data-live={live}
      style={{ "--level": level } as CSSProperties}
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
export function Waveform({
  state,
  live = false,
  level = 0,
}: {
  state: VoiceState;
  live?: boolean;
  level?: number;
}) {
  return (
    <div
      className="waveform"
      data-state={state}
      data-live={live}
      style={{ "--level": level } as CSSProperties}
      aria-hidden="true"
    >
      {Array.from({ length: 33 }, (_, index) => (
        <span
          key={index}
          style={
            {
              "--height": `${4 + Math.sin(index * 1.8) ** 2 * 19 * Math.sin(((index + 1) / 34) * Math.PI)}px`,
              "--delay": `${index * -0.13}s`,
            } as CSSProperties
          }
        />
      ))}
    </div>
  );
}
