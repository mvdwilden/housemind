import { describe, expect, it, vi } from "vitest";
import { Draft, type Send } from "./draft.svelte";
import type { Answered } from "./outbox";

interface House {
  calendar: boolean;
  pets: string[];
  peak: number | null;
  language: string;
  level: number;
}
const KEPT: House = { calendar: false, pets: ["hall"], peak: null, language: "nl", level: 4 };

function calendar(draft: Draft<House>, on: boolean, kept = KEPT): void {
  draft.put("calendar", { command: { type: "house_setting", key: "calendar", value: on }, view: (s) => ({ ...s, calendar: on }) }, kept);
}
function level(draft: Draft<House>, to: number): void {
  draft.put("level", { command: { type: "set_level", level: to }, view: (s) => ({ ...s, level: to }) }, KEPT);
}
function pets(draft: Draft<House>, room: string, on: boolean): void {
  const value = draft.among("pets", room, on, KEPT.pets.includes(room));
  draft.put("pets", {
    command: { type: "house_setting", key: "pet_areas", value },
    view: (s) => ({ ...s, pets: [...s.pets.filter((r) => value[r] !== false), ...Object.keys(value).filter((r) => value[r] && !s.pets.includes(r))] }),
  }, KEPT);
}

/** A server that answers when the test says so. */
function wire() {
  const sent: Record<string, unknown>[] = [];
  let answer: Answered | undefined;
  const send: Send = (message, answered) => {
    sent.push(message);
    answer = answered;
  };
  return { sent, send, reply: (ok: boolean, left?: number[]) => answer?.(ok, left) };
}

describe("a window that keeps with one Bewaren (E5.18, audit P2-46)", () => {
  it("sends nothing until Bewaren, and shows the choice at once", () => {
    const draft = new Draft<House>();
    const { sent, send, reply } = wire();
    calendar(draft, true);
    expect(draft.open).toBe(true);
    expect(draft.over(KEPT).calendar).toBe(true);
    expect(sent).toEqual([]);
    draft.save(send, ["settings"]);
    expect(draft.busy).toBe(true);
    draft.save(send); // tapped twice: once
    expect(sent).toEqual([{ type: "save", changes: [{ type: "house_setting", key: "calendar", value: true }], then: ["settings"] }]);
    reply(true);
    expect(draft.busy).toBe(false);
    expect(draft.open).toBe(false);
  });

  it("has nothing to keep when a choice goes back to what it was", () => {
    const draft = new Draft<House>();
    calendar(draft, true);
    calendar(draft, false);
    pets(draft, "kitchen", true);
    pets(draft, "kitchen", false);
    expect(draft.open).toBe(false);
  });

  it("sends only the ticks that changed", () => {
    const draft = new Draft<House>();
    const { sent, send } = wire();
    pets(draft, "kitchen", true);
    pets(draft, "hall", false);
    pets(draft, "study", true);
    pets(draft, "study", false);
    expect(draft.over(KEPT).pets).toEqual(["kitchen"]);
    draft.save(send);
    expect((sent[0].changes as { value: unknown }[])[0].value).toEqual({ kitchen: true, hall: false });
  });

  it("leaves what was not kept as you set it, and only that", () => {
    const draft = new Draft<House>();
    const { send, reply } = wire();
    const done = vi.fn();
    calendar(draft, true);
    draft.put("peak", { command: { type: "energy_setting", peakLimitKw: 7 }, view: (s) => ({ ...s, peak: 7 }) }, KEPT);
    draft.save(send, [], done);
    reply(false, [1]);
    expect(done).toHaveBeenCalledWith(false);
    expect(draft.has("calendar")).toBe(false);
    expect(draft.has("peak")).toBe(true);
    expect(draft.over(KEPT).peak).toBe(7);
  });

  it("keeps the whole draft when it did not reach HouseMind", () => {
    const draft = new Draft<House>();
    const { send, reply } = wire();
    const here = vi.fn();
    calendar(draft, true);
    draft.put("pets", { keep: here, view: (s) => ({ ...s, pets: [] }) }, KEPT);
    draft.save(send);
    reply(false); // no connection: nothing came back
    expect(draft.has("calendar") && draft.has("pets")).toBe(true);
    expect(here).not.toHaveBeenCalled();
    expect(draft.busy).toBe(false);
  });

  it("does not lose a choice made while the last one was on its way", () => {
    const draft = new Draft<House>();
    const { sent, send, reply } = wire();
    pets(draft, "kitchen", true);
    draft.save(send);
    pets(draft, "study", true);
    reply(true);
    expect(draft.open).toBe(true);
    draft.save(send);
    expect(sent).toHaveLength(2);
  });

  it("keeps the language of the house and the level after everything else", () => {
    const draft = new Draft<House>();
    const { sent, send } = wire();
    level(draft, 1);
    draft.put("house_language", { command: { type: "house_setting", key: "house_language", value: "en" }, view: (s) => ({ ...s, language: "en" }) }, KEPT);
    calendar(draft, true);
    draft.save(send);
    expect((sent[0].changes as { key?: string; type: string }[]).map((c) => c.key ?? c.type)).toEqual(["calendar", "house_language", "set_level"]);
  });

  it("keeps what belongs to this device without asking the server", () => {
    const draft = new Draft<House>();
    const { sent, send } = wire();
    const here = vi.fn();
    const done = vi.fn();
    draft.put("scheme", { keep: here, view: (s) => ({ ...s, language: "x" }) }, KEPT);
    draft.save(send, [], done);
    expect(here).toHaveBeenCalledOnce();
    expect(sent).toEqual([]);
    expect(done).toHaveBeenCalledWith(true);
    expect(draft.open).toBe(false);
  });
});
