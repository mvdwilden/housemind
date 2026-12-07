// What the drawings of the rooms are made of (E11.55): walls, a window, a lamp, a person, a sofa.
// Only shapes and colours: no name or text from Home Assistant comes into it.

export interface RoomLook {
  light: boolean;
  someone: boolean;
  closed: boolean;
  day: boolean;
  screen?: boolean; // a television is on
  music?: boolean; // music plays
}

export const ROOM_W = 320;
export const ROOM_H = 150;
export const W = ROOM_W;
export const H = ROOM_H;
export const B = 132; // the floor
export const many = (count: number, draw: (i: number) => string) => Array.from({ length: count }, (_, i) => draw(i)).join("");
export const n = (v: number) => String(Math.round(v * 10) / 10);

export type Draw = (look: RoomLook, id: string) => string;

export function sky(id: string, top: string, bottom: string): string {
  return `<defs><linearGradient id="${id}g" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${top}"/><stop offset="1" stop-color="${bottom}"/></linearGradient><radialGradient id="${id}w"><stop stop-color="#ffd98a" stop-opacity=".95"/><stop offset=".45" stop-color="#ffb84d" stop-opacity=".35"/><stop offset="1" stop-color="#ffb84d" stop-opacity="0"/></radialGradient></defs><rect width="${W}" height="${H}" fill="url(#${id}g)"/>`;
}
/** The wall and the floor: warm with the lamp on, light by day, brown without either. */
export function walls(look: RoomLook, id: string, warm = ["#f9e2b4", "#e8b671"], cool = ["#e6f2f5", "#f4f9f9"], floor = ["#8a5a3c", "#c9ae93"]): string {
  const [a, b] = look.light ? warm : look.day ? cool : ["#d9c8b4", "#b99c86"];
  return sky(id, a, b) + `<rect y="${B}" width="${W}" height="${H - B}" fill="${floor[look.day && !look.light ? 1 : 0]}"/>`;
}
export const glow = (id: string, x: number, y: number, r: number) => `<circle cx="${x}" cy="${y}" r="${r}" fill="url(#${id}w)"/>`;

export function pane(x: number, y: number, w: number, h: number, day: boolean): string {
  const out = day
    ? `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#bfe3f7"/><circle cx="${n(x + w * 0.72)}" cy="${n(y + h * 0.32)}" r="${n(h * 0.15)}" fill="#ffe48a"/><path d="M${x} ${n(y + h * 0.78)}q${n(w * 0.28)} ${n(-h * 0.2)} ${n(w * 0.55)} ${n(-h * 0.06)}t${n(w * 0.45)} ${n(-h * 0.06)}V${y + h}H${x}z" fill="#9ccf9f"/>`
    : `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#101a3a"/><g fill="#fff"><circle cx="${n(x + w * 0.2)}" cy="${n(y + h * 0.3)}" r="1"/><circle cx="${n(x + w * 0.42)}" cy="${n(y + h * 0.62)}" r=".9"/><circle cx="${n(x + w * 0.86)}" cy="${n(y + h * 0.7)}" r="1"/></g>` + moon(x + w * 0.7, y + h * 0.18, h * 0.13);
  return `<rect x="${x - 3}" y="${y - 3}" width="${w + 6}" height="${h + 6}" rx="2.5" fill="#fff"/>${out}<path d="M${x + w / 2} ${y}v${h}" stroke="#fff" stroke-width="2.6"/><rect x="${x - 6}" y="${y + h + 3}" width="${w + 12}" height="4" rx="1.6" fill="#fff"/>`;
}
export function moon(x: number, y: number, r: number): string {
  const k = r / 15;
  return `<path d="M${n(x)} ${n(y)}a${n(15 * k)} ${n(15 * k)} 0 1 0 ${n(15 * k)} ${n(19 * k)}a${n(12 * k)} ${n(12 * k)} 0 0 1 ${n(-15 * k)} ${n(-19 * k)}z" fill="#f4ecd4"/>`;
}
export const curtain = (x: number, y: number, w: number, h: number, colours: [string, string], count: number) =>
  `<g data-curtain="closed"><rect x="${x - 3}" y="${y - 3}" width="${w + 6}" height="3" rx="1" fill="#4c2f2a"/>${many(count, (i) => `<rect x="${n(x + (i * w) / count)}" y="${y}" width="${n(w / count + 0.3)}" height="${h}" fill="${colours[i % 2]}"/>`)}</g>`;
