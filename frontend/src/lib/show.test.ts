import { describe, expect, it } from "vitest";
import { asleep, dateOf, lampsSentence, livingHouseAt, questionOf, SKIES, snapshotAt, START, type ShowHouse } from "./show";

const t = (key: string, params: Record<string, string | number> = {}, count?: number) =>
  [key, ...Object.values(params), ...(count === undefined ? [] : [count])].join(" ");
const at = (hour: number, more: Partial<ShowHouse> = {}): ShowHouse => ({ ...START, minutes: hour * 60, ...more });

describe("the example of the wall tablet (E11.56)", () => {
  it("has the sun up by day and down at night, with what it does in words", () => {
    expect(livingHouseAt(at(13.4), t).sun).toMatchObject({ day: true, text: "living_house.sun.high 19:45" });
    expect(livingHouseAt(at(7.2), t).sun).toMatchObject({ day: true, morning: true, text: "living_house.sun.rising 19:45" });
    expect(livingHouseAt(at(19.3), t).sun).toMatchObject({ day: true, morning: false, text: "living_house.sun.setting 19:45" });
    expect(livingHouseAt(at(20), t).sun?.text).toBe("living_house.sun.gone 07:00");
    expect(livingHouseAt(at(2), t).sun).toMatchObject({ day: false, text: "living_house.sun.rises 07:00" });
    for (let minutes = 0; minutes < 1440; minutes += 5) {
      const sun = livingHouseAt({ ...START, minutes }, t).sun!;
      expect(sun.height > 0.001).toBe(sun.day && sun.way > 0 && sun.way < 1);
      expect(sun.way).toBeGreaterThanOrEqual(0);
      expect(sun.way).toBeLessThanOrEqual(1);
    }
  });

  it("is winter when it snows: a short day and a low sun", () => {
    expect(livingHouseAt(at(17.5, { sky: "snowy" }), t).sun?.day).toBe(false);
    expect(livingHouseAt(at(12, { sky: "snowy" }), t).sun!.height).toBeLessThan(21);
    expect(dateOf(at(12, { sky: "snowy" })).getMonth()).toBe(0);
    expect(dateOf(at(12)).getMonth()).toBe(8);
    expect(dateOf(at(19.25)).getMinutes()).toBe(15);
  });

  it("has light when it is dark and people are up, none by day or when all sleep", () => {
    const lit = (house: ShowHouse) => Object.values(livingHouseAt(house, t).windows).filter((w) => w.light).length;
    expect(lit(at(13))).toBe(0);
    expect(lit(at(3))).toBe(0);
    expect(lit(at(20.2))).toBeGreaterThanOrEqual(3);
    expect(lit(at(17, { sky: "lightning-rainy" }))).toBeGreaterThan(lit(at(17)));
    expect(livingHouseAt(at(21), t).windows.living.closed).toBe(true);
    expect(livingHouseAt(at(13), t).windows.living.closed).toBe(false);
    // Around the house: a string of lights on a dry evening, and the garage open for who comes home.
    const evening = livingHouseAt(at(20.5), t).windows;
    expect([evening.terrace.light, evening.garden.light, evening.garage.closed]).toEqual([2, 1, true]);
    expect(livingHouseAt(at(20.5, { sky: "rainy" }), t).windows.terrace.light).toBe(0);
    expect(livingHouseAt(at(18), t).windows.garage).toMatchObject({ light: 2, closed: false });
    expect(asleep(3 * 60)).toBe(true);
    expect(asleep(13 * 60)).toBe(false);
  });

  it("keeps what was switched in the example", () => {
    expect(livingHouseAt(at(13, { lamps: { kitchen: 2 } }), t).windows.kitchen.light).toBe(2);
    expect(livingHouseAt(at(13, { curtains: true }), t).windows.living.closed).toBe(true);
  });

  it("draws only what the house has, and solar power follows the clouds", () => {
    const none = livingHouseAt(at(13, { has: { solar: false, battery: false, charger: false, garage: false, terrace: false, garden: false } }), t);
    expect(none.energy).toEqual({});
    const around = (windows: object) => Object.keys(windows).filter((name) => ["garage", "terrace", "garden"].includes(name));
    expect(around(none.windows)).toEqual([]);
    expect(around(livingHouseAt(at(13), t).windows)).toEqual(["garage", "terrace", "garden"]);
    const sun = (sky: ShowHouse["sky"]) => livingHouseAt(at(13, { sky }), t).energy.solar!.watts!;
    expect(sun("sunny")).toBeGreaterThan(sun("cloudy"));
    expect(sun("cloudy")).toBeGreaterThan(sun("rainy"));
    expect(livingHouseAt(at(2), t).energy.solar?.watts).toBe(0);
    for (const sky of SKIES) for (let hour = 0; hour < 24; hour++) {
      const { battery, charger } = livingHouseAt(at(hour, { sky }), t).energy;
      expect(battery!.pct).toBeGreaterThanOrEqual(12);
      expect(battery!.pct).toBeLessThanOrEqual(96);
      expect(charger!.pct).toBeLessThanOrEqual(88);
    }
  });

  it("gives the tablet its words, in the language of the screen", () => {
    const snap = snapshotAt(at(13), t, "en");
    expect(snap.tablet).toMatchObject({ awake: true, night: false, name: "ui.knowledge.room.living", weather: "Weather.sunny" });
    expect(snap.orb).toBe("calm");
    expect(snapshotAt(at(2), t, "en")).toMatchObject({ orb: "sleeping", line: "show.night" });
    expect(lampsSentence(livingHouseAt(at(13), t), t)).toBe("show.lamps_none");
    expect(lampsSentence(livingHouseAt(at(13, { lamps: { kitchen: 2 } }), t), t)).toBe("show.lamps ui.knowledge.room.kitchen");
    expect(lampsSentence(livingHouseAt(at(13, { lamps: { garage: 2, garden: 1 } }), t), t)).toBe("show.lamps ui.knowledge.room.garage, show.part.garden");
    expect(questionOf(livingHouseAt(at(13), t), t).question).toBe("show.close_curtains");
    expect(questionOf(livingHouseAt(at(22), t), t).question).toBe("show.open_curtains");
  });
});
