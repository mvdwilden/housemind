// A flowing conversation with Vesta (E10.52, chapter 170): the microphone stays open and she
// talks at the same time. The sound of who speaks goes to HouseMind only while somebody speaks,
// and what she says comes back in pieces that are played one after the other. HouseMind talks
// with Google; this page knows neither the key nor Google's address.
import { loudness, to16k } from "./listen";

export const RATE = 24000; // of her voice, 16 bits, one channel
const QUIETEST = 0.005; // how loud somebody is at least, in a quiet room and from a distance
const LOUDEST = 0.06; // … and in a noisy one: louder than this always counts
const ABOVE = 1.6; // times louder than the loudest of the room itself
const FADES = 0.985; // a softer room is learned in a few seconds
const GONE = 0.96; // … and one where it became quiet, such as after her own voice, in about one
const OVER_HER = 0.012; // while she talks herself: at least this loud
const SURE_MS = 220; // … and this long, so a cough does not cut her short
const LEARN_MS = 400; // how loud she comes back herself is learned while she begins
const TAIL_MS = 350; // of the sound after the last word; then silence goes, not the television
const HANG_MS = 1400; // this quiet after speaking: Google knows the sentence is over
const NOISE_MS = 12000; // nobody speaks this long without a breath: it is the room itself
const BEFORE_MS = 500; // of the sound before somebody spoke, so the first word is whole
const AHEAD_S = 0.12; // a little sound ready before she begins
const GAP_MS = 250; // a pause this short between two pieces is not the end
const BUSY_MS = 30000; // she thinks at most this long before silence counts again

/** ``tail``: the sentence goes on for all we know, but nobody is heard now. */
export type Heard = "shut" | "opens" | "open" | "tail" | "closes";

/** Whose turn it is: yours, or hers while she looks it up and while she talks. */
export type Turn = "yours" | "thinks" | "hers";

/** Whether somebody speaks now: louder than the room, and in her turn clearly louder than what
 * is heard then – her own voice coming back, a television (B-634). Pure steps, to be tested. */
export class Gate {
  open = false;
  private room = QUIETEST / ABOVE; // the loudest of the room itself, lately
  private hers = 0; // the same in her turn, with her own voice in it
  private turn: Turn = "yours";
  private learnsFrom = 0;
  private loudSince: number | null = null;
  private lastLoud = 0;
  private openSince = 0;

  /** The loudness from which it counts as speaking. */
  limit(): number {
    const room = Math.min(LOUDEST, Math.max(QUIETEST, this.room * ABOVE));
    return this.turn === "yours" ? room : Math.max(OVER_HER, room, this.hers * ABOVE);
  }

  hear(level: number, at: number, turn: Turn): Heard {
    const before = this.turn;
    this.turn = turn;
    if (turn !== before && turn === "yours") {
      this.room = Math.max(this.room, this.hers * 0.8);
      this.hers = 0;
    } else if (turn !== before) {
      this.learnsFrom = at;
      this.loudSince = null;
      if (before === "yours" && this.open) {
        // Google heard that your sentence was over. What is still there is the room, or a
        // television, and must not cut her short.
        this.open = false;
        return "closes";
      }
    }
    const loud = level > this.limit();
    if (this.open) {
      if (loud) this.lastLoud = at;
      if (at - this.openSince > NOISE_MS) this.room = lately(this.room, level);
      const quiet = at - this.lastLoud;
      if (quiet <= HANG_MS) return quiet > TAIL_MS ? "tail" : "open";
      this.open = false;
      this.loudSince = null;
      return "closes";
    }
    const learns = turn !== "yours" && at - this.learnsFrom < LEARN_MS;
    if (loud && !learns) {
      this.loudSince ??= at;
      if (turn === "yours" || at - this.loudSince >= SURE_MS) {
        this.open = true;
        this.openSince = this.lastLoud = at;
        return "opens";
      }
      return "shut";
    }
    this.loudSince = null;
    if (turn === "yours") this.room = lately(this.room, level);
    else this.hers = learns ? Math.max(level, this.hers * FADES) : lately(this.hers, level);
    return "shut";
  }
}

/** The loudest of the last seconds: up at once, down slowly, and faster where it became quiet. */
function lately(was: number, level: number): number {
  if (level > was) return was + (level - was) * 0.5;
  return was * (level < was / 4 ? GONE : FADES);
}

/** The last half second before somebody spoke: it goes along, so no word loses its beginning. */
export class Before {
  private pieces: { pcm: ArrayBuffer; ms: number }[] = [];
  keep(pcm: ArrayBuffer, ms: number): void {
    this.pieces.push({ pcm, ms });
    while (this.pieces.length > 1 && this.pieces.reduce((sum, p) => sum + p.ms, 0) - this.pieces[0].ms >= BEFORE_MS) this.pieces.shift();
  }
  take(): ArrayBuffer[] {
    const all = this.pieces.map((p) => p.pcm);
    this.pieces = [];
    return all;
  }
}

/** 16-bit sound as the browser plays it. */
export function floats(pcm: ArrayBuffer): Float32Array<ArrayBuffer> {
  const from = new Int16Array(pcm, 0, Math.floor(pcm.byteLength / 2));
  const out = new Float32Array(from.length);
  for (let i = 0; i < from.length; i++) out[i] = from[i] / 0x8000;
  return out;
}

/** Her voice as it comes, one piece after the other. */
class Player {
  speaking = false;
  private gain: GainNode;
  private analyser: AnalyserNode;
  private samples: Uint8Array<ArrayBuffer>;
  private playing = new Set<AudioBufferSourceNode>();
  private next = 0;
  private ending: ReturnType<typeof setTimeout> | undefined;

