import type { Source } from "./plainTalk";
import { ApiError, api, jsonBody } from "./assistantApi";
import { Playback } from "./playback";

export const liveVoices = [
  "Charon", "Algenib", "Orus", "Achird", "Zubenelgenubi", "Sulafat",
  "Umbriel", "Puck", "Algieba", "Sadachbia", "Fenrir", "Enceladus", "Iapetus",
] as const;
export type LiveVoice = (typeof liveVoices)[number];
// Google's own short descriptions of the voices, to make comparing easier. Charon stays the default.
export const voiceStyles: Record<LiveVoice, string> = {
  Charon: "informativ", Algenib: "raspig", Orus: "bestämd", Achird: "vänlig", Zubenelgenubi: "ledig",
  Sulafat: "varm", Umbriel: "avslappnad", Puck: "pigg", Algieba: "mjuk", Sadachbia: "livlig", Fenrir: "ivrig",
  Enceladus: "luftig", Iapetus: "klar",
};

// Gemini Live speaks 24 kHz PCM. Playing it in a 24 kHz context avoids the browser's per-chunk
// linear interpolation to 48 kHz (a thin, metallic top end); the device resamples once instead.
function voiceContext() {
  try {
    return new AudioContext({ sampleRate: 24000, latencyHint: "interactive" });
  } catch {
    return new AudioContext({ latencyHint: "interactive" });
  }
}
type ServerSource = { titel: string; url: string };
type Role = "user" | "assistant";
type Phase = "listening" | "thinking" | "speaking" | "connecting";
type LiveEvent =
  | { event: "ready" | "interrupted" | "generation_complete" | "user_speech" }
  | { event: "reconnecting" | "resumed" }
  | { event: "search"; running: boolean; step?: string; elapsed_ms?: number; quiet_ms?: number }
  | { event: "turn_complete"; tool_pending?: boolean }
  | { event: "error"; text: string }
  | { event: "hermes_review" | "hermes_approval"; id: string; text: string }
  | { event: "hermes_clear" }
  | { event: "router_result"; text: string; sources?: ServerSource[] }
  | { event: "sources"; items: Source[] }
  | { event: "hermes_status"; text: string; id: string | null }
  | { event: "transcript"; role: Role; text: string; finished: boolean }
  | { event: "activity"; tool: string; phase: "start" | "end"; status?: string; control?: boolean };

type CallEvents = {
  phase: (phase: Phase) => void;
  // Before the call is ready: "permission" only while the browser really asks about the microphone.
  starting?: (stage: "permission" | "connecting") => void;
  level: (level: number) => void;
  transcript: (role: Role, text: string, finished: boolean) => void;
  boundary: (interrupted: boolean, cut?: boolean) => void;  // cut: words of the answer were never heard.
  // The whole answer has been made and played. Gemini may take a moment more to end the turn.
  heard?: () => void;
  closed: (error: string, gestureRequired?: boolean) => void;
  // The phone took the microphone or the sound (notification centre, a phone call): the user has not ended the call.
  broken?: () => void;
  greetingStarted: () => void;
  review: (prompt: { id: string; text: string } | null) => void;
  approval: (prompt: { id: string; text: string } | null) => void;
  status: (text: string, id: string | null) => void;
  result: (text: string, sources: Source[]) => void;
  // Where the latest answer comes from.
  sources?: (items: Source[]) => void;
  activity?: (tool: string, phase: "start" | "end", status?: string, control?: boolean) => void;
  search?: (status: object) => void;  // What the long search is doing right now.
};

