// What this device sent and what became of it (audit P2-43). A tap without a connection was gone
// without a word, and so was one that was on its way when the connection fell away. Every command
// of a person gets a number; the server gives it back once it is done, kept or refused.

/** Sent by the screen itself, not by a tap: without a connection nobody misses it, and what it
 * is about comes again by itself after connecting. */
const OWN = new Set([
  "hello", "get", "mic", "listen_start", "listen_end", "listen_cancel", "vesta_read", "vesta_closed",
  "offer_closed", "ask_shown", "ask_closed", "live_start", "live_end", "live_quiet", "live_hush",
]);
const OWN_CHOICES = new Set(["tour", "seen_version", "brain_tab", "tidy_tab"]); // which tab was open
const HOLDING = new Set(["hold", "release"]); // a window that opens or closes (E5.17)

/** Whether a person did this and must hear it when it does not arrive. */
export function fromPerson(message: Record<string, unknown>): boolean {
  const type = String(message.type);
  if (OWN.has(type)) return false;
  if (type === "set_pref") return !OWN_CHOICES.has(String(message.key));
  if (type === "levels") return !HOLDING.has(String(message.do));
  return true;
}

/** `left`: which changes of one Bewaren were not kept (E5.18), by their place in it. */
export type Answered = (ok: boolean, left?: number[]) => void;

const RECENT_MS = 60_000; // later nobody knows any more what they tapped
/** HouseMind says at once that it read something. Without that word for so long, nothing comes
 * through: the line is open, and dead – a phone that went from the wifi to its own network. */
export const HEARD_MS = 10_000;

export class Outbox {
  private n = 0;
  private waiting = new Map<number, { at: number; answered?: Answered; told: boolean; read?: boolean }>();

  /** The number that goes along with this message. */
  add(at: number, told: boolean, answered?: Answered): number {
    this.waiting.set(++this.n, { at, answered, told });
    return this.n;
  }

  /** The server read it, and is at work on it. */
  got(n: number): void {
    const found = this.waiting.get(n);
    if (found) found.read = true;
  }

  /** Something a person did, that nobody says to have read. */
  unread(): boolean {
    return [...this.waiting.values()].some((one) => one.told && !one.read);
  }

  /** What a person did was sent, and not read for so long that nothing comes through any more.
   * While the server is still at work on something it read, it reads nothing else. */
  stuck(now: number): boolean {
    const all = [...this.waiting.values()];
    const busy = all.some((one) => one.read && now - one.at <= RECENT_MS);
    return !busy && all.some((one) => one.told && !one.read && now - one.at >= HEARD_MS);
  }

  /** The server did, kept or refused it. */
  done(n: number, ok: boolean, left?: number[]): void {
    const found = this.waiting.get(n);
    this.waiting.delete(n);
    found?.answered?.(ok, left);
  }

  /** Nothing more comes for what is still waiting: the connection fell away, or it was more than
   * the server reads. Whether there is something to tell the person. */
  lost(now: number): boolean {
    const left = [...this.waiting.values()];
    this.waiting.clear();
    for (const one of left) one.answered?.(false);
    return left.some((one) => one.told && now - one.at <= RECENT_MS);
  }
}
