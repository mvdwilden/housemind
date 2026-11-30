// Choosing devices per room in Huisinstellingen (what opens at an alarm, the signal lamps,
// what goes up at a fire). The administrator (30-11-2026): one long list of sixty lamps in three
// narrow columns, each name with its room twice, was "onoverzichtelijk". Now a window splits
// them per room, a series of the same name with a number (Lamp 1 to Lamp 10) is one row, and
// search finds a name or a room. Generic: rooms and names come from Home Assistant.

export interface Choice {
  id: string;
  name: string; // the name in Home Assistant
  short?: string; // the name without its room (from the server); else the name
  area: string; // the room's name, "" without one
  suggested?: boolean;
}

export interface Series {
  key: string;
  label: string; // "Lamp 1–10"
  items: Choice[];
}

export type Row = { kind: "one"; item: Choice } | { kind: "series"; series: Series };

export interface Room {
  area: string; // "" for devices without a room
  rows: Row[];
  items: Choice[]; // every device in the room, in order
  suggested: boolean;
}

const SERIES_FROM = 3; // three or more of the same name with a number: one row
const NUMBERED = /^(.*?)[\s\-–—_.#]*(\d+)$/u;

export const shortOf = (c: Choice): string => c.short || c.name;

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** The rows of one room: a device on its own, or a series of three or more. */
export function rowsOf(items: Choice[]): Row[] {
  const sorted = [...items].sort((a, b) => collator.compare(shortOf(a), shortOf(b)));
  const bases = new Map<string, Choice[]>();
  for (const item of sorted) {
    const m = NUMBERED.exec(shortOf(item));
    if (!m || !m[1].trim()) continue;
    const key = m[1].trim().toLocaleLowerCase();
    bases.set(key, [...(bases.get(key) ?? []), item]);
  }
  const rows: Row[] = [];
  const done = new Set<string>();
  for (const item of sorted) {
    if (done.has(item.id)) continue;
    const m = NUMBERED.exec(shortOf(item));
    const members = m && m[1].trim() ? bases.get(m[1].trim().toLocaleLowerCase()) ?? [] : [];
    if (m && members.length >= SERIES_FROM) {
      const numbers = members.map((c) => Number(NUMBERED.exec(shortOf(c))?.[2] ?? 0));
      const label = `${m[1].trim()} ${Math.min(...numbers)}–${Math.max(...numbers)}`;
      rows.push({ kind: "series", series: { key: `${item.area}\u0000${m[1].trim().toLocaleLowerCase()}`, label, items: members } });
      for (const c of members) done.add(c.id);
    } else {
      rows.push({ kind: "one", item });
      done.add(item.id);
    }
  }
  return rows;
}

/** Per room, rooms by name and the devices without a room last. */
export function rooms(items: Choice[]): Room[] {
  const by = new Map<string, Choice[]>();
  for (const item of items) by.set(item.area, [...(by.get(item.area) ?? []), item]);
  return [...by.entries()]
    .sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : collator.compare(a, b)))
    .map(([area, list]) => {
      const rows = rowsOf(list);
      const ordered = rows.flatMap((r) => (r.kind === "one" ? [r.item] : r.series.items));
      return { area, rows, items: ordered, suggested: list.some((c) => c.suggested) };
    });
}

/** What search keeps: a room whose name matches keeps all its devices; else the devices whose
 * name matches. Without search, everything. */
export function search(items: Choice[], text: string): Choice[] {
  const words = text.trim().toLocaleLowerCase().split(/\s+/u).filter(Boolean);
  if (!words.length) return items;
  return items.filter((c) => {
    const hay = `${c.area} ${c.name} ${shortOf(c)}`.toLocaleLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** How many of these are chosen: none, some or all – for a tick on a room or a series. */
export function ticked(items: Choice[], chosen: ReadonlySet<string>): "none" | "some" | "all" {
  const n = items.filter((c) => chosen.has(c.id)).length;
  return n === 0 ? "none" : n === items.length ? "all" : "some";
}

/** A tick on a room or a series: all on, or – when all were on – all off. */
export function toggleAll(items: Choice[], chosen: ReadonlySet<string>): Set<string> {
  const next = new Set(chosen);
  const on = ticked(items, chosen) !== "all";
  for (const c of items) {
    if (on) next.add(c.id);
    else next.delete(c.id);
  }
  return next;
}

/** The labels of what is chosen, for the line in Huisinstellingen: "Hal beneden · Lamp 1".
 * A whole series is one label ("Garage · Lamp 1–10"), and so is a whole room ("Garage"). */
export function chosenLabels(items: Choice[], chosen: ReadonlySet<string>): string[] {
  const out: string[] = [];
  for (const room of rooms(items)) {
    if (room.area && room.items.length > 1 && ticked(room.items, chosen) === "all") {
      out.push(room.area);
      continue;
    }
    for (const row of room.rows) {
      if (row.kind === "series") {
        if (ticked(row.series.items, chosen) === "all") out.push(label(room.area, row.series.label));
        else for (const c of row.series.items) if (chosen.has(c.id)) out.push(label(room.area, shortOf(c)));
      } else if (chosen.has(row.item.id)) {
        out.push(label(room.area, room.area && shortOf(row.item) === room.area ? "" : shortOf(row.item)));
      }
    }
  }
  return out;
}

const label = (area: string, name: string): string => (area && name ? `${area} · ${name}` : area || name);
