// The example of the wall tablet (E11.56): an invented house where you choose the time, the
// weather and what the house has, and see what the screen then shows. The same example is in
// the demo house and on HouseMind's web page. It is only a picture: there is no house behind it,
// and nothing is sent. The words come from the language files, as everywhere.
import type { LivingHouseView, ProposalView, Snapshot } from "./types";
import type { T } from "./ui";

/** The skies to choose from, in Home Assistant's own words. */
export const SKIES = ["sunny", "cloudy", "rainy", "lightning-rainy", "snowy", "fog"] as const;
export type Sky = (typeof SKIES)[number];
export const HAS = ["solar", "battery", "charger", "garage", "terrace", "garden"] as const;
export type Part = (typeof HAS)[number];

export interface ShowHouse {
  minutes: number; // since midnight
  sky: Sky;
  has: Record<Part, boolean>;
  lamps: Record<string, number>; // what was switched in the example, per window
  curtains: boolean | null; // closed or open by an answer; null: as the hour has it
}

export const START: ShowHouse = { minutes: 19 * 60 + 15, sky: "sunny", has: { solar: true, battery: true, charger: true, garage: true, terrace: true, garden: true }, lamps: {}, curtains: null };

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
const smooth = (a: number, b: number, v: number) => {
  const x = clamp((v - a) / (b - a), 0, 1);
  return x * x * (3 - 2 * x);
};
const hhmm = (minutes: number) => `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(Math.floor(minutes) % 60).padStart(2, "0")}`;

/** With snow it is winter: a short day and a low sun. Otherwise a day in September. */
export function season(sky: Sky): { rise: number; set: number; top: number; month: number; day: number } {
  return sky === "snowy" ? { rise: 520, set: 1005, top: 20, month: 0, day: 11 } : { rise: 420, set: 1185, top: 40, month: 8, day: 14 };
}

/** The date and time on the clock of the example; the year is this one. */
export function dateOf(house: ShowHouse, today = new Date()): Date {
  const { month, day } = season(house.sky);
  return new Date(today.getFullYear(), month, day, Math.floor(house.minutes / 60), Math.floor(house.minutes) % 60);
}

/** Everyone is asleep: the last lamp is out until the first one gets up. */
export const asleep = (minutes: number) => minutes < 390 || minutes >= 1395;

function sunOf(house: ShowHouse): { height: number; day: boolean; way: number; word: string; at: number } {
  const { rise, set, top } = season(house.sky);
  const now = house.minutes;
  if (now >= rise && now <= set) {
    const way = (now - rise) / (set - rise);
    const height = top * Math.sin(Math.PI * way);
    const word = set - now <= 45 ? "setting" : now - rise <= 30 ? "rising" : top >= 40 && height >= top - 4 ? "high" : "sets";
    return { height, day: true, way, word, at: set };
  }
  const way = ((now - set + 1440) % 1440) / (1440 - (set - rise));
  const since = now - set;
  const word = since >= 0 && since <= 30 ? "gone" : rise - now >= 0 && rise - now <= 30 ? "rising" : "rises";
  return { height: -32 * Math.sin(Math.PI * way), day: false, way, word, at: rise };
}

const CLOUD: Record<Sky, number> = { sunny: 0, cloudy: 0.5, rainy: 0.84, "lightning-rainy": 1, snowy: 0.72, fog: 0.66 };
const POWER: Record<Sky, number> = { sunny: 1, cloudy: 0.42, rainy: 0.16, "lightning-rainy": 0.08, snowy: 0.12, fog: 0.2 };

/** The invented house at this moment: lamps on when it is dark and people are about, curtains
 *  closed in the evening, and solar power that follows the sun and the clouds. */
