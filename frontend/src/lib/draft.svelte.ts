// What someone changed in a window and has not kept yet (E5.18, audit P2-46). Nothing goes to
// HouseMind – and nothing changes on this device – until Bewaren; closing the window without it
// keeps nothing. The window shows the draft over what is kept, so a choice looks chosen at once.
import type { Answered } from "./outbox";

export type Command = { type: string } & Record<string, unknown>;
export type Send = (message: Record<string, unknown>, answered?: Answered) => boolean | void;

export interface Change<T> {
  /** For the server: the ordinary command. `what`: the text that names it, for when it could not
   * be kept. */
  command?: Command;
  /** For this device only (E11.23): what to do at Bewaren. */
  keep?: () => void;
  /** What the window shows then, over what is kept now. */
  view: (now: T) => T;
}

/** These wait for the rest: a voice is of the language it was chosen in, and what belongs to a
 * level is only kept at that level. */
const LAST = ["house_language", "level"];

export class Draft<T extends object> {
  private changes = $state.raw<Record<string, Change<T>>>({});
  busy = $state(false);

  /** One thing changed. Back to what is kept already: nothing to keep any more. */
  put(id: string, change: Change<T>, kept: T): void {
    const next = { ...this.changes };
    if (JSON.stringify(change.view(kept)) === JSON.stringify(kept)) delete next[id];
    else next[id] = change;
    this.changes = next;
  }

  /** A tick, or a choice per line, in a list: only what differs from what is kept goes along
   * (audit P2-43). The choices so far, with this one. */
  among<V>(id: string, item: string, value: V, kept: V): Record<string, V> {
    const now = { ...((this.changes[id]?.command?.value as Record<string, V> | undefined) ?? {}) };
    if (value === kept) delete now[item];
    else now[item] = value;
    return now;
  }

  /** What the window shows. */
  over(kept: T): T {
    return Object.values(this.changes).reduce((now, change) => change.view(now), kept);
  }

  has(id: string): boolean {
    return id in this.changes;
  }

  get open(): boolean {
    return Object.keys(this.changes).length > 0;
  }

  /** Whether something in it is for the server, not only for this device. */
  get server(): boolean {
    return Object.values(this.changes).some((change) => change.command);
  }

  /** Bewaren: everything in one go, one answer. What was kept leaves the draft; what was not
   * stays as you set it, so nothing has to be typed again. `then`: the lists this window shows.
   * `done`: when everything for the server was answered, with whether all of it was kept. */
  save(send: Send, then: string[] = [], done?: (all: boolean) => void): void {
    if (this.busy || !this.open) return;
    const ids = Object.keys(this.changes).sort((a, b) => LAST.indexOf(a) - LAST.indexOf(b));
    const sent = this.changes;
    const ask = ids.filter((id) => sent[id].command);
    const finish = (left: string[]) => {
      this.busy = false;
      // A choice changed again while this was on its way stays: that one was not kept yet.
      this.changes = Object.fromEntries(
        Object.entries(this.changes).filter(([id, change]) => left.includes(id) || change !== sent[id]),
      );
      done?.(left.length === 0);
    };
    if (!ask.length) {
      for (const id of ids) sent[id].keep?.();
      return finish([]);
    }
    this.busy = true;
    send({ type: "save", changes: ask.map((id) => sent[id].command), then }, (ok, left) => {
      const not = ok ? [] : (left ?? ask.map((_, i) => i)).map((i) => ask[i]);
      // Not sent at all: then this device keeps nothing either, the window stays as it is.
      if (!ok && !left) return finish(ids);
      for (const id of ids) if (!not.includes(id)) sent[id].keep?.();
      finish(not);
    });
  }
}
