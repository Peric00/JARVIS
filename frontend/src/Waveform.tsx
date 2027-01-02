import { useEffect, useRef } from "react";
import type { AudioLevel } from "./audioLevel";
import type { VoiceState } from "./Orb";

// The voice as 33 thin bars, drawn on one small surface. As 33 elements with a height each, every change of the
// level laid the page out again and was the most expensive part of the voice view (measured 2026-12-27).
const BARS = Array.from({ length: 33 }, (_, index) =>
  4 + Math.sin(index * 1.8) ** 2 * 19 * Math.sin(((index + 1) / 34) * Math.PI));
const BAR = 2;
const STEP = 5;  // A bar and the gap after it.
const WIDTH = BARS.length * STEP - (STEP - BAR);
const HEIGHT = 26;  // The tallest bar at full level. Lower rows let it stick out, like before.
const EASE_MS = 90;

type Colours = [string, string];

function draw(canvas: HTMLCanvasElement, [top, bottom]: Colours, height: number, level: number) {
  const pen = canvas.getContext("2d");
  if (!pen) return;
  const ratio = window.devicePixelRatio || 1;
  const wide = Math.round(WIDTH * ratio), high = Math.round(HEIGHT * ratio);
  if (canvas.width !== wide || canvas.height !== high) {
    canvas.width = wide;
    canvas.height = high;
  }
  pen.setTransform(ratio, 0, 0, ratio, 0, 0);
  pen.clearRect(0, 0, WIDTH, HEIGHT);
  pen.globalAlpha = Math.min(1, 0.35 + level);
  BARS.forEach((bar, index) => {
    const size = BAR + bar * height;
    const start = (HEIGHT - size) / 2;
    const light = pen.createLinearGradient(0, start, 0, start + size);
    light.addColorStop(0, top);
    light.addColorStop(1, bottom);
    pen.fillStyle = light;
    pen.beginPath();
    pen.roundRect(index * STEP, start, BAR, size, BAR / 2);
    pen.fill();
  });
}

export default function Waveform({ state, live = false, level, reduced = false, paused = false }: {
  state: VoiceState;
  live?: boolean;
  level: AudioLevel;
  reduced?: boolean;
  paused?: boolean;  // Out of sight: nothing is drawn until it is shown again.
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const node = canvas.current!;
    const style = getComputedStyle(node);
    const colours: Colours = [style.getPropertyValue("--cyan"), style.getPropertyValue("--blue")];
    const still = reduced || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let height = level.value;  // The height that is shown. It glides to the measured level; the brightness follows at once.
    let from = height;
    let to = height;
    let since = 0;
    let frame = 0;
    const step = (now: number) => {
      frame = 0;
      if (level.value !== to) {
        from = height;
        to = level.value;
        since = now;
      }
      const part = still ? 1 : Math.min(1, (now - since) / EASE_MS);
      height = from + (to - from) * part;
      draw(node, colours, height, level.value);
      if (part < 1) frame = requestAnimationFrame(step);
    };
    draw(node, colours, height, level.value);
    if (paused) return;
    const unwatch = level.watch(() => { frame ||= requestAnimationFrame(step); });
    return () => {
      unwatch();
      cancelAnimationFrame(frame);
    };
  }, [level, reduced, paused]);

  return (
    <div className="waveform" data-state={state} data-live={live} aria-hidden="true">
      <canvas ref={canvas} style={{ width: WIDTH, height: HEIGHT }} />
    </div>
  );
}
