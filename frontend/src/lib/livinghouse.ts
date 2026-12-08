// The living house (E11.54): the house itself on the screen, as it is now. The sky has the
// colours of where the sun really is, the weather is the weather of now, and a window is lit
// when a lamp behind it is on. What this house does not have is not drawn. Only numbers and
// colours go into the drawing – never a name or a text from Home Assistant.
import type { LivingHouseView } from "./types";

export interface Weather {
  cloud: number; // 0 clear … 1 closed
  rain: number;
  snow: number;
  fog: number;
  storm: boolean;
  gloom: number; // how much darker the sky is
}

const CLEAR: Weather = { cloud: 0, rain: 0, snow: 0, fog: 0, storm: false, gloom: 0 };
// Home Assistant's own words for the weather.
const WEATHER: Record<string, Partial<Weather>> = {
  sunny: {},
  "clear-night": {},
  partlycloudy: { cloud: 0.32 },
  cloudy: { cloud: 0.62, gloom: 0.04 },
  windy: { cloud: 0.2 },
  "windy-variant": { cloud: 0.45 },
  fog: { cloud: 0.66, fog: 1 },
  rainy: { cloud: 0.84, rain: 0.6, gloom: 0.22 },
  pouring: { cloud: 0.95, rain: 1, gloom: 0.32 },
  hail: { cloud: 0.9, rain: 0.8, gloom: 0.28 },
  lightning: { cloud: 1, storm: true, gloom: 0.45 },
  "lightning-rainy": { cloud: 1, rain: 0.9, storm: true, gloom: 0.45 },
  snowy: { cloud: 0.72, snow: 1 },
  "snowy-rainy": { cloud: 0.8, snow: 0.6, rain: 0.25 },
};

/** The weather in the drawing; without a weather report, or with a word it does not know, a
 *  quiet sky with a few clouds. */
export function weatherOf(word: string | null | undefined): Weather {
  return { ...CLEAR, ...(WEATHER[word ?? ""] ?? { cloud: 0.2 }) };
}

/** The small icon beside the weather in words (components/Icon): the sun by day, the moon by night. */
export function weatherIcon(word: string | null | undefined, sunHeight: number): string {
  const { storm, snow, rain, fog, cloud } = weatherOf(word);
  if (storm) return "storm";
  if (snow) return "snow";
  if (rain) return "rain";
  if (fog) return "fog";
  if (cloud >= 0.4) return "cloud";
  if (sunHeight <= -1) return cloud > 0.25 ? "cloud" : "moon";
  return cloud > 0.25 ? "partly" : "sun";
}

// --- Colours ----------------------------------------------------------------------------------

