// The colours of the charts – the energy plan, the clock of today, the ring of the disk – made
// for the colour scheme that shows (E11.23, E11.24, audit P3-19). They were fixed, chosen on a
// dark background: on Licht seven of the ten did not reach 3:1, the least for a graphic (WCAG
// 1.4.11). Now a light and a dark set, and each colour is held against the backgrounds of the
// scheme itself: on a scheme someone made it goes towards the text until it can be seen.
import { contrast, mix } from "./livinghouse";

const SETS = {
  dark: {
    blue: "#3d8bfd", orange: "#ff9150", dear: "#e8590c", yellow: "#f3b65b", sky: "#74c0fc",
    violet: "#9c8cff", teal: "#5ed4c4", pink: "#f06595", green: "#69db7c", red: "#ff6b6b",
  },
  light: {
    blue: "#1d5fd1", orange: "#d4610e", dear: "#a33a06", yellow: "#a87400", sky: "#1f86c4",
    violet: "#6a52dc", teal: "#0b867b", pink: "#d02f6b", green: "#2f8a42", red: "#d92b2b",
  },
} as const;
const LEAST = 3; // WCAG 1.4.11: a part of a graphic against what is around it
const GROUNDS = ["inkt", "vlak", "verhoogd"]; // what a chart lies on

/** `colour` when it can be seen on every ground, else as little nearer the text as needed. The
 * text of a scheme can always be read there, so there is always such a colour. */
export function seen(colour: string, grounds: string[], text: string): string {
  for (let part = 0; part < 1; part += 0.05) {
    const tried = mix(colour, text, part);
    if (grounds.every((ground) => contrast(tried, ground) >= LEAST)) return tried;
  }
  return text;
}

/** The CSS variables of the charts for one scheme: `--chart-blue`, and `--chart-blue-word` for
 * words on it, black or white, whichever reads best (always 4.5:1 or more). `--chart-quiet` is
 * for the use of the house itself: there, but behind the rest. */
export function chartVars(scheme: { base: string; colours: Record<string, string> }): Record<string, string> {
  const base = scheme.base === "light" ? "light" : "dark";
  const grounds = GROUNDS.flatMap((role) => scheme.colours[role] ?? []);
  const text = scheme.colours.tekst ?? (base === "light" ? "#000000" : "#ffffff");
  const set: Record<string, string> = { ...SETS[base], quiet: mix(scheme.colours.inkt ?? (base === "light" ? "#ffffff" : "#000000"), text, 0.45) };
  const vars: Record<string, string> = {};
  for (const [name, colour] of Object.entries(set)) {
    const shown = seen(colour, grounds, text);
    vars[`--chart-${name}`] = shown;
    vars[`--chart-${name}-word`] = contrast("#000000", shown) >= contrast("#ffffff", shown) ? "#000000" : "#ffffff";
  }
  return vars;
}
