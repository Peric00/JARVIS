precision highp float;

// JARVIS orb, Design V3: a glass sphere around a reactor core, held by three gimbal rings in real 3D.
// Everything is analytic (no textures, no noise lookups), so one cheap pass is enough on iPhone.
uniform vec2 resolution;
uniform vec4 motion;  // time, measured audio level (real, never simulated), activity, alert
uniform vec4 mood;    // weights: listening, thinking, speaking, disconnected
uniform float seek;   // weight: looking for something on the web

const vec3 DEEP = vec3(0.012, 0.075, 0.270);
const vec3 BLUE = vec3(0.13, 0.40, 1.00);
const vec3 CYAN = vec3(0.30, 0.84, 1.00);
const vec3 ICE = vec3(0.84, 0.95, 1.00);
const vec3 VIOLET = vec3(0.50, 0.34, 1.00);
const vec3 MINT = vec3(0.24, 0.96, 0.86);
const vec3 ROYAL = vec3(0.10, 0.26, 1.00);
const vec3 CORAL = vec3(1.00, 0.36, 0.34);
const float RADIUS = 0.56;

mat2 rotate(float angle) {
  float s = sin(angle);
  float c = cos(angle);
  return mat2(c, -s, s, c);
}

// Folding filaments of plasma: thin where two waves cancel, so they read as threads and not as fog.
float filaments(vec3 p, float time, float churn) {
  p.xz = rotate(time * 0.26) * p.xz;
  p.xy = rotate(0.5 + time * 0.07) * p.xy;
  p += 0.22 * sin(p.yzx * 3.4 + time * vec3(0.7, 0.5, 0.6));
  float a = sin(p.x * 4.2 + sin(p.y * 3.0 + time * 0.7) * (1.2 + churn));
  float b = sin(p.z * 4.6 + sin(p.x * 2.6 - time * 0.5) * 1.4);
  float c = sin(p.y * 5.2 + p.z * 1.7 - time * 0.4);
  return exp(-abs(a * b) * 15.0) * (0.45 + 0.55 * c * c) + exp(-abs(b * c) * 24.0) * 0.45;
}

// A thin circle in space, seen straight from the front. Returns its brightness and its depth, so the far
// half can pass behind the glass. facing = 1 looks at the ring from the front, 0 from the side.
vec2 ring(vec2 p, float lean, float turn, float radius, float width, float segments, float spin) {
  vec3 n = vec3(sin(lean) * cos(turn), sin(lean) * sin(turn), cos(lean));
  vec3 u = normalize(cross(vec3(0.0, 1.0, 0.001), n));
  vec3 v = cross(n, u);
  vec2 slope = -n.xy / n.z;
  float z = dot(slope, p);
  vec3 q = vec3(p, z);
  float distance = length(q);
  float gradient = length(p + z * slope) / max(distance, 0.001);
  float off = abs(distance - radius) / max(gradient, 1.0);
  float angle = atan(dot(q, v), dot(q, u)) + spin;
  // Machined segments with narrow gaps, and one light that travels around the ring.
  float gap = segments > 0.0 ? smoothstep(0.02, 0.07, abs(fract(angle * segments / 6.2832) - 0.5) * 0.98) : 1.0;
  float sweep = pow(0.5 + 0.5 * cos(angle * 1.0 - spin * 2.4), 7.0);
  float line = gap * exp(-pow(off / width, 2.0)) + 0.20 * exp(-off / (width * 5.0));
  return vec2(line * (0.30 + 1.15 * sweep), z);
}

