import { describe, expect, it } from "vitest";
import { contrast, Falling, flowsOf, frontSvg, houseSvg, mix, moonPath, numbersOf, sceneOf, VEIL, weatherIcon, weatherOf, windowAt } from "./livinghouse";
import type { LivingHouseView } from "./types";

const WORDS = ["sunny", "clear-night", "partlycloudy", "cloudy", "fog", "hail", "lightning", "lightning-rainy", "pouring", "rainy", "snowy", "snowy-rainy", "windy", "windy-variant", "exceptional"];
const view = (more: Partial<LivingHouseView> = {}, height = 30, way = 0.4): LivingHouseView => ({
  weather: "sunny", weatherText: "20 °C, sunny", windows: {}, energy: {},
  sun: { height, top: 55, day: height > 0, way, morning: way < 0.5, moon: 0.3, text: null }, ...more,
});

describe("the living house", () => {
  it("knows every word Home Assistant has for the weather, and takes another calmly", () => {
    for (const word of WORDS) expect(weatherOf(word).cloud).toBeGreaterThanOrEqual(0);
    expect(weatherOf("rainy").rain).toBeGreaterThan(0);
    expect(weatherOf("pouring").rain).toBeGreaterThan(weatherOf("rainy").rain);
    expect(weatherOf("snowy").snow).toBe(1);
    expect(weatherOf("lightning-rainy").storm).toBe(true);
    expect(weatherOf("fog").fog).toBe(1);
    expect(weatherOf("sunny").cloud).toBe(0);
    for (const word of WORDS) expect(["sun", "moon", "partly", "cloud", "rain", "snow", "fog", "storm"]).toContain(weatherIcon(word, 20));
    expect(weatherIcon("sunny", 20)).toBe("sun");
    expect(weatherIcon("clear-night", -20)).toBe("moon");
    expect(weatherIcon("partlycloudy", 20)).toBe("partly");
    expect(weatherIcon("partlycloudy", -20)).toBe("cloud");
    expect(weatherIcon("pouring", 20)).toBe("rain");
    expect(weatherIcon("lightning-rainy", 20)).toBe("storm");
    expect(weatherIcon(undefined, 20)).toBe("sun");
    expect(weatherOf("something new")).toEqual(weatherOf(null));
    expect(weatherOf(undefined).rain).toBe(0);
  });

  it("lets the words over the drawing always be read: at least 4.5 to 1", () => {
    for (const word of WORDS) {
      for (let height = -40; height <= 70; height += 0.5) {
        for (const way of [0.2, 0.8]) {
          const s = sceneOf(view({ weather: word }, height, way), 12);
          const behind = [...s.sky, s.palette.grass, s.palette.field, s.palette.leaves, s.palette.hedge, s.palette.trunk, s.cloudColour, "#f3f8fd"];
          for (const colour of s.weather.snow ? behind : behind.slice(0, -1)) {
            expect(contrast(s.words, mix(colour, s.veil, VEIL)), `${word} ${height} ${colour}`).toBeGreaterThanOrEqual(4.5);
          }
        }
      }
    }
  });

  it("puts the sun left in the morning, right in the evening, and lower in winter", () => {
    const [early, noon, late] = [0.1, 0.5, 0.9].map((way) => sceneOf(view({}, 20, way), 12).sun);
    expect(early.x).toBeLessThan(noon.x);
    expect(noon.x).toBeLessThan(late.x);
    expect(noon.y).toBeLessThan(early.y);
    const winter = view({}, 14, 0.5);
    winter.sun!.top = 14;
    expect(sceneOf(winter, 12).sun.y).toBeGreaterThan(noon.y);
    const night = sceneOf(view({}, -20, 0.5), 0);
    expect(night.sun.on).toBe(false);
    expect(night.moon.strength).toBeGreaterThan(0.9);
    expect(sceneOf(view({ weather: "cloudy" }, -20, 0.5), 0).moon.strength).toBeLessThan(0.5);
  });

  it("draws a sky without a place or a weather report too", () => {
    const day = sceneOf(null, 13);
    const night = sceneOf({ ...view(), sun: null, weather: null }, 2);
    expect(day.height).toBeGreaterThan(30);
    expect(night.height).toBeLessThan(-10);
    expect(houseSvg(day, "x-")).toContain("data-window");
  });

  it("draws solar panels, a battery and a charge point only in a house that has them", () => {
    const none = houseSvg(sceneOf(view(), 12), "x-") + frontSvg(sceneOf(view(), 12));
    for (const part of ["solar", "battery", "charger", "car"]) expect(none).not.toContain(`data-part="${part}"`);
    const s = sceneOf(view({ energy: { solar: { watts: 2300 }, battery: { pct: 63, watts: 800 }, charger: { car: true, pct: 71, watts: 0 } } }), 12);
    const all = houseSvg(s, "x-") + frontSvg(s);
    for (const part of ["solar", "battery", "charger", "car"]) expect(all).toContain(`data-part="${part}"`);
    expect(all.match(/data-part="bar"/g)).toHaveLength(3); // 63%: three of four
    const away = sceneOf(view({ energy: { charger: { car: false, pct: null, watts: 0 } } }), 12);
    expect(houseSvg(away, "x-")).toContain('data-part="charger"');
    expect(frontSvg(away)).not.toContain('data-part="car"');
  });

  it("lets energy flow only where it flows, with small numbers in the language of the screen", () => {
    const energy = { solar: { watts: 2300 }, battery: { pct: 63, watts: 800 }, charger: { car: true, pct: 71, watts: 0 } };
    expect(flowsOf(sceneOf(view({ energy }), 12)).map((f) => f.from)).toEqual(["sun", "sun"]);
    expect(numbersOf(sceneOf(view({ energy }), 12), "nl").map((p) => p.text)).toEqual(["2,3 kW", "63%", "71%"]);
    const evening = { solar: { watts: 0 }, battery: { pct: 40, watts: -600 } };
    expect(flowsOf(sceneOf(view({ energy: evening }), 20)).map((f) => f.from)).toEqual(["battery"]);
    expect(numbersOf(sceneOf(view({ energy: evening }), 20), "en").map((p) => p.text)).toEqual(["40%"]);
    const unknown = { solar: { watts: null }, battery: { pct: null, watts: null }, charger: { car: true, pct: null, watts: 7400 } };
    expect(numbersOf(sceneOf(view({ energy: unknown }), 20), "en").map((p) => p.text)).toEqual(["7.4 kW"]);
  });

  it("lights a window when a lamp behind it is on, and closes the curtains", () => {
    const s = sceneOf(view({ windows: { living: { light: 2, closed: false, someone: true }, kitchen: { light: 1, closed: null, someone: false }, bedroom: { light: 0, closed: true, someone: false }, outside: { light: 2, closed: null, someone: false } } }, -15), 20);
    const svg = houseSvg(s, "x-");
    expect(svg).toContain('data-window="living" data-light="2"');
    expect(svg).toContain('data-window="kitchen" data-light="1"');
    expect(svg).toContain('data-window="bedroom" data-light="0"');
    expect(svg).toContain('data-closed="bedroom"');
    expect(svg).not.toContain('data-closed="living"');
    expect(svg).toContain('data-part="outside-lamp"');
    expect(svg).not.toContain("NaN");
    expect(windowAt("attic")).toEqual(windowAt("living"));
  });

  it("snows: a snowman; the moon grows and shrinks", () => {
    expect(frontSvg(sceneOf(view({ weather: "snowy" }), 12))).toContain('data-part="snowman"');
    expect(frontSvg(sceneOf(view(), 12))).not.toContain("snowman");
    expect(new Set([0, 0.2, 0.4, 0.6, 0.8].map((p) => moonPath(p))).size).toBe(5);
  });

  it("keeps the rain within what a wall tablet can carry, and stops it", () => {
    let strokes = 0;
    const c = new Proxy({}, { get: (_, k) => (k === "lineTo" ? () => strokes++ : k === "arc" ? () => strokes++ : () => {}), set: () => true }) as unknown as CanvasRenderingContext2D;
    const f = new Falling(() => 0.5);
    f.draw(c, 4000, 3000, weatherOf("pouring"), 0.03, 1);
    expect(strokes).toBeLessThanOrEqual(150);
    strokes = 0;
    f.draw(c, 4000, 3000, weatherOf("sunny"), 0.03, 2);
    expect(strokes).toBe(0);
  });
});
