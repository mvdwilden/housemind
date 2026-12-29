import type { HistoryView } from "./history";
// What the server sends (src/housemind/server/views.py). Level decides which parts exist.

import type { Texts } from "./i18n";

/** An icon of the set and what it shows of the state now (E11.14, E11.15): a lamp's brightness,
 * a battery's level, how far a shutter is closed. */
export interface IconLook {
  icon?: string;
  pct?: number;
  onOff?: boolean; // a lamp that cannot dim: it says "on", not "100%" (18-12-2026)
  level?: number;
  closed?: number;
}

export interface Device extends IconLook {
  id: string;
  name: string;
  domain: string;
  state: string;
  on: boolean;
  /** A device's own light or one of its settings (E3.18): no lamp, nothing HouseMind switches. */
  kind?: "" | "status_led" | "setting";
  /** What it is, in a word (E3.11): "lamp", "instelling", "meet de lucht" …; and only AI said so. */
  function?: string;
  fromAi?: boolean;
  device?: string;
  /** A group (E3.28): its members, and whether it lives in the radio network (E11.32). */
  members?: string[];
  radio?: boolean;
}

/** A room's entities per device (E3.18), its settings last. */
export interface DeviceGroup {
  id: string;
  name: string;
  model: string;
  items: Device[];
}
/** A device group as the server sends it: ids into the room's devices (code QA 3, punt 16). */
export interface DeviceGroupRef {
  id: string;
  name: string;
  model: string;
  items: string[];
}

export interface Room {
  id: string;
  name: string;
  floor: string | null;
  role: string;
  icon?: string; // the icon of its role, or the one chosen in HA (E11.14)
  active?: (IconLook & { name: string })[]; // what is on: lamps first (E11.14)
  occupied: boolean;
  dark: boolean;
  lightsOn: number;
  closed?: boolean | null; // the curtains; null without (E11.55)
  drawing?: string; // which drawing its card has (E11.55)
  temperature: number | null;
  summary: string;
  devices: Device[];
  groups?: DeviceGroupRef[];
  appliances?: { id: string; name: string; icon: string; status: string }[]; // one line each (E11.63)
  scenes?: { id: string; name: string; source: "start" | "person" }[];
  zones?: RoomZone[];
}

/** One zone of a presence sensor (E3.24): someone there or not, and what follows it. */
export interface RoomZone {
  id: string;
  name: string;
  on: boolean;
  state: string;
  note: string;
}

export interface Floor {
  id: string;
  name: string;
  rooms: string[];
}

/** Why Vesta is red, orange or amber, for the line under her word (E10.4). */
export interface Why {
  text: string;
  notification: number | null;
  proposal: number | null;
}

export interface Notice extends IconLook {
  id: number;
  kind: "emergency" | "important" | "info" | "learning";
  text: string;
  at: string;
  day?: string; // yyyy-mm-dd in the house: Logboek shows the date beside the time (10-12-2026)
  actions: string[];
  proposal: number | null;
  labels?: Record<string, string>; // a button's own words, such as an alarm's name (E9.10)
  // Per person (E10.40): what "Niet meer tonen" offers, whether this person put it off or
  // switched it off, until when, and what of it can be shown again.
  mute?: { key: string; text: string }[];
  hidden?: "muted" | "later";
  laterUntil?: string;
  unmute?: { key: string; text: string }[];
}

export interface ProposalView extends IconLook {
  id: number;
  question: string;
  reason: string;
  domain: string;
  area: string;
  canRule: boolean;
  areaId: string | null; // its path in the network while it waits (E11.31)
  entity: string;
  at: string;
  lamps?: ProposalLamp[]; // a stand for a room: what each lamp gets (E5.16)
}

export interface ProposalLamp {
  name: string;
  pct?: number;
  kelvin?: number;
  colour?: string; // a colour name of the stand
  text?: string; // "alleen helderheid", "blijft zoals hij is", "gaat uit"
  off?: boolean;
  stays?: boolean;
}


export interface ReadyCounter {
  key: string;
  label: string;
  value: number;
  target: number;
  text: string; // "96 situaties gezien · 20 nodig"
  met: boolean; // enough of this (never for the corrections: those count against)
  history?: number; // how much of it came from the history (E4.14)
}

/** "Wat ik nu zou doen" (E-295, 20.14): per room, what HouseMind would do now. */
/** Straks, in Brein › Ritme: the next moments of the day and what HouseMind will then do. */
export interface LaterLine {
  text: string;
  chip: string; // Doe ik, Vraag ik eerst, Zou ik, or Niet: and why
  outcome: string; // executed, proposed, observed or denied
  icon?: string;
  pct?: number;
}

export interface LaterMoment {
  key: string; // dark, light, bed or wake
  at: string;
  title: string;
  how: string;
  lines: LaterLine[];
  nothing: string | null;
}

export interface Later {
  at: string;
  moments: LaterMoment[];
  unknown: string[];
  blocked: string | null;
}

/** "Zelf een stap zetten" (20.10): the three steps, with what may not and why. */
export interface OwnStep {
  key: string;
  step: string | null; // the step an administrator set here, if any
  choices: { step: string; name: string; allowed: boolean; why: string | null }[];
  goes?: string | null; // which automations go off on Autonoom, and which it asks about (E4.26)
}

