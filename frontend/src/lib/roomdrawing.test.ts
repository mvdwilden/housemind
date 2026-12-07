import { describe, expect, it } from "vitest";
import { KINDS, roomSvg, type RoomLook } from "./roomdrawing";

const look = (over: Partial<RoomLook> = {}): RoomLook => ({ light: false, someone: false, closed: false, day: true, ...over });
// Rooms where nobody is drawn: privacy goes first.
const NOBODY = ["toilet", "wellness", "velvet"];

describe("the drawing of a room (E11.55)", () => {
  it("has many kinds, and an unknown one gets the room without a purpose", () => {
    expect(KINDS.length).toBeGreaterThan(35);
    expect(roomSvg("ballroom", look(), "a-")).toBe(roomSvg("other", look(), "a-"));
  });

  it("is other with the lamp on, at night, and with someone there", () => {
    for (const role of KINDS) {
      const off = roomSvg(role, look({ day: false }), "a-");
      expect(roomSvg(role, look({ day: false, light: true }), "a-"), role).not.toBe(off);
      expect(roomSvg(role, look(), "a-"), role).not.toBe(off);
      const someone = roomSvg(role, look({ someone: true }), "a-").includes("data-someone");
      expect(someone, role).toBe(!NOBODY.includes(role));
    }
  });

  it("closes the curtains where the drawing has a window with curtains", () => {
    for (const role of ["living", "bedroom", "child_bedroom", "office", "dining", "library", "hobby", "baby", "pets", "practice", "other"]) {
      expect(roomSvg(role, look({ closed: true }), "a-"), role).toContain('data-curtain="closed"');
      expect(roomSvg(role, look(), "a-"), role).not.toContain('data-curtain="closed"');
    }
  });

  it("shows a television that is on and music that plays", () => {
    for (const kind of ["tv", "cinema", "games"]) {
      expect(roomSvg(kind, look({ screen: true }), "a-"), kind).toContain('data-screen="on"');
      expect(roomSvg(kind, look(), "a-"), kind).not.toContain("data-screen");
    }
    expect(roomSvg("music", look({ music: true }), "a-")).toContain("data-music");
  });

  it("is a proper drawing: no broken numbers, its own ids, and not too long", () => {
    for (const role of KINDS) {
      for (const light of [true, false]) {
        const svg = roomSvg(role, look({ light, someone: true, closed: true }), "x1-");
        expect(svg, role).not.toMatch(/NaN|undefined/);
        expect([...svg.matchAll(/ id="([^"]+)"/g)].every((m) => m[1].startsWith("x1-")), role).toBe(true);
        expect(svg.length, role).toBeLessThan(9000);
      }
    }
  });
});
