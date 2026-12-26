import { describe, expect, it } from "vitest";
import { chartVars, seen } from "./chartcolours";
import { contrast } from "./livinghouse";

// A scheme of HouseMind and ones a person could make: each passes the readability check of the
// server (text 4.5:1 on every background). tests/test_ui_chart_colours.py looks at the real
// files in a real browser.
const LICHT = { base: "light", colours: { inkt: "#F2F4F9", vlak: "#FFFFFF", verhoogd: "#EEF1F7", tekst: "#121829" } };
const OWN = [
  { base: "light", colours: { inkt: "#C9CFDC", vlak: "#D5DAE4", verhoogd: "#BFC6D4", tekst: "#10131C" } }, // dull
  { base: "light", colours: { inkt: "#F4D58D", vlak: "#FFE8A8", verhoogd: "#EFC764", tekst: "#2B1B00" } }, // yellow
  { base: "dark", colours: { inkt: "#3A3F4C", vlak: "#444A59", verhoogd: "#4C5364", tekst: "#FFFFFF" } }, // grey
  { base: "dark", colours: { inkt: "#5A1F1F", vlak: "#6A2626", verhoogd: "#742B2B", tekst: "#FFF3EE" } }, // red
];
const NAMES = ["blue", "orange", "dear", "yellow", "sky", "violet", "teal", "pink", "green", "red", "quiet"];

describe("the colours of the charts (E11.24, audit P3-19)", () => {
  it("can be seen on every background of every scheme, also one someone made", () => {
    for (const scheme of [LICHT, ...OWN]) {
      const vars = chartVars(scheme);
      for (const name of NAMES) {
        for (const role of ["inkt", "vlak", "verhoogd"] as const) {
          expect(contrast(vars[`--chart-${name}`], scheme.colours[role]), `${name} on ${scheme.colours[role]}`).toBeGreaterThanOrEqual(3);
        }
        expect(contrast(vars[`--chart-${name}`], vars[`--chart-${name}-word`])).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("keeps a colour that can be seen as it is, and changes another no more than needed", () => {
    expect(seen("#1d5fd1", ["#ffffff"], "#000000")).toBe("#1d5fd1");
    const nearer = seen("#f3b65b", ["#ffffff"], "#000000");
    expect(contrast(nearer, "#ffffff")).toBeGreaterThanOrEqual(3);
    expect(contrast(nearer, "#ffffff")).toBeLessThan(4);
  });

  it("has colours without a scheme too", () => {
    expect(chartVars({ base: "dark", colours: {} })["--chart-blue"]).toBe("#3d8bfd");
    expect(Object.keys(chartVars({ base: "light", colours: {} }))).toHaveLength(NAMES.length * 2);
  });
});