/** One skill in one room on "Klaar voor autonomie?" (E4.27). */
export interface ReadySkill {
  skill: string;
  area: string;
  what: string;
  skillName: string; // "licht bij binnenkomen", for the list with filters
  room: string; // "Keuken"
  step: string;
  stepName: string;
  heldBack: boolean;
  ready: boolean;
  progress: number;
  bar: { value: number; target: number; against?: boolean; history?: number };
  good?: number | null; // how often it went well (E4.9); null: nothing judged yet
  watching?: boolean; // an automation or another system steers it: HouseMind only watches
  proven?: boolean; // right often enough: one question, in Wacht op jou
  unseen?: boolean; // a rule of a new device that has not come up yet (E3.8): its own flag (E11.43)
  byDoor?: string; // a small room with one door: its door says who is in (E3.27)
  counters: ReadyCounter[];
  text: string;
  when?: string; // when HouseMind does it, in the words of its step, from Betrokken (E4.28)
  whenDetail?: string; // on Expert: sensors, thresholds, wait, source and how sure (E4.29)
  numbers?: { score: number; confidence: number; hits: number; misses: number; corrections: number; since: string | null };
  own?: OwnStep; // an administrator on Expert
  forget?: boolean; // "Vergeet dit" for an administrator (E4.16)
  steer?: { ids: string[]; text: string }; // the HA automation that steers it (E4.25)
  question?: SteerQuestion; // for an administrator: switch it off, or on again (E4.25)
}

/** The question in a row (E4.25): "off" on Autonomous while an automation still steers it,
 * "on" after a step back while HouseMind switched one off. After a no only the button stays. */
export interface SteerQuestion {
  kind: "off" | "on";
  id: string;
  text: string;
  declined: boolean;
  button: string;
}

export interface ReadyAutomation {
  id: string;
  name: string;
  state: string;
  ready: number;
  total: number;
  rooms?: string[]; // the rooms it teaches, for the room filter
  text: string;
  history?: string | null; // what the history says about it (E4.14)
  // The one list of automations (E11.45): what it teaches, what it does (AI), and for an
  // administrator Uitzetten or Weer aanzetten (E3.50).
  teaches?: string[];
  does?: DoesView | null;
  canTurnOff?: boolean;
  canTurnOn?: boolean;
  causes?: string[]; // what starts it, for the filter (E11.45)
  labels?: string[]; // in Home Assistant (E3.14)
  categories?: string[];
}

/** A part (lighting, covers, climate …) on "Klaar voor autonomie?": skills from level 3. */
export interface ReadyPart {
  domain: string;
  name: string;
  off?: boolean; // the part is off: asleep, what it learned kept (E4.3)
  offSince?: string | null;
  counts: Record<string, number>;
  cap: string | null;
  capName: string | null;
  text: string;
  limit: boolean;
  corrections?: { weeks: number[]; text: string }; // per week, oldest first, from level 3 (E1.7)
  own?: OwnStep; // an administrator from level 3 (20.10)
  skills?: ReadySkill[];
  rooms?: number; // in how many rooms, each once; 0 for the whole house (E11.7)
  automations?: ReadyAutomation[];
  appliances?: ApplianceView[]; // Huishouden: only messages (E11.64)
}

/** A household appliance as one (E3.56): what it does now and which messages it gives. */
export interface ApplianceView {
  id: string;
  name: string;
  icon: string;
  room: string;
  status: string;
  tells: string;
  away: string; // an oven: on while nobody is home is always told
  could: string; // what Home Assistant could tell but keeps off
  mayTurnOn: boolean; // an administrator
}

export interface PartView {
  part: string;
  state: string; // off, observe, propose, autonomous
  experimental: boolean;
  does?: string | null; // a part that only gives messages: on or off, and what it does (E11.64)
  offSince?: string | null;
  goes?: string | null; // which automations go off on Autonoom, and which it asks about (E4.26)
}

export interface RuleView extends IconLook {
  id: number;
  text: string;
}

/** The temperature of a house rule: its unit in this house and how far it goes (E1.11). */
export interface RuleDegrees { unit: string; low: number; high: number; step: number; start: number }

/** The house in motion (E11.31): the newest thing done or asked, from its room to the device. */
export interface LivePath {
  area: string;
  entity: string;
  outcome: string;
  at: string;
  text: string;
  id: number | null; // the decision, for 'Waarom?' beside the line
  flowFor: number; // ms the line still flows after it happened; the line under it stays
}




export interface Prefs {
  brainTab?: string; // the tab open in Brein last (E11.42, B-316)
  tidyTab?: string; // the tab open in the Check-up last (E14.15, B-536)
  amount: "less" | "normal" | "more";
  kinds: Record<"important" | "info" | "learning", boolean>;
  maxPerDay: number;
  questionsPerDay: number; // the question budget on level 4 (E10.31)
  language: string;
  textSize: "normal" | "large";
  timing?: "normal" | "longer" | "long"; // time to talk and to read (E11.26)
  theme: "auto" | "dark" | "light";
  emergencyPush: boolean | null; // messages in danger: yes, no, or not chosen (E10.38)
  bundleAt: string; // the day's bundle, "HH:MM" (B-30)
  quietFrom: string; // own quiet hours on level 4, "" = learned (E10.39)
  quietUntil: string;
  briefing: Record<"weather" | "agenda" | "energy", boolean>;
  bedtimeCheck: boolean;
  fluent?: boolean; // talking freely with Vesta, over Google's line (E10.52)
  reportDay: number;
  spokenPerDay: number;
  address: "je" | "u";
  tour?: number[]; // the levels this person saw the tour for (E11.5)
}

export interface EnergyPoint {
  at: string;
  price: number | null;
  solar: number;
  house: number;
  boiler: number;
  grid: number; // + from the grid, − to the grid
  battery?: number; // measured, before now only: + charging, − giving (E8.4, E8.21)
  car?: number; // measured, before now only
  extra?: number; // after now: what HouseMind plans besides the boiler (preheating, an appliance)
  gap?: number; // measured: what went out without coming in – a measurement is missing (E8.21)
  past: boolean; // before now: what was measured today
  sell?: number | null; // Expert: the price for giving back (B-225)
  solarLow?: number; // Expert: the margin of the sun, when HouseMind measured enough (B-225)
  solarHigh?: number;
}

// The day clock (E8.20, B-223): the coming 24 hours per quarter, with what HouseMind does.
export interface EnergyClock {
  start: number; // minutes after midnight of the first quarter
  now: string;
  soc?: number | null; // how full the home battery is now, measured (E8.4)
  doing: string | null;
  summary: string; // the clock in words, for who cannot see the colours
  points: { at: string; price: number | null; solar: number; doing: string | null }[];
}

