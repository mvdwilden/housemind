// A drawing of each room, by what kind of room it is, as it is now (E11.55): the lamp is on or
// off, someone is there or not, the curtains are open or closed, and outside it is day or night.
// Only shapes and colours: no name or text from Home Assistant comes into it.

import { B, curtain, glow, H, many, moon, n, pane, pendant, person, picture, plant, sky, standing, tree, W, walls, type Draw, type RoomLook } from "./roomparts";
import { ANY_TIME, SPECIAL } from "./roomspecial";

export { ROOM_H, ROOM_W, type RoomLook } from "./roomparts";

const living: Draw = (look, id) => {
  let s = walls(look, id, ["#f5d3a2", "#d99c62"]) + pane(34, 24, 88, 62, look.day);
  s += look.closed ? curtain(28, 20, 100, 78, ["#8c3f4a", "#7a3340"], 11)
    : `<rect x="22" y="17" width="112" height="3" rx="1.5" fill="#4c2f2a"/>` + [20, 120].map((x) => many(3, (i) => `<rect x="${n(x + i * 5.2)}" y="20" width="5.4" height="80" fill="${i % 2 ? "#8c3f4a" : "#7a3340"}"/>`)).join("");
  s += picture(150, 30) + `<ellipse cx="180" cy="139" rx="96" ry="7" fill="#b2584f" opacity=".75"/>`;
  s += `<rect x="136" y="104" width="104" height="30" rx="8" fill="#2f4a6b"/><rect x="136" y="88" width="104" height="26" rx="9" fill="#3a5980"/><rect x="128" y="98" width="16" height="36" rx="7" fill="#2a4463"/><rect x="232" y="98" width="16" height="36" rx="7" fill="#2a4463"/>`;
  if (look.someone) s += `<g data-someone fill="#241b3a"><g transform="translate(176 116) scale(.95)"><circle cx="0" cy="-34" r="8"/><path d="M-9 -23q9 -6 18 0l2 23 -22 0z"/></g><rect x="164" y="110" width="50" height="12" rx="6"/></g>`;
  return s + standing(id, 266, look.light) + plant(296);
};
const kitchen: Draw = (look, id) => {
  let s = walls(look, id, undefined, undefined, ["#7b5238", "#cdb59b"]) + pane(36, 34, 62, 42, look.day);
  s += [206, 252].map((x) => `<rect x="${x}" y="22" width="44" height="30" rx="2" fill="#2f7d78"/><circle cx="${x + 38}" cy="45" r="1.6" fill="#d6ebe6"/>`).join("");
  s += `<rect x="126" y="46" width="62" height="4" rx="1.5" fill="#7a5236"/><rect x="132" y="32" width="9" height="14" rx="2" fill="#e8a25c"/><rect x="144" y="28" width="10" height="18" rx="2" fill="#fff"/><rect x="157" y="34" width="8" height="12" rx="2" fill="#7fb8a4"/>`;
  s += `<rect x="104" y="88" width="196" height="6" fill="#5b3a2a"/><rect x="108" y="94" width="188" height="40" fill="#2f7d78"/>` + [155, 202, 249].map((x) => `<path d="M${x} 94v40" stroke="#256660" stroke-width="1.6"/><circle cx="${x - 6}" cy="112" r="1.6" fill="#d6ebe6"/>`).join("");
  s += `<path d="M128 88v-13q0 -7 7 -7q7 0 7 6" stroke="#5b6b88" stroke-width="3.2" fill="none"/><path d="M228 88h30l-2 -15h-26z" fill="#3f5b73"/><rect x="226" y="70" width="34" height="4" rx="2" fill="#2f4760"/>`;
  s += pendant(id, 64, look.light, 8) + pendant(id, 156, look.light, 0, 40);
  s += `<rect x="14" y="92" width="76" height="5" rx="2" fill="#7a5236"/><path d="M22 96v38M82 96v38" stroke="#6a452d" stroke-width="4"/><circle cx="50" cy="87" r="5" fill="#e8734f"/><circle cx="59" cy="88" r="4.5" fill="#f3b65b"/><path d="M40 90q14 6 28 0l-3 4h-22z" fill="#fff"/>`;
  return s + (look.someone ? person(176, B + 4, 1.02, "#2b2145") : "");
};
const dining: Draw = (look, id) => {
  let s = walls(look, id, ["#f6dcb0", "#e0aa70"]) + pane(26, 26, 72, 52, look.day);
  if (look.closed) s += curtain(20, 22, 84, 70, ["#4b7f7a", "#3e6f6b"], 10);
  s += `<rect x="236" y="54" width="58" height="80" rx="3" fill="#8a5d48"/><path d="M236 80h58M236 107h58" stroke="#76503d" stroke-width="3"/>` + many(4, (i) => `<rect x="${243 + i * 12}" y="${62 + (i % 2) * 3}" width="7" height="${17 - (i % 2) * 3}" rx="2" fill="${["#fff", "#f3b65b", "#7fb8a4", "#e8734f"][i]}"/>`);
  s += pendant(id, 160, look.light, 14, 62);
  const chair = (x: number, side: number) => `<path d="M${x} 134v-22h${22 * side}v22M${x} 112v-30" stroke="#5b3a2a" stroke-width="5" fill="none" stroke-linecap="round"/>`;
  s += chair(92, 1) + chair(228, -1);
  if (look.someone) s += `<g data-someone transform="translate(106 112) scale(.95)" fill="#2b2145"><circle cx="0" cy="-34" r="8"/><path d="M-9 -23q9 -6 18 0l2 23 -22 0z"/></g>`;
  return s + `<rect x="108" y="96" width="104" height="6" rx="2.5" fill="#7a5236"/><path d="M120 101v33M200 101v33" stroke="#6a452d" stroke-width="5"/><path d="M152 96q8 -14 16 0z" fill="#fff"/><circle cx="132" cy="93" r="4" fill="#e8734f"/><rect x="184" y="86" width="6" height="10" rx="1.5" fill="#bfe3f7"/>`;
};
const bedroom: Draw = (look, id) => {
  let s = walls(look, id, ["#ecd2c4", "#cfa4a0"], ["#e8e6f5", "#f2f1fa"], ["#6d5468", "#b9a8bd"]) + pane(28, 26, 74, 54, look.day);
  if (look.closed) s += curtain(22, 22, 86, 70, ["#6a5c9e", "#5c4f8d"], 10);
  s += `<g transform="translate(146 134) scale(1.18)"><rect y="-44" width="8" height="44" rx="2" fill="#7b5b4a"/><rect x="4" y="-22" width="104" height="16" rx="4" fill="#d9d3e6"/><path d="M22 -22q4 -12 22 -12h52q12 0 12 14v4h-86z" fill="#7265a8"/><rect x="8" y="-32" width="22" height="12" rx="6" fill="#f1eef8"/>${look.someone ? `<circle data-someone cx="23" cy="-32" r="7.5" fill="#2b2145"/>` : ""}<path d="M8 -6v6M104 -6v6" stroke="#7b5b4a" stroke-width="4"/></g>`;
  s += `<rect x="114" y="108" width="26" height="26" rx="2" fill="#8a5d48"/><path d="M127 108v-10" stroke="#3a2a22" stroke-width="2.4"/><path d="M116 98l5 -14h12l5 14z" fill="${look.light ? "#ffe7b3" : "#a497b8"}"/>` + (look.light ? glow(id, 127, 94, 34) : "");
  return s + `<rect x="186" y="26" width="26" height="32" rx="2" fill="#fff"/><circle cx="199" cy="40" r="8" fill="#9c8cff"/><rect x="220" y="32" width="26" height="26" rx="2" fill="#fff"/><path d="M223 55l9 -13 11 13z" fill="#5ed4c4"/>`;
};
const child: Draw = (look, id) => {
  let s = walls(look, id, ["#f7dfc0", "#eac08e"], ["#e4eefb", "#f1f6fd"], ["#8f6a57", "#c9ae93"]) + pane(30, 30, 66, 48, look.day);
  if (look.closed) s += curtain(24, 26, 78, 64, ["#5b84c9", "#4a73b8"], 9);
  s += `<path d="M112 14q96 34 196 0" stroke="#6b7896" stroke-width="1.6" fill="none"/>` + ([[128, 20, "#ff9150"], [160, 27, "#5ed4c4"], [194, 30, "#5b6cc9"], [228, 28, "#ff9150"], [262, 23, "#f3b65b"]] as [number, number, string][]).map(([x, y, c]) => `<path d="M${x} ${y}l14 1 -8 14z" fill="${c}"/>`).join("");
  s += `<ellipse cx="170" cy="138" rx="104" ry="8" fill="#f0a58d" opacity=".85"/><rect x="104" y="112" width="20" height="20" rx="2" fill="#5b6cc9"/><rect x="126" y="112" width="20" height="20" rx="2" fill="#ff9150"/><rect x="115" y="92" width="20" height="20" rx="2" fill="#5ed4c4"/><circle cx="212" cy="124" r="9" fill="#ff5468"/><path d="M203 123q9 6 18 0" stroke="#fff" stroke-width="3" fill="none"/>`;
  s += `<rect x="240" y="70" width="56" height="64" rx="3" fill="#fff"/><path d="M240 91h56M240 112h56" stroke="#d5deec" stroke-width="3"/>` + ["#8c3f4a", "#3e6f78", "#f3b65b", "#5b6cc9"].map((c, i) => `<rect x="${246 + i * 8}" y="75" width="6" height="15" fill="${c}"/>`).join("") + `<circle cx="258" cy="103" r="6" fill="#7fb8a4"/><rect x="274" y="96" width="14" height="14" rx="2" fill="#ffb784"/><path d="M262 70v-8" stroke="#3a2a22" stroke-width="2.4"/><path d="M251 62l5 -14h12l5 14z" fill="${look.light ? "#ffe7b3" : "#a497b8"}"/>` + (look.light ? glow(id, 262, 58, 36) : "");
  return s + (look.someone ? person(172, B + 3, 0.74, "#33457d") : "");
};
const bathroom: Draw = (look, id) => {
  let s = walls(look, id, ["#e4eedd", "#c4dcc8"], ["#dcf0f2", "#eef8f8"], ["#7fa5ae", "#a9cbd1"]);
  s += `<g stroke="#fff" opacity=".4">` + many(4, (i) => `<path d="M0 ${26 + i * 26}H${W}"/>`) + many(8, (i) => `<path d="M${20 + i * 40} 0V${B}"/>`) + "</g>";
  if (look.light) s += `<g opacity=".8">${glow(id, 92, 26, 58)}</g>`;
  s += `<path d="M196 132V30h26" stroke="#56727d" stroke-width="4" fill="none"/><path d="M212 30h22l5 9h-32z" fill="#56727d"/><path d="M186 94h108v9q0 29 -24 29h-60q-24 0 -24 -29z" fill="#fff"/><path d="M180 92h120v6h-120z" fill="#e1ecef"/>`;
  s += `<circle cx="92" cy="52" r="26" fill="#fff"/><circle cx="92" cy="52" r="22" fill="#e6f4fb"/><path d="M78 60l20 -24M90 66l16 -19" stroke="#fff" stroke-width="3.4"/><path d="M58 96h68q-4 18 -20 20v16h-28v-16q-16 -2 -20 -20z" fill="#fff"/><path d="M92 96v-8q0 -4 8 -4" stroke="#56727d" stroke-width="3.4" fill="none"/><rect x="150" y="62" width="22" height="40" rx="2" fill="#5ed4c4"/><path d="M146 60h30" stroke="#56727d" stroke-width="3"/>`;
  return s + (look.someone ? person(140, B + 4, 1, "#2b2145") : "");
};
const toilet: Draw = (look, id) => {
  let s = walls(look, id, ["#eef0d8", "#d8dfb8"], ["#e4f1ee", "#f2f9f7"], ["#7f9a94", "#b4cdc7"]);
  s += `<rect y="84" width="${W}" height="48" fill="#fff" opacity=".35"/><path d="M0 84H${W}" stroke="#fff" stroke-width="3" opacity=".8"/>` + pendant(id, 160, look.light, 2, 56);
  s += `<rect x="134" y="62" width="52" height="34" rx="4" fill="#fff"/><path d="M152 68h16" stroke="#c7d5d8" stroke-width="3" stroke-linecap="round"/><path d="M130 98h60q0 22 -18 26l3 10h-30l3 -10q-18 -4 -18 -26z" fill="#fff"/><rect x="126" y="94" width="68" height="7" rx="3.5" fill="#e1ecef"/>`;
  s += `<rect x="218" y="92" width="18" height="16" rx="8" fill="#fff"/><path d="M214 92h26" stroke="#56727d" stroke-width="3" stroke-linecap="round"/>` + picture(52, 30);
  return s + plant(262, "#c56a43", "#3d8a5c");
};
const hall: Draw = (look, id) => {
  let s = walls(look, id) + `<rect x="30" y="26" width="56" height="108" rx="3" fill="#fff"/><rect x="35" y="31" width="46" height="103" fill="#1d6f72"/><rect x="46" y="42" width="24" height="26" rx="2" fill="${look.day ? "#cdeaf7" : "#16224a"}"/><circle cx="74" cy="94" r="2.6" fill="#e8f6f3"/>`;
  s += `<path d="M116 46h64" stroke="#7a5236" stroke-width="5" stroke-linecap="round"/><path d="M128 46v7M148 46v7M168 46v7" stroke="#7a5236" stroke-width="3"/><path d="M122 53q6 -6 12 0l4 44h-20z" fill="#7d4b5f"/><path d="M142 53q6 -6 12 0l3 34h-18z" fill="#3e6f78"/><path d="M162 53q6 -6 12 0l3 40h-18z" fill="#d98b4c"/>`;
  s += many(5, (i) => `<rect x="${214 + i * 22}" y="${B - (i + 1) * 18}" width="${W - 214 - i * 22}" height="19" fill="${i % 2 ? "#9a6a45" : "#a87750"}"/>`) + pendant(id, 150, look.light, 2, 62);
  return s + (look.someone ? person(108, B + 4, 1.05, "#2b2145") : "");
};
const office: Draw = (look, id) => {
  let s = walls(look, id, undefined, undefined, ["#7b5a45", "#c2a78c"]) + pane(206, 26, 84, 54, look.day);
  if (look.closed) s += curtain(200, 22, 96, 70, ["#5f7688", "#53697a"], 11);
  s += `<rect x="28" y="38" width="70" height="4" rx="1.5" fill="#7a5236"/>` + ["#e8734f", "#3e6f78", "#f3b65b", "#5b6cc9", "#7fb8a4", "#8c3f4a"].map((c, i) => `<rect x="${34 + i * 9}" y="${18 + (i % 3) * 4}" width="7" height="${20 - (i % 3) * 4}" fill="${c}"/>`).join("");
  s += `<rect x="70" y="92" width="148" height="6" rx="2" fill="#8a5d48"/><path d="M82 98v36M206 98v36" stroke="#76503d" stroke-width="5"/><rect x="130" y="56" width="52" height="32" rx="3" fill="#22304f"/><rect x="134" y="60" width="44" height="24" fill="${look.someone ? "#5ed4c4" : "#33426f"}"/><path d="M148 92h16" stroke="#22304f" stroke-width="5"/><path d="M196 92v-18l-10 -8" stroke="#3a2a22" stroke-width="3" fill="none"/><path d="M178 70l12 -10 6 8 -10 8z" fill="${look.light ? "#ffe7b3" : "#8b7a86"}"/>` + (look.light ? glow(id, 184, 76, 40) : "");
  s += `<path d="M96 134v-20M84 134h24M84 114h24" stroke="#33457d" stroke-width="4" stroke-linecap="round"/><rect x="76" y="74" width="8" height="38" rx="4" fill="#33457d"/>`;
  if (look.someone) s += `<g data-someone><circle cx="98" cy="66" r="11" fill="#2b2145"/><path d="M86 112v-22q0 -12 12 -12q12 0 12 12l14 8v5l-18 -3v12z" fill="#33457d"/></g>`;
  return s + plant(262, "#c56a43", "#3d8a5c");
};
const utility: Draw = (look, id) => {
  let s = walls(look, id, ["#f3e6c0", "#e2c288"], ["#e8eef4", "#f4f7fa"], ["#7d8794", "#bfc8d2"]) + pendant(id, 226, look.light, 2, 52);
  const machine = (x: number, drum: string) => `<rect x="${x}" y="70" width="62" height="64" rx="4" fill="#fff"/><path d="M${x} 84h62" stroke="#d5deec" stroke-width="2"/><circle cx="${x + 12}" cy="77" r="3" fill="#5ed4c4"/><circle cx="${x + 31}" cy="110" r="19" fill="#c9d6e4"/><circle cx="${x + 31}" cy="110" r="14" fill="${drum}"/><path d="M${x + 20} 113q11 -9 22 0" stroke="#fff" stroke-width="3" fill="none" opacity=".7"/>`;
  s += `<rect x="30" y="30" width="150" height="5" rx="2" fill="#7a5236"/><rect x="42" y="12" width="14" height="18" rx="2" fill="#5b6cc9"/><rect x="60" y="16" width="20" height="14" rx="2" fill="#f3b65b"/><rect x="130" y="10" width="12" height="20" rx="3" fill="#7fb8a4"/>`;
  s += machine(38, "#4a7fb5") + machine(108, "#5b6b88") + `<path d="M196 100h62l-7 34h-48z" fill="#c9996b"/><path d="M192 98h70" stroke="#b08257" stroke-width="6" stroke-linecap="round"/><path d="M204 96q8 -18 22 -8q18 -10 26 8z" fill="#8fb4d8"/>`;
  return s + (look.someone ? person(284, B + 4, 1, "#2b2145") : "");
};
const garage: Draw = (look, id) => {
  let s = walls(look, id, ["#efe0bd", "#d6b887"], ["#e6eaf0", "#f2f4f8"], ["#6b7280", "#aab3c0"]);
  s += `<rect x="34" y="30" width="178" height="104" rx="3" fill="#8a94a8"/>` + many(5, (i) => `<rect x="40" y="${35 + i * 20}" width="166" height="17" rx="2" fill="${i === 1 ? (look.day ? "#cdeaf7" : "#16224a") : "#dfe5ec"}"/>`);
  s += pendant(id, 258, look.light, 2, 46) + `<rect x="236" y="60" width="62" height="5" rx="2" fill="#7a5236"/><rect x="242" y="44" width="16" height="16" rx="2" fill="#e8734f"/><rect x="264" y="40" width="10" height="20" rx="3" fill="#5b6cc9"/><rect x="280" y="48" width="14" height="12" rx="2" fill="#f3b65b"/>`;
  s += `<g fill="none" stroke="#2b3550" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><circle cx="106" cy="114" r="20"/><circle cx="174" cy="114" r="20"/><path d="M106 114l18 -34h38l12 34M124 80l14 34h-32M138 114l24 -34M158 72h10M118 74h14"/></g>`;
  return s + (look.someone ? person(250, B + 4, 1, "#2b2145") : "");
};
const outside: Draw = (look, id) => {
  const { day, light } = look;
  let s = day ? sky(id, "#8fcbf1", "#dff2fd") + `<circle cx="50" cy="40" r="32" fill="#fff8d8" opacity=".45"/><circle cx="50" cy="40" r="18" fill="#ffe48a"/>`
    : sky(id, "#0c1430", "#24365f") + `<g fill="#dfe8ff">` + many(22, (i) => `<circle cx="${(i * 97 + 13) % W}" cy="${(i * 41 + 9) % 82}" r="${[0.8, 1, 1.4][i % 3]}" opacity="${0.4 + (i % 5) * 0.12}"/>`) + "</g>" + moon(48, 26, 14);
  s += `<path d="M0 110q90 -26 180 -8t140 -8v60h-320z" fill="${day ? "#a9d6a6" : "#152542"}"/><path d="M0 130q120 -10 320 -2v30h-320z" fill="${day ? "#8cc49a" : "#101c36"}"/>` + tree(258, B + 2, 0.95, day) + tree(110, B, 0.55, day) + tree(302, B + 4, 0.6, day);
  s += many(6, (i) => `<rect x="${150 + i * 14}" y="100" width="11" height="36" rx="2" fill="${day ? "#c9996b" : "#26335a"}"/>`) + `<path d="M148 110h84M148 124h84" stroke="${day ? "#b08257" : "#1e2a4c"}" stroke-width="4"/>`;
  if (light) s += glow(id, 60, 86, 46);
  s += `<rect x="57.5" y="92" width="5" height="42" fill="#3a466f"/><rect x="52" y="74" width="16" height="20" rx="4" fill="${light ? "#fff0c9" : "#8a93ab"}"/>`;
  return s + (look.someone ? person(196, B + 6, 0.95, day ? "#2b2145" : "#0a1024") : "");
};
/** A room of no kind HouseMind knows: light, friendly, and without a purpose. */
const other: Draw = (look, id) => {
  let s = walls(look, id, ["#f3ddb5", "#dfb37c"], ["#eaf0ee", "#f6f9f7"]) + pane(196, 28, 80, 56, look.day);
  s += look.closed ? curtain(190, 24, 92, 76, ["#7f8a5c", "#707b50"], 10)
    : `<rect x="184" y="21" width="104" height="3" rx="1.5" fill="#4c2f2a"/>` + [182, 276].map((x) => many(3, (i) => `<rect x="${x + i * 5}" y="24" width="5.2" height="76" fill="${i % 2 ? "#7f8a5c" : "#707b50"}"/>`)).join("");
  s += `<rect x="72" y="24" width="60" height="110" rx="3" fill="#fff"/><rect x="77" y="29" width="50" height="105" fill="#c9996b"/><path d="M85 38h34v36h-34zM85 84h34v38h-34z" fill="none" stroke="#b08257" stroke-width="3"/><circle cx="121" cy="82" r="3" fill="#5b3a2a"/>`;
  s += pendant(id, 160, look.light, 12, 58) + `<ellipse cx="166" cy="140" rx="76" ry="6" fill="#7fb8a4" opacity=".6"/>` + plant(216, "#8a4c33", "#3d8a5c");
  return s + (look.someone ? person(160, B + 4, 1, "#2b2145") : "");
};

const DRAWINGS: Record<string, Draw> = {
  living, kitchen, dining, bedroom, guest_room: bedroom, child_bedroom: child, bathroom, toilet, hall, office, utility, garage, outside, other, ...SPECIAL,
};

export const KINDS = Object.keys(DRAWINGS);

/** The inside of the drawing of a room of this kind; `id`: the start of its own ids. */
export function roomSvg(kind: string, look: RoomLook, id: string): string {
  const draw = DRAWINGS[kind] ?? other;
  // No lamp on and dark outside: the room lies in the blue of the night.
  const blue = !look.light && !look.day && draw !== outside && !ANY_TIME.includes(draw) ? `<rect width="${W}" height="${H}" fill="#0d1a45" opacity="${look.screen ? 0.42 : 0.76}"/>` : "";
  return draw(look, id) + blue;
}
