import { describe, expect, it } from "vitest";
import { chosenLabels, rooms, rowsOf, search, ticked, toggleAll, type Choice } from "./choose";

const lamp = (id: string, short: string, area: string, suggested = false): Choice => ({ id, name: `${area} - ${short}`, short, area, suggested });

const house: Choice[] = [
  lamp("g1", "Lamp 1", "Garage"), lamp("g2", "Lamp 2", "Garage"), lamp("g10", "Lamp 10", "Garage"),
  lamp("e1", "Lamp 1", "Eetkamer"), lamp("e2", "Lamp 2", "Eetkamer"),
  { id: "t1", name: "Eettafel - Lamp 1", short: "Eettafel - Lamp 1", area: "Eetkamer" },
  { id: "t2", name: "Eettafel - Lamp 2", short: "Eettafel - Lamp 2", area: "Eetkamer" },
  { id: "t3", name: "Eettafel - Lamp 3", short: "Eettafel - Lamp 3", area: "Eetkamer" },
  lamp("h1", "Kapstok links", "Hal beneden", true), lamp("h2", "Lamp 1", "Hal beneden", true),
  { id: "x", name: "Losse lamp", area: "" },
];

describe("Choosing per room in Huisinstellingen (the administrator, 30-11-2026)", () => {
  it("splits per room, rooms by name and the devices without a room last", () => {
    expect(rooms(house).map((r) => r.area)).toEqual(["Eetkamer", "Garage", "Hal beneden", ""]);
    expect(rooms(house).find((r) => r.area === "Hal beneden")?.suggested).toBe(true);
    expect(rooms(house).find((r) => r.area === "Garage")?.suggested).toBe(false);
  });

  it("makes three or more of the same name with a number one row, in number order", () => {
    const garage = rowsOf(house.filter((c) => c.area === "Garage"));
    expect(garage).toHaveLength(1);
    expect(garage[0].kind === "series" && garage[0].series.label).toBe("Lamp 1–10");
    expect(garage[0].kind === "series" && garage[0].series.items.map((c) => c.id)).toEqual(["g1", "g2", "g10"]);
    // Two of a name stay two rows; three of another name are one.
    const dining = rowsOf(house.filter((c) => c.area === "Eetkamer"));
    expect(dining.map((r) => (r.kind === "one" ? r.item.id : r.series.label))).toEqual(["Eettafel - Lamp 1–3", "e1", "e2"]);
  });

  it("finds a room by its name with all its devices, or a device by its name", () => {
    expect(search(house, "garage").map((c) => c.id)).toEqual(["g1", "g2", "g10"]);
    expect(search(house, "kapstok").map((c) => c.id)).toEqual(["h1"]);
    expect(search(house, "eettafel 2").map((c) => c.id)).toEqual(["t2"]);
    expect(search(house, "  ")).toHaveLength(house.length);
  });

  it("ticks a whole room or series: all on, and off again when all were on", () => {
    const garage = house.filter((c) => c.area === "Garage");
    let chosen = new Set(["g2"]);
    expect(ticked(garage, chosen)).toBe("some");
    chosen = toggleAll(garage, chosen);
    expect(ticked(garage, chosen)).toBe("all");
    chosen = toggleAll(garage, chosen);
    expect(ticked(garage, chosen)).toBe("none");
  });

  it("shows what is chosen short: a whole room or series as one label", () => {
    const chosen = new Set(["g1", "g2", "g10", "h2", "t1", "t2", "t3", "x"]);
    expect(chosenLabels(house, chosen)).toEqual(["Eetkamer · Eettafel - Lamp 1–3", "Garage", "Hal beneden · Lamp 1", "Losse lamp"]);
    expect(chosenLabels(house, new Set())).toEqual([]);
  });
});