// A stretch in the timeline under the plan (B-224).
export interface EnergyBlock {
  row: string; // boiler, heat_pump, export, appliance
  action: string;
  from: number; // index of the first point
  to: number; // index after the last point
  label: string;
  start: string;
  end: string;
  why: string;
  price: string | null;
  expected?: string | null; // what it should bring (E8.15)
}

// The sum (E8.21): in and out, and what went out without coming in.
export interface EnergySum {
  in: number;
  out: number;
  gap: number;
}

export type EnergyTodayKey =
  | "solar_kwh"
  | "import_kwh"
  | "battery_out_kwh"
  | "house_kwh"
  | "car_kwh"
  | "battery_in_kwh"
  | "export_kwh";

export interface EnergyLive {
  solar: number | null;
  grid: number | null; // + from the grid, − to the grid
  house: number | null; // the rest
  batteries?: { name: string | null; pct: number | null; watts: number | null; about?: boolean }[]; // + charging
  cars?: { name: string | null; watts: number | null; plugged: boolean | null; pct: number | null; about?: boolean }[];
  about?: string[]; // "solar", "grid": roughly, from a kWh counter
  sum?: EnergySum | null;
}

export interface EnergyView {
  sentence: string;
  more?: string; // Lees meer: the manual's part that explains the sentence (E8.6)
  has: Record<string, boolean | number>;
  // Now and today (E8.17, B-252, E8.21): the sun, the grid, each home battery and each car –
  // only shown (E8.4) – and the house as the rest, with the sum.
  live?: EnergyLive;
  today?: Partial<Record<EnergyTodayKey, number>>;
  todaySum?: EnergySum;
  without?: string; // what the plan after now leaves out ("zonder batterij en auto")
  chart?: EnergyPoint[];
  clock?: EnergyClock | null;
  blocks?: EnergyBlock[];
  currency?: string;
  steps?: { device: string; what: string; start: string; end: string; why: string; price?: string | null; expected?: string | null; calc?: string }[];
  // What each part brought in the last four weeks; a part that did not pay rests (E8.15).
  parts?: { name: string; text: string; resting: boolean; amount: number; icon?: string }[];
  // The prices in numbers, and what is in them – only what the integration states (E8.19).
  priceRange?: string;
  priceBasis?: string;
  peak?: string; // the limit on a quarter's power, and whose it is (E8.14)
  tips?: string[]; // without steering, never a notification (B-254)
  measuringDay?: { day: number; of: number } | null; // the first weeks (E8.6)
  costs?: { today: string; month: string; exportKwh: number }; // B-255
  savings?: {
    measuring: boolean;
    daysLeft: number;
    total: number;
    kwh: number;
    miss: number | null; // how far the comparison may be off by itself (E1.9)
    sure: boolean;
    compared: number;
    days: { day: string; label: string; cost: number; expected: number; saving: number }[];
  };
  baseLoad?: string;
  usersToday?: ({ name: string; kwh: number } & IconLook)[];
  table?: (EnergyPoint & { steps: string })[];
  users?: ({ name: string; watts: number } & IconLook)[];
}

export interface EnergySettingsView {
  goal: string;
  peakLimitKw: number | null;
  priceMode: string;
  has: Record<string, boolean | number>;
  country: string;
}

/** One thing the brain thought (E11.30): saw → thought → did; more per level. */
export interface MindItem extends IconLook {
  at: string;
  area: string;
  outcome: string;
  outcomeName: string;
  text: string;
  saw?: string[];
  thought?: string;
  did?: string;
  details?: string[];
  checks?: { name: string; state: "ok" | "stop" | "none"; means?: string }[]; // the gate's checks, Expert (QA 3), as a bar
  cause?: string; // from level 2: what it saw and what it did, for the flow (E11.30)
  effect?: string;
  title?: string; // on Huis, in few words: "Licht in de keuken uit"
}

export interface Snapshot {
  orb: string;
  secured?: boolean; // the alarm is on (E10.3)
  vesta?: { name: string; formal: boolean; talks?: boolean }; // talks: freely (E10.52)
  themes?: SchemeView[]; // the colour schemes that passed the check (E11.23, E11.24)
  manual?: { available: boolean; links: Record<string, string> }; // the manual in the app (E18.8)
  line: string;
  why?: Why | null; // why Vesta has her colour, in that line instead (E10.4)
  mind?: MindItem[];
  level: number;
  language: string;
  texts: Texts;
  fallback: Texts;
  levels: { level: number; key: string }[];
  user: { name: string | null; isAdmin: boolean };
  paused: { active: boolean; open: boolean; until: string | null; domains: Record<string, string | null>; hour?: string | null; morning?: string | null; parts?: string[] };
  tests?: { id: number; room: string; part: string; until: string }[]; // a testkwartier that runs (E17.8)
  features: { energy: boolean; ai: string };
  version: string;
  news?: News | null; // what is new, by level, once (E18.6)
  languageNames: Record<string, string>;
  haOldest?: string; // the lowest Home Assistant version (Over HouseMind, E11.51)
  prefs: Prefs;
  onboarding: { person: boolean; house: boolean; again?: boolean }; // again: with the answers of now (E13.17)
  houseMode?: string; // home, away, sleep, vacation or guests (E3.40)
  safeMode?: string | null; // after a failed update: failed or newer (E13.13)
  speech?: { cloud: string[]; local: boolean } | null; // where Vesta's voice goes (20.19)
  // Not set up yet (E13.4): "pending", the step the administrator is at, or "done".
  setup?: { state: string; language: string; readWait?: number; labels?: number }; // readWait: seconds Klaar still waits (E13.7); labels used as a hint (E3.14)
  activeAreas: number;
  totalAreas: number;
  day?: string;
  dayNote?: { kind: string; source: string; text: string } | null;
  areas: { id: string; name: string }[];
  tablet: TabletView | null;
  livingHouse?: LivingHouseView | null; // the house itself, as it is now (E11.54)
  rooms?: Room[];
  notifications?: Notice[];
  proposals?: ProposalView[];
  floors?: Floor[];
  rules?: RuleView[];
  ruleDegrees?: RuleDegrees; // the unit and limits of a rule's temperature (E1.11)
  readiness?: ReadyPart[];
  readinessOther?: ReadyAutomation[]; // automations no part lists, in the same list (E11.45)
  knowledgeWaiting?: number; // what waits in Wat ik weet, an administrator from Involved (E11.48)
  youGet?: string[]; // what this person gets (E10.35)
  keepTerms?: string[]; // how long HouseMind keeps what (E15.6)
  history?: HistoryView; // reading the history (E4.14)
  rhythm?: Rhythm; // the rhythm of the house, from Involved (E3.41, E3.42)
  rhythmLine?: string; // Informed: the rhythm in one sentence on Huis (E3.42)
  dayRing?: number[]; // Ontzorgd: a dot per thing done today (E11.27)
  livePath?: LivePath | null; // from Betrokken: the newest decision as a path (E11.31)
  dayRooms?: { room: string; marks: { at: number; outcome: string }[] }[]; // levels 2 and 3 (E11.30)
  reaction?: { ms: number | null; maxMs: number | null }; // Expert: in Over HouseMind (QA 3)
  energy?: EnergyView | null;
  demo?: DemoLive; // only in a demo house: the bar with the house's own time (E17.3)
}

