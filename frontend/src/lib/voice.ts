// Vesta's voice in the app (E10.10, E10.12, E10.49, B-82). HA turns her line into sound; the
// app plays it. A browser only plays sound after a tap, so a tap on the Orb (or Ask) unlocks it.
// She speaks aloud only on a device with a microphone – where you can talk back – and only after
// "Vesta hardop op dit apparaat" (B-535); otherwise you read her words.
import { canListen } from "./listen";

const KEY = "housemind.voice";
// A very short silent sound, played during the first tap so later lines may play.
export const SILENT =
  "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQAAAAA=";

let player: HTMLAudioElement | null = null;
// A second player whose sound goes through an analyser, so Vesta moves with her voice, like
// the meter while she listens (wish of the administrator). Only for sound from this page's
// own address: other sound would be silenced by the browser, so it plays the plain way.
let routed: HTMLAudioElement | null = null;
let analyser: AnalyserNode | null = null;
let samples: Uint8Array<ArrayBuffer> | null = null;
let current: HTMLAudioElement | null = null;
let talking = false;
let finished: (() => void) | null = null; // ends the line she is saying now
const BEGIN_MS = 12000; // no sound within this: she is not going to speak
const HALFWAY_MS = 6000; // it stopped halfway this long: the rest does not come

/** Whether someone switched Vesta's voice on for this device (her words always show as
 * text). Off until someone chose it (E10.49). */
export function voiceWanted(storage: Pick<Storage, "getItem"> | null): boolean {
  try {
    return storage?.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

/** Aloud here: switched on, and a microphone, so you can answer her (E10.49). */
function allowed(): boolean {
  return voiceWanted(store()) && canListen();
}

export function setVoiceWanted(storage: Pick<Storage, "setItem"> | null, on: boolean): void {
  try {
    storage?.setItem(KEY, on ? "on" : "off");
  } catch {
    // private window or blocked storage: it stays on for this visit
  }
}

function store(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** Called inside the tap itself: from now on this page may play her voice. */
export function unlockVoice(): void {
  if (player || typeof Audio === "undefined" || !allowed()) return;
  player = new Audio();
  player.src = SILENT;
  player.play().catch(() => undefined);
  try {
    const Context = window.AudioContext;
    if (!Context) return;
    routed = new Audio();
    routed.src = SILENT;
    routed.play().catch(() => undefined);
    const context = new Context();
    const source = context.createMediaElementSource(routed);
    analyser = context.createAnalyser();
    analyser.fftSize = 256;
    samples = new Uint8Array(new ArrayBuffer(analyser.fftSize));
    source.connect(analyser);
    analyser.connect(context.destination);
    context.resume().catch(() => undefined);
  } catch {
    routed = null;
    analyser = null;
  }
}

let talk: AudioContext | null = null;
let live: (() => number) | null = null; // how loud she is in a conversation (E10.52)

/** Where her voice in a conversation plays (E10.52). Called inside the tap that begins it: only
 * then a browser lets it sound. Null where that is not possible. */
export function talkContext(): AudioContext | null {
  try {
    talk ??= new AudioContext();
    talk.resume().catch(() => undefined);
    return talk;
  } catch {
    return null;
  }
}

export function liveVoice(level: (() => number) | null): void {
  live = level;
}

/** How loud her voice is now, 0 – 1, for the Orb to move with. Measured when the sound
 * comes through the analyser; otherwise a calm, voice-like wave while she speaks. */
export function voiceLevel(at: number): number {
  if (live) return live();
  if (!talking) return 0;
  if (current !== null && current === routed && analyser && samples) {
    analyser.getByteTimeDomainData(samples);
    let sum = 0;
    for (const sample of samples) sum += ((sample - 128) / 128) ** 2;
    return Math.min(1, Math.sqrt(sum / samples.length) * 4);
  }
  return speechWave(at);
}

/** A wave that moves like speech: syllables on a slower phrase. */
export function speechWave(at: number): number {
  const syllables = 0.5 + 0.5 * Math.sin(at / 95);
  const phrase = 0.6 + 0.4 * Math.sin(at / 410);
  return Math.max(0, Math.min(1, 0.15 + 0.7 * syllables * phrase));
}

function sameOrigin(url: string): boolean {
  try {
    return typeof location !== "undefined" && new URL(url, location.href).origin === location.origin;
  } catch {
    return false;
  }
}

/** Play one line; ``speaking`` follows it, for the Orb. Without a tap first, or with the voice
 * off on this device, nothing plays – the words are on the screen anyway. ``over`` comes exactly
 * once, when she is done: whether she could be heard. Only then may the microphone open
 * (B-613): her voice may take seconds to begin, and she must not listen to herself. */
export function playVoice(
  url: string | null, speaking: (on: boolean) => void, byItself = false, over: (heard: boolean) => void = () => undefined,
): void {
  // By herself she only speaks on a phone where HouseMind is open and in view (E10.10).
  const away = byItself && typeof document !== "undefined" && document.visibilityState !== "visible";
  if (!url || !player || !allowed() || away) return over(false);
  finished?.(); // a line she was still saying ends here
  const element = routed && sameOrigin(url) ? routed : player;
  let heard = false;
  let silence: ReturnType<typeof setTimeout> | undefined;
  const done = () => {
    if (finished !== done) return;
    finished = null;
    clearTimeout(silence);
    talking = false;
    speaking(false);
    over(heard);
  };
  // No sound at all, or it stopped halfway and nothing came any more: she is done.
  const waitFor = (ms: number) => {
    clearTimeout(silence);
    silence = setTimeout(() => {
      element.pause();
      done();
    }, ms);
  };
  finished = done;
  current = element;
  element.onplaying = () => {
    if (finished !== done) return;
    clearTimeout(silence);
    heard = talking = true;
    speaking(true);
  };
  element.onwaiting = () => finished === done && heard && waitFor(HALFWAY_MS);
  element.onended = element.onerror = element.onpause = done;
  element.src = url;
  waitFor(BEGIN_MS);
  element.play().catch(done);
}

/** Stop the line she is saying now. */
export function hushVoice(): void {
  player?.pause();
  routed?.pause();
}

/** Whether her voice is on for this device. */
export function aloud(): boolean {
  return allowed();
}

/** The speaker button in her window (E10.20): her voice off or on for this device; off also
 * stops what she is saying now. The same setting as in My preferences. */
export function setAloud(on: boolean): void {
  setVoiceWanted(store(), on);
  if (!on) hushVoice();
}
