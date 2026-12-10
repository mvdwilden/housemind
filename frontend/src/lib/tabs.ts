// A row of tabs (E11.42, E14.15): one part at a time, in Brein and in the Check-up. What both
// share: which tab opens, and the keys that move along the row.

/** The tab that opens: the one asked for or kept for this person, if it is there; otherwise
 * the first. */
export function openTab<K extends string>(wanted: string | null | undefined, tabs: K[], first: K): K {
  return tabs.find((t) => t === wanted) ?? tabs[0] ?? first;
}

/** Arrow keys move along the tabs, Home and End to the first and the last (WAI-ARIA tabs). */
export function nextTab<K extends string>(tabs: K[], current: K, key: string): K | null {
  const i = tabs.indexOf(current);
  if (key === "ArrowRight") return tabs[(i + 1) % tabs.length];
  if (key === "ArrowLeft") return tabs[(i - 1 + tabs.length) % tabs.length];
  if (key === "Home") return tabs[0];
  if (key === "End") return tabs[tabs.length - 1];
  return null;
}