const stall = "Gemini Live-anslutningen stängdes. Du kan starta om eller välja lokalt röstläge.";
// Waits before each new attempt; the server notices a dead connection within about 40 seconds.
const REDIAL_DELAYS = [1000, 3000, 8000, 15000, 25000];
// About 0.5 s of 16 kHz PCM16 microphone audio (25 frames of 20 ms).
const MAX_QUEUED_MICROPHONE = 16000;
const MAX_STALL_MS = 5000;
// "Tänker" starts when your voice goes quiet. A cough or a tap sounds the same but gets no answer: without any sign
// from Gemini the call listens again. Recognized words and tools may take longer.
const NO_WORDS_MS = 4000;
const NO_ANSWER_MS = 20000;
// iOS can mute the microphone or stop the sound for a moment. After this long it does not come back by itself.
const INTERRUPTED_MS = 2500;
// The end of the last word. Less than this is never missed.
const UNHEARD_SECONDS = 0.4;
// A call that is taken up again can meet the old one while the server closes it.
const OLD_CALL_TRIES = 12;

// Gemini sends a whole answer within seconds, so most of it plays after generation is complete. Then
// only the browser can stop playback, and it does so for real words: not a lone filler or noise
// transcribed as a sound, and not JARVIS' own voice heard back through the microphone (echo).
const FILLERS = new Set(["hm", "hmm", "mm", "mhm", "eh", "öh", "äh", "ah", "oh", "uh", "um", "ja", "aa"]);

function words(text: string) {
  return text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim().split(" ").filter(Boolean);
}

export function bargesIn(heard: string, spoken: string) {
  const said = words(heard).filter((word) => !FILLERS.has(word));
  const letters = said.join("").length;
  if (!said.length || (said.length < 2 && letters < 4)) return false;
  // Echo: the heard words appear, in order, in what JARVIS is saying in this answer.
  const own = ` ${words(spoken).join(" ")} `;
  return !own.includes(` ${said.join(" ")} `);
}

function measure(name: string, start: number, end = performance.now()) {
  if (end >= start) performance.measure(`jarvis: live ${name}`, { start, end });
}

// Whether the browser will ask the user about the microphone. "unknown" where it cannot tell.
export async function microphonePermission(): Promise<PermissionState | "unknown"> {
  try {
    const status = await navigator.permissions.query({ name: "microphone" as PermissionName });
    return status.state;
  } catch {
    return "unknown";
  }
}

