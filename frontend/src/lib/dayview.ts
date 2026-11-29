// The day in pictures (E11.12, E11.27, E11.30, design 52): the ring around Vesta, how often a part went
// well, and where the power of the house flows now.
import type { EnergyLive, ReadyPart } from "./types";

/** A moment of the day on a clock of 24 hours: midnight at the top, clockwise. */
export function onRing(at: number, r: number, c: number): { x: number; y: number } {
  const angle = 2 * Math.PI * at;
  return { x: +(c + r * Math.sin(angle)).toFixed(2), y: +(c - r * Math.cos(angle)).toFixed(2) };
}

/** How often a part went well: the average of how often its skills went well (E4.9), or null
 * without any. A row where nothing was judged yet says nothing; so does the bar of what
 * HouseMind does itself, which counts what was put back. A row without ``good`` measures. */
export function partScore(part: ReadyPart): number | null {
  const bars = (part.skills ?? [])
    .map((s) => (s.good !== undefined ? s.good : s.bar?.against ? null : s.bar?.value))
    .filter((v): v is number => typeof v === "number");
  return bars.length ? Math.round(bars.reduce((a, b) => a + b, 0) / bars.length) : null;
}

export interface Power {
  key: string; // solar, from_grid, to_grid, battery, car
  watts: number | null;
  active: boolean; // power flows that way now (more than 50 W)
  name?: string | null; // a battery or a car by its own name, when there are more
  pct?: number | null; // how full a battery or the car is
  state?: "charging" | "giving" | "idle" | "plugged";
  about?: boolean; // roughly: from a kWh counter
}

const ACTIVE = 50;

/** What flows into the house and out of it, from the live values (E8.17, E8.21): on the left the
 * sun, the grid and a battery that gives; on the right the car, a battery that charges or waits,
 * and the grid. Both sides of the grid are there, the one that stands still dashed, so you see
 * it is there. ``active`` when more than 50 W flows. Only shown: HouseMind steers neither the
 * battery nor the car (E8.4). */
export function powerFlow(live: EnergyLive): { into: Power[]; out: Power[] } {
  const into: Power[] = [];
  const out: Power[] = [];
  const about = new Set(live.about ?? []);
  if (live.solar !== null) into.push({ key: "solar", watts: live.solar, active: live.solar > ACTIVE, about: about.has("solar") });
  if (live.grid !== null) into.push({ key: "from_grid", watts: Math.max(live.grid, 0), active: live.grid > ACTIVE, about: about.has("grid") });
  for (const car of live.cars ?? []) {
    const w = car.watts ?? 0;
    const state = w > ACTIVE ? "charging" : car.plugged ? "plugged" : "idle";
    out.push({ key: "car", watts: car.watts, active: w > ACTIVE, name: car.name, pct: car.pct, state, about: car.about });
  }
  for (const b of live.batteries ?? []) {
    const w = b.watts ?? 0;
    const box = { key: "battery", name: b.name, pct: b.pct, about: b.about };
    if (w < -ACTIVE) into.push({ ...box, watts: -w, active: true, state: "giving" });
    else if (b.watts === null) out.push({ ...box, watts: null, active: false }); // its power is not known
    else out.push({ ...box, watts: Math.max(w, 0), active: w > ACTIVE, state: w > ACTIVE ? "charging" : "idle" });
  }
  if (live.grid !== null) out.push({ key: "to_grid", watts: Math.max(-live.grid, 0), active: live.grid < -ACTIVE, about: about.has("grid") });
  return { into, out };
}