// 'Speel het huis' (E17.3, chapter 25): only in a demo house.
export interface DemoLive {
  now: string; // the demo house's time when the server sent it
  speed: number; // 0.05 (twenty times slower) … 1 … 20 (twenty times faster)
  running: boolean; // Play; false: Stop – the time stands still (B-188)
  busy: { what: string; kind: string; done: number } | null; // a jump or a story going on
  held: boolean; // 'Lang weg': the residents stay away
}

export interface PlayLine {
  at: string;
  day: string; // the house's own date (yyyy-mm-dd)
  text: string;
  type: "done" | "notice";
  kind: string | null;
}

export interface PlayView {
  house: string;
  speeds: number[];
  jumps: string[];
  stories: string[];
  rooms: { id: string; area: string; name: string; on: boolean; kind: "presence" | "motion" }[];
  residents: { id: string; name: string; home: boolean }[];
  switches: { id: string; name: string; room: string; kind: string; on: boolean }[];
  openings: { id: string; name: string; kind: string; open: boolean }[];
  weather: { condition: string; temperature: number | null; set: string | null; outdoorSet: number | null; outdoor: number[]; choices: string[] } | null;
  temperatures: { area: string; name: string; value: number | null }[];
  emergencies: { key: string; id: string; room: string; on: boolean }[];
  energy: { prices: boolean; price: string | null; solar: boolean; sky: string | null } | null;
  held: boolean;
  learning: boolean;
  live: DemoLive;
  steps: { observe: number; propose: number; autonomous: number };
  last: { kind: string; key: string; since: string } | null;
  happened: PlayLine[];
}

/** Test het huis (E17.4, E17.5, E17.8, E17.9, E17.10, E17.11, E17.12, design 70): what the panel shows for one room. */
/** How a line of Speel het na goes for real (E17.5): on Autonoom, Voorstellen or Observeren, held
 * by a hand, steered by something else, not at all, or an emergency. */
export type TestKind = "auto" | "ask" | "watch" | "hand" | "other" | "not" | "emergency";

// The drawn phone of Test het huis (E17.15): what would come in the chosen situation.
export interface TestPhone {
  name: string;
  messages: { tone: "emergency" | "important" | "learning" | "info"; title: string; text: string; buttons: string[]; camera: boolean; who: string }[];
  none: string | null;
  send: boolean; // there is a message, and a phone of whoever tests
  why: string | null; // … or why not
  sent: string | null; // on their phone now, for a minute
}

export interface TestView {
  rooms: { id: string; name: string; icon?: string }[];
  area: string | null;
  now: string; // what the room measures now, in one line
  // Speel het na: only what the room has (E17.5); a part of the day brings its light (E17.6).
  situations: { key: string; on: boolean; implied: boolean }[];
  // Per line how it goes for real, and whether Doe het echt does it – else why not (E17.5).
  lines: ({ text: string; real: string; kind: TestKind; outcome: string; will: boolean; skip: string | null } & IconLook)[];
  // Doe het echt in this room (E17.5): until when, and per line done, back, kept, left or not.
  plays: { id: number; until: string; running: boolean; lines: ({ text: string; state: "done" | "back" | "kept" | "left" | "skipped" | "note"; say: string } & IconLook)[] }[];
  // Loop zelf rond, the testkwartier (E17.8): the parts this room can test for real, and the one running.
  quarter: { parts: { key: string; name: string; running: { id: number; until: string } | null }[]; minutes: number[]; standard: number };
  anyRunning: boolean;
  nothing: string | null;
  happened: { id: number; at: string; text: string; outcome: string; check: string | null; ms: number | null; test: boolean }[];
  blocked: string | null; // an emergency now: no testing (E17.12)
  phone?: TestPhone | null;
}