export class LiveCall {
  private context = voiceContext();
  private analyser = this.context.createAnalyser();
  private request = new AbortController();
  private socket?: WebSocket;
  private stream?: MediaStream;
  private microphone?: AudioWorkletNode;
  private meter?: number;
  private timer?: number;
  private closed = false;
  private ready = false;
  private reconnecting = false;
  // Received speech waits here and is scheduled about a second ahead (see playback.ts).
  private output = new Playback(this.context, this.analyser, {
    firstScheduled: (start) => this.firstScheduled(start),
    firstRendered: () => {
      if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ event: "audio_rendered" }));
    },
    gap: (seconds) => {
      const end = performance.now();
      measure("playback gap", end - seconds * 1000, end);
    },
    idle: () => {
      this.events.level(0);
      if (this.generationComplete) this.events.heard?.();
      if (this.complete) this.resetResponse();
      else this.changePhase("thinking");
    },
  });
  private overflowReported = false;
  // What the user said and what JARVIS said during the current answer, for the barge-in decision.
  private heardDuringAnswer = "";
  // When the microphone last carried a voice other than JARVIS' own echo during the answer.
  private voiceDuringAnswer?: number;
  private spokenInAnswer = "";
  private firstAudio?: { scheduled: number; speech: number };
  private heardAudio = false;
  private complete = false;
  private generationComplete = false;
  private lastVoice?: number;
  private speechStarted?: number;
  private interruptStarted?: number;
  private ended?: number;
  private phase: Phase = "listening";
  private voice: LiveVoice = "Charon";
  private redials = 0;
  private redialing = false;
  private backlogSince?: number;
  private returning = false;  // The user comes back to a call that was cut off.
  private capturing?: Promise<boolean>;
  private answerTimer?: number;
  private wordsHeard = false;
  private interruptedTimer?: number;
  cut = false;  // Set when the call stops: words of the last answer were never heard.
  private opened: string[] = [];  // Notices opened during the call, for JARVIS to tell.

  constructor(private events: CallEvents) {
    // The operating system can suspend audio mid-call (for example when a Bluetooth headset switches
    // to its call mode). Waiting speech then stays queued; resume and continue where it stopped.
    this.context.onstatechange = () => {
      if (this.closed) return;
      if (this.context.state === "running") this.output.pump();
      else if (this.ready && this.context.state !== "closed") {
        void this.context.resume().catch(() => {});
        this.watchInterruption(() => this.context.state !== "running");
      }
    };
  }

  async start(voice: LiveVoice, greet: boolean, automatic: boolean, notice?: string, returning = false) {
    const signal = this.request.signal;
    this.voice = voice;
    this.returning = returning;
    // JARVIS speaks first, or goes on in the same call: the microphone is needed at once.
    const captureFirst = greet || returning;
    try {
      // Sound is unlocked first, synchronously, while a tap still counts as the user's gesture (iPhone).
      let startCapture: (captured: Promise<boolean>) => void = () => {};
      const capturing = new Promise<boolean>((resolve) => { startCapture = (captured) => void captured.then(resolve); });
      const unlocking = this.unlock(automatic, captureFirst ? capturing : undefined);
      const permission = await microphonePermission();
      // A greeting needs the microphone anyway, so it starts at once, alongside unlocking sound.
      if (captureFirst) this.capturing = capturing;
      startCapture(captureFirst ? this.capture(permission) : Promise.resolve(false));
      let unlocked = await unlocking;
      if (signal.aborted) return;
      if (!unlocked && automatic && captureFirst && await capturing) {
        // iPhone and iPad: Safari blocks sound until a tap, but allows it for a page that is
        // capturing the microphone, so the greeting can start without a tap (Siri shortcut or
        // Home Screen app).
        unlocked = await this.unlock(false);
      }
      if (signal.aborted) return;
      if (!unlocked) {
        this.fail("Tryck på Starta samtal för att börja.", true);
        return;
      }
      // With the permission already given, connect while the microphone starts. Otherwise wait for
      // the user's answer, so JARVIS never greets while the question is still on screen.
      if (captureFirst && permission !== "granted" && !await capturing) return;
      const connecting = this.connect(greet, notice);
      if (captureFirst && !await capturing) return;
      await connecting;
    } catch (cause) {
      this.fail(cause instanceof Error ? cause.message : stall);
    }
  }

  private async ticket(choice: object): Promise<string> {
    const signal = this.request.signal;
    for (let attempt = 1; ; attempt++) {
      try {
        const response = await api("/live/ticket", { ...jsonBody(choice), signal });
        return (await response.json()).ticket;
      } catch (error) {
        if (!this.returning || !(error instanceof ApiError) || error.status !== 409 || attempt >= OLD_CALL_TRIES) throw error;
        await new Promise((done) => window.setTimeout(done, 1000));
        signal.throwIfAborted();
      }
    }
  }

  private async connect(greet: boolean, notice?: string) {
    const signal = this.request.signal;
    const voice = this.voice;
    {
      // activity asks the proxy for real tool start/end events, shown under the orb.
      // A notice id asks JARVIS to present that verified agent result first.
      const choice = greet
        ? { voice, greet, activity: true, ...(notice ? { notice } : {}) }
        : { voice, activity: true };
      const ticket = await this.ticket(choice);
      signal.throwIfAborted();
      const url = new URL("/api/live", location.href);
      url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(url, ["jarvis-live", ticket]);
      this.socket = socket;
      this.backlogSince = undefined;
      socket.binaryType = "arraybuffer";
      socket.onmessage = ({ data }) => {
        if (this.closed) return;
        try {
          if (data instanceof ArrayBuffer) this.play(data);
          else {
            const event = JSON.parse(data) as LiveEvent;
            if (event.event === "ready") {
              if (this.ready) return;
              this.ready = true;
              this.reconnecting = false;  // The server may have retried Gemini before the call started.
              clearTimeout(this.timer);
              if (this.redialing) {
                // Back after a lost connection: same microphone, no new greeting.
                this.redialing = false;
                this.redials = 0;
                this.reconnecting = false;
                this.changePhase("listening");
              } else if (greet) {
                this.events.greetingStarted();
                this.changePhase("thinking");
                this.expectAnswer(NO_ANSWER_MS);
              } else {
                void (this.capturing ?? this.capture()).then((captured) => {
                  if (captured && !this.closed) this.events.phase("listening");
                });
              }
              for (const id of this.opened.splice(0)) this.present(id);
            } else this.event(event);
          }
        } catch {
          this.fail("Gemini Live skickade ett ljudsvar som inte kunde spelas upp.");
        }
      };
      socket.onclose = () => this.lost(socket);
      socket.onerror = () => this.lost(socket);
      this.timer = window.setTimeout(() => this.lost(socket), 15000);
    }
  }

  // A dropped connection during a call (Wi-Fi to mobile data, a short outage) is dialled again with the
  // same microphone, so the page keeps its permission. Gemini starts a new session without a greeting.
  private lost(socket: WebSocket) {
    if (this.closed || socket !== this.socket) return;
    clearTimeout(this.timer);
    socket.onclose = socket.onerror = socket.onmessage = null;
    socket.close();
    if (!this.stream || this.redials >= REDIAL_DELAYS.length) {
      this.fail(stall);
      return;
    }
    const delay = REDIAL_DELAYS[this.redials++];
    this.ready = false;
    this.redialing = true;
    this.reconnecting = true;
    if (this.output.active || this.spokenInAnswer) this.events.boundary(true, this.unfinished());
    this.clearAudio();
    this.changePhase("connecting");
    void this.redial(delay);
  }

  private async redial(delay: number) {
    await new Promise((done) => window.setTimeout(done, delay));
    if (!navigator.onLine) {
      await new Promise<void>((done) => {
        const back = () => { window.removeEventListener("online", back); done(); };
        window.addEventListener("online", back);
        window.setTimeout(back, 30000);
      });
    }
    if (this.closed) return;
    try {
      await this.connect(false);
    } catch {
      if (this.socket) this.lost(this.socket);
      else this.fail(stall);
    }
  }

  // capturing: Safari allows sound once the microphone runs, so try again as soon as it does
  // instead of waiting out the whole timeout.
  private async unlock(automatic: boolean, capturing?: Promise<boolean>) {
    let timeout: number | undefined;
    try {
      await Promise.race([
        this.context.resume(),
        new Promise<void>((resolve) => { timeout = window.setTimeout(resolve, automatic ? 1000 : 2500); }),
        ...(capturing ? [capturing.then((captured) => captured ? this.context.resume() : new Promise<void>(() => {}))] : []),
      ]);
      return this.context.state === "running";
    } catch {
      return false;
    } finally {
      clearTimeout(timeout);
    }
  }

  private starting(stage: "permission" | "connecting") {
    if (!this.closed && !this.stream && (stage === "permission" || !this.ready)) this.events.starting?.(stage);
  }

  private async capture(permission?: PermissionState | "unknown") {
    let asking: number | undefined;
    try {
      // The audio module loads while the microphone starts.
      const module = this.context.audioWorklet.addModule("/live-microphone.js");
      module.catch(() => {});
      permission ??= await microphonePermission();
      // Only say that JARVIS waits for the user when the browser actually asks. Where the browser
      // cannot tell, a microphone that takes a while to open means the question is on screen.
      if (permission === "prompt") this.starting("permission");
      else if (permission === "unknown") asking = window.setTimeout(() => this.starting("permission"), 700);
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      window.clearTimeout(asking);
      try {
        await module;
        this.request.signal.throwIfAborted();
      } catch (error) {
        stream.getTracks().forEach((track) => track.stop());
        throw error;
      }
      this.starting("connecting");
      if (this.closed) {
        stream.getTracks().forEach((track) => track.stop());
        return false;
      }
      this.stream = stream;
      for (const track of stream.getAudioTracks()) {
        track.onended = () => this.breakOff();
        track.onmute = () => this.watchInterruption(() => track.muted);
      }
      // Input 1 is JARVIS' own playback: the module lowers what is only the echo of it (see live-microphone.js).
      this.microphone = new AudioWorkletNode(this.context, "live-microphone", { numberOfInputs: 2 });
      this.microphone.port.onmessage = ({ data }) => this.frame(data.audio, data.rms, data.echo);
      this.context.createMediaStreamSource(stream).connect(this.microphone, 0, 0);
      this.analyser.connect(this.microphone, 0, 1);
      const mute = this.context.createGain();
      mute.gain.value = 0;
      this.microphone.connect(mute).connect(this.context.destination);
      this.analyser.connect(this.context.destination);
      const samples = new Float32Array(this.analyser.fftSize);
      this.meter = window.setInterval(() => {
        if (this.firstAudio) {
          const timestamp = this.context.getOutputTimestamp();
          const { scheduled, speech } = this.firstAudio;
          if (timestamp.contextTime && timestamp.performanceTime && timestamp.contextTime >= scheduled) {
            measure("speech end to playback", speech,
              timestamp.performanceTime - (timestamp.contextTime - scheduled) * 1000);
            this.firstAudio = undefined;
          }
        }
        if (this.output.active) {
          this.analyser.getFloatTimeDomainData(samples);
          const rms = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
          this.events.level(Math.min(1, rms * 5));
        }
      }, 20);
      return true;
    } catch (error) {
      window.clearTimeout(asking);
      if (this.closed) return false;
      const permission = error instanceof DOMException && error.name === "NotAllowedError";
      this.fail("Mikrofonen kunde inte startas i Gemini Live.", permission);
      return false;
    }
  }

  // Back to listening when nothing answers, so the call never looks busy while nothing happens.
  private expectAnswer(wait: number) {
    window.clearTimeout(this.answerTimer);
    this.answerTimer = window.setTimeout(() => {
      if (this.closed || this.phase !== "thinking" || this.output.active || this.reconnecting) return;
      this.changePhase("listening");
    }, wait);
  }

  private watchInterruption(broken: () => boolean) {
    window.clearTimeout(this.interruptedTimer);
    this.interruptedTimer = window.setTimeout(() => {
      if (!this.closed && this.ready && broken()) this.breakOff();
    }, INTERRUPTED_MS);
  }

  private breakOff() {
    if (this.closed) return;
    if (!this.events.broken) return this.fail("Mikrofonen kopplades från.");
    this.stop();
    this.events.broken();
  }

  private changePhase(phase: Phase) {
    if (phase !== "thinking") window.clearTimeout(this.answerTimer);
    if (this.phase === phase) return;
    this.phase = phase;
    this.events.phase(phase);
  }

  private frame(audio: ArrayBuffer, rms: number, echo = false) {
    const socket = this.socket;
    if (!this.ready || this.reconnecting || this.closed || socket?.readyState !== WebSocket.OPEN) return;
    const now = performance.now();
    // While the network path changes (for example Wi-Fi, mobile data or the server's IPv6 dropping out),
    // frames cannot leave the device. Keep at most about half a second queued and drop newer frames, so
    // Gemini never hears delayed speech. A stall that lasts too long means the connection is gone:
    // dial again with the same microphone.
    if (socket.bufferedAmount > MAX_QUEUED_MICROPHONE) {
      this.backlogSince ??= now;
      if (now - this.backlogSince > MAX_STALL_MS) {
        this.backlogSince = undefined;
        this.lost(socket);
      }
      return;
    }
    if (this.backlogSince !== undefined) {
      this.backlogSince = undefined;
      socket.send(JSON.stringify({ event: "audio_backlog" }));
    }
    const playing = this.output.active;
    if (!playing) this.events.level(Math.min(1, rms * 6));
    // Gemini needs every echo-cancelled frame to detect speech. Local RMS
    // drives timing and display only, including while audio is playing.
    const voiced = rms > 0.012 && !echo;
    // The user's own voice while JARVIS speaks: louder than the predicted echo and not a faint rest.
    if (playing && !echo && rms > 0.004) this.voiceDuringAnswer = now;
    if (voiced) {
      if (playing && this.lastVoice === undefined) this.interruptStarted = now;
      this.speechStarted ??= now;
      this.lastVoice = now;
      if (!playing) this.changePhase("listening");
    } else if (this.lastVoice !== undefined && now - this.lastVoice >= 360) {
      this.ended = this.lastVoice;
      this.lastVoice = undefined;
      if (!playing) {
        this.changePhase("thinking");
        this.expectAnswer(this.wordsHeard ? NO_ANSWER_MS : NO_WORDS_MS);
      }
    }
    socket.send(audio);
  }

  private play(data: ArrayBuffer) {
    if (!data.byteLength) return;
    if (!this.heardAudio) {
      this.complete = false;
      this.generationComplete = false;
      this.heardAudio = true;
    }
    if (!this.output.push(data) && !this.overflowReported) {
      // Far beyond any spoken answer: the rest of this answer is dropped, the call goes on.
      this.overflowReported = true;
      if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ event: "audio_overflow" }));
    }
    this.changePhase("speaking");
  }

  private firstScheduled(start: number) {
    const speech = this.ended ?? this.lastVoice;
    if (speech === undefined) return;
    measure("speech end to first audio", speech);
    this.firstAudio = { scheduled: start, speech };
    if (this.speechStarted !== undefined) measure("user turn duration", this.speechStarted, speech);
  }

  private event(event: LiveEvent) {
    if (event.event === "error") this.fail(event.text);
    if (event.event === "reconnecting" || event.event === "resumed") {
      this.reconnecting = event.event === "reconnecting";
      if (this.reconnecting && !this.ready && this.socket) {
        // The server is already trying Gemini again before the call started: wait for it, not redial.
        const socket = this.socket;
        clearTimeout(this.timer);
        this.timer = window.setTimeout(() => this.lost(socket), 45000);
      }
      this.lastVoice = this.speechStarted = this.interruptStarted = undefined;
      if (!this.output.active) this.changePhase(this.reconnecting ? "connecting" : "listening");
      return;
    }
    if (event.event === "hermes_review") this.events.review(event);
    if (event.event === "hermes_approval") this.events.approval(event);
    if (event.event === "hermes_status") this.events.status(event.text, event.id);
    if (event.event === "hermes_clear") {
      this.events.review(null);
      this.events.approval(null);
    }
    if (event.event === "router_result")
      this.events.result(event.text, (event.sources ?? []).map(({ titel, url }) => ({ title: titel, url })));
    if (event.event === "sources") this.events.sources?.(event.items);
    if (event.event === "search") this.events.search?.(event);
    if (event.event === "activity") {
      this.events.activity?.(event.tool, event.phase, event.status, event.control);
      // A running tool may take its time; its answer should come soon after it.
      window.clearTimeout(this.answerTimer);
      if (event.phase === "end") {
        // The search is over and JARVIS is about to tell the answer: that is not listening.
        if (event.tool === "leta_vidare" && event.status !== "avbruten" && !this.output.active && this.lastVoice === undefined && !this.reconnecting)
          this.changePhase("thinking");
        this.expectAnswer(NO_ANSWER_MS);
      }
    }
    if (event.event === "user_speech" || event.event === "transcript" && event.role === "user") {
      this.wordsHeard = true;
      if (this.phase === "thinking") this.expectAnswer(NO_ANSWER_MS);
    }
    if (event.event === "transcript") this.events.transcript(event.role, event.text, event.finished);
    if (event.event === "transcript" && event.role === "assistant") this.spokenInAnswer += ` ${event.text}`;
    // Generation finishes long before its queued audio has played. While that tail plays, Gemini no
    // longer interrupts; the user's transcribed words decide (see bargesIn).
    let recognizedSpeech = false;
    if (event.event === "transcript" && event.role === "user" && this.generationComplete && this.output.active) {
      this.heardDuringAnswer += ` ${event.text}`;
      // A transcript alone is not enough: the microphone must also have carried a voice that is not the
      // echo of JARVIS. A misheard faint rest of JARVIS' own voice then never stops the answer.
      const voiced = this.voiceDuringAnswer !== undefined && performance.now() - this.voiceDuringAnswer < 2000;
      recognizedSpeech = voiced && bargesIn(this.heardDuringAnswer, this.spokenInAnswer);
    }
    if (event.event === "interrupted" || recognizedSpeech) {
      const cut = this.unfinished();
      if (this.output.active && this.socket?.readyState === WebSocket.OPEN)
        this.socket.send(JSON.stringify({ event: "audio_interrupted" }));
      this.clearAudio();
      if (this.interruptStarted !== undefined) measure("interruption", this.interruptStarted);
      this.interruptStarted = undefined;
      this.events.boundary(true, cut);
      this.heardDuringAnswer = this.spokenInAnswer = "";
      this.complete = false;
      this.ended = undefined;
      this.changePhase("listening");
    }
    if (event.event === "generation_complete") {
      this.generationComplete = true;
      if (this.heardAudio && !this.output.active) this.events.heard?.();
    }
    if (event.event === "turn_complete") {
      if (event.tool_pending) {
        if (!this.output.active && this.lastVoice === undefined) this.changePhase("thinking");
        this.expectAnswer(NO_ANSWER_MS);
        return;
      }
      this.events.boundary(false);
      this.complete = true;
      this.generationComplete = true;
      if (!this.output.active) this.resetResponse();
    }
  }

  private resetResponse() {
    if (this.heardAudio && this.socket?.readyState === WebSocket.OPEN)
      this.socket.send(JSON.stringify({ event: "audio_completed" }));
    if (this.ended !== undefined) measure("speech end to listening", this.ended);
    this.ended = undefined;
    this.speechStarted = undefined;
    this.interruptStarted = undefined;
    this.wordsHeard = false;
    this.heardAudio = false;
    this.overflowReported = false;
    this.heardDuringAnswer = this.spokenInAnswer = "";
    this.voiceDuringAnswer = undefined;
    this.output.newResponse();
    this.generationComplete = false;
    this.changePhase(this.reconnecting ? "connecting" : "listening");
  }

  // Whether words of the answer are missing. All of it may be generated while much is still to be played, and a whole
  // sentence before a tool call is not an answer that was cut off.
  private unfinished() {
    if (this.output.buffered > UNHEARD_SECONDS) return true;
    return !!this.spokenInAnswer.trim() && !this.generationComplete && !/[.!?…]["”)]?\s*$/.test(this.spokenInAnswer);
  }

  private clearAudio() {
    this.output.clear();
    this.events.level(0);
    this.firstAudio = undefined;
    this.heardAudio = false;
    this.overflowReported = false;
  }

  private fail(message: string, gestureRequired = false) {
    if (this.closed) return;
    this.stop();
    this.events.closed(message, gestureRequired);
  }

  // Returns whether the answer was sent.
  decide(action: "review" | "approval" | "cancel", id: string, choice: "once" | "deny") {
    if (this.socket?.readyState !== WebSocket.OPEN) return false;
    this.socket.send(JSON.stringify({ action, id, choice }));
    return true;
  }

  // An opened notice: JARVIS tells it in this call, as soon as nobody is talking.
  present(id: string) {
    if (this.ready && this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ event: "notice", id }));
    else this.opened.push(id);
  }

  // The user pressed Avsluta. Every other way a call stops is an interruption, and the server then keeps the
  // conversation so that the next call can go on where it was.
  hangUp() {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ event: "ended" }));
    this.stop();
  }

  stop() {
    if (this.closed) return;
    this.closed = true;
    this.request.abort();
    clearTimeout(this.timer);
    clearTimeout(this.answerTimer);
    clearTimeout(this.interruptedTimer);
    clearInterval(this.meter);
    this.microphone?.port.close();
    this.microphone?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    this.cut = this.unfinished();
    this.clearAudio();
    this.output.dispose();
    this.socket?.close();
    void this.context.close().catch(() => {});
  }
}