export function livingHouseAt(house: ShowHouse, t: T): LivingHouseView {
  const now = house.minutes;
  const sun = sunOf(house);
  const { height } = sun;
  const { rise, top } = season(house.sky);
  const night = asleep(now);
  const dark = height < 7 + CLOUD[house.sky] * (house.sky === "lightning-rainy" ? 24 : 9);
  const between = (a: number, b: number) => now >= a && now < b;
  const lit = (name: string, usual: number) => house.lamps[name] ?? usual;
  const window = (name: string, usual: number, closed: boolean | null) => {
    const light = lit(name, usual);
    return { light, closed, someone: light > 0 };
  };
  const windows = {
    bedroom: window("bedroom", between(405, 445) || between(1335, 1380) ? 1 : 0, night || now < 435 || now >= 1335),
    living: window("living", !night && dark && (between(430, 530) || between(930, 1350)) ? 2 : 0, house.curtains ?? (night || now < rise - 10 || (height < -2 && now > 720))),
    kitchen: window("kitchen", !night && dark && (between(410, 510) || between(990, 1290)) ? 2 : 0, null),
    bathroom: window("bathroom", between(415, 450) || between(1310, 1345) ? 2 : 0, null),
    upstairs: window("upstairs", !night && dark && between(960, 1230) ? 2 : 0, night || (height < -2 && now > 1200)),
    outside: window("outside", height < 0 && (between(720, 1395) || between(390, 800)) ? 1 : 0, null),
    door: window("door", 0, null),
    // Around the house, what it has: the garage is open for who comes home, and the terrace and the
    // garden have light on a dry evening.
    ...(house.has.garage ? { garage: window("garage", between(1070, 1100) || (dark && between(1100, 1170)) ? 2 : 0, !between(1070, 1100)) } : {}),
    ...(house.has.terrace ? { terrace: window("terrace", dark && POWER[house.sky] > 0.3 && between(1140, 1350) ? 2 : 0, null) } : {}),
    ...(house.has.garden ? { garden: window("garden", dark && between(1020, 1395) ? 1 : 0, null) } : {}),
  };
  const sunny = height > 0 ? Math.sin((Math.min(1, height / 40) * Math.PI) / 2) * POWER[house.sky] : 0;
  const watts = Math.round((4400 * sunny) / 10) * 10;
  const full = 26 + 66 * Math.max(0.25, POWER[house.sky]);
  const pct = now < 480 ? 32 - (6 * now) / 480 : now < 980 ? 26 + (full - 26) * smooth(480, 980, now) : full - ((now - 980) / 460) * 44 * Math.max(0.45, POWER[house.sky]);
  const lamps = Object.values(windows).some((w) => w.light === 2);
  return {
    weather: house.sky === "sunny" && !sun.day ? "clear-night" : house.sky,
    weatherText: null,
    sun: {
      height, top, day: sun.day, way: clamp(sun.way, 0, 1), morning: sun.day ? now < (rise + season(house.sky).set) / 2 : sun.way >= 0.5,
      moon: 0.2, text: t(`living_house.sun.${sun.word}`, { time: hhmm(sun.at) }),
    },
    windows,
    energy: {
      ...(house.has.solar ? { solar: { watts } } : {}),
      ...(house.has.battery ? { battery: { pct: Math.round(clamp(pct, 12, 96)), watts: house.has.solar && watts > 900 ? Math.round(watts * 0.4) : lamps ? -420 : 0 } } : {}),
      ...(house.has.charger ? { charger: { car: true, pct: Math.round(58 + 30 * smooth(540, 1020, now)), watts: between(540, 1020) ? 1800 : 0 } } : {}),
    },
  };
}

// The rooms behind the windows and around the house, by the names they have elsewhere in the app.
const ROOMS: Record<string, string> = {
  ...Object.fromEntries(["living", "kitchen", "bedroom", "bathroom", "garage", "outside"].map((room) => [room, `ui.knowledge.room.${room}`])),
  upstairs: "ui.knowledge.room.child_bedroom", terrace: "show.part.terrace", garden: "show.part.garden",
};
export const roomName = (window: string, t: T) => t(ROOMS[window]);
/** The icon of what the house has, where it has another name than the icon. */
export const HAS_ICONS: Partial<Record<Part, string>> = { garage: "garage_door", garden: "outside" };