export function pendant(id: string, x: number, on: boolean, length: number, reach = 44): string {
  return (on ? `<polygon points="${x},${length + 6} ${x - reach},${B} ${x + reach},${B}" fill="#fff6dd" opacity=".5"/><g opacity=".9">${glow(id, x, length + 12, 30)}</g>` : "") +
    `<path d="M${x} 0V${length}" stroke="#4a3b2a" stroke-width="2"/><path d="M${x - 14} ${length + 14}q14 -26 28 0z" fill="#3a2f4e"/><circle cx="${x}" cy="${length + 15}" r="5" fill="${on ? "#fffdf2" : "#8b84a0"}"/>`;
}
export const person = (x: number, y: number, k: number, colour: string) =>
  `<g data-someone transform="translate(${x} ${y}) scale(${k})" stroke="${colour}" fill="none" stroke-linecap="round" stroke-linejoin="round"><circle cx="3" cy="-57" r="7.6" fill="${colour}" stroke="none"/><path d="M1 -42L0 -28" stroke-width="12"/><path d="M1 -25L10 -13L10 -3h4" stroke-width="5.6"/><path d="M-1 -25L-6 -13L-15 -4" stroke-width="5.6"/><path d="M3 -42L12 -33L17 -27" stroke-width="4.4"/><path d="M-1 -42L-9 -33L-12 -25" stroke-width="4.4"/></g>`;
export const plant = (x: number, pot = "#8a4c33", green = "#3d6b4c") =>
  `<g transform="translate(${x} ${B + 2})"><rect x="-9" y="-16" width="18" height="16" rx="3" fill="${pot}"/><path d="M0 -16q-16 -22 -11 -38q9 12 11 36q0 -30 10 -42q7 18 -8 44z" fill="${green}"/></g>`;
export const standing = (id: string, x: number, on: boolean) =>
  (on ? glow(id, x, 62, 44) : "") + `<path d="M${x} ${B + 2}V66M${x - 10} ${B + 2}h20" stroke="#3a2a22" stroke-width="3"/><path d="M${x - 14} 70l6 -22h16l6 22z" fill="${on ? "#ffe7b3" : "#8b7a86"}"/>`;
export const picture = (x: number, y: number) => `<rect x="${x}" y="${y}" width="44" height="32" rx="2" fill="#fff"/><path d="M${x + 3} ${y + 29}l12 -15 9 9 6 -7 11 13z" fill="#7fb8a4"/><circle cx="${x + 33}" cy="${y + 9}" r="4" fill="#f3b65b"/>`;
export function tree(x: number, y: number, k: number, day: boolean): string {
  const [leaf, trunk, hedge] = day ? ["#4f9a72", "#7a6457", "#5fa27b"] : ["#1b3350", "#141a30", "#213c5c"];
  const ball = (dx: number, dy: number, r: number, fill: string) => `<circle cx="${n(x + dx * k)}" cy="${n(y + dy * k)}" r="${n(r * k)}" fill="${fill}"/>`;
  return `<rect x="${n(x - 4 * k)}" y="${n(y - 60 * k)}" width="${n(8 * k)}" height="${n(60 * k)}" rx="3" fill="${trunk}"/>` + ball(0, -82, 34, leaf) + ball(-22, -64, 24, leaf) + ball(23, -62, 25, leaf) + ball(9, -92, 15, hedge);
}
