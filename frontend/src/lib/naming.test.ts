import { describe, expect, it } from "vitest";
import { inParts, PART, roomOf, shownItems, tickAll, ticked, valueOf, wanted, warnLine, whyLine, type Owns } from "./naming";
import type { NamingItem } from "./types";

const t = (key: string, params: Record<string, string | number> = {}) => `${key} ${JSON.stringify(params)}`;
function item(more: Partial<NamingItem>): NamingItem {
  return {
    key: "naming_name:1", kind: "name", name: "SW-01", room: "Keuken", icon: null, now: "SW-01", to: "Lamp", value: "Lamp", fresh: false,
    why: "technical", params: {}, ticked: true, ai: false, helps: true, joins: false, warns: [], warnsMore: 0, ...more,
  };
}

describe("Namen en indeling (E14.3)", () => {
  it("asks for what is ticked, as HouseMind proposed it", () => {
    const list = [item({}), item({ key: "naming_room:2", kind: "room", value: "hall", ticked: false })];
    expect(wanted(list, {})).toEqual([{ key: "naming_name:1" }]);
  });

  it("sends a person's own name, without the spaces around it", () => {
    const own: Owns = { "naming_name:1": { value: "  Leeslamp ", ticked: true } };
    expect(wanted([item({})], own)).toEqual([{ key: "naming_name:1", value: "Leeslamp" }]);
  });

  it("sends a long list in parts, all of it, and says which one is the last (audit P3-27)", () => {
    const list = Array.from({ length: PART * 2 + 1 }, (_, i) => ({ key: `naming_name:${i}` }));
    const parts = inParts(list);
    expect(parts.map((p) => [p.items.length, p.more])).toEqual([[PART, true], [PART, true], [1, false]]);
    expect(parts.flatMap((p) => p.items)).toEqual(list);
    expect(inParts(list.slice(0, PART)).map((p) => p.more)).toEqual([false]);
    // Also with long names of their own, a part fits in one message (64 kB).
    const own = { key: `naming_name:${"d".repeat(32)}`, value: "é".repeat(60) };
    expect(new TextEncoder().encode(JSON.stringify(Array(PART).fill(own))).length).toBeLessThan(64 * 1024);
  });

  it("never asks for a name nobody said", () => {
    const empty = item({ value: "", to: "", ticked: true });
    expect(ticked(empty, {})).toBe(false);
    expect(wanted([empty], { "naming_name:1": { value: "   ", ticked: true } })).toEqual([]);
    expect(whyLine(empty, "keep", t)).toContain("why.name.own");
    expect(wanted([item({})], { "naming_name:1": { value: "" } })).toEqual([]);
  });

  it("ticks or unticks the shown list, and nothing else", () => {
    const list = [item({}), item({ key: "naming_label:3", kind: "label", value: "x", ticked: false })];
    const labels = shownItems(list, "label");
    const own = tickAll(labels, {}, true);
    expect(wanted(labels, own)).toEqual([{ key: "naming_label:3" }]);
    expect(ticked(list[0], tickAll(labels, {}, false))).toBe(true);
    expect(shownItems(list, null)).toHaveLength(2);
  });

  it("says why, and in a house that wants short names that the room may go", () => {
    expect(whyLine(item({ why: "style" }), "keep", t)).toContain("why.name.style ");
    expect(whyLine(item({ why: "style" }), "short", t)).toContain("why.name.style_short");
  });

  it("warns for an automation that steers the whole room", () => {
    expect(warnLine(item({}), "nl", t)).toBe("");
    const line = warnLine(item({ kind: "room", warns: ["Alles uit", "Welterusten"], warnsMore: 2 }), "nl", t);
    expect(line).toContain("warn_room");
    expect(line).toContain("‘Alles uit’");
    expect(warnLine(item({ kind: "label", warns: ["Alles uit"] }), "nl", t)).toContain("warn_label");
  });

  it("knows the room a person chose", () => {
    const room = item({ key: "naming_room:2", kind: "room", value: "hall", to: "Hal" });
    const rooms = [{ id: "hall", name: "Hal" }, { id: "attic", name: "Zolder" }];
    expect(roomOf(room, {}, rooms)).toBe("Hal");
    expect(roomOf(room, { "naming_room:2": { value: "attic" } }, rooms)).toBe("Zolder");
    expect(valueOf(room, {})).toBe("hall");
  });
});