/** What she answers to "which lamps are still on": what you see in the picture. */
export function lampsSentence(view: LivingHouseView, t: T): string {
  const rooms = Object.keys(ROOMS).filter((name) => view.windows[name]?.light);
  return rooms.length ? t("show.lamps", { rooms: rooms.map((name) => roomName(name, t)).join(", ") }) : t("show.lamps_none");
}

/** The question she asks: close the curtains, or open them if they are closed. */
export function questionOf(view: LivingHouseView, t: T): ProposalView {
  const closed = Boolean(view.windows.living.closed);
  return {
    id: 1, question: t(closed ? "show.open_curtains" : "show.close_curtains"), reason: t("show.why"), domain: t("ui.domain.covers"),
    area: roomName("living", t), canRule: true, areaId: null, entity: "", at: "", icon: closed ? "curtains" : "curtains_closed",
  } as ProposalView;
}

/** What the wall tablet gets to show: no more than it uses. */
export function snapshotAt(house: ShowHouse, t: T, language: string, more: { orb?: string | null; question?: ProposalView | null; did?: LivingHouseView["did"] } = {}): Snapshot {
  const view = livingHouseAt(house, t);
  const night = asleep(house.minutes);
  const weather = t(`weather.${view.weather}`);
  return {
    language,
    level: 2,
    orb: more.orb ?? (night ? "sleeping" : "calm"),
    line: night ? t("show.night") : t("status.people_home", {}, 3),
    proposals: more.question ? [more.question] : [],
    livingHouse: { ...view, did: more.did ?? null },
    tablet: {
      area: "living", name: roomName("living", t), awake: true, night: false, weather: weather.charAt(0).toUpperCase() + weather.slice(1),
      summary: night ? "" : t("ui.room.occupied"),
      scenes: [{ id: "movie", name: t("scenes.name.movie"), source: "start" }, { id: "cosy", name: t("scenes.name.cosy"), source: "start" }],
    },
  } as unknown as Snapshot;
}

/** The colours of the day along the time slider. */
export function dayColours(sky: Sky): string {
  const { rise, set } = season(sky);
  const at = (minutes: number) => `${((minutes / 1440) * 100).toFixed(1)}%`;
  return `linear-gradient(90deg, #0c1733, #1b2e52 ${at(rise - 80)}, #c58a9c ${at(rise)}, #94cdf5 ${at(rise + 90)}, #4fa3e6 ${at((rise + set) / 2)}, #94cdf5 ${at(set - 110)}, #f58f6c ${at(set)}, #3b3a72 ${at(set + 70)}, #0c1733 ${at(set + 170)})`;
}

/** Small drawings on the buttons for the weather. */
export const SKY_ICONS: Record<Sky, string> = {
  sunny: "M12 7.6a4.4 4.4 0 1 0 0 8.8a4.4 4.4 0 0 0 0-8.8zM12 2.6v2.6M12 18.8v2.6M2.6 12h2.6M18.8 12h2.6M5.4 5.4l1.8 1.8M16.8 16.8l1.8 1.8M5.4 18.6l1.8-1.8M16.8 7.2l1.8-1.8",
  cloudy: "M7 18.5a4.3 4.3 0 0 1-.4-8.6 5.8 5.8 0 0 1 11-1.1 4.9 4.9 0 0 1-.6 9.7z",
  rainy: "M7 14.5a4 4 0 0 1-.3-8 5.6 5.6 0 0 1 10.7-1 4.5 4.5 0 0 1-.5 9zM8.5 18l-1 3M12.5 18l-1 3M16.5 18l-1 3",
  "lightning-rainy": "M7 14.5a4 4 0 0 1-.3-8 5.6 5.6 0 0 1 10.7-1 4.5 4.5 0 0 1-.5 9M12.6 11.5l-3 5h4l-2.4 5",
  snowy: "M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9M9.5 4.6 12 7l2.5-2.4M9.5 19.4 12 17l2.5 2.4",
  fog: "M4 8h13M7 12h13M4 16h11M18 16h2",
};
