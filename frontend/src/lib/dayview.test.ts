import { describe, expect, it } from "vitest";
import { onRing, partScore, powerFlow } from "./dayview";
import type { ReadyPart } from "./types";

describe("the day in pictures (E11.12, E11.27, E11.30)", () => {
  it("puts a moment of the day on the ring like a clock: midnight on top", () => {
    expect(onRing(0, 100, 120)).toEqual({ x: 120, y: 20 });
    expect(onRing(0.25, 100, 120)).toEqual({ x: 220, y: 120 }); // 06:00 on the right
    expect(onRing(0.5, 100, 120)).toEqual({ x: 120, y: 220 }); // noon at the bottom
  });

  it("scores a part by how often its skills went well", () => {
    const part = { skills: [{ bar: { value: 80, target: 90 } }, { bar: { value: 60, target: 90 } }] } as unknown as ReadyPart;
    expect(partScore(part)).toBe(70);
    expect(partScore({ skills: [] } as unknown as ReadyPart)).toBeNull();
  });

  it("shows what flows into the house and out of it: the sun, the grid, each battery and the car", () => {
    const flow = powerFlow({
      solar: 5600,
      grid: -300,
      house: 900,
      batteries: [{ name: null, pct: 62, watts: 1200 }],
      cars: [{ name: null, watts: 3200, plugged: true, pct: null }],
    });
    // The grid stands on both sides; the side that stands still is idle (dashed).
    expect(flow.into.map((p) => [p.key, p.watts, p.active])).toEqual([["solar", 5600, true], ["from_grid", 0, false]]);
    expect(flow.out.map((p) => [p.key, p.watts, p.active, p.state])).toEqual([
      ["car", 3200, true, "charging"],
      ["battery", 1200, true, "charging"],
      ["to_grid", 300, true, undefined],
    ]);
    expect(flow.out[1].pct).toBe(62);
    // In the evening the battery gives: it moves to the left. A car that waits is "plugged".
    const evening = powerFlow({
      solar: 0,
      grid: 400,
      house: 1100,
      batteries: [{ name: "Garage", pct: 40, watts: -700 }, { name: "Zolder", pct: 55, watts: 0 }],
      cars: [{ name: null, watts: 0, plugged: true, pct: 55 }],
      about: ["grid"],
    });
    expect(evening.into.map((p) => [p.key, p.name ?? null, p.state])).toEqual([
      ["solar", null, undefined],
      ["from_grid", null, undefined],
      ["battery", "Garage", "giving"],
    ]);
    expect(evening.into[1].about).toBe(true); // roughly, from the kWh counters
    expect(evening.out.map((p) => [p.key, p.name ?? null, p.state, p.active])).toEqual([
      ["car", null, "plugged", false],
      ["battery", "Zolder", "idle", false],
      ["to_grid", null, undefined, false],
    ]);
    // Without a grid and nothing going out, the flow ends at the house.
    expect(powerFlow({ solar: 800, grid: null, house: null }).out).toEqual([]);
  });
});