export interface DeviceRow extends IconLook {
  id: string;
  name: string;
  area: string;
  device: string; // the device it belongs to, for "Per ruimte" (E11.45)
  deviceId: string;
  typeKey: string;
  part: string;
  step: string; // autonomous, propose, observe, measure, left_alone
  domain: string;
  kind: string | null;
  safety: string | null;
  maxStep: string | null;
  controls: boolean;
  excluded: boolean;
  state: string;
  detects?: string | null; // a camera: which detections HouseMind follows (E9.25)
  daylight?: string; // a light sensor that sees no daylight, and what HouseMind goes by there (E5.29)
  works?: string; // a switch of your own: which lamps a press on it works, and how (E5.34)
  vesta?: string; // how Vesta says it (E10.7)
  labels?: string[]; // its labels in Home Assistant, and its device's (E3.14)
  labelHint?: string | null; // the label that gave its part
  // A group (E3.28): what kind, its members, and whether it switches them in one go.
  group?: { source: string; sourceName: string; radio: boolean; members: string[]; steers: boolean; why?: string };
  partOf?: { id: string; name: string }; // the group that switches this device
  areaId?: string;
  levels?: LevelsView; // a lamp's standen (E5.8, E5.11, E5.12, E5.13, E5.14, E5.17, E5.25)
  temps?: TempsView; // its room's Temperaturen (E7.2)
}

/** A lamp's standen in Brein › Apparaten (B-413). */
export interface LevelsView {
  on: boolean; // standen on: what was set goes before what HouseMind learned (16-12-2026)
  can: "onoff" | "dim" | "white" | "colour";
  pct: number[];
  colour: { rhythm?: boolean; kelvin?: number; name?: string }[];
  dim: "keep" | "off";
  keep?: "stands" | "on" | "off"; // Altijd aan or Altijd uit (E5.31)
  keepStand?: number; // Altijd aan: on this stand, 0 – 3
  source: "own" | "group" | "start";
  sourceName: string;
  kelvin: [number, number];
  colours: { key: string; name: string }[];
  edit: boolean;
  rhythm: { by: "ha"; name: string | null; ours?: boolean } | { by: "own"; on: boolean } | null;
  offWait?: OffWaitView | null; // uit na … zonder beweging (E5.4); null: never by itself (outside)
}

/** How long a lamp waits once its room is empty (E5.4). */
export interface OffWaitView {
  minutes: number | null; // the minutes set for it, also while its standen are off; null: none
  own: boolean; // its own minutes count now; false: what the room learned counts
  room: number; // the room's learned or start wait, in minutes
  roomText: string; // "5 min", "1,5 min"
  learned: boolean;
  along?: boolean; // a switch that is a lamp: with the other lamps here (E5.33)
  line: string; // the line in the lamp's row
  sensed: boolean; // a sensor can tell nobody is there (E4.18)
  motionOnly: boolean; // only motion: someone sitting still is not seen
  max: number;
}

export interface AutomationView {
  id: string;
  name: string;
  state: "taken_over" | "still_off" | "off" | "unreadable" | "hand" | "signal" | "danger" | "left_alone" | "along" | "stays" | "kept" | "ready" | "own" | "button" | "asked" | "learning";
  text: string;
  teaches: string[];
  canTurnOff: boolean;
  canTurnOn: boolean;
  history?: string | null; // what the history says about it (E4.14)
  rooms: string[]; // what the buttons above the list filter on (E11.45)
  parts: string[];
  causes: string[];
  scene: boolean;
  labels?: string[]; // in Home Assistant (E3.14)
  categories?: string[];
  labelHint?: string | null; // the category or label that gave its part
  does?: DoesView | null; // what it does in plain words, from AI (B-346)
}

/** What an automation or script does, in plain words from AI (B-346): only to read. */
export interface DoesView {
  text: string;
  part: string;
  takeOver: "yes" | "partly" | "no";
}

/** A scene or script in Home Assistant, only to look at (E1.12, E11.45). */
export interface SceneScriptView {
  id: string;
  name: string;
  kind: "scene" | "script";
  rooms: string[];
  parts: string[];
  text: string;
  labels?: string[]; // in Home Assistant (E3.14)
  categories?: string[];
  labelHint?: string | null;
  does?: DoesView | null; // a script, in plain words from AI (B-346)
}

/** One thing HouseMind knows of the house (E3.20): a room's or a switch's role, what a sensor
 * measures (from behaviour, E3.13), where the rules doubt (B-359), what an entity is (E3.11),
 * with where it stands (E11.48) – so that every answer can be taken back (E3.22). */
export interface KnowledgeRow {
  id: string; // "area:hobby:role"
  kind: "area" | "entity";
  field: "role" | "measures" | "temperature" | "opening" | "status_led" | "function" | "one_door" | "covering" | "detector" | "lamp" | "button" | "rolled_up" | "works" | "senses" | "leads_out";
  label: string; // what it is about: "Ruimte", "Schakelaar", "Deur of raam" …
  name: string;
  what: string; // what HouseMind thinks: "Werkkamer", "een lamp", "meet licht"
  role: string;
  source: "ai" | "behaviour" | "rules" | "person";
  fromAI: boolean; // still only AI's: watched and learned, not proposed or done (50.8)
  note: string; // what Klopt means for it
  state: "open" | "yes" | "no"; // Te bevestigen, Bevestigd, Klopt niet (E11.48)
  since: string; // when it got this state
  room: string; // its room's name, or "" (E11.48)
  roomId: string;
  device?: string; // the device an entity belongs to, to fold per device (E11.48)
  deviceId?: string;
  deviceModel?: string; // its type, beside the device's name (E3.21)
  was?: string; // what HouseMind thought itself, under a person's own answer (E3.22)
  why?: string;
  certainty?: number; // percent
  options?: { id: string; name: string }[]; // another sensor of the room (B-359)
  unknown?: boolean; // a room HouseMind does not know (E3.23): only the list, no Klopt
}

/** Wat ik weet in Brein (E11.48), for administrators on Betrokken and Expert: Herkend (a count),
 * every finding with its state, and the scenes and scripts to read. */
export interface HouseKnowledgeView {
  ai: boolean;
  busy: boolean;
  recognised: number;
  rows: KnowledgeRow[];
  functions: { id: string; name: string }[];
  described: number;
  roles: { id: string; name: string }[];
  switchRoles: { id: string; name: string }[]; // what a switch drives (E3.19)
  scenes: SceneScriptView[];
}

export interface VestaVoice {
  engine: string;
  language: string | null;
  voice: string | null;
}

