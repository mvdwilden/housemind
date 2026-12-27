// The Vesta window (E10.15, E10.16, B-85): one conversation, the same on every level – after a
// tap on her, the microphone button or a typed question. Pure steps, so they can be tested.

import type { Browser, MicProblem } from "./michelp";

export type VestaPhase = "thinking" | "speaking" | "listening" | "hearing" | "idle";
export interface VestaTurn {
  who: "vesta" | "you";
  text: string;
  more?: VestaMore; // Lees meer: the part of the manual or the Help question (E10.26)
  ai?: boolean; // the answer came via the AI (E10.27)
  partial?: boolean; // an AI's answer as it is written; her answer replaces it (E10.19)
}

/** Where Lees meer goes: a part of the manual in the app, or a Help question. */
export interface VestaMore {
  kind: "manual" | "help";
  id: string;
  title: string;
}
export interface VestaWindow {
  open: boolean;
  phase: VestaPhase;
  turns: VestaTurn[];
  level: number; // how loud you speak now (0–1), for the meter
  listenStart: number; // when the microphone opened (ms)
  noMic: boolean; // the microphone did not work on this device
  micHelp: { problem: MicProblem; browser: Browser } | null; // why not, and how to fix it
  confirm: string | null; // she asks yes or no (a house rule): the buttons are in the window
  typed: boolean; // the conversation is typed: there is more time to read and type
  ask: VestaAsk | null; // a question that waits for an answer, with its own buttons (E10.28)
  offer: VestaOffer | null; // "Zal ik het voor je openen?": a part of a screen (E10.25)
  choices: VestaChoice[] | null; // her choices after a tap without an AI, or the AI's own (E10.18)
  area: string | null; // the room it is about: her window shows it; null: the house (E10.56)
  undo: number[] | null; // what happened after your yes, for Ongedaan maken (E10.56)
  live: boolean; // you talk freely with her: the microphone stays open (E10.52)
}

/** One of her choices: after a tap without an AI ("tap"), or the AI asking back ("ai"). */
export interface VestaChoice {
  id: string;
  text: string;
  kind: "tap" | "ai";
}

/** Where a setting is: Mijn voorkeuren or Huisinstellingen, and the part of that screen. */
export interface VestaOffer {
  sheet: string;
  section: string;
}

/** A question Vesta asks: a proposal, a task, or (administrators) an automation – by herself, or
 * after a tap (E10.18, E10.28). A proposal also has Waarom? ("why"). */
export interface VestaAsk {
  key: string;
  kind:
    | "proposal"
    | "automation"
    | "restore"
    | "vacation"
    | "task"
    | "knowledge"
    | "unusual" // something unusual: Ja, zet uit / Nee, laat aan (E12.15)
    | "rule_suggest"; // a house rule the AI suggests: Ja / Nee (E12.16)
  text: string;
  actions: string[];
  words?: Record<string, string>; // the word on a button that depends on the device (E10.56)
  softer?: string; // the milder answer: softer_light, softer_close or softer_open
  area?: string | null; // the room it is about
  proposal: number | null;
  notification: number;
  follow: boolean; // the next one after an answer: it may come in the open window (E10.30)
}

export const CLOSED: VestaWindow = {
  open: false, phase: "idle", turns: [], level: 0, listenStart: 0, noMic: false, micHelp: null, confirm: null, typed: false, ask: null, offer: null, choices: null,
  area: null, undo: null, live: false,
};
export const CLOSE_MS = 15000; // the window closes this long after her last word (E10.30)
export const TYPED_CLOSE_MS = 60000; // after a typed answer: time to read and type again

/** You typed to her – in the talk bar or in her window: it opens (or continues) the window. */
export function typedTo(window: VestaWindow, text: string): VestaWindow {
  const turns = window.open ? [...window.turns, { who: "you" as const, text }] : [{ who: "you" as const, text }];
  return window.open
    ? { ...window, phase: "thinking", turns, confirm: null, typed: true }
    : { ...CLOSED, open: true, phase: "thinking", turns, typed: true };
}

/** Her answer in the open window: what you said (when spoken), then her words; a yes or no
 * question keeps its token so the buttons are in the window, not behind it. Her open question
 * and her choices come with every answer while they are open (E10.18): an answer without them
 * means they are over. */
export function saidTo(
  window: VestaWindow, text: string, heard?: string, confirm?: string, offer?: VestaOffer | null,
  more?: VestaMore, ai?: boolean, ask?: VestaAsk | null, choices?: VestaChoice[] | null,
  about: { area?: string | null; undo?: number[] | null } = {},
): VestaWindow {
  const turns = window.turns.filter((turn) => !turn.partial); // her answer replaces it (E10.19)
  if (heard) turns.push({ who: "you", text: heard });
  turns.push({ who: "vesta", text, ...(more ? { more } : {}), ...(ai ? { ai } : {}) });
  return {
    ...window, turns, phase: "idle", confirm: confirm ?? null, offer: offer ?? null, ask: ask ?? null,
    choices: choices && choices.length ? choices : null,
    // Without a word about it the room stays, so you see there what your answer did (E10.56).
    area: ask?.area ?? (about.area === undefined ? window.area : about.area),
    undo: about.undo?.length ? about.undo : null,
  };
}

