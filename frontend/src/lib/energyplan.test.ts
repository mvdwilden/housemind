import { describe, expect, it } from "vitest";
import { flows, hourTicks, kw, negativeRuns, nowIndex, price, priceBand, readout, timelineRows, total } from "./energyplan";
import type { EnergyBlock, EnergyPoint } from "./types";

// The texts as the app has them, enough for these tests.
const TEXTS: Record<string, string> = {
  "format.decimal": ",",
  "ui.energy.per_kwh": "{price}/kWh",
  "ui.energy.legend.sell": "terugleverprijs",
  "ui.energy.readout.solar": "zon {kw}",
  "ui.energy.readout.house": "huis {kw}",
  "ui.energy.readout.from_grid": "uit het net {kw}",
  "ui.energy.readout.to_grid": "naar het net {kw}",
  "ui.energy.readout.from_battery": "uit de batterij {kw}",
  "ui.energy.readout.to_battery": "in de batterij {kw}",
  "ui.energy.readout.car": "auto {kw}",
  "ui.energy.readout.boiler": "boiler {kw}",
  "ui.energy.readout.extra": "apparaat of voorverwarmen {kw}",
  "ui.energy.readout.gap": "niet gemeten {kw}",
  "ui.energy.measured": "gemeten",
};
const t = (key: string, params: Record<string, string | number> = {}) =>
  (TEXTS[key] ?? key).replace(/\{(\w+)\}/g, (_, k: string) => String(params[k] ?? ""));

// The prices of a real day (25-10-2026): negative from the night until the afternoon, dear at 18:45.
const DAY = [0.01, -0.002, -0.006, -0.004, 0.0, 0.048, 0.132, 0.151, 0.175, 0.124, 0.062, 0.028];

function point(over: Partial<EnergyPoint> = {}): EnergyPoint {
  return { at: "13:45", price: -0.006, solar: 3600, house: 1500, boiler: 0, grid: -2100, past: true, ...over };
}

describe("the energy plan in pictures (E8.20)", () => {
  it("shows a negative price as negative, and dear against the day", () => {
    expect(priceBand(-0.006, DAY)).toBe("negative");
    expect(priceBand(0.175, DAY)).toBe("peak");
    expect(priceBand(0.132, DAY)).toBe("high");
    expect(priceBand(0.062, DAY)).toBe("mid");
    expect(priceBand(0.01, DAY)).toBe("low");
    expect(priceBand(0.25, [0.25, 0.25])).toBe("mid"); // a fixed price has no cheap or dear hours
    expect(priceBand(null, DAY)).toBeNull();
  });

  it("finds the stretches with a negative price, for the light blue band", () => {
    expect(negativeRuns(DAY.map((price) => ({ price })))).toEqual([[1, 4]]);
    expect(negativeRuns([{ price: 0.1 }, { price: null }])).toEqual([]);
  });

  it("puts what comes in above the line and what goes out below it, and both add up (E8.21)", () => {
    // Measured: the sun charges the battery and the car, the rest goes to the grid.
    const f = flows(point({ house: 700, battery: 800, car: 1900, grid: -200 }));
    expect(f.up).toEqual([["solar", 3600], ["from_battery", 0], ["gap", 0], ["from_grid", 0]]);
    expect(f.down).toEqual([["house", 700], ["boiler", 0], ["extra", 0], ["car", 1900], ["to_battery", 800], ["to_grid", 200]]);
    expect(total(f.up)).toBe(total(f.down));
    // In the evening the battery gives to the house: it is above the line.
    const evening = flows(point({ solar: 0, house: 2000, battery: -1500, grid: 500 }));
    expect(total(evening.up)).toBe(2000);
    expect(evening.up[1]).toEqual(["from_battery", 1500]);
    // A missing measurement stands apart above the line, so the bars still add up.
    const missing = flows(point({ solar: 0, house: 0, car: 3700, grid: 3100, gap: 600 }));
    expect(total(missing.up)).toBe(total(missing.down));
    // After now the plan: what HouseMind starts itself counts, no battery or car.
    const plan = flows(point({ past: false, solar: 1000, house: 400, boiler: 2000, extra: 600, grid: 2000 }));
    expect(total(plan.up)).toBe(total(plan.down));
  });

  it("writes a price with its sign, as the server does (E8.19)", () => {
    expect(price(-0.006, "€", t)).toBe("−€ 0,006");
    expect(price(0.175, "€", t)).toBe("€ 0,175");
    expect(price(0.12, "€", t)).toBe("€ 0,12");
    expect(price(-0.0004, "€", t)).toBe("€ 0,00");
    expect(kw(-1500, t)).toBe("1,5 kW");
  });

  it("says every stream of one moment in one line when the chart is touched", () => {
    expect(readout(point(), "€", t)).toBe("13:45 (gemeten) · −€ 0,006/kWh · zon 3,6 kW · huis 1,5 kW · naar het net 2,1 kW");
    expect(readout(point({ house: 700, battery: 800, car: 1900, grid: -200 }), "€", t)).toBe(
      "13:45 (gemeten) · −€ 0,006/kWh · zon 3,6 kW · huis 0,7 kW · auto 1,9 kW · in de batterij 0,8 kW · naar het net 0,2 kW",
    );
    expect(readout(point({ battery: -1500 }), "€", t)).toContain("uit de batterij 1,5 kW");
    expect(readout(point({ gap: 600 }), "€", t)).toContain("niet gemeten 0,6 kW");
    // After now the plan, with what HouseMind starts itself.
    expect(readout(point({ past: false, boiler: 2000, extra: 600 }), "€", t)).toBe(
      "13:45 · −€ 0,006/kWh · zon 3,6 kW · huis 1,5 kW · boiler 2,0 kW · apparaat of voorverwarmen 0,6 kW · naar het net 2,1 kW",
    );
    // Expert also sees the price for giving back, when it differs.
    expect(readout(point({ sell: 0.01 }), "€", t, true)).toContain("terugleverprijs € 0,01");
    expect(readout(point({ sell: 0.01 }), "€", t, false)).not.toContain("terugleverprijs");
  });

  it("has a timeline row per device with something to do, never the battery or the car", () => {
    const blocks = [{ row: "export" }, { row: "boiler" }, { row: "boiler" }] as EnergyBlock[];
    expect(timelineRows(blocks)).toEqual(["boiler", "export"]);
    expect(timelineRows([{ row: "battery" }] as EnergyBlock[])).toEqual([]);
    expect(timelineRows([])).toEqual([]);
  });

  it("knows where the measured part ends", () => {
    expect(nowIndex([{ past: true }, { past: true }, { past: false }])).toBe(2);
    expect(nowIndex([{ past: false }])).toBe(0);
    expect(nowIndex([])).toBe(0);
  });

  it("labels whole hours, about eight along the axis", () => {
    const points = Array.from({ length: 72 }, (_, i) => ({ at: `${String(Math.floor(i / 2) % 24).padStart(2, "0")}:${i % 2 ? "30" : "00"}` }));
    const ticks = hourTicks(points);
    expect(ticks.length).toBeLessThanOrEqual(10);
    expect(ticks.every((i) => points[i].at.endsWith(":00"))).toBe(true);
  });
});