export interface VestaSettings {
  name: string;
  defaultName: string;
  language: string;
  houseLanguage: string; // the language of the house, to change in House settings (E10.13)
  languages: Record<string, string>; // each language in its own words
  chosen: VestaVoice | null;
  recommended: VestaVoice | null;
  engines: { id: string; name: string; voices: { id: string; name: string }[]; cloud?: boolean; names?: boolean; speaks?: boolean }[];
}

/** A colour scheme from a file (E11.23, E11.24): the colours by their design-system role. */
export interface SchemeView {
  id: string;
  name: string;
  hint: string;
  base: "dark" | "light";
  level: "AA" | "AAA";
  colours: Record<string, string>;
  glow: number;
  own: boolean;
}

/** Why a colour scheme file is left out (E11.24). */
export interface SchemeProblem {
  file: string;
  code: "unreadable" | "id" | "base" | "level" | "missing" | "not_a_colour" | "contrast";
  role: string | null;
  on: string | null;
  ratio: number | null;
  need: number | null;
  value: string | null;
}

export interface HouseSettings {
  vesta?: VestaSettings;
  themes?: { ok: { id: string; name: string; own: boolean; file: string; level: string }[]; problems: SchemeProblem[]; example: string };
  knowledgeUpdates: boolean;
  knowledgeVersion: string | null;
  updatesPublished: boolean;
  care: { person: string; contact: string; consent: boolean; ownAccount?: boolean; agreed?: boolean } | null; // M-8
  persons: { id: string; name: string }[];
  contacts: { id: string; name: string }[];
  experimental: string[];
  currency: string;
  givenBack: boolean;
  consentLearning: boolean;
  historyLearning?: boolean;
  history?: HistoryView; // learning from the history (E4.14)
  maxStep: Record<string, string>;
  parts?: PartView[]; // one list, Uit to Autonoom (E4.3)
  petAreas: string[];
  newPersonLevel: number; // where a new resident begins (E2.6)
  residentTopLevel?: number; // the highest level for a non-administrator (QA 3)
  phonelessResidents: boolean; // residents without a phone of their own (E3.31)
  departed?: { id: string; name: string }[]; // no longer in HA: to forget (QA 2, M-9)
  privateNames?: string[]; // their first names, only to leave them out at an AI (B-174)
  namesInRooms?: string[]; // names found in room names, also left out
  livedIn?: boolean; // looking lived-in on vacation (E9.13)
  vestaWindow?: boolean; // Vesta opens her window with a question by herself, for the whole house (E10.29)
  // Which alarm is "the alarm" (B-67) and the sounds that only count after a choice (16.2).
  security?: {
    alarms: { id: string; name: string; inUse: boolean }[];
    alarm: string | null;
    auto: string | null; // the only alarm in use: taken by itself (E9.10)
    cameras: boolean;
    sounds: string[];
    chosen: string[];
    hasAlarm: boolean;
    coverings: { id: string; name: string; short?: string; area: string }[]; // may open at an alarm (B-170)
    open: string[]; // chosen by an administrator; nothing by default
    selfArm?: { away: boolean; night: boolean }; // on by itself, the standing yes (E9.11)
    selfCan?: { away: boolean; night: boolean }; // possible: that mode, no code
    // The alarm reaction (E9.9, E9.14): lamps that flash red, what goes up at a fire.
    signalLamps?: { id: string; name: string; short?: string; area: string; suggested: boolean }[];
    signal?: string[];
    fireCovers?: { id: string; name: string; short?: string; area: string }[];
    fireOpen?: string[];
  };
  calendar?: boolean; // one yes to read the calendar (20.19)
  calendarAsked?: boolean; // answered, yes or no
  hasCalendar?: boolean; // the house has a calendar in HA
  areas: { id: string; name: string }[];
  automations: AutomationView[];
  scenesScripts?: SceneScriptView[];
  snapshots?: string[]; // days to go back to (20.13)
  ai: {
    enabled: boolean;
    provider: string;
    baseUrl: string;
    modelRoutine: string;
    modelStrong: string;
    monthlyBudget: number;
    maxBudget?: number; // in the house's own currency
    hasKey: boolean;
    status: string;
    consent: boolean;
    local: boolean;
    remote?: boolean; // an own AI address outside the home network (QA 2, M-7)
    spent: number;
    budgetState: string;
    budget: number;
    taskModels?: Record<string, string>; // Expert: a model per task (E12.5)
    spentByTask?: Record<string, number>;
    // The AI tasks of Home Assistant to choose from, and where each works (E12.4).
    aiTasks?: { id: string; name: string; place: "local" | "cloud" | "unknown" }[];
    aiTaskLimit?: number; // questions a day to one in the cloud
    images?: boolean; // camera images described by the AI in the house (E12.11)
  };
  gemini?: {
    // Vesta's voice from Google Gemini (E10.50)
    enabled: boolean;
    voice: string; // empty: the recommended one
    monthlyBudget: number;
    maxBudget: number;
    hasKey: boolean;
    consent: boolean;
    talk?: boolean; // a flowing conversation too (E10.52)
    talkConsent?: boolean; // … with a yes of its own (E15.12)
    names?: boolean; // first names aloud (E10.51)
    namesConsent?: boolean; // … again with a yes of its own (E15.12)
    status: string; // why she speaks as she does now
    spent: number;
    budget: number;
    voices: { id: string; name: string }[]; // the recommended one first
    example: { said: string; sent: string } | null; // what goes to Google of a sentence
  };
  // The notices of the phone app (E11.65); null: nobody in this house has the app.
  phoneApp?: {
    status: string; // no_key, key, environment, no_phone, on
    hasKey: boolean;
    keyId: string;
    teamId: string;
    phones: number; // that can show a notice
    mine: number;
    list: { person: string; phone: string; name: string; seen: string | null }[];
  } | null;
}

export interface Toast {
  id: number;
  text: string;
  undo: boolean;
}

