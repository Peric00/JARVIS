import { api, jsonBody } from "./assistantApi";

import { speechSegments } from "./speechText";

export type Recording = { finish: () => void; discard: () => void };

function rms(analyser: AnalyserNode, samples: Float32Array<ArrayBuffer>) {
  analyser.getFloatTimeDomainData(samples);
  return Math.sqrt(
    samples.reduce((sum, value) => sum + value * value, 0) / samples.length,
  );
}

export async function recordSpeech(
  onLevel: (level: number) => void,
  onStopped: (blob: Blob | null, heardSpeech: boolean) => void,
  autoStop: boolean,
): Promise<Recording> {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    throw new Error(
      "Webbläsaren stöder inte mikrofoninspelning. Prova aktuell Edge eller Chrome.",
    );
  }
  const context = new AudioContext();
  let stream: MediaStream | undefined;
  try {
    await context.resume();
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find(
      (type) => MediaRecorder.isTypeSupported(type),
    );
    const recorder = new MediaRecorder(
      stream,
      mimeType ? { mimeType } : undefined,
    );
    const source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser); // Intentionally never connected to speakers.
    const samples = new Float32Array(analyser.fftSize);
    const chunks: Blob[] = [];
    const started = Date.now();
    let lastSpeech = started;
    let voicedFrames = 0;
    let discarded = false;
    let stopped = false;
    let bytes = 0;
    const finish = () => {
      if (stopped) return;
      stopped = true;
      clearInterval(meter);
      if (recorder.state !== "inactive") recorder.stop();
      stream?.getTracks().forEach((track) => track.stop());
      source.disconnect();
      void context.close();
      onLevel(0);
    };
    const meter = window.setInterval(() => {
      const level = rms(analyser, samples);
      onLevel(Math.min(1, level * 6));
      if (level > 0.012) {
        voicedFrames++;
        lastSpeech = Date.now();
      }
      // Optional conservative end-of-turn detection. Manual stop is always available.
      if (autoStop && voicedFrames >= 8 && Date.now() - lastSpeech > 2200)
        finish();
      if (Date.now() - started > 30000 || bytes > 10_000_000) finish();
    }, 50);
    recorder.ondataavailable = (event) => {
      if (event.data.size) {
        chunks.push(event.data);
        bytes += event.data.size;
      }
    };
    recorder.onerror = () => {
      discarded = true;
      finish();
    };
    recorder.onstop = () =>
      onStopped(
        discarded ? null : new Blob(chunks, { type: recorder.mimeType }),
        voicedFrames >= 4,
      );
    recorder.start(250);
    return {
      finish,
      discard: () => {
        discarded = true;
        finish();
      },
    };
  } catch (error) {
    stream?.getTracks().forEach((track) => track.stop());
    void context.close();
    throw error;
  }
}

// One player per UI session. A generation counter prevents late network results
// from playing after Stop, and the same analyser supplies real output levels.
export class SpeechPlayer {
  private context: AudioContext | null = null;
  private source: AudioBufferSourceNode | null = null;
  private request: AbortController | null = null;
  private generation = 0;
  private settle: (() => void) | null = null;

  async unlock() {
    this.context ??= new AudioContext();
    await this.context.resume();
  }

  stop() {
    this.generation++;
    this.request?.abort();
    this.source?.stop();
    this.source = null;
    this.settle?.();
    this.settle = null;
  }

  async play(
    text: string,
    onLevel: (level: number) => void,
    onPlaying: () => void,
  ) {
    this.stop();
    const generation = this.generation;
    const context = this.context;
    if (!context || context.state !== "running")
      throw new Error("Ljudet är blockerat. Tillåt ljud och försök igen.");
    const preparedAt = performance.now();
    const chunks = speechSegments(text);
    performance.measure("jarvis: speech preparation", { start: preparedAt });
    if (!chunks.length) return;
    const request = new AbortController();
    this.request = request;
    const load = async (chunk: string) => {
      const requestedAt = performance.now();
      const response = await api("/speech", {
        ...jsonBody({ text: chunk }),
        signal: request.signal,
      });
      const data = await response.arrayBuffer();
      performance.measure("jarvis: speech request", { start: requestedAt });
      const decodingAt = performance.now();
      const audio = await context.decodeAudioData(data);
      performance.measure("jarvis: audio decode", { start: decodingAt });
      return audio;
    };
    let pending = load(chunks[0]);
    let playbackEndedAt = preparedAt;
    try {
      for (let index = 0; index < chunks.length; index++) {
        const audio = await pending;
        if (generation !== this.generation) return;
        const next = chunks[index + 1];
        if (next) {
          pending = load(next);
          // Observe rejection during playback and propagate it in order.
          void pending.catch(() => {});
        }
        performance.measure(index ? "jarvis: playback gap" : "jarvis: first playback",
          { start: playbackEndedAt });
        await this.playBuffer(context, audio, onLevel, onPlaying);
        playbackEndedAt = performance.now();
        if (generation !== this.generation) return;
      }
    } finally {
      request.abort();
      if (this.request === request) this.request = null;
    }
  }

  private async playBuffer(
    context: AudioContext,
    audio: AudioBuffer,
    onLevel: (level: number) => void,
    onPlaying: () => void,
  ) {
    const source = context.createBufferSource();
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    const samples = new Float32Array(analyser.fftSize);
    source.buffer = audio;
    source.connect(analyser);
    analyser.connect(context.destination);
    this.source = source;
    await new Promise<void>((resolve) => {
      const meter = window.setInterval(
        () => onLevel(Math.min(1, rms(analyser, samples) * 5)),
        50,
      );
      const finish = () => {
        source.onended = null;
        clearInterval(meter);
        source.disconnect();
        analyser.disconnect();
        onLevel(0);
        this.source = null;
        this.settle = null;
        resolve();
      };
      this.settle = finish;
      source.onended = finish;
      source.start();
      onPlaying();
    });
  }

  dispose() {
    this.stop();
    void this.context?.close();
    this.context = null;
  }
}
