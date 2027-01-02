import fragmentSource from "./orb.frag?raw";

export type OrbState = "idle" | "connecting" | "listening" | "thinking" | "searching" | "speaking" | "interrupted" | "disconnected" | "error";

// Per state: animation speed, activity, alert, then the mood weights the shader blends between
// (listening, thinking, speaking, disconnected, searching). Every change is eased, so states melt into each other.
const appearance: Record<OrbState, number[]> = {
  idle: [0.34, 0.62, 0, 0, 0, 0, 0, 0],
  // Waking up: the rings sweep faster and the core brightens, between blue and violet.
  connecting: [0.75, 0.82, 0, 0.3, 0.45, 0, 0, 0],
  listening: [0.5, 0.86, 0, 1, 0, 0, 0, 0],
  thinking: [0.95, 0.92, 0, 0, 1, 0, 0, 0],
  // Calm and deep blue, with one beam of light that goes slowly around inside the glass.
  searching: [0.46, 0.84, 0, 0, 0, 0, 0, 1],
  speaking: [0.62, 1, 0, 0, 0, 1, 0, 0],
  interrupted: [0.22, 0.78, 0.3, 0.6, 0, 0, 0, 0],
  disconnected: [0.12, 0.4, 0, 0, 0, 0, 1, 0],
  error: [0.14, 0.55, 1, 0, 0, 0, 0.4, 0],
};

function compile(gl: WebGLRenderingContext, type: number, source: string) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (gl.getShaderParameter(shader, gl.COMPILE_STATUS)) return shader;
  console.warn("JARVIS WebGL shader:", gl.getShaderInfoLog(shader));
  gl.deleteShader(shader);
  return null;
}

export function mountOrb(
  canvas: HTMLCanvasElement,
  read: () => { state: OrbState; level: number; reduced: boolean; paused: boolean },
) {
  const gl = canvas.getContext("webgl", {
    antialias: false,
    depth: false,
    powerPreference: "low-power",
  });
  if (!gl) {
    canvas.dataset.fallback = "context";
    return;
  }

  const vertex = compile(gl, gl.VERTEX_SHADER, "attribute vec2 point; void main() { gl_Position = vec4(point, 0.0, 1.0); }");
  const fragment = compile(gl, gl.FRAGMENT_SHADER, fragmentSource.trimStart());
  const program = gl.createProgram();
  const buffer = gl.createBuffer();
  function release() {
    gl!.deleteShader(vertex);
    gl!.deleteShader(fragment);
    gl!.deleteProgram(program);
    gl!.deleteBuffer(buffer);
  }
  if (!vertex || !fragment || !program || !buffer) {
    canvas.dataset.fallback = "shader";
    release();
    return;
  }
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    canvas.dataset.fallback = "link";
    release();
    return;
  }
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const point = gl.getAttribLocation(program, "point");
  gl.enableVertexAttribArray(point);
  gl.vertexAttribPointer(point, 2, gl.FLOAT, false, 0, 0);
  const resolution = gl.getUniformLocation(program, "resolution");
  const motion = gl.getUniformLocation(program, "motion");
  const moodLocation = gl.getUniformLocation(program, "mood");
  const seekLocation = gl.getUniformLocation(program, "seek");

  const systemMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let frame = 0;
  let wait = 0;
  let lastFrame = 0;
  let time = 0;
  let level = 0;
  let activity = appearance[read().state][1];
  let alert = appearance[read().state][2];
  const mood = appearance[read().state].slice(3);
  let size = 1;
  let visible = true;
  let lost = false;
  let dirty = true;

  // Asks for the next frame only when it is time to draw. Every frame asked for makes the browser go through all
  // animations on the page, also when the orb then skips it.
  function later(interval: number) {
    window.clearTimeout(wait);
    wait = window.setTimeout(schedule, Math.max(0, interval - 14));
  }

  function schedule() {
    if (!frame && !document.hidden && visible && !lost && !read().paused)
      frame = requestAnimationFrame(draw);
  }

  function draw(now: number) {
    frame = 0;
    const { state, level: targetLevel, reduced } = read();
    const still = reduced || systemMotion.matches;
    const interval = size < 310 ? 40 : 33;
    if (!still && !dirty && now - lastFrame < interval) {
      schedule();
      return;
    }
    const delta = Math.min(80, now - lastFrame);
    lastFrame = now;
    const [speed, targetActivity, targetAlert, ...targetMood] = appearance[state];
    const blend = still ? 1 : 1 - Math.exp(-delta / 155);
    // Colours and moods change more slowly than the level, for soft transitions between states.
    const fade = still ? 1 : 1 - Math.exp(-delta / 420);
    time += still ? 0 : delta * speed / 1000;
    level += ((still ? 0 : targetLevel) - level) * blend;
    activity += (targetActivity - activity) * fade;
    alert += (targetAlert - alert) * fade;
    for (let index = 0; index < mood.length; index++) mood[index] += (targetMood[index] - mood[index]) * fade;
    if (canvas.width !== size || canvas.height !== size) {
      canvas.width = canvas.height = size;
    }
    gl!.viewport(0, 0, size, size);
    gl!.uniform2f(resolution, size, size);
    gl!.uniform4f(motion, time, level, activity, alert);
    gl!.uniform4f(moodLocation, mood[0], mood[1], mood[2], mood[3]);
    gl!.uniform1f(seekLocation, mood[4]);
    gl!.drawArrays(gl!.TRIANGLES, 0, 3);
    canvas.dataset.ready = "true";
    dirty = false;
    if (!still) later(interval);
  }

  function update() {
    dirty = true;
    schedule();
  }
  function pause() {
    window.clearTimeout(wait);
    cancelAnimationFrame(frame);
    frame = 0;
    lastFrame = 0;
  }
  function onVisibility() {
    pause();
    update();
  }
  function onLoss() {
    canvas.dataset.fallback = "lost";
    lost = true;
    pause();
    delete canvas.dataset.ready;
  }

  const resize = new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    // Hidden with its page: keep the drawing surface. It used to shrink to one pixel and be built again at every switch.
    if (!width) return;
    // Sharp enough for the glass and the motes, but bounded so phones and the Windows panel stay cool.
    size = Math.max(1, Math.round(Math.min(width * Math.min(devicePixelRatio, 1.5), width < 380 ? 460 : 640)));
    update();
  });
  const intersection = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    onVisibility();
  });
  resize.observe(canvas);
  intersection.observe(canvas);
  document.addEventListener("visibilitychange", onVisibility);
  systemMotion.addEventListener("change", update);
  canvas.addEventListener("webglcontextlost", onLoss);
  update();

  return {
    update,
    dispose() {
      pause();
      resize.disconnect();
      intersection.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      systemMotion.removeEventListener("change", update);
      canvas.removeEventListener("webglcontextlost", onLoss);
      delete canvas.dataset.ready;
      release();
    },
  };
}