/** The house itself, as it is now (E11.54): what the drawing shows. What is not known is null;
 *  what the house does not have is not there. */
export interface LivingHouseView {
  weather: string | null; // Home Assistant's own word for the weather
  weatherText: string | null;
  sun: {
    height: number; // degrees above the horizon
    top: number; // how high it comes today
    day: boolean;
    way: number; // from sunrise (0) to sunset (1), or through the night
    morning: boolean; // the colours of the dawn, or of the evening
    moon: number; // 0 new, 0.5 full
    text: string | null;
  } | null;
  // light: 0 off, 1 soft, 2 on; closed: the curtains, null without
  windows: Record<string, { light: number; closed: boolean | null; someone: boolean }>;
  energy: {
    solar?: { watts: number | null };
    battery?: { pct: number | null; watts: number | null };
    charger?: { car: boolean; pct: number | null; watts: number };
  };
  did?: { window: string; at: string } | null; // the lamp or curtain HouseMind just switched
}

export interface TabletView {
  area: string;
  name: string;
  awake: boolean;
  night: boolean;
  weather: string | null;
  summary: string;
  scenes: { id: string; name: string; source: "start" | "person" }[];
  // The doorbell (E9.24): its camera straight from Home Assistant, for 30 seconds.
  doorbell?: { at: string; seconds: number; left: number; where: string; url: string | null } | null;
  // The alarm or a fire, while it goes on (E9.17): red, what, where and when; a break-in with a
  // camera's image and the button to the alarm, a fire without anything that distracts.
  alarm?: { kind: string; title: string; where: string; at: string; advice: string; url?: string | null; alarm?: string | null } | null;
}

export interface IntegrationView {
  available: boolean;
  installed: string | null;
  foreign: boolean;
  current: string | null;
  loaded: boolean;
  setup: "configured" | "discovered" | null;
  forward: string;
  name: string;
  agents: string[];
  // Vesta's own Assist pipeline (E13.10): hers, someone's with HouseMind's agent, none yet, or
  // no agent yet (the link comes first).
  pipeline?: { state: "ours" | "other" | "none" | "no_agent"; name?: string; language?: string; voice?: string };
  // Whether HA really reaches HouseMind now (20.23): ok, an old key, or nothing heard.
  contact?: "ok" | "refused" | "none";
  linking?: boolean; // "Koppelen" under way: restarting HA, finishing the link (20.23)
  finish?: "done" | "restart" | "failed" | null; // how finishing it in HA last went
  speech?: { cloud: string[]; local: boolean } | null; // where her voice goes (20.19); null while HA restarts
}


/** "Mijn gegevens" (E15.6): what HouseMind keeps about one person. */
export interface MyData {
  known: boolean;
  level: number;
  preferences: Record<string, unknown>;
  consents: Record<string, unknown>;
  conversations: number;
  answers: { at: string; device: string; answer: string }[];
  rules: string[];
}

/** What is new in this version, as much as fits the level (E18.6). */
export interface News {
  version: string;
  one?: string;
  list?: string[];
}

/** One thing in Home Assistant netjes (E14.4, B-245). */
export interface TidyItem {
  key: string;
  kind:
    | "integration_down"
    | "device_down"
    | "unavailable"
    | "not_provided"
    | "duplicate"
    | "missing_ref"
    | "not_provided_group"
    | "unavailable_group"
    | "meter_still"
    | "meter_still_group"
    | "integration_silent"
    | "energy_no_grid"
    | "energy_issues"
    | "energy_missing"
    | "unused_on"
    | "unused_off";
  name: string;
  target: string;
  since: string;
  heavy: boolean;
  followsCount: number;
  follows: { entityId: string; name: string; room: string | null }[];
  depends: string[];
  dependsCount: number;
  used: number;
  open: string;
  entity?: { entityId: string; name: string; room: string | null; icon?: string };
  state?: string;
  missing?: string[];
  suggest?: { entityId: string; name: string; room: string | null };
  source?: { id: string; name: string | null }; // the integration (B-258)
  rooms: string[];
  meter?: { role: string; value: string; unit: string | null; expected_wh: number | null }; // B-265
  candidates?: { entityId: string; name: string; room: string | null }[]; // B-267
  issues?: { type: string; entityId: string; name: string; room: string | null }[]; // B-267
  energyMissing?: { what: string; name: string; kwh?: string | null }[]; // E8.21
  can: ("off" | "off_all" | "not_duplicate" | "leave" | "mark" | "review" | "keep_on" | "keep")[]; // B-239, B-243, B-244
  markTarget: string | null; // what 'Bewust uit' goes on
  suggestMark?: { how: "hours" | "dark"; start?: string; end?: string }; // 'Meestal uit … – bewust?'
  review?: string; // the mark that asks 'Klopt dit nog?'
  days?: number; // B-240: not run for this many days
  never?: boolean; // never ran: counted from when HouseMind first saw it
  season?: boolean; // an automation for a season, which waited a year
}

type TidyEntity = { entityId: string; name: string; room: string | null; icon?: string };

/** The three tiles of Home Assistant netjes (B-241). */
export interface TidySystem {
  at: string;
  backup: { state: "ok" | "old" | "none" | "own" | "unknown"; at?: string; days?: number; heavy?: boolean; keep?: TidyKeep };
  database: {
    state: "ok" | "grows" | "unknown";
    bytes?: number;
    engine?: string | null;
    growth?: number | null;
    busiest?: (TidyEntity & { every: number })[];
  };
  disk: {
    state: "ok" | "filling" | "full" | "unknown";
    used?: number;
    total?: number;
    usedText?: string; // as Home Assistant says it ("40.7 GB")
    totalText?: string;
    share?: number;
    heavy?: boolean;
    free?: number;
    backup?: number; // the size of the newest automatic backup (E14.9)
    room?: number; // how many more backups fit, rounded down
    looseBytes?: number; // what the old loose backups take, when the disk fills
    backups?: number; // what all backups on this device take, for the ring (E14.9)
  };
  keepAll: boolean; // Home Assistant keeps every automatic backup (E14.9)
  loose: { id: string; name: string; date: string; size: number }[]; // old loose backups, oldest first
}