const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v));
/** From 0 at a to 1 at b, without a hard edge. */
const smooth = (a: number, b: number, v: number) => {
  const x = clamp((v - a) / (b - a));
  return x * x * (3 - 2 * x);
};
const rgb = (c: string) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
const hex = (c: number[]) => "#" + c.map((v) => Math.round(clamp(v, 0, 255)).toString(16).padStart(2, "0")).join("");
export const mix = (a: string, b: string, t: number): string => {
  const [x, y] = [rgb(a), rgb(b)];
  return hex(x.map((v, i) => v + (y[i] - v) * t));
};
export const luminance = (c: string): number => {
  const [r, g, b] = rgb(c).map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
export const contrast = (a: string, b: string): number => {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};
const grey = (c: string, t: number, dark = 1) => {
  const [r, g, b] = rgb(c);
  const l = (0.3 * r + 0.59 * g + 0.11 * b) * dark;
  return mix(c, hex([l * 0.82, l * 0.93, l * 1.14]), t);
};

type Sky = [string, string, string]; // above, the middle, near the ground
type Step = [number, ...Sky]; // from this height of the sun
const DAWN: Step[] = [
  [-20, "#050916", "#0c1733", "#1b2e52"], [-8, "#141d45", "#3a4278", "#8f6f97"], [-1, "#4a5a9a", "#c58a9c", "#f7b79a"],
  [5, "#86a9dc", "#f0c3bd", "#fde0c0"], [14, "#74b4ea", "#bfe0f6", "#fdeedd"], [35, "#4fa3e6", "#94cdf5", "#dff2fd"],
];
const DUSK: Step[] = [
  [-20, "#050916", "#0c1733", "#1b2e52"], [-8, "#101842", "#3b3a72", "#8b5a84"], [-1, "#2f3578", "#a05c8c", "#f58f6c"],
  [5, "#4a6cb4", "#e7a487", "#ffcf8f"], [14, "#6fb0e6", "#c3dcee", "#fde6c4"], [35, "#4fa3e6", "#94cdf5", "#dff2fd"],
];
function skyAt(steps: Step[], height: number): Sky {
  let before = steps[0];
  if (height <= before[0]) return [before[1], before[2], before[3]];
  for (const step of steps.slice(1)) {
    if (height <= step[0]) {
      const f = (height - before[0]) / (step[0] - before[0]);
      return [mix(before[1], step[1], f), mix(before[2], step[2], f), mix(before[3], step[3], f)];
    }
    before = step;
  }
  return [before[1], before[2], before[3]];
}

const NAMES = ["wall", "wing", "roof", "roof2", "trim", "glass", "hedge", "leaves", "trunk", "field", "grass", "door", "path"] as const;
type Palette = Record<(typeof NAMES)[number], string>;
const PALETTES = {
  dawn: ["#e9d5cf", "#f4e4dc", "#6b5a73", "#7b6884", "#fff3ea", "#9fb3cf", "#6f8f78", "#5f8570", "#6d5560", "#8fa58a", "#7c947d", "#3f7f7b", "#d8c3bb"],
  day: ["#eef1f5", "#ffffff", "#5a6782", "#6b7896", "#ffffff", "#a9d0ea", "#5fa27b", "#4f9a72", "#7a6457", "#8cc49a", "#78b58a", "#2c8f86", "#dfe5ec"],
  dusk: ["#9a86a0", "#ab96ae", "#45406a", "#524c7a", "#d6c0cc", "#6c74a0", "#4a6670", "#415e66", "#4a4058", "#5c7272", "#4c6068", "#2f767a", "#8a7c98"],
  night: ["#222c4d", "#293459", "#121a35", "#18213f", "#4a5885", "#1a2342", "#15233a", "#142338", "#141a30", "#141f38", "#101930", "#1d4f58", "#2a3558"],
};
function paletteAt(height: number, morning: boolean, w: Weather): Palette {
  const low = morning ? PALETTES.dawn : PALETTES.dusk;
  const colours = height <= -9 ? PALETTES.night
    : height < 0 ? PALETTES.night.map((c, i) => mix(c, low[i], (height + 9) / 9))
    : height < 14 ? low.map((c, i) => mix(c, PALETTES.day[i], height / 14))
    : PALETTES.day;
  return Object.fromEntries(NAMES.map((name, i) => [name, grey(colours[i], w.cloud * 0.22 + w.gloom * 0.4, 1 - w.cloud * 0.14 - w.gloom * 0.3)])) as Palette;
}

// --- The scene --------------------------------------------------------------------------------

export const DARK_WORDS = "#0d1530";
export const LIGHT_WORDS = "#ffffff";
/** How much veil there is at least behind words over the drawing. */
export const VEIL = 0.56;

export interface Scene {
  height: number; // of the sun
  weather: Weather;
  daylight: number; // 0 dark … 1 full daylight
  sky: Sky;
  /** Words over the sky: dark by day, white at night; `veil` is the soft light or dark behind
   *  them, so they can always be read (E11.21). */
  words: string;
  veil: string;
  /** The colour under the drawing where the words are: the sky with its veil. */
  ground: string;
  bright: boolean; // whether the sky is light: Vesta's shape then has her deep colour
  palette: Palette;
  sun: { x: number; y: number; on: boolean; strength: number; colour: string };
  arc: string; // the way of the sun today, as a dotted line
  moon: { x: number; y: number; strength: number; phase: number };
  shadow: { points: string; strength: number };
  cloudColour: string;
  windows: LivingHouseView["windows"];
  energy: LivingHouseView["energy"];
}

/** Without the place of the house: where the sun would be in an ordinary house at this hour. */
function guessed(hour: number): NonNullable<LivingHouseView["sun"]> {
  const day = hour >= 7 && hour <= 20;
  const way = day ? (hour - 7) / 13 : ((hour - 20 + 24) % 24) / 11;
  return { height: Math.sin(Math.PI * way) * (day ? 40 : -30), top: 40, day, way, morning: day ? hour < 13 : way >= 0.5, moon: 0.2, text: null };
}

export function sceneOf(view: LivingHouseView | null | undefined, hour: number): Scene {
  const weather = weatherOf(view?.weather);
  const at = view?.sun ?? guessed(hour);
  const { height } = at;
  const daylight = smooth(-8, 12, height);
  let sky = skyAt(at.morning ? DAWN : DUSK, height).map((c) => grey(c, weather.cloud * 0.95, 1 - weather.gloom)) as Sky;
  if (weather.fog) sky = sky.map((c) => mix(c, height > 0 ? "#d5dde4" : "#3a4663", 0.35)) as Sky;
  const clear = Math.max(0, 1 - weather.cloud * 1.2);
  // The arc is as high as the sun comes today: low in winter, high in summer.
  const high = clamp(320 + 2.7 * at.top, 330, 485);
  const x = 540 + 700 * at.way;
  const shade = clamp((x - 900) / 370, -1.1, 1.1);
  const long = 722 - 30 * smooth(4, 36, height);
  const wall = view?.windows.garage ? Math.round(LEFT + GARAGE_WALL * SIZE) : 1122; // where the house ends
  // The veil has the colour of the sky itself: warm when the sun comes up or goes down.
  const words = luminance(mix(sky[0], sky[1], 0.5)) > 0.12 ? DARK_WORDS : LIGHT_WORDS;
  const veil = words === DARK_WORDS ? mix("#ffffff", sky[2], 0.55) : "#070c1c";
  return {
    height,
    weather,
    daylight,
    sky,
    words,
    veil,
    ground: mix(mix(sky[0], sky[1], 0.5), veil, VEIL),
    bright: words === DARK_WORDS,
    palette: paletteAt(height, at.morning, weather),
    sun: {
      x, y: 600 - high * Math.sin(Math.PI * at.way), on: at.day && height > -4, strength: clear,
      colour: mix("#ff9d5c", "#fff0b8", smooth(0, 16, height)),
    },
    arc: `M540 600 C640 ${(600 - high / 0.75).toFixed(0)} 1140 ${(600 - high / 0.75).toFixed(0)} 1240 600`,
    moon: {
      x: 580 + 620 * at.way, y: 600 - 450 * Math.sin(Math.PI * at.way),
      strength: at.day ? 0 : (1 - weather.cloud * 0.92) * smooth(0, -5, height), phase: at.moon,
    },
    shadow: {
      points: `694,641 ${wall},641 ${(wall - shade * 330).toFixed(0)},${long.toFixed(0)} ${(694 - shade * 330).toFixed(0)},${long.toFixed(0)}`,
      strength: at.day && height > 0 ? clamp(height / 7) * clear * 0.14 : 0,
    },
    cloudColour: mix(
      mix(mix("#ffffff", "#77859c", weather.storm ? 0.95 : weather.rain ? 0.6 + weather.rain * 0.2 : weather.snow ? 0.28 : weather.cloud * 0.34), sky[2], 0.12 + 0.2 * (1 - daylight)),
      "#25325a", (1 - daylight) * 0.8,
    ),
    windows: view?.windows ?? {},
    energy: view?.energy ?? {},
  };
}

/** The lit part of the moon, as a path of radius r: 0 new, 0.25 first quarter, 0.5 full. A new
 *  moon still shows as a thin crescent. */
export function moonPath(phase: number, r = 34): string {
  const p = clamp(phase, 0.07, 0.93);
  const waxing = p <= 0.5;
  const q = waxing ? p : 1 - p;
  const side = waxing ? 1 : 0; // waxing: the right side is lit
  const inner = Math.abs(Math.cos(2 * Math.PI * q)) * r;
  const back = q < 0.25 ? 1 - side : side;
  return `M0 ${-r}A${r} ${r} 0 0 ${side} 0 ${r}A${inner.toFixed(1)} ${r} 0 0 ${back} 0 ${-r}Z`;
}

// Where the clouds are: x, y, size, and from which weather they are there.
export const CLOUDS: [number, number, number, number][] = [
  [640, 170, 0.9, 0], [1150, 140, 1.15, 0], [860, 110, 1.5, 0.3], [520, 210, 1.4, 0.3], [1010, 190, 1.3, 0.4], [330, 150, 1.6, 0.4],
  [740, 200, 1.9, 0.6], [1230, 210, 1.9, 0.6], [130, 190, 1.8, 0.6], [960, 110, 2.3, 0.7], [560, 90, 2.2, 0.7], [-60, 120, 2, 0.7],
];
export const CLOUD = "M-74 26a27 27 0 0 1 6 -53a42 42 0 0 1 78 -14a33 33 0 0 1 50 34a18 18 0 0 1 -3 33z";
export function cloudStrength(scene: Scene, from: number): number {
  const { weather, daylight } = scene;
  if (weather.fog) return 0.25;
  if (from > weather.cloud) return 0;
  return weather.cloud ? 0.94 : 0.85 * Math.max(0.25, daylight);
}

/** The stars: the same every time, so they stay where they are. */
export const STARS: [number, number, number, number][] = (() => {
  let seed = 7;
  const next = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  return Array.from({ length: 190 }, () => [Math.round(next() * 2800 - 700), Math.round(next() * 960 - 480), [0.8, 1, 1.3, 1.8, 2.2][Math.floor(next() * 5)], Math.round((0.3 + next() * 0.7) * 100) / 100]);
})();

// --- The house --------------------------------------------------------------------------------

// The house stands in the scene at (LEFT, GROUND), SIZE times as large as it is drawn.
export const SIZE = 1.62;
export const LEFT = 600;
export const GROUND = 640;
const n = (v: number) => String(Math.round(v * 10) / 10);

// The five windows and the door in the drawing: x, y, width, height; and what stands around it.
export const WINDOWS: Record<string, [number, number, number, number]> = {
  bedroom: [90, 116, 48, 36], living: [78, 180, 72, 44], bathroom: [196, 132, 32, 30], upstairs: [262, 132, 32, 30],
  kitchen: [240, 184, 62, 32], door: [195, 187, 12, 16], outside: [220, 182, 13, 18],
  garage: [329, 190, 58, 50], terrace: [68, 226, 84, 34], garden: [14, 160, 48, 48],
};
// With a garage, the charge point and the battery are beside it, this much further to the right.
const ASIDE = 86;
const GARAGE_WALL = 408; // where the garage ends
const aside = (s: Scene) => (s.windows.garage ? ASIDE : 0);

/** From where to where the house stands in the scene with everything it has: what every screen
 *  has to show. */
export function extentOf(s: Scene): [number, number] {
  const right = s.windows.garage ? LEFT + SIZE * (s.energy.battery ? 354 + ASIDE : GARAGE_WALL) : 1200;
  return [s.windows.terrace ? 600 : 630, Math.round(right)];
}
/** The middle of a window in the scene: where the light goes to when Vesta switches something. */
export function windowAt(name: string): [number, number] {
  const [x, y, w, h] = WINDOWS[name] ?? WINDOWS.living;
  return [LEFT + (x + w / 2) * SIZE, GROUND + (y + h / 2 - 240) * SIZE];
}
/** Vesta in the house: the round window in the gable. */
export const GABLE: [number, number] = [LEFT + 114 * SIZE, GROUND + (80 - 240) * SIZE];

function tree(x: number, y: number, k: number, s: Scene): string {
  const p = s.palette;
  const white = mix("#3a4a75", "#ffffff", s.daylight);
  const ball = (dx: number, dy: number, r: number, fill = p.leaves, more = "") => `<circle cx="${n(x + dx * k)}" cy="${n(y + dy * k)}" r="${n(r * k)}" fill="${fill}"${more}/>`;
  return `<rect x="${n(x - 4 * k)}" y="${n(y - 60 * k)}" width="${n(8 * k)}" height="${n(62 * k)}" rx="3" fill="${p.trunk}"/>` +
    ball(0, -82, 34) + ball(-22, -64, 24) + ball(23, -62, 25) + ball(9, -92, 17, p.hedge, ' opacity=".7"') +
    (s.weather.snow ? `<path d="M${n(x - 33 * k)} ${n(y - 88 * k)}a${n(33 * k)} ${n(33 * k)} 0 0 1 ${n(66 * k)} 0q${n(-10 * k)} ${n(-9 * k)} ${n(-18 * k)} ${n(-k)}q${n(-8 * k)} ${n(-10 * k)} ${n(-18 * k)} 0q${n(-9 * k)} ${n(-8 * k)} ${n(-30 * k)} ${n(k)}z" fill="${white}"/>` : "");
}

function window_(name: string, s: Scene, id: string): string {
  const [x, y, w, h] = WINDOWS[name];
  const p = s.palette;
  const state = s.windows[name] ?? { light: 0, closed: null, someone: false };
  const on = state.light;
  const dark = 1 - s.daylight;
  let out = "";
  if (on && dark > 0.15) out += `<ellipse cx="${x + w / 2}" cy="${y + h / 2}" rx="${n(w * 1.2)}" ry="${n(h * 1.25)}" fill="url(#${id}warm)" opacity="${n((on === 2 ? 0.8 : 0.45) * dark)}"/>`;
  out += `<rect x="${x - 3}" y="${y - 3}" width="${w + 6}" height="${h + 6}" rx="2.5" fill="${p.trim}"/><rect data-window="${name}" data-light="${on}" x="${x}" y="${y}" width="${w}" height="${h}" fill="${on === 2 ? `url(#${id}lit)` : on ? `url(#${id}soft)` : p.glass}"/>`;
  if (state.someone && on && !state.closed && w > 40) out += `<path d="M${n(x + w * 0.6)} ${y + h}v-9q0 -8 8 -8q8 0 8 8v9z" fill="#4a2f2a" opacity=".85"/><circle cx="${n(x + w * 0.6 + 8)}" cy="${y + h - 22}" r="6" fill="#4a2f2a" opacity=".85"/>`;
  if (state.closed) {
    for (let i = 0; i < 6; i++) {
      const odd = i % 2;
      const colour = on === 2 ? (odd ? "#f1c98a" : "#e0ae68") : on ? (odd ? "#c98f5f" : "#a96f45") : mix(p.glass, odd ? "#8c5a6a" : "#7a4c5e", 0.55);
      out += `<rect data-closed="${name}" x="${n(x + (i * w) / 6)}" y="${y}" width="${n(w / 6 + 0.2)}" height="${h}" fill="${colour}"/>`;
    }
  } else {
    if (state.closed === false) out += `<path d="M${x} ${y}h${n(w * 0.2)}q${n(-w * 0.02)} ${h * 0.5} ${n(-w * 0.08)} ${h}h${n(-w * 0.12)}zM${x + w} ${y}h${n(-w * 0.2)}q${n(w * 0.02)} ${h * 0.5} ${n(w * 0.08)} ${h}h${n(w * 0.12)}z" fill="${on ? "#f3d9c4" : mix(p.glass, "#ffffff", 0.2 + 0.8 * s.daylight)}" opacity=".85"/>`;
    out += `<path d="M${x + w / 2} ${y}V${y + h}" stroke="${p.trim}" stroke-width="2"/>`;
    if (!on && s.daylight > 0.6) out += `<path d="M${n(x + w * 0.12)} ${n(y + h * 0.8)}L${n(x + w * 0.42)} ${y}h${n(w * 0.14)}L${n(x + w * 0.26)} ${n(y + h * 0.8)}z" fill="#fff" opacity=".28"/>`;
  }
  out += `<rect x="${x - 5}" y="${y + h + 3}" width="${w + 10}" height="4" rx="1.5" fill="${p.trim}"/>`;
  if (s.weather.snow) out += `<rect x="${x - 5}" y="${y + h}" width="${w + 10}" height="4.5" rx="2.2" fill="${mix("#4a5a88", "#ffffff", s.daylight)}"/>`;
  return out;
}

/** The house with everything it has; `id`: the start of the ids of its gradients. */
export function houseSvg(s: Scene, id: string): string {
  const p = s.palette;
  const { daylight: l, weather, energy } = s;
  const snow = weather.snow > 0;
  const dark = 1 - l;
  const white = mix("#42527f", "#ffffff", l);
  const right = aside(s);
  let out = (right ? tree(378, 238, 1, s) + garage(s, id) : tree(358, 238, 0.56, s)) + tree(38, 240, 0.74, s);
  out += `<rect x="272" y="30" width="20" height="40" fill="${p.roof2}"/><rect x="269" y="27" width="26" height="6" rx="1" fill="${p.roof}"/><rect x="118" y="112" width="204" height="128" fill="${p.wall}"/><polygon points="104,120 138,48 306,48 338,120" fill="${p.roof}"/>`;
  const roof = (u: number, v: number): [number, number] => { const a = 138 - 34 * v; return [a + (306 + 32 * v - a) * u, 48 + 72 * v]; };
  const point = (q: [number, number]) => `${n(q[0])} ${n(q[1])}`;
  if (!energy.solar) {
    for (let v = 0.2; v < 0.99; v += 0.2) out += `<path d="M${point(roof(0.3, v))}L${point(roof(1, v))}" stroke="${p.roof2}" stroke-width="1.4" opacity=".7"/>`;
  } else {
    const shine = s.height > 0 ? Math.sin((clamp(s.height / 40) * Math.PI) / 2) * Math.max(0, 1 - weather.cloud) : 0;
    for (let r = 0; r < 2; r++) for (let c = 0; c < 4; c++) {
      const u = 0.4 + c * 0.13;
      const v = 0.16 + r * 0.36;
      out += `<polygon data-part="solar" points="${[roof(u, v), roof(u + 0.12, v), roof(u + 0.12, v + 0.32), roof(u, v + 0.32)].map(point).join(" ")}" fill="${mix("#0c1330", "#23385f", l)}" stroke="${mix("#2a3766", "#6f93c9", l)}" stroke-width="1.1"/>`;
      if (shine > 0.2) out += `<path d="M${point(roof(u + 0.02, v + 0.04))}L${point(roof(u + 0.07, v + 0.28))}" stroke="#e6f2ff" stroke-width="1.7" opacity="${n(shine * 0.75)}"/>`;
    }
  }
  if (snow) out += `<path d="M104 121L138 48q84 -14 168 0l11 24q-12 8 -24 1q-14 9 -30 1q-16 8 -34 0q-16 9 -33 1q-18 8 -38 0z" fill="${white}"/><path d="M104 119h234l1 5q-12 5 -24 0t-24 1t-26 -1t-28 1t-28 -1t-28 1t-28 -1t-49 -1z" fill="${white}"/><rect x="268" y="22" width="28" height="7" rx="3.5" fill="${white}"/>`;
  out += `<rect x="58" y="104" width="112" height="136" fill="${p.wing}"/><polygon points="58,106 114,44 170,106" fill="${p.wing}"/><polygon points="114,28 182,104 172,112 114,48 56,112 46,104" fill="${p.roof2}"/>`;
  if (snow) out += `<path d="M43 103L114 24L185 103l-6 4q-6 -5 -10 -8q-8 0 -10 -10q-9 -2 -11 -11q-9 -2 -11 -11q-9 -3 -11 -11l-12 -11q-4 9 -13 13q-3 9 -12 12q-2 9 -11 12q-3 9 -11 10q-4 3 -8 -3z" fill="${white}"/>`;
  // Vesta lives here too: the round window has her colour.
  out += `<circle cx="114" cy="80" r="22" style="fill:var(--vesta)" opacity="${n(0.12 + 0.3 * dark)}"/><circle cx="114" cy="80" r="9.4" fill="${p.trim}"/><circle cx="114" cy="80" r="7" style="fill:var(--vesta)"/><circle cx="112" cy="78" r="2.4" fill="#fff" opacity=".8"/>`;
  for (const name of ["bedroom", "living", "bathroom", "upstairs", "kitchen"]) out += window_(name, s, id);
  const lamp = (s.windows.outside?.light ?? 0) > 0;
  const hall = lamp || (s.windows.door?.light ?? 0) > 0;
  if (lamp) out += `<ellipse cx="210" cy="206" rx="62" ry="54" fill="url(#${id}warm)" opacity="${n(0.35 + 0.5 * dark)}"/>`;
  out += `<rect x="186" y="178" width="30" height="62" rx="2" fill="${p.trim}"/><rect x="189" y="181" width="24" height="59" fill="${p.door}"/><rect x="195" y="187" width="12" height="16" rx="1" fill="${hall ? `url(#${id}lit)` : p.glass}"/><circle cx="209" cy="214" r="1.8" fill="${p.trim}"/><rect x="223" y="186" width="7" height="11" rx="2" fill="${lamp ? "#fff1cc" : p.trim}"/>`;
  if (lamp) out += `<circle data-part="outside-lamp" cx="226.5" cy="192" r="24" fill="url(#${id}warm)" opacity="${n(0.5 + 0.5 * dark)}"/>`;
  const hedge = (x: number, w: number) => `<rect x="${x}" y="226" width="${w}" height="17" rx="8" fill="${p.hedge}"/>` + (snow ? `<rect x="${x}" y="223" width="${w}" height="10" rx="5" fill="${white}"/>` : "");
  out += hedge(40, 140) + hedge(232, right ? 84 : energy.charger ? 68 : 98);
  if (right && (energy.battery || energy.charger)) out += `<g transform="translate(${right} 0)">`;
  if (energy.battery) {
    const bars = energy.battery.pct === null ? 0 : Math.ceil(energy.battery.pct / 25);
    out += `<rect data-part="battery" x="329" y="194" width="25" height="47" rx="4" fill="${mix("#55628c", "#f4f7fb", l)}" stroke="${mix("#6b79a6", "#c8d3e2", l)}"/><rect x="334" y="200" width="15" height="28" rx="2.5" fill="${mix("#1a2445", "#dde6f0", l)}"/>`;
    for (let i = 0; i < Math.min(4, bars); i++) out += `<rect data-part="bar" x="335.5" y="${n(222.2 - i * 6.6)}" width="12" height="4.6" rx="1.4" fill="${mix("#5ed4c4", "#0e9f8f", l)}"/>`;
    out += `<path d="M343 230.5l-4 5h3l-1 4 4.4 -5.4h-3z" fill="${mix("#ffd65c", "#e09b14", l)}"/>`;
  }
  if (energy.charger) out += `<rect data-part="charger" x="306" y="190" width="12" height="20" rx="3.5" fill="${mix("#66739c", "#ffffff", l)}" stroke="${mix("#7a87b2", "#c2cfdf", l)}" stroke-width=".8"/><circle cx="312" cy="198" r="3.2" fill="none" stroke="#19b8a3" stroke-width="1.7"/>`;
  if (right && (energy.battery || energy.charger)) out += "</g>";
  return out;
}

/** The garage against the house: its door with small windows, a lamp above it, and an open door
 *  when it is open. */
function garage(s: Scene, id: string): string {
  const p = s.palette;
  const l = s.daylight;
  const dark = 1 - l;
  const { light, closed } = s.windows.garage;
  const white = mix("#42527f", "#ffffff", l);
  const open = closed === false;
  const lit = light === 2 ? `url(#${id}lit)` : light ? `url(#${id}soft)` : p.glass;
  let out = `<g data-part="garage"><rect x="318" y="168" width="${GARAGE_WALL - 318}" height="72" fill="${mix(p.wall, p.roof, 0.07)}"/><polygon points="300,174 318,150 396,150 ${GARAGE_WALL + 8},174" fill="${p.roof}"/><path d="M318 158h94.500M312 166h105" stroke="${p.roof2}" stroke-width="1.4" opacity=".7"/>`;
  if (s.weather.snow) out += `<path d="M300 175L318 150q40 -8 78 0l${GARAGE_WALL + 9 - 396} 25q-12 4 -22 0t-24 1t-26 -1t-28 1z" fill="${white}"/>`;
  if (light) out += `<ellipse cx="358" cy="208" rx="62" ry="52" fill="url(#${id}warm)" opacity="${n(0.3 + 0.5 * dark)}"/>`;
  out += `<g transform="translate(-7 0)"><rect x="333" y="187" width="64" height="53" rx="1.5" fill="${p.trim}"/>`;
  const door = mix(p.trim, p.roof2, 0.2);
  if (open) {
    const inside = light ? lit : mix(p.roof, "#0a1024", 0.45);
    const thing = light ? "#7a4a2c" : mix(p.roof, "#0a1024", 0.7);
    out += `<rect data-window="garage" data-light="${light}" data-open="garage" x="336" y="190" width="58" height="50" fill="${inside}"/>` +
      `<path d="M340 206h20M340 220h20M341 200h6v6h-6zM350 202h8v4h-8zM342 213h9v7h-9z" stroke="${thing}" stroke-width="1.6" fill="${thing}" opacity=".7"/>` +
      `<g fill="none" stroke="${thing}" stroke-width="1.8" opacity=".75"><circle cx="370" cy="233" r="6.2"/><circle cx="386" cy="233" r="6.2"/><path d="M370 233l5 -9h8l3 9M375 224l5 9M373 221h4M383 224l1.5 -5h3"/></g>` +
      `<rect x="336" y="190" width="58" height="6" fill="${door}"/><path d="M336 196h58" stroke="${mix(door, "#000000", 0.18)}" stroke-width="1"/>`;
  } else {
    out += `<rect x="336" y="190" width="58" height="50" fill="${door}"/><rect data-window="garage" data-light="${light}" x="339" y="194" width="52" height="8" fill="${lit}"/><path d="M352 193v10M365 193v10M378 193v10" stroke="${door}" stroke-width="3"/><path d="M336 206h62M336 217.500h62M336 229h62" stroke="${mix(door, "#0a1024", 0.16 + 0.1 * dark)}" stroke-width="1.2"/><rect x="361" y="232.5" width="8" height="2" rx="1" fill="${mix(door, "#0a1024", 0.4)}"/>`;
  }
  out += `</g><path d="M352 187v-5h12v5z" fill="${light ? "#fff1cc" : p.trim}"/>`;
  if (light) out += `<circle data-part="garage-lamp" cx="358" cy="184" r="24" fill="url(#${id}warm)" opacity="${n(0.45 + 0.5 * dark)}"/>`;
  return out + "</g>";
}

/** The terrace before the living room: a deck with a table, two chairs and a parasol, and a string
 *  of lights above it that is on when a lamp on the terrace is. */
function terrace(s: Scene, id: string): string {
  if (!s.windows.terrace) return "";
  const { daylight: l, weather } = s;
  const on = s.windows.terrace.light;
  const snow = weather.snow > 0;
  const white = mix("#42527f", "#ffffff", l);
  const deck = snow ? mix(mix("#3d3350", "#c79d72", l), white, 0.7) : mix("#3d3350", "#c79d72", l);
  const wood = mix("#241d33", "#8a5f3f", l);
  const soft = mix("#2b5a66", "#4fb3a6", l);
  let out = `<g data-part="terrace"><path d="M668 645H868L838 703H604z" fill="${deck}"/><path d="M604 703H838v7H604z" fill="${mix(deck, "#1a1020", 0.35)}"/><path d="M653 654.500H863.500M638 666H857.500M622 679H851M606 692H844" stroke="${mix(deck, "#1a1020", 0.22)}" stroke-width="1.6"/>`;
  if (on) out += `<ellipse cx="734" cy="676" rx="160" ry="46" fill="url(#${id}warm)" opacity="${n((on === 2 ? 0.55 : 0.35) * (0.35 + 0.65 * (1 - l)))}"/>`;
  const chair = (x: number, k: number) => `<g transform="translate(${x} 694) scale(${k} 1)"><path d="M-2 0L2 -22M26 0L24 -20M0 -20L-12 -50" stroke="${wood}" stroke-width="4" stroke-linecap="round" fill="none"/><path d="M-14 -50q-3 -4 2 -5q5 0 7 6l9 26h22q4 0 4 4t-4 4h-25q-4 0 -5 -4z" fill="${soft}"/></g>`;
  out += chair(698, 1) + chair(800, -1) + `<path d="M728 664h42M749 664v28M734 693h30" stroke="${wood}" stroke-width="4.5" stroke-linecap="round"/>`;
  if (snow) out += `<path d="M726 664q4 -8 22 -8t24 8z" fill="${white}"/>`;
  // The lantern on the table.
  out += `<rect x="743" y="646" width="12" height="16" rx="3" fill="${on ? "#ffe6ad" : mix("#1c2547", "#e9eef5", l)}" stroke="${wood}" stroke-width="1.5"/>`;
  if (on) out += `<circle data-part="terrace-lamp" cx="749" cy="654" r="34" fill="url(#${id}warm)" opacity="${n(0.4 + 0.5 * (1 - l))}"/>`;
  // The string of lights, from the parasol to a post; by day the parasol is open over its start.
  const [from, to, y, sag] = [662, 832, 586, 26];
  out += `<path d="M${from} 688V572M${to} 704V${y - 4}" stroke="${wood}" stroke-width="4" stroke-linecap="round"/><ellipse cx="${from}" cy="689" rx="15" ry="4.5" fill="${mix(wood, "#000000", 0.25)}"/><path d="M${from} ${y}Q${(from + to) / 2} ${y + sag * 2} ${to} ${y}" fill="none" stroke="${mix("#0b1124", "#4a4458", l)}" stroke-width="2"/>`;
  for (let i = 1; i < 9; i++) {
    const f = i / 9;
    const bx = from + (to - from) * f;
    const by = y + 4 * sag * f * (1 - f) + 5;
    if (on) out += `<circle cx="${n(bx)}" cy="${n(by)}" r="13" fill="url(#${id}warm)" opacity="${n(0.5 + 0.5 * (1 - l))}"/>`;
    out += `<circle data-window="terrace" data-light="${on}" cx="${n(bx)}" cy="${n(by)}" r="4" fill="${on ? "#ffe9b0" : mix("#39456e", "#f7f3e6", l)}" stroke="${mix("#1a2244", "#c9bfae", l)}" stroke-width=".8"/>`;
  }
  // The parasol is open when the sun is out, and closed when it rains, snows or is dark.
  const shade = l > 0.4 && !weather.rain && !snow && !weather.storm && !weather.fog;
  const [first, second] = [mix("#3a4a6e", "#f08a6a", l), mix("#4a5a82", "#fff1e2", l)];
  out += shade
    ? `<path d="M${from - 58} 604q12 -40 58 -42q46 2 58 42z" fill="${first}"/><path d="M${from - 38} 604q8 -34 38 -42q-13 16 -16 42zM${from + 16} 604q-3 -26 -16 -42q30 8 38 42z" fill="${second}"/>`
    : `<path d="M${from} 564q8 34 5 66h-10q-3 -32 5 -66z" fill="${first}"/><path d="M${from} 564q1 34 1.5 66h-3q0 -32 1.5 -66z" fill="${second}"/>`;
  return out + "</g>";
}

/** The fence, whose colour is behind words on a wall tablet. */
export const fenceColour = (s: Scene) => mix(s.palette.trim, s.palette.wall, 0.4);

/** The garden: flowers, a low fence, and small lamps on the lawn and in the tree that are on when a
 *  lamp in the garden is. */
function garden(s: Scene, id: string): string {
  if (!s.windows.garden) return "";
  const { daylight: l, palette: p, weather } = s;
  const on = s.windows.garden.light;
  const snow = weather.snow > 0;
  const white = mix("#42527f", "#ffffff", l);
  const wood = fenceColour(s);
  let out = '<g data-part="garden">';
  const fence = (from: number, to: number) => {
    let f = `<path d="M${from} 620H${to}M${from} 634H${to}" stroke="${mix(wood, p.roof, 0.18)}" stroke-width="4"/>`;
    for (let x = from + 4; x < to - 4; x += 15) f += `<path d="M${x} 644V612l4.5 -6 4.5 6V644z" fill="${wood}"/>` + (snow ? `<path d="M${x - 1} 613l5.5 -7 5.5 7z" fill="${white}"/>` : "");
    return f;
  };
  const right = Math.round(extentOf(s)[1] + 18);
  out += fence(470, 636) + fence(right, right + 240);
  const bed = (x: number, y: number, r: number) => {
    let b = `<ellipse cx="${x}" cy="${y}" rx="${r}" ry="${n(r * 0.2)}" fill="${snow ? white : mix(p.trunk, p.grass, 0.35)}"/>`;
    const colours = ["#ff8fa0", "#ffd65c", "#c79bff", "#ffffff", "#ff9d6e"];
    if (!snow) for (let i = 0; i < 9; i++) {
      const fx = x - r * 0.82 + (r * 1.64 * i) / 8;
      const h = 13 + ((i * 7) % 5) * 3;
      const fy = y + ((i % 3) - 1) * r * 0.07;
      b += `<path d="M${n(fx)} ${n(fy)}v-${h}" stroke="${p.leaves}" stroke-width="3"/><circle cx="${n(fx)}" cy="${n(fy - h)}" r="5.5" fill="${mix(p.leaves, colours[i % 5], 0.25 + 0.75 * l)}"/><circle cx="${n(fx)}" cy="${n(fy - h)}" r="1.9" fill="${mix(p.leaves, "#fff3c4", 0.3 + 0.7 * l)}"/>`;
    }
    return b;
  };
  if (!s.windows.terrace) out += bed(770, 672, 76);
  if (s.windows.garage || !s.energy.charger) out += bed(1034, 672, 52);
  out += bed(s.windows.terrace ? 510 : 560, 686, 46);
  const lamp = (x: number, y: number) =>
    (on ? `<ellipse cx="${x}" cy="${y}" rx="52" ry="15" fill="url(#${id}warm)" opacity="${n(0.35 + 0.6 * (1 - l))}"/>` : "") +
    `<rect x="${x - 3.5}" y="${y - 30}" width="7" height="30" rx="2" fill="${mix("#0d142b", "#56607c", l)}"/><rect data-window="garden" data-light="${on}" x="${x - 6}" y="${y - 41}" width="12" height="12" rx="3" fill="${on ? "#fff0c4" : mix("#2c3862", "#e8edf4", l)}"/><path d="M${x - 8} ${y - 41}h16l-4 -5h-8z" fill="${mix("#0d142b", "#56607c", l)}"/>` +
    (on ? `<circle cx="${x}" cy="${y - 35}" r="30" fill="url(#${id}warm)" opacity="${n(0.45 + 0.55 * (1 - l))}"/>` : "");
  out += lamp(964, 682) + lamp(s.windows.terrace ? 574 : 848, s.windows.terrace ? 716 : 706) + lamp(right + 60, 690);
  // Lights in the tree beside the house.
  const [tx, ty] = [LEFT + 38 * SIZE, GROUND - 82 * 0.74 * SIZE];
  for (const [dx, dy] of [[-30, 14], [-14, -10], [8, 24], [18, -20], [-4, -32], [-46, 28], [4, 2], [-18, 38], [-34, -12], [24, 4]]) {
    if (on) out += `<circle cx="${n(tx + dx)}" cy="${n(ty + dy)}" r="11" fill="url(#${id}warm)" opacity="${n(0.4 + 0.6 * (1 - l))}"/><circle cx="${n(tx + dx)}" cy="${n(ty + dy)}" r="3" fill="#fff0c4"/>`;
  }
  return out + "</g>";
}

/** How far the car stands to the right – before the garage, if there is one – and its cable. */
function cable(s: Scene): [number, string] {
  const point = n(1106 + aside(s) * SIZE);
  const far = aside(s) ? 78 : 0;
  return [far, aside(s) ? `M${point} 609C${point} 662 ${1200 + far} 640 ${1178 + far} 681` : "M1106 609C1108 668 1196 636 1178 681"];
}

/** What stands before the house: the terrace and the garden, the car at the charge point, the
 *  bushes, a snowman in the snow. */
export function frontSvg(s: Scene, id: string): string {
  const { daylight: l, palette: p } = s;
  const snow = s.weather.snow > 0;
  const white = mix("#42527f", "#ffffff", l);
  const bushAt = aside(s) ? 1356 : 1216;
  let out = garden(s, id) + terrace(s, id);
  if (s.energy.charger?.car) {
    const [far, end] = cable(s);
    const [c, low, glass] = [mix("#33518f", "#4f7fd0", l), mix("#263d70", "#3c66b0", l), mix("#0d1736", "#d3e8f7", l)];
    out += `<g data-part="car"><ellipse cx="${1084 + far}" cy="716" rx="106" ry="9" fill="#000" opacity=".2"/><path d="${end}" stroke="${mix("#0a1024", "#2b3550", l)}" stroke-width="4" fill="none"/><g transform="translate(${986 + far} 712)"><path d="M2 -18q-2 -18 16 -22l36 -6q24 -28 56 -28h26q30 0 46 30l8 4q10 4 9 22q0 12 -10 12h-176q-9 0 -11 -12z" fill="${c}"/><path d="M2 -18h197q0 12 -10 12h-176q-9 0 -11 -12z" fill="${low}"/><path d="M62 -46q18 -20 44 -20h3v20zM115 -66h22q22 0 34 20h-56z" fill="${glass}"/><circle cx="46" cy="-8" r="19" fill="#131a2c"/><circle cx="46" cy="-8" r="9" fill="#aebbd0"/><circle cx="154" cy="-8" r="19" fill="#131a2c"/><circle cx="154" cy="-8" r="9" fill="#aebbd0"/><path d="M2 -24h10q4 0 4 5h-14z" fill="#ffe9a8"/><path d="M199 -30h-8q-3 5 0 9h8z" fill="#ff5468"/><circle cx="187" cy="-34" r="5" fill="${low}"/><circle cx="187" cy="-34" r="2.6" fill="#5ed4c4"/>${snow ? `<path d="M104 -72q20 -9 42 -2q16 4 22 14q-30 -8 -74 -4q4 -7 10 -8z" fill="${white}"/>` : ""}</g></g>`;
  }
  if (snow) out += `<g data-part="snowman" transform="translate(${s.windows.terrace ? "640 764) scale(.9" : "716 736"})"><ellipse cx="0" cy="2" rx="40" ry="7" fill="#1a2a55" opacity=".16"/><circle cx="0" cy="-26" r="29" fill="${white}"/><circle cx="0" cy="-66" r="21" fill="${white}"/><circle cx="0" cy="-97" r="15" fill="${white}"/><path d="M-16 -82q16 8 32 0v6q-16 8 -32 0zM9 -78l6 20 -8 2 -4 -20z" fill="#0b7a70"/><path d="M2 -97l20 4 -20 4z" fill="#ff9150"/><g fill="#131a2c"><circle cx="-5" cy="-101" r="2"/><circle cx="6" cy="-101" r="2"/><circle cx="0" cy="-62" r="2"/><circle cx="0" cy="-52" r="2"/></g><path d="M-13 -107h26M-9 -108v-15h18v15z" stroke="#25304f" stroke-width="3" fill="#25304f"/><path d="M-20 -70l-22 -14M20 -70l22 -12" stroke="#6a4a36" stroke-width="3.4" stroke-linecap="round"/></g>`;
  const bush = snow ? white : p.hedge;
  out += `<ellipse cx="628" cy="742" rx="54" ry="26" fill="${bush}"/><ellipse cx="600" cy="756" rx="44" ry="22" fill="${snow ? white : p.leaves}"/><ellipse cx="${bushAt}" cy="752" rx="58" ry="26" fill="${bush}"/>`;
  if (!snow && l > 0.2) for (const [x, y, c] of [[612, 734, "#ffb784"], [636, 728, "#ffe48a"], [652, 740, "#ff8fa0"], [bushAt - 16, 742, "#ffe48a"], [bushAt + 12, 738, "#ffb784"]] as [number, number, string][]) out += `<circle cx="${x}" cy="${y}" r="5" fill="${mix(p.leaves, c, l)}"/>`;
  return out;
}

// --- Energy -----------------------------------------------------------------------------------

const FLOWS = 100; // watts – less does not show as a flow

/** Where energy flows now, as dotted lines in the scene – only where it really does. */
export function flowsOf(s: Scene): { path: string; from: "sun" | "battery" }[] {
  const { solar, battery, charger } = s.energy;
  const sun = (solar?.watts ?? 0) >= FLOWS;
  const out: { path: string; from: "sun" | "battery" }[] = [];
  const right = Math.round(aside(s) * SIZE);
  if (sun) out.push({ path: "M1034 396L1113 452V545", from: "sun" });
  if ((battery?.watts ?? 0) >= FLOWS) out.push({ path: `M1113 545H${1153 + right}V566`, from: sun ? "sun" : "battery" });
  if ((battery?.watts ?? 0) <= -FLOWS) out.push({ path: `M${1153 + right} 566V545H1113V500`, from: "battery" });
  if (charger?.car && charger.watts >= FLOWS) out.push({ path: `M1113 545${right ? `H${1106 + right}` : ""}V566${cable(s)[1]}`, from: sun ? "sun" : "battery" });
  return out;
}

/** The small numbers at the panels, the battery and the car. */
export function numbersOf(s: Scene, language: string): { x: number; y: number; text: string }[] {
  const kw = (watts: number) => `${(watts / 1000).toLocaleString(language, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} kW`;
  const { solar, battery, charger } = s.energy;
  const out: { x: number; y: number; text: string }[] = [];
  const car = 938 + cable(s)[0];
  if ((solar?.watts ?? 0) >= FLOWS) out.push({ x: 1010, y: 268, text: kw(solar!.watts!) });
  if (battery && battery.pct !== null) out.push({ x: 1153 + Math.round(aside(s) * SIZE), y: 516, text: `${battery.pct}%` });
  if (charger?.car && charger.pct !== null) out.push({ x: car, y: 688, text: `${charger.pct}%` });
  else if (charger?.car && charger.watts >= FLOWS) out.push({ x: car, y: 688, text: kw(charger.watts) });
  return out;
}

// --- Rain and snow ----------------------------------------------------------------------------

/** Rain and snow on a canvas over the drawing: calm, and no more than a wall tablet can carry. */
export class Falling {
  private drops: number[][] = [];
  private flakes: number[][] = [];
  constructor(private random: () => number = Math.random) {}

  draw(c: CanvasRenderingContext2D, w: number, h: number, weather: Weather, dt: number, now: number): void {
    c.clearRect(0, 0, w, h);
    const r = this.random;
    const rain = Math.round(Math.min(150, (w * h) / 5200) * weather.rain);
    while (this.drops.length < rain) this.drops.push([r() * w * 1.2, r() * h, 0.7 + r() * 0.6]);
    this.drops.length = rain;
    if (rain) {
      c.strokeStyle = "rgba(222,235,250,.55)";
      c.lineWidth = 1.4;
      c.beginPath();
      for (const p of this.drops) {
        p[1] += dt * h * 1.15 * p[2];
        p[0] -= dt * w * 0.07;
        if (p[1] > h) { p[1] = -20; p[0] = r() * w * 1.2; }
        c.moveTo(p[0], p[1]);
        c.lineTo(p[0] - 2.4 * p[2], p[1] + 17 * p[2]);
      }
      c.stroke();
      c.strokeStyle = "rgba(240,247,255,.55)";
      c.lineWidth = 1;
      for (let i = 0; i < 12; i++) { // rings where a drop falls
        const f = (now * 1.5 + i * 0.37) % 1;
        c.globalAlpha = 1 - f;
        c.beginPath();
        c.ellipse((((i * 197) % 100) / 100) * w, h * (0.8 + (((i * 61) % 100) / 100) * 0.19), 3 + f * 13, 1 + f * 3.4, 0, 0, 7);
        c.stroke();
      }
      c.globalAlpha = 1;
    }
    const snow = Math.round(Math.min(120, (w * h) / 6400) * weather.snow);
    while (this.flakes.length < snow) this.flakes.push([r() * w, r() * h, 0.5 + r(), r() * 7]);
    this.flakes.length = snow;
    c.fillStyle = "rgba(255,255,255,.93)";
    for (const p of this.flakes) {
      p[1] += dt * h * 0.075 * p[2];
      p[0] += Math.sin(now * 0.8 + p[3]) * dt * 16 + dt * 7;
      if (p[1] > h) { p[1] = -6; p[0] = r() * w; }
      if (p[0] > w + 8) p[0] = -8;
      c.beginPath();
      c.arc(p[0], p[1], p[2] * 2.6 * Math.max(0.6, Math.min(1.3, w / 1000)), 0, 7);
      c.fill();
    }
  }
}