/** An AI's answer as it is written (E10.19): one turn of hers that grows while she still
 * thinks; her answer replaces it (saidTo). Only in an open window. */
export function partialTo(window: VestaWindow, text: string): VestaWindow {
  if (!window.open) return window;
  const turns = window.turns.filter((turn) => !turn.partial);
  return { ...window, turns: [...turns, { who: "vesta", text, partial: true }] };
}

/** How long the window stays after her last word; null: until it is closed. */
export function closeDelay(window: VestaWindow, typedMs = TYPED_CLOSE_MS, answerMs = CLOSE_MS): number | null {
  if (window.micHelp || window.confirm || window.ask || window.offer) return null; // to read or answer
  return window.typed || window.choices ? typedMs : answerMs; // time to choose (E10.18)
}

/** Whether Vesta may ask now (E10.28): the app in view, no other screen open, not typing, and
 * her window closed – never in the middle of something, never over a question or an answer you
 * are reading. Only her next question after your answer comes in the open window (E10.30). */
export function mayAsk(state: { visible: boolean; busy: boolean; typing: boolean; window: VestaWindow; follow?: boolean }): boolean {
  const w = state.window;
  const open = state.follow === true && w.phase === "idle" && !w.confirm && !w.ask && !w.offer && !w.choices && !w.micHelp;
  return state.visible && !state.busy && !state.typing && (!w.open || open);
}

/** Her question in the window: a new window, or the next turn of the conversation. */
export function askedTo(window: VestaWindow, ask: VestaAsk): VestaWindow {
  const turn = { who: "vesta" as const, text: ask.text };
  return window.open
    ? { ...window, phase: "idle", turns: [...window.turns, turn], ask, choices: null, area: ask.area ?? null, undo: null }
    : { ...CLOSED, open: true, phase: "idle", turns: [turn], ask, area: ask.area ?? null };
}


/** The sign on a button of hers, beside its word (E10.56): paths of 24 by 24, one line. */
export const SIGNS: Record<string, string> = {
  yes: "M5 12.5l4.5 4.5L19 7.5",
  no: "M7 7l10 10M17 7 7 17",
  softer: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M12 3v1.6 M12 19.4V21 M3 12h1.6 M19.4 12H21 M5.6 5.6l1.1 1.1 M17.3 17.3l1.1 1.1 M18.4 5.6l-1.1 1.1 M6.7 17.3l-1.1 1.1",
  half: "M5 4h14 M6 4v16h12V4 M6 12h12",
  later: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z M12 7.5V12l3 2",
  always: "M17 3l3 3-3 3 M20 6H8a4 4 0 0 0-4 4v1 M7 21l-3-3 3-3 M4 18h12a4 4 0 0 0 4-4v-1",
  never: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z M6 6l12 12",
  why: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z M9.7 9.6a2.4 2.4 0 1 1 3.4 2.2c-.7.3-1.1.8-1.1 1.6 M12 16.4h.01",
  seen: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
  mute: "M6 16V11a6 6 0 0 1 9.5-4.9 M18 11v5l2 2H8 M10 21h4 M4 4l16 16",
  undo: "M9 7H15a4.5 4.5 0 0 1 0 9H7 M9 3.5 5.5 7 9 10.5",
};
const SIGN_OF: Record<string, string> = {
  do: "yes", yes: "yes", not_now: "no", no: "no", hour: "later", later: "later", snooze: "later", from_now: "always",
  always: "always", never: "never", why: "why", seen: "seen", dismiss: "mute", mute: "mute", undo: "undo",
};
export function signOf(action: string, softer = ""): string {
  if (action === "softer") return softer === "softer_light" ? SIGNS.softer : SIGNS.half; // dim it, or half
  return SIGNS[action.startsWith("later_") ? "later" : (SIGN_OF[action] ?? "yes")];
}

/** What the window shows in a flowing conversation (E10.52): she talks, she looks something up, or
 * it is your turn. */
export function livePhase(speaking: boolean, thinking: boolean): VestaPhase {
  return speaking ? "speaking" : thinking ? "thinking" : "listening";
}

/** What Vesta does now, in words next to her name (E10.4): ``ui.vesta.now.<word>``. */
export const DOING = [
  "calm", "thinking", "learning", "attention", "paused", "sleeping", "secured", "emergency", "listening", "speaking", "inactive",
] as const;
export type Doing = (typeof DOING)[number];

/** The word follows what the Orb in her window shows (``shown``, the same colour and shape),
 * and also says when she listens or speaks. An emergency always comes first. */
export function doing(shown: string, phase: VestaPhase, speaking: boolean): Doing {
  if (shown === "emergency") return "emergency";
  if (phase === "listening") return "listening";
  if (speaking || phase === "speaking") return "speaking";
  return (DOING as readonly string[]).includes(shown) ? (shown as Doing) : "calm";
}

