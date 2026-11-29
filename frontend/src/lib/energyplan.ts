// The energy plan in pictures (E8.20, B-223 – B-225, B-253): what the day clock and the plan
// draw – price bands, the stretches with a negative price, power in and out, the line when
// touched. The home battery and the car only before now, as measured (E8.4); in and out add up
// on both sides of now (E8.21). Showing only: nothing here changes the house.

import type { EnergyBlock, EnergyPoint } from "./types";
import type { T } from "./ui";

export type Band = "negative" | "low" | "mid" | "high" | "peak";

/** The band of a price: negative always stands out; expensive is measured against the day. */
export function priceBand(price: number | null, prices: (number | null)[]): Band | null {
  if (price === null) return null;
  if (price < -0.0005) return "negative";
  const known = prices.filter((p): p is number => p !== null);
  const hi = Math.max(...known);
  if (hi - Math.min(...known) < 0.005) return "mid"; // a fixed price has no cheap or dear hours
  if (price >= hi * 0.85) return "peak";
  if (price >= hi * 0.7) return "high";
  return price >= hi * 0.3 ? "mid" : "low";
}

/** The stretches with a negative price, as [first, end) of the points. */
export function negativeRuns(points: { price: number | null }[]): [number, number][] {
  const out: [number, number][] = [];
  points.forEach((p, i) => {
    if (p.price === null || p.price >= -0.0005) return;
    const last = out[out.length - 1];
    if (last && last[1] === i) last[1] = i + 1;
    else out.push([i, i + 1]);
  });
  return out;
}

export type Flow =
  | "solar"
  | "from_battery"
  | "gap"
  | "from_grid"
  | "house"
  | "boiler"
  | "extra"
  | "car"
  | "to_battery"
  | "to_grid";

/** What comes in (above the line) and what goes out (below it), in watts; the two add up
 * (E8.21). Before now what was measured, with the batteries, the car and what went out without
 * coming in (``gap``); after now the plan, with what HouseMind starts itself (``extra``), and
 * no battery or car: HouseMind does not steer them and cannot tell what they will do. */
export function flows(p: EnergyPoint): { up: [Flow, number][]; down: [Flow, number][] } {
  const battery = p.battery ?? 0;
  return {
    up: [
      ["solar", p.solar],
      ["from_battery", Math.max(-battery, 0)],
      ["gap", p.gap ?? 0],
      ["from_grid", Math.max(p.grid, 0)],
    ],
    down: [
      ["house", p.house],
      ["boiler", p.boiler],
      ["extra", p.extra ?? 0],
      ["car", p.car ?? 0],
      ["to_battery", Math.max(battery, 0)],
      ["to_grid", Math.max(-p.grid, 0)],
    ],
  };
}

export function total(parts: [Flow, number][]): number {
  return parts.reduce((sum, [, w]) => sum + Math.max(w, 0), 0);
}

export function kw(watts: number, t: T): string {
  return `${(Math.round(Math.abs(watts) / 100) / 10).toFixed(1).replace(".", t("format.decimal"))} kW`;
}

/** A price per kWh as the server shows it (E8.19): with its sign, three decimals where two say too little. */
export function price(value: number, currency: string, t: T): string {
  let digits = Math.abs(value).toFixed(3);
  if (digits.endsWith("0")) digits = digits.slice(0, -1);
  const minus = Math.round(value * 1000) < 0 ? "−" : "";
  return `${minus}${currency} ${digits.replace(".", t("format.decimal"))}`;
}

/** The line above the plan for one point: everything at that moment, in words. */
export function readout(p: EnergyPoint, currency: string, t: T, expert = false): string {
  const parts = [p.past ? `${p.at} (${t("ui.energy.measured")})` : p.at];
  if (p.price !== null) parts.push(t("ui.energy.per_kwh", { price: price(p.price, currency, t) }));
  if (expert && p.sell != null && Math.abs(p.sell - (p.price ?? 0)) > 0.0005) {
    parts.push(`${t("ui.energy.legend.sell")} ${price(p.sell, currency, t)}`);
  }
  // Every stream at that moment, in one line (E8.21).
  const battery = p.battery ?? 0;
  parts.push(t("ui.energy.readout.solar", { kw: kw(p.solar, t) }));
  if (battery < -50) parts.push(t("ui.energy.readout.from_battery", { kw: kw(battery, t) }));
  parts.push(t("ui.energy.readout.house", { kw: kw(p.house, t) }));
  if ((p.car ?? 0) > 50) parts.push(t("ui.energy.readout.car", { kw: kw(p.car ?? 0, t) }));
  if (battery > 50) parts.push(t("ui.energy.readout.to_battery", { kw: kw(battery, t) }));
  if (p.boiler > 50) parts.push(t("ui.energy.readout.boiler", { kw: kw(p.boiler, t) }));
  if ((p.extra ?? 0) > 50) parts.push(t("ui.energy.readout.extra", { kw: kw(p.extra ?? 0, t) }));
  if ((p.gap ?? 0) > 50) parts.push(t("ui.energy.readout.gap", { kw: kw(p.gap ?? 0, t) }));
  if (p.grid > 50) parts.push(t("ui.energy.readout.from_grid", { kw: kw(p.grid, t) }));
  else if (p.grid < -50) parts.push(t("ui.energy.readout.to_grid", { kw: kw(p.grid, t) }));
  return parts.join(" · ");
}

export const ROW_ORDER = ["boiler", "heat_pump", "export", "appliance"];

/** The rows of the timeline: a row per device with something to do, in a fixed order. */
export function timelineRows(blocks: EnergyBlock[]): string[] {
  const rows = new Set(blocks.map((b) => b.row));
  return ROW_ORDER.filter((r) => rows.has(r));
}

/** The first point after now: where the measured part ends (B-253). */
export function nowIndex(points: { past: boolean }[]): number {
  const i = points.findIndex((p) => !p.past);
  return i < 0 ? points.length : i;
}

/** Hour labels: about eight along the axis, on whole hours. */
export function hourTicks(points: { at: string }[], most = 8): number[] {
  const whole = points.map((p, i) => [p, i] as const).filter(([p]) => p.at.endsWith(":00"));
  const every = Math.max(1, Math.ceil(whole.length / most));
  const hours = whole.filter(([p]) => Number(p.at.slice(0, 2)) % every === 0);
  return (hours.length ? hours : whole).map(([, i]) => i);
}