/** What Home Assistant does with its automatic backups (E14.9): how often and how many. */
export interface TidyKeep {
  recurrence: "daily" | "custom_days" | "never";
  days: string[]; // "mon" … "sun"
  copies: number | null;
  keepDays: number | null;
}

/** The last update and what changed since (B-242). */
export interface TidyThing {
  key: string;
  part: "core" | "os" | "supervisor" | null; // else an integration, an app or firmware (E14.10)
  name: string;
  from: string | null;
  to: string;
}

export interface TidyUpdate {
  from: Record<string, string>;
  to: Record<string, string>;
  things: TidyThing[];
  at: string;
  since: string;
  errors: { domain: "automation" | "script"; name: string; error: string; at: string; open: string }[]; // E14.16
  done: "well" | "lost" | "errors" | null; // the line after the last look (E14.10)
  checks: string[];
  next: string | null;
  lost: { source: string; name: string; down: boolean; count: number; entities: TidyEntity[]; open: string }[];
  back: TidyEntity[];
  backCount: number;
  known: boolean;
}

/** A new version of Home Assistant that waits, and what in it touches this house (E14.16). */
export interface TidyComing {
  from: string;
  to: string;
  versions: string[]; // the monthly versions read
  unread: string[]; // could not be read: no changes there does not mean none
  older: string[]; // the first and the last that were too far back to read
  all: number; // changes in those versions, for any house
  changes: { version: string; title: string; integrations: string[]; text: string; ai: boolean; url: string }[];
}

/** An earlier update, and what went wrong then (E14.10). */
export interface TidyHistory {
  at: string;
  things: TidyThing[];
  looked: number;
  lost: number;
  lostNames: string[];
  errors: number;
  back: number;
}

/** The last round of Home Assistant netjes (E14.1, B-245). */
export interface TidyView {
  checkedAt: string | null;
  startsAt: string | null;
  count: number;
  broken: TidyItem[];
  unused: TidyItem[]; // B-240
  system: TidySystem | null; // B-241
  update: TidyUpdate | null; // B-242
  coming: TidyComing | null; // E14.16
  history: TidyHistory[]; // E14.10
  off: { target: string; name: string; kind: "entity" | "automation"; reason: string; at: string }[]; // B-243
  decided: { key: string; choice: string; name: string; at: string; count?: number }[]; // B-244
  marks: { target: string; name: string; how: string; start: string | null; end: string | null; until: string | null; reviewAt: string; at: string }[]; // B-239
}

/** Namen en indeling in Check-up (E14.3): one proposal, as Nu → Voorstel. */
export interface NamingItem {
  key: string;
  kind: "room" | "name" | "label" | "category";
  name: string; // what it is called now
  room: string | null;
  icon: string | null;
  now: string; // its room, name or labels now, in words; empty: none
  to: string; // the proposal in words; empty: a person says it
  value: string; // the proposal as Home Assistant knows it: a name, or an id
  fresh: boolean; // a new label or category
  why: string;
  params: Record<string, string | number>;
  ticked: boolean;
  ai: boolean;
  helps: boolean; // HouseMind itself gets wiser from it
  joins: boolean; // it will join the rules of its new room
  warns: string[]; // automations that steer the whole room or label
  warnsMore: number;
}
export interface NamingView {
  style: "keep" | "short"; // the room in the names
  rooms: { id: string; name: string }[];
  items: NamingItem[];
  done: { id: number; at: string; kind: NamingItem["kind"]; name: string; now: string; was: string }[];
}

/** The rhythm of the house (E3.41, E3.42, chapter 35). */
export interface RhythmMoment {
  key: string;
  label: string;
  value?: string;
  learning?: string;
  detail?: string; // Expert: how many days the time held
}

export interface RhythmDay {
  key: string;
  label: string;
  bar: { kind: "sleep" | "morning" | "away" | "home"; from: number; to: number }[];
  unsure?: { from: number; to: number }[]; // not sure yet, striped over the bar (E3.42)
  learning?: boolean; // the bar comes from the nights so far, not from settled times
  moments: RhythmMoment[];
}

export interface RhythmOther {
  key: string;
  label: string;
  value?: string;
  from?: string;
  to?: string | null;
}

/** What HouseMind learned in one room (E12.14): its own sentences, and the AI's story. */
export interface RhythmHabit {
  area: string;
  icon?: string; // the room's icon (E11.14)
  room: string;
  lines: string[];
  text: string | null; // the AI's story, only when written for exactly these sentences
  ai: boolean;
}

export interface Rhythm {
  now?: string | null; // the part of the day now, from the house's rhythm (E3.44)
  today?: string; // today's type of day and the minute now: the line "nu" on its bar (E3.42)
  minute?: number;
  days: RhythmDay[];
  other: RhythmOther[];
  note: string | null;
  habits?: RhythmHabit[];
}

/** One temperature in the Temperaturen window (E7.2) and where it comes from. */
export interface TempValue {
  value: number;
  from: "own" | "learned" | "start" | "start_away";
}

/** Temperaturen of a room (E7.2): Thuis, Slapen and Weg per way of working, and "Pas na". */
export interface TempsView {
  area: string;
  room: string;
  count: number; // thermostats in the room: they all get these
  one: boolean; // one setpoint for heating and cooling
  limits: Partial<Record<"heat" | "cool", [number, number]>>;
  values: Partial<Record<"heat" | "cool", Record<"home" | "sleep" | "away", TempValue>>>;
  after: number; // hours before Weg
  afterSteps: number[];
  step: number; // half degrees, or whole ones in Fahrenheit (E1.11)
  setback: number; // how far Weg starts from Thuis
  own: boolean;
  now: "heat" | "cool"; // what the room's thermostats do now: the window opens there
}