void main() {
  vec2 uv = (2.0 * gl_FragCoord.xy - resolution) / min(resolution.x, resolution.y);
  float time = motion.x;
  float level = motion.y;
  float activity = motion.z;
  float alert = motion.w;
  float listen = mood.x;
  float think = mood.y;
  float speak = mood.z;
  float dim = mood.w;

  // Blue and cyan at rest, mint when listening, violet when thinking, icy white when speaking,
  // and deep royal blue around a white light when searching.
  vec3 core = mix(CYAN, ICE, 0.35);
  core = mix(core, MINT, listen * 0.65);
  core = mix(core, mix(VIOLET, ICE, 0.25), think * 0.75);
  core = mix(core, ICE, speak * 0.8);
  core = mix(core, mix(ROYAL, ICE, 0.72), seek * 0.9);
  core = mix(core, CORAL, alert * 0.85);
  vec3 stream = mix(BLUE, CYAN, 0.45);
  stream = mix(stream, MINT, listen * 0.6);
  stream = mix(stream, VIOLET, think * 0.75);
  stream = mix(stream, CYAN, speak * 0.8);
  stream = mix(stream, ROYAL, seek * 0.9);
  stream = mix(stream, CORAL, alert * 0.7);
  vec3 rim = mix(mix(BLUE, VIOLET, 0.35), CYAN, 0.3 + 0.4 * speak);
  rim = mix(rim, mix(ROYAL, ICE, 0.25), seek * 0.7);
  rim = mix(rim, CORAL, alert * 0.6);

  float radius = RADIUS + level * 0.030 + 0.005 * sin(time * 0.9);
  vec2 p = uv / radius;
  float r = length(p);
  vec3 color = vec3(0.0);
  float alpha = 0.0;
  float border = 1.0 - smoothstep(0.80, 0.995, length(uv));

  // Bloom around the glass; louder audio, brighter bloom.
  float glow = 0.28 + 0.34 * activity + level * 0.9;
  if (r > 0.96) {
    color += stream * exp(-(r - 1.0) * 6.5) * 0.42 * glow;
    color += mix(BLUE, VIOLET, 0.45 + 0.3 * p.y) * exp(-(r - 1.0) * 2.1) * 0.12 * glow;
    // Speech leaves the sphere as calm waves of light. They follow the real level only.
    float wave = pow(0.5 + 0.5 * cos((r - 1.0) * 34.0 - time * 7.0), 10.0);
    color += core * wave * exp(-(r - 1.0) * 4.0) * level * (0.25 + 0.5 * speak);
    color *= border;
  }

  if (r < 1.0) {
    vec3 outside = color;
    float z = sqrt(max(0.0, 1.0 - r * r));
    vec3 normal = vec3(p, z);
    vec3 inside = vec3(0.0);

    // March from the front glass to the back. The glass bends the picture slightly towards the middle.
    vec2 bent = p * (0.90 + 0.10 * r * r);
    float churn = think * 1.1 + speak * 0.4;
    for (int slice = 0; slice < 8; slice++) {
      float fraction = (float(slice) + 0.5) / 8.0;
      vec3 point = vec3(bent, z * (1.0 - 2.0 * fraction));
      float d2 = dot(point, point);
      float threads = filaments(point * 1.12, time, churn) * smoothstep(0.02, 0.30, d2);
      float shade = 1.0 - fraction * 0.55;
      vec3 tint = mix(stream, mix(VIOLET, BLUE, 0.35), smoothstep(-0.5, 0.9, point.y * -0.8 + point.x * 0.5));
      inside += tint * threads * (0.95 + 0.70 * activity + level * 0.9) * shade;
      inside += mix(BLUE, stream, 0.6) * exp(-d2 * 2.6) * 0.34 * shade;
    }
    inside *= 0.30 * z;

    // The reactor: a hot heart inside two counter-rotating machined circles.
    float beat = 1.0 + 0.05 * sin(time * 1.8) + level * 0.55;
    float heart = length(bent) / beat;
    inside += core * (exp(-heart * heart * 60.0) * 3.2 + exp(-heart * heart * 11.0) * 0.55) * (0.62 + 0.55 * activity + level);
    float lean = 0.38 + 0.14 * sin(time * 0.37) - 0.22 * listen;
    vec2 inner = ring(bent / beat, lean, time * 0.23, 0.31, 0.011, 12.0, time * (0.55 + think * 1.6));
    vec2 outer = ring(bent / beat, lean + 0.10, 2.2 - time * 0.19, 0.45, 0.008, 36.0, -time * (0.35 + think * 1.2));
    inside += mix(core, ICE, 0.35) * inner.x * 1.5 * (0.5 + 0.5 * activity);
    inside += stream * outer.x * 1.25 * (0.5 + 0.5 * activity);

    // Searching: a soft beam from the heart, like a lighthouse in mist, and a fainter one opposite it. No edges: it is
    // only light in the glass. It stands still when motion is reduced.
    float along = cos(atan(bent.y, bent.x) + time * 2.1 - 2.2);
    float beam = pow(0.5 + 0.5 * along, 26.0) + 0.30 * pow(0.5 - 0.5 * along, 40.0);
    float mist = smoothstep(0.06, 0.34, r) * (1.0 - 0.55 * r);
    inside += mix(mix(BLUE, CYAN, 0.4), ICE, 0.35 + 0.5 * beam) * beam * mist * seek * 0.85;

    vec3 body = mix(DEEP, vec3(0.130, 0.060, 0.400), smoothstep(0.5, -0.9, p.y - p.x * 0.35));
    color = body * (0.30 + 0.45 * z * z + 0.55 * pow(1.0 - z, 2.0)) + inside;

    // Glass: a coloured edge, two studio lights and a curved window reflection.
    float fresnel = pow(1.0 - z, 3.2);
    vec3 key = normalize(vec3(-0.50, 0.66, 0.56));
    vec3 counter = normalize(vec3(0.64, -0.56, 0.42));
    vec3 reflection = reflect(vec3(0.0, 0.0, -1.0), normal);
    float facing = dot(normal, key);
    vec3 edge = mix(rim, ICE, smoothstep(0.2, 0.95, facing) * 0.7);
    color += edge * fresnel * (1.25 + 0.45 * activity + level * 0.8);
    color += ICE * pow(max(0.0, dot(reflection, key)), 240.0) * 1.5;
    color += ICE * smoothstep(0.76, 0.98, facing) * 0.055;
    vec2 towards = p / max(r, 0.001);
    float window = smoothstep(0.045, 0.0, abs(r - 0.87)) * smoothstep(0.55, 0.95, dot(towards, vec2(-0.60, 0.80)));
    float bounce = smoothstep(0.030, 0.0, abs(r - 0.92)) * smoothstep(0.60, 1.0, dot(towards, vec2(0.70, -0.71)));
    color += ICE * window * 0.34 + mix(VIOLET, CYAN, 0.35) * bounce * 0.42;
    color += mix(CYAN, VIOLET, 0.5 + 0.4 * think) * pow(max(0.0, dot(normal, counter)), 4.0) * fresnel * 0.8;

    float cover = smoothstep(1.0, 0.984, r);
    color = mix(outside, color, cover);
    alpha = 0.985 * cover;
  }

  // Three gimbal rings around the sphere. They swing in 3D and settle towards you while listening.
  for (int index = 0; index < 3; index++) {
    float i = float(index);
    float size = 0.690 + i * 0.090 + level * 0.018 * (i + 1.0);
    float lean = 1.13 - i * 0.16 + 0.10 * sin(time * (0.21 + i * 0.05) + i * 2.0) - listen * 0.30;
    float turn = 1.95 + i * 2.05 + time * (0.10 + 0.03 * i) * (index == 1 ? -1.0 : 1.0) * (1.0 + think);
    float pace = (0.20 + 0.06 * i) * (index == 1 ? -1.0 : 1.0) * (1.0 + think * 2.6 + speak * 0.6);
    vec2 orbit = ring(uv, lean, turn, size, 0.0052 - i * 0.0009, index == 0 ? 0.0 : (index == 1 ? 24.0 : 60.0), time * pace);
    float hidden = orbit.y < 0.0 && r < 1.0 ? 0.05 : 1.0;
    float depth = 0.55 + 0.45 * smoothstep(-size, size, orbit.y);
    vec3 metal = index == 0 ? mix(stream, ICE, 0.45) : (index == 1 ? mix(rim, stream, 0.5) : mix(VIOLET, stream, 0.35));
    color += metal * orbit.x * hidden * depth * border * (0.85 + 0.60 * activity + level * 0.8);
  }

  // Sparks in tilted orbits; the ones behind the sphere are hidden by the glass.
  for (int index = 0; index < 14; index++) {
    float i = float(index);
    float angle = i * 2.399 + time * (0.07 + fract(i * 0.618) * 0.11 + think * 0.14);
    float distance = radius * (1.14 + fract(i * 0.37) * 0.46);
    float tilt = 0.25 + fract(i * 0.73) * 1.1;
    vec3 point = vec3(cos(angle) * distance, sin(angle) * distance * sin(tilt), sin(angle) * cos(tilt));
    point.xy = rotate(i * 0.9) * point.xy;
    vec2 away = uv - point.xy;
    float visible = point.z < 0.0 && length(point.xy) < radius ? 0.0 : 1.0;
    float spark = exp(-dot(away, away) * (4500.0 + fract(i * 0.53) * 6000.0)) * (0.55 + 0.45 * sin(time * 1.4 + i * 3.7));
    color += mix(CYAN, mix(ICE, VIOLET, fract(i * 0.41)), fract(i * 0.29)) * spark * visible * (0.5 + 0.6 * activity + level * 0.8);
  }

  // Calm when offline: the same orb, quieter and colder.
  color *= mix(1.0, 0.42, dim) * (0.76 + 0.24 * activity);
  color = 1.0 - exp(-color * 1.42);
  alpha = max(alpha, max(color.r, max(color.g, color.b)));
  gl_FragColor = vec4(color, alpha);
}
