// Playback of Gemini Live's spoken answers (24 kHz mono PCM16).
//
// Gemini delivers speech much faster than real time: measured 2026-12-13 against gemini-3.8-live,
// a 49 s answer arrived in 7.6 s (6.4x real time, 41 s ahead of playback at most) and a 22 s answer
// in 3 s (7.5x). Scheduling every chunk in the audio graph at once made a long answer (the morning
// brief is about 80 s) cross the old 45 s safety limit, which ended the call with "Gemini Live skickade
// mer ljud än som kunde spelas upp i tid".
//
// Here received audio waits compactly as PCM16 (2 bytes per sample) and only the next two seconds are
// scheduled. The wait is bounded by MAX_QUEUED_SECONDS, far above any spoken answer, so memory stays
// controlled without treating normal answers as errors. Clearing (barge-in, a new connection) removes
// both the waiting and the scheduled audio, so old audio is never played.

export const SAMPLE_RATE = 24000;
// About ten minutes of speech, 29 MB of PCM16. Gemini Live answers are a few minutes at most.
export const MAX_QUEUED_SECONDS = 600;
// Seconds scheduled ahead in the audio graph. Two seconds leave room for a busy device: in a full test run on a
// loaded machine, one second ran dry once (an 8 ms gap) before the next refill. Barge-in still stops at once.
const HORIZON = 2;
const PUMP_MS = 200;
const START_DELAY = 0.008;

type Hooks = {
  // A response's first chunk was scheduled at this context time.
  firstScheduled: (start: number) => void;
  // A response's first chunk has finished playing on the device.
  firstRendered: () => void;
  // Audio ran out before the next chunk arrived (seconds of silence inserted).
  gap: (seconds: number) => void;
  // Nothing is waiting or playing any more.
  idle: () => void;
};

export class Playback {
  private waiting: Int16Array[] = [];
  private waitingSamples = 0;
  private carry?: number;  // A byte left over from an odd-sized chunk; the next chunk completes the sample.
  private sources = new Set<AudioBufferSourceNode>();
  private nextTime = 0;
  private timer?: number;
  private first = true;
  private firstSource?: AudioBufferSourceNode;
  private overflowed = false;
  private stopped = false;

  constructor(private context: AudioContext, private output: AudioNode, private hooks: Hooks) {}

  // Whether audio is waiting or playing.
  get active() {
    return this.sources.size > 0 || this.waitingSamples > 0;
  }

  // Seconds of received audio not yet played.
  get buffered() {
    const scheduled = Math.max(0, this.nextTime - this.context.currentTime);
    return this.waitingSamples / SAMPLE_RATE + (this.sources.size ? scheduled : 0);
  }

  // Adds a received chunk. Returns false when the chunk did not fit within the limit (it is dropped).
  push(data: ArrayBuffer): boolean {
    if (this.stopped || !data.byteLength) return true;
    let bytes = new Uint8Array(data);
    if (this.carry !== undefined) {
      const joined = new Uint8Array(bytes.length + 1);
      joined[0] = this.carry;
      joined.set(bytes, 1);
      bytes = joined;
      this.carry = undefined;
    }
    if (bytes.length % 2) {
      this.carry = bytes[bytes.length - 1];
      bytes = bytes.subarray(0, bytes.length - 1);
    }
    if (!bytes.length) return true;
    const samples = new Int16Array(bytes.length / 2);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    for (let i = 0; i < samples.length; i++) samples[i] = view.getInt16(i * 2, true);
    if ((this.waitingSamples + samples.length) / SAMPLE_RATE + this.scheduledAhead() > MAX_QUEUED_SECONDS) {
      this.overflowed = true;
      return false;
    }
    this.waiting.push(samples);
    this.waitingSamples += samples.length;
    this.pump();
    if (this.timer === undefined) this.timer = window.setInterval(() => this.pump(), PUMP_MS);
    return true;
  }

  // Whether a chunk was dropped since the last clear (reported once by the caller).
  get overflow() {
    return this.overflowed;
  }

  // Removes all waiting and scheduled audio (barge-in, reconnect, end of call).
  clear() {
    this.waiting = [];
    this.waitingSamples = 0;
    this.carry = undefined;
    for (const source of this.sources) {
      source.onended = null;
      try {
        source.stop();
      } catch {
        // Already stopped.
      }
      source.disconnect();
    }
    this.sources.clear();
    this.firstSource = undefined;
    this.nextTime = 0;
    this.first = true;
    this.overflowed = false;
    this.stopTimer();
  }

  // A new response starts with its own first-chunk measurements.
  newResponse() {
    if (!this.active) {
      this.first = true;
      this.nextTime = 0;
    }
  }

  dispose() {
    this.clear();
    this.stopped = true;
  }

  // Schedules waiting audio until about HORIZON seconds are queued in the audio graph. While the
  // context is suspended (for example when the operating system moves audio to a headset), its clock
  // stands still, so nothing more is scheduled and no audio is lost; playback continues on resume.
  pump() {
    if (this.stopped || this.context.state === "closed") return;
    const now = this.context.currentTime;
    while (this.waiting.length && this.scheduledAhead() < HORIZON) {
      const samples = this.waiting.shift()!;
      this.waitingSamples -= samples.length;
      const buffer = this.context.createBuffer(1, samples.length, SAMPLE_RATE);
      const channel = buffer.getChannelData(0);
      for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
      const source = this.context.createBufferSource();
      source.buffer = buffer;
      source.connect(this.output);
      const start = Math.max(now + START_DELAY, this.nextTime);
      if (!this.first && this.nextTime && start > this.nextTime) this.hooks.gap(start - this.nextTime);
      this.nextTime = start + buffer.duration;
      this.sources.add(source);
      if (this.first) {
        this.first = false;
        this.firstSource = source;
        this.hooks.firstScheduled(start);
      }
      source.onended = () => this.ended(source);
      source.start(start);
    }
    if (!this.waiting.length && !this.sources.size) this.stopTimer();
  }

  private ended(source: AudioBufferSourceNode) {
    source.disconnect();
    this.sources.delete(source);
    if (source === this.firstSource) {
      this.firstSource = undefined;
      this.hooks.firstRendered();
    }
    this.pump();
    if (!this.active) {
      this.stopTimer();
      this.hooks.idle();
    }
  }

  private scheduledAhead() {
    return this.sources.size ? Math.max(0, this.nextTime - this.context.currentTime) : 0;
  }

  private stopTimer() {
    if (this.timer !== undefined) window.clearInterval(this.timer);
    this.timer = undefined;
  }
}
