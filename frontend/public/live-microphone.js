// Turns the microphone into 20 ms frames of 16 kHz PCM16 for Gemini Live.
//
// Input 0 is the echo-cancelled microphone. Input 1 is what JARVIS plays right now. The browser's echo
// cancellation leaves a faint rest of JARVIS' own voice (about -55 dBFS measured in Edge), and Gemini's
// speech detection reacts to exactly that: it heard JARVIS and cut the answer off. While JARVIS speaks, this
// module learns how much of the played sound comes back, and with which delay (an echo power estimate on
// 20 ms energies, as in a residual echo suppressor), and lowers only frames that the echo explains. A
// voice clearly above the predicted echo passes unchanged. When JARVIS is quiet nothing is changed: there
// is no level gate on the user's speech.

const TAPS = 16; // 16 frames of 20 ms: echo may trail the played sound by up to 320 ms.
const SILENT = 1e-7; // Played energy below this (about -70 dBFS) in the whole window: JARVIS is quiet.
const FLOOR = 10 ** -4.8; // -48 dBFS: while JARVIS speaks, quieter frames never count as the user's voice.
const MARGIN = 8; // The user's voice must be 9 dB above the predicted echo.
const CONFIRM = 2; // Two frames (40 ms) in a row before the voice opens the path.
const HOLD = 10; // Then keep passing 200 ms after the voice, so words are not chopped.
const ATTENUATION = 0.001; // -60 dB for frames explained by JARVIS' own voice.
const CAP = 0.1 / TAPS; // Echo gain per tap: at most -10 dB in total. Also the cautious start of a call.
const STEP = 0.5; // NLMS step size.
const LEARN = 1e-4; // Learn only while something of at least -40 dBFS has been played in the window.
const REGULARIZE = 1e-6;
const CUTOFF = 7000; // Low-pass before 16 kHz, so sounds above 8 kHz do not fold into the speech band.
const FILTER_TAPS = 31;

class EchoSuppressor {
  history = new Float64Array(TAPS);
  weights = new Float64Array(TAPS).fill(CAP);
  hold = 0;
  streak = 0;

  // Returns true when the frame is explained by JARVIS' own voice and should be lowered.
  echo(mic, played) {
    this.history.copyWithin(1, 0, TAPS - 1);
    this.history[0] = played;
    let loudest = 0;
    let predicted = 0;
    let norm = REGULARIZE;
    for (let tap = 0; tap < TAPS; tap++) {
      const value = this.history[tap];
      loudest = Math.max(loudest, value);
      predicted += this.weights[tap] * value;
      norm += value * value;
    }
    if (loudest < SILENT) {
      this.hold = this.streak = 0;
      return false;
    }
    const voice = mic > Math.max(FLOOR, MARGIN * predicted);
    if (!voice && !this.hold && loudest > LEARN) {
      const change = (STEP * (mic - predicted)) / norm;
      for (let tap = 0; tap < TAPS; tap++)
        this.weights[tap] = Math.min(CAP, Math.max(0, this.weights[tap] + change * this.history[tap]));
    }
    this.streak = voice ? this.streak + 1 : 0;
    if (this.streak >= CONFIRM) this.hold = HOLD;
    if (this.hold) {
      if (!voice) this.hold--;
      return false;
    }
    return true;
  }
}

function lowPass(rate) {
  const taps = new Float32Array(FILTER_TAPS);
  const middle = (FILTER_TAPS - 1) / 2;
  const cutoff = Math.min(CUTOFF, rate / 2) / rate;
  let sum = 0;
  for (let i = 0; i < FILTER_TAPS; i++) {
    const x = i - middle;
    const sinc = x === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * x) / (Math.PI * x);
    const window = 0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (FILTER_TAPS - 1)); // Hamming.
    taps[i] = sinc * window;
    sum += taps[i];
  }
  return taps.map((tap) => tap / sum);
}

class LiveMicrophone extends AudioWorkletProcessor {
  frame = new Int16Array(320);
  offset = 0;
  energy = 0;
  played = 0;
  playedCount = 0;
  taps = lowPass(sampleRate);
  recent = new Float32Array(FILTER_TAPS);
  position = 0;
  step = sampleRate / 16000;
  next = 0; // Where the next 16 kHz sample falls, counted from the previous filtered input sample.
  previous = 0;
  suppressor = new EchoSuppressor();

  constructor() {
    super();
    this.port.onmessage = ({ data }) => {
      // A new call or a resumed session starts cautious again.
      if (data === "reset") this.suppressor = new EchoSuppressor();
    };
  }

  process(inputs) {
    const samples = inputs[0]?.[0];
    if (!samples) return true;
    const playing = inputs[1]?.[0];
    for (let index = 0; index < samples.length; index++) {
      if (playing) {
        this.played += playing[index] * playing[index];
        this.playedCount++;
      }
      // Low-pass filter, then linear interpolation to 16 kHz. Phase is kept across callbacks.
      this.recent[this.position] = samples[index];
      this.position = (this.position + 1) % FILTER_TAPS;
      let filtered = 0;
      for (let tap = 0; tap < FILTER_TAPS; tap++)
        filtered += this.taps[tap] * this.recent[(this.position + tap) % FILTER_TAPS];
      while (this.next <= 1) {
        this.push(this.previous + (filtered - this.previous) * this.next);
        this.next += this.step;
      }
      this.next -= 1;
      this.previous = filtered;
    }
    return true;
  }

  push(sample) {
    const value = Math.max(-1, Math.min(1, sample));
    this.energy += value * value;
    this.frame[this.offset++] = value * (value < 0 ? 32768 : 32767);
    if (this.offset !== this.frame.length) return;
    const energy = this.energy / this.offset;
    const played = this.playedCount ? this.played / this.playedCount : 0;
    const echo = this.suppressor.echo(energy, played);
    if (echo) for (let i = 0; i < this.frame.length; i++) this.frame[i] = Math.round(this.frame[i] * ATTENUATION);
    this.port.postMessage({ audio: this.frame.buffer, rms: Math.sqrt(energy), echo, playing: played >= SILENT },
      [this.frame.buffer]);
    this.frame = new Int16Array(320);
    this.offset = 0;
    this.energy = 0;
    this.played = 0;
    this.playedCount = 0;
  }
}

registerProcessor("live-microphone", LiveMicrophone);