  constructor(
    private context: AudioContext,
    private changed: (speaking: boolean) => void,
  ) {
    this.gain = context.createGain();
    this.analyser = context.createAnalyser();
    this.analyser.fftSize = 256;
    this.samples = new Uint8Array(new ArrayBuffer(this.analyser.fftSize));
    this.gain.connect(this.analyser);
    this.analyser.connect(context.destination);
  }

  play(pcm: ArrayBuffer): void {
    const sound = floats(pcm);
    if (!sound.length) return;
    const buffer = this.context.createBuffer(1, sound.length, RATE);
    buffer.copyToChannel(sound, 0);
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.gain);
    const now = this.context.currentTime;
    if (this.next < now) this.next = now + AHEAD_S;
    source.start(this.next);
    this.next += buffer.duration;
    this.playing.add(source);
    source.onended = () => {
      this.playing.delete(source);
      if (!this.playing.size) this.ending = setTimeout(() => this.say(false), GAP_MS);
    };
    clearTimeout(this.ending);
    this.say(true);
  }

  private say(on: boolean): void {
    if (on === this.speaking) return;
    this.speaking = on;
    this.changed(on);
  }

  /** Stop at once; what still waited is not played. */
  hush(): void {
    clearTimeout(this.ending);
    for (const source of this.playing) {
      source.onended = null;
      source.stop();
    }
    this.playing.clear();
    this.next = 0;
    this.soften(false);
    this.say(false);
  }

  /** Somebody speaks through her: softer, until it is clear that it is meant for her. */
  soften(on: boolean): void {
    this.gain.gain.setTargetAtTime(on ? 0.2 : 1, this.context.currentTime, 0.04);
  }

  level(): number {
    if (!this.speaking) return 0;
    this.analyser.getByteTimeDomainData(this.samples);
    let sum = 0;
    for (const sample of this.samples) sum += ((sample - 128) / 128) ** 2;
    return Math.min(1, Math.sqrt(sum / this.samples.length) * 4);
  }

  close(): void {
    this.hush();
    this.gain.disconnect();
    this.analyser.disconnect();
  }
}

/** What a conversation needs of the page around it. */
export interface Around {
  send: (pcm: ArrayBuffer) => void; // somebody speaks
  quiet: () => void; // nobody speaks any more
  level: (level: number) => void; // how loud, for the meter
  speaking: (on: boolean) => void; // her voice
  silence: () => void; // nobody said anything for a while: it is over
}

/** One conversation on this screen: the microphone and her voice, both at once. */
export class LiveTalk {
  private player: Player;
  private gate = new Gate();
  private before = new Before();
  private closed = false;
  private busySince: number | null = null;
  private last = performance.now(); // when somebody last spoke, she or you
  private stopMic: () => void = () => undefined;
  private timer: ReturnType<typeof setInterval>;

  constructor(
    context: AudioContext,
    private around: Around,
    silenceMs: number,
  ) {
    this.player = new Player(context, (on) => {
      this.last = performance.now();
      this.around.speaking(on);
    });
    this.timer = setInterval(() => {
      const now = performance.now();
      const busy = this.busySince !== null && now - this.busySince < BUSY_MS;
      if (busy || this.player.speaking || this.gate.open) this.last = now;
      else if (now - this.last > silenceMs) this.around.silence();
    }, 250);
  }

  /** Open the microphone; asks permission the first time, and throws when it is not allowed. */
  async listen(): Promise<void> {
    const stream = await navigator.mediaDevices.getUserMedia({
      // Not made louder by the browser: that turns a soft television into somebody who speaks.
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false },
    });
    const stopTracks = () => stream.getTracks().forEach((track) => track.stop());
    if (this.closed) return stopTracks();
    this.stopMic = stopTracks; // whatever goes wrong below, it does not stay open
    const context = new AudioContext();
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(2048, 1, 1);
    processor.onaudioprocess = (event) => this.hear(event.inputBuffer.getChannelData(0), context.sampleRate);
    source.connect(processor);
    processor.connect(context.destination);
    this.last = performance.now();
    this.stopMic = () => {
      processor.onaudioprocess = null;
      processor.disconnect();
      source.disconnect();
      stopTracks();
      void context.close();
    };
  }

  private hear(input: Float32Array, rate: number): void {
    const pcm = to16k(input, rate).buffer as ArrayBuffer;
    const level = loudness(input);
    const turn = this.player.speaking ? "hers" : this.busySince !== null ? "thinks" : "yours";
    const heard = this.gate.hear(level, performance.now(), turn);
    this.around.level(this.player.speaking && !this.gate.open ? 0 : level);
    if (heard === "shut") {
      this.before.keep(pcm, (input.length / rate) * 1000);
      return;
    }
    if (heard === "opens") {
      if (this.player.speaking) this.player.soften(true);
      for (const piece of this.before.take()) this.around.send(piece);
    }
    this.around.send(heard === "tail" || heard === "closes" ? new ArrayBuffer(pcm.byteLength) : pcm);
    if (heard === "closes") {
      this.player.soften(false);
      this.around.quiet();
    }
  }

  play(pcm: ArrayBuffer): void {
    this.player.play(pcm);
  }

  hush(): void {
    this.player.hush();
  }

  /** She looks something up: that silence is hers, not yours. */
  thinking(on: boolean): void {
    this.busySince = on ? performance.now() : null;
    if (!on) this.last = performance.now();
  }

  get speaking(): boolean {
    return this.player.speaking;
  }

  voice(): number {
    return this.player.level();
  }

  /** Over: the microphone shuts at once. ``finish``: she still says what she was saying. */
  async close(finish = false): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    clearInterval(this.timer);
    this.stopMic();
    this.around.level(0);
    if (finish) while (this.player.speaking) await new Promise((resolve) => setTimeout(resolve, 100));
    this.player.close();
  }
}
