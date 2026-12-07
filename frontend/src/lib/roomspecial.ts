// The drawings of the rooms not every house has (E11.55): a music room, a home cinema, a
// library, a gym, an attic … Which one a room gets comes from its name or its icon in Home
// Assistant (brain/room_drawings.py).

import { B, curtain, glow, H, many, moon, n, pane, pendant, person, picture, plant, sky, standing, tree, W, walls, type Draw } from "./roomparts";

const y0 = B + 2;
const sitter = (x: number, y: number) => `<g data-someone transform="translate(${x} ${y}) scale(.95)" fill="#241b3a"><circle cx="0" cy="-34" r="8"/><path d="M-9 -23q9 -6 18 0l2 23 -22 0z"/></g>`;
const rug = (x: number, r: number, fill: string) => `<ellipse cx="${x}" cy="139" rx="${r}" ry="7" fill="${fill}" opacity=".75"/>`;
const bulb = (id: string, x: number, on: boolean, y = 22) => (on ? glow(id, x, y + 6, 52) : "") + `<path d="M${x} 0V${y}" stroke="#4a3b2a" stroke-width="2"/><circle cx="${x}" cy="${y + 6}" r="6" fill="${on ? "#fff3c4" : "#a9a3b5"}"/>`;
const flame = (x: number, y: number, on: boolean) => on ? `<path d="M${x} ${y}q-5 -6 0 -13q5 7 0 13z" fill="#ffcf6b"/>` : "";

/** A sofa or armchair with rolled arms and a buttoned back, in leather. */
function chesterfield(x: number, w: number, [main, dark, seat]: [string, string, string]): string {
  const cols = Math.max(3, Math.round(w / 15));
  const at = (i: number) => n(x + ((i + 1) * w) / cols);
  const arm = (ax: number) => `<rect x="${ax}" y="${y0 - 40}" width="17" height="36" rx="7" fill="${main}"/><circle cx="${ax + 8.5}" cy="${y0 - 37}" r="9.5" fill="${main}" stroke="${dark}" stroke-width="1.5"/><circle cx="${ax + 8.5}" cy="${y0 - 37}" r="4" fill="${dark}" opacity=".45"/>`;
  return `<rect x="${x}" y="${y0 - 52}" width="${w}" height="42" rx="11" fill="${main}"/>` +
    `<path d="${many(cols - 1, (i) => `M${at(i)} ${y0 - 49}v20m-${n(w / cols / 2)} -13l${n(w / cols / 2)} -4l${n(w / cols / 2)} 4`)}" stroke="${dark}" fill="none" opacity=".5"/>` +
    many(cols - 1, (i) => `<circle cx="${at(i)}" cy="${y0 - 43}" r="1.7" fill="${dark}"/><circle cx="${at(i)}" cy="${y0 - 34}" r="1.7" fill="${dark}"/>`) +
    `<rect x="${x + 5}" y="${y0 - 28}" width="${w - 10}" height="13" rx="5" fill="${seat}"/>${w > 70 ? `<path d="M${x + w / 2} ${y0 - 28}v13" stroke="${dark}" opacity=".6"/>` : ""}<rect x="${x + 2}" y="${y0 - 16}" width="${w - 4}" height="12" rx="3" fill="${dark}"/>` +
    arm(x - 8) + arm(x + w - 9) + `<path d="M${x} ${y0 - 4}v4M${x + w} ${y0 - 4}v4" stroke="#2a1a12" stroke-width="5"/>`;
}

const SPINES = ["#8c3f4a", "#2f7d78", "#f3b65b", "#33457d", "#7fb8a4", "#b5654a", "#5b6cc9", "#d9c8a4"];
function books(x: number, y: number, w: number, h: number, rows: number, wood = "#6a452d", back = "#4e3120"): string {
  const row = h / rows;
  const d = SPINES.map(() => "");
  let s = `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="2" fill="${wood}"/>`;
  for (let r = 0; r < rows; r++) {
    s += `<rect x="${x + 3}" y="${n(y + r * row + 3)}" width="${w - 6}" height="${n(row - 5)}" fill="${back}"/>`;
    for (let i = 0, bx = x + 5; bx < x + w - 11; i++) {
      const bw = 5 + ((i * 7 + r * 3) % 4);
      const bh = Math.round((row - 9) * (0.72 + ((i * 5 + r * 7) % 4) * 0.09));
      d[(i * 3 + r * 5) % SPINES.length] += `M${bx} ${n(y + (r + 1) * row - 2)}v-${bh}h${bw}v${bh}z`;
      bx += bw + ((i + r * 2) % 7 === 6 ? 7 : 1);
    }
  }
  return s + SPINES.map((c, i) => `<path d="${d[i]}" fill="${c}"/>`).join("");
}
function screen(x: number, y: number, w: number, h: number, on = false, frame = "#171c30"): string {
  return `<rect x="${x - 3}" y="${y - 3}" width="${w + 6}" height="${h + 6}" rx="3" fill="${frame}"/>` + (on
    ? `<g data-screen="on"><rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#6fb7ee"/><circle cx="${n(x + w * 0.74)}" cy="${n(y + h * 0.3)}" r="${n(h * 0.14)}" fill="#ffe48a"/><path d="M${x} ${y + h}V${n(y + h * 0.72)}l${n(w * 0.24)} ${n(-h * 0.3)} ${n(w * 0.2)} ${n(h * 0.22)} ${n(w * 0.16)} ${n(-h * 0.14)} ${n(w * 0.4)} ${n(h * 0.3)}V${y + h}z" fill="#2f7d78"/></g>`
    : `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#2a3350"/><path d="M${n(x + w * 0.62)} ${y}h${n(w * 0.16)}l${n(-w * 0.3)} ${h}h${n(-w * 0.16)}z" fill="#fff" opacity=".08"/>`);
}
function jar(x: number, y: number, colour: string, h = 18): string {
  return `<rect x="${x}" y="${y - h}" width="13" height="${h}" rx="3" fill="#eef4f4"/><rect x="${x + 1.5}" y="${y - h + 6}" width="10" height="${h - 7.5}" rx="2" fill="${colour}"/><rect x="${x + 1}" y="${y - h - 3}" width="11" height="4" rx="1" fill="#8a5d48"/>`;
}
const bottle = (x: number, y: number, colour: string) => `<path d="M${x} ${y}v-13q0 -3 2.5 -4v-7h4v7q2.5 1 2.5 4v13z" fill="${colour}"/>`;
const box = (x: number, y: number, w: number, h: number) => `<rect x="${x}" y="${y - h}" width="${w}" height="${h}" rx="1.5" fill="#c9996b"/><path d="M${x + w / 2 - 4} ${y - h}h8v${h}h-8z" fill="#e0bb8e"/>`;
/** The sky outside, with its stars at night, and the garden under it. */
function outdoors(id: string, day: boolean): string {
  return (day ? sky(id, "#8fcbf1", "#dff2fd") + `<circle cx="272" cy="34" r="28" fill="#fff8d8" opacity=".45"/><circle cx="272" cy="34" r="15" fill="#ffe48a"/>`
    : sky(id, "#0c1430", "#24365f") + `<path d="${many(20, (i) => `M${(i * 97 + 13) % W} ${(i * 41 + 9) % 76}h1.4v1.4h-1.4z`)}" fill="#dfe8ff"/>` + moon(268, 20, 13)) +
    `<path d="M0 108q90 -22 180 -6t140 -8v60h-320z" fill="${day ? "#a9d6a6" : "#152542"}"/>`;
}

const music: Draw = (look, id) => {
  let s = walls(look, id, ["#f2cf9c", "#cd8f58"], ["#efe8de", "#f8f3ec"]);
  s += [132, 168].map((x, i) => `<circle cx="${x}" cy="42" r="16" fill="#221d2e"/><circle cx="${x}" cy="42" r="10" fill="none" stroke="#3d3650"/><circle cx="${x}" cy="42" r="5" fill="${i ? "#5ed4c4" : "#ff9150"}"/>`).join("");
  s += `<g transform="rotate(14 68 70)"><path d="M65 20h6v42h-6z" fill="#4e2f1e"/><circle cx="68" cy="72" r="13" fill="#d98b4c"/><circle cx="68" cy="90" r="17" fill="#d98b4c"/><circle cx="68" cy="80" r="5" fill="#4e2f1e"/></g>`;
  s += rug(150, 88, "#8c5a4f") + standing(id, 212, look.light) + chesterfield(100, 90, ["#7a2f33", "#541d22", "#8d3b3e"]);
  s += `<rect x="230" y="70" width="72" height="64" rx="3" fill="#2a2230"/><rect x="226" y="98" width="80" height="8" fill="#fff"/><path d="${many(9, (i) => `M${232 + i * 8.4} 98v4.6`)}" stroke="#171421" stroke-width="3"/><rect x="252" y="78" width="28" height="15" fill="#f7f3ea"/>`;
  if (look.someone) s += sitter(146, 118);
  if (look.music) s += `<g data-music fill="#5ed4c4" stroke="#5ed4c4" stroke-width="2.4">` + ([[236, 56, 1], [262, 40, 1.2], [292, 52, 0.9]] as number[][]).map(([x, y, k]) => `<g transform="translate(${x} ${y}) scale(${k})"><ellipse cx="0" cy="0" rx="4.4" ry="3.2"/><path d="M4 0V-17q6 1 7 7" fill="none"/></g>`).join("") + "</g>";
  return s;
};
const tv: Draw = (look, id) => {
  let s = walls(look, id, ["#f1d3a6", "#d19c69"], ["#e9ecf2", "#f5f7fa"]);
  s += `<rect x="68" y="18" width="112" height="72" rx="4" fill="#3b4560" opacity=".14"/>` + screen(78, 24, 92, 54, look.screen) + `<rect x="70" y="104" width="108" height="24" rx="3" fill="#8a5d48"/><path d="M106 104v24M142 104v24" stroke="#76503d" stroke-width="2"/><path d="M78 128v6M170 128v6" stroke="#5b3a2a" stroke-width="4"/><rect x="86" y="97" width="30" height="7" rx="2" fill="#2b3350"/>`;
  s += rug(236, 70, "#5b6b88") + standing(id, 192, look.light) + `<rect x="212" y="86" width="84" height="30" rx="10" fill="#4f7a72"/><rect x="212" y="106" width="84" height="26" rx="7" fill="#436a63"/><path d="M254 88v36" stroke="#3a5c56" stroke-width="1.6"/><rect x="204" y="98" width="15" height="36" rx="7" fill="#3a5c56"/><rect x="289" y="98" width="15" height="36" rx="7" fill="#3a5c56"/><rect x="222" y="94" width="20" height="17" rx="4" fill="#f3b65b" transform="rotate(-8 232 102)"/>`;
  return s + (look.someone ? sitter(268, 116) : "") + plant(48);
};
const cinema: Draw = (look, id) => {
  let s = sky(id, look.light ? "#6a3347" : "#2a2038", look.light ? "#8a4547" : "#3d2a44") + `<rect y="${B}" width="${W}" height="${H - B}" fill="#331c29"/>`;
  s += `<path d="${many(18, (i) => `M${(i * 73 + 11) % W} ${(i * 29 + 5) % 18}h1.5v1.5h-1.5z`)}" fill="#ffe9b8" opacity=".8"/>`;
  if (look.screen) s += `<polygon points="160,0 80,24 240,24" fill="#dff2fd" opacity=".16"/>`;
  s += screen(84, 24, 152, 66, look.screen, "#0f0c18");
  for (const x of [50, 242]) s += many(5, (i) => `<rect x="${n(x + i * 5.6)}" y="14" width="5.8" height="92" fill="${i % 2 ? "#a82a3a" : "#8c1f30"}"/>`);
  s += `<rect x="44" y="10" width="232" height="7" rx="3" fill="#701827"/>`;
  for (const x of [26, 294]) s += (look.light ? glow(id, x, 54, 34) : "") + `<path d="M${x - 8} 62l3 -15h10l3 15z" fill="${look.light ? "#ffe7b3" : "#6d5468"}"/>`;
  const row = (count: number, x: number, step: number, y: number, w: number, c: string) => many(count, (i) => `<rect x="${x + i * step}" y="${y}" width="${w}" height="46" rx="9" fill="${c}"/><rect x="${x + i * step + 4}" y="${y + 5}" width="${w - 8}" height="10" rx="5" fill="#fff" opacity=".1"/>`);
  s += row(6, 62, 34, 102, 28, "#7d2230");
  if (look.someone) s += `<g data-someone fill="#150f1e"><circle cx="142" cy="108" r="10"/><circle cx="186" cy="110" r="9"/></g>`;
  return s + row(5, 60, 44, 116, 38, "#a8323e");
};
const library: Draw = (look, id) => {
  let s = walls(look, id, ["#f0cf9a", "#c98f55"], ["#efe9dc", "#f7f3ea"]) + books(76, 8, 160, 124, 4);
  s += pane(258, 28, 46, 54, look.day);
  if (look.closed) s += curtain(252, 24, 58, 72, ["#3e5f4b", "#34523f"], 7);
  s += `<path d="M226 134L206 10M240 134L220 10${many(6, (i) => `M${n(223 - i * 3.3)} ${116 - i * 20}h14`)}" stroke="#c9996b" stroke-width="3.4" stroke-linecap="round"/>` + rug(146, 80, "#7a2f33");
  s += standing(id, 188, look.light) + chesterfield(118, 46, ["#8f4d26", "#633214", "#a55f33"]);
  if (look.someone) s += sitter(141, 118) + `<path data-book d="M131 100q10 -4 10 2q0 -6 10 -2v9q-10 -3 -10 2q0 -5 -10 -2z" fill="#f7f3ea"/>`;
  return s;
};
const dressing: Draw = (look, id) => {
  let s = walls(look, id, ["#f9e3cf", "#e6ba97"], ["#f3ecf2", "#faf6f9"], ["#8f6a57", "#d3bda8"]);
  s += `<rect x="78" y="16" width="148" height="118" rx="4" fill="#8a5d48"/><rect x="83" y="21" width="138" height="66" fill="${look.light ? "#f7e8d3" : "#e2d5c8"}"/><path d="M83 31h138" stroke="#4a3b2a" stroke-width="3"/>`;
  s += ["#33457d", "#e8734f", "#f7f3ea", "#7d4b5f", "#2f7d78", "#f3b65b", "#5b6cc9", "#8c3f4a", "#7fb8a4"].map((c, i) => `<path d="M${96 + i * 14} 31v5" stroke="#4a3b2a" stroke-width="1.6"/><path d="M${89 + i * 14} 41q7 -8 14 0l1 ${30 + (i % 3) * 6}h-16z" fill="${c}"/>`).join("");
  s += [0, 1, 2].map((i) => `<rect x="${83 + i * 47}" y="91" width="44" height="19" rx="2" fill="#f1e4d4"/><rect x="${83 + i * 47}" y="112" width="44" height="19" rx="2" fill="#e6d4c0"/><path d="M${100 + i * 47} 100h10M${100 + i * 47} 121h10" stroke="#8a5d48" stroke-width="2.4" stroke-linecap="round"/>`).join("");
  s += `<ellipse cx="266" cy="78" rx="25" ry="46" fill="#c9996b"/><ellipse cx="266" cy="78" rx="21" ry="42" fill="#e6f4fb"/><path d="M254 92l20 -34M262 104l18 -30" stroke="#fff" stroke-width="4"/><path d="M252 118l-8 16M280 118l8 16" stroke="#a87750" stroke-width="4"/>`;
  if (look.light) s += `<g opacity=".75">${glow(id, 152, 22, 64)}</g>`;
  return s + (look.someone ? person(232, y0 + 2, 1, "#2b2145") : "");
};
const hobby: Draw = (look, id) => {
  let s = walls(look, id, ["#fbe6b8", "#eec07a"], ["#f1f3e6", "#f9faf2"]) + pane(28, 26, 64, 46, look.day);
  if (look.closed) s += curtain(22, 22, 76, 62, ["#d98b4c", "#c67a3d"], 9);
  s += `<path d="M118 134L138 30M166 134L146 30M142 60V134" stroke="#8a5d48" stroke-width="4" stroke-linecap="round"/><rect x="112" y="40" width="60" height="52" rx="2" fill="#fff"/><rect x="116" y="44" width="52" height="44" fill="#cfe8f5"/><path d="M116 88V74q14 -14 26 -4t26 -8v26z" fill="#7fb8a4"/><circle cx="154" cy="55" r="6" fill="#ff9150"/><path d="M122 66q8 -8 14 0" stroke="#5b6cc9" stroke-width="3" fill="none"/><path d="M108 92h68" stroke="#8a5d48" stroke-width="5" stroke-linecap="round"/>`;
  s += pendant(id, 240, look.light, 4, 44) + `<rect x="196" y="56" width="94" height="4" rx="1.5" fill="#7a5236"/>` + ["#e8734f", "#f3b65b", "#5ed4c4", "#5b6cc9", "#8c3f4a", "#7fb8a4"].map((c, i) => `<rect x="${201 + i * 14}" y="44" width="10" height="12" rx="2" fill="${c}"/><path d="M${201 + i * 14} 46h10" stroke="#fff" stroke-width="2"/>`).join("");
  s += `<rect x="190" y="98" width="108" height="6" rx="2" fill="#8a5d48"/><path d="M200 104v30M288 104v30" stroke="#76503d" stroke-width="5"/><path d="M206 84l3 -16M211 84l0 -20M215 84l4 -15" stroke="#c9996b" stroke-width="2.4"/><rect x="203" y="82" width="15" height="16" rx="2" fill="#5b6cc9"/><circle cx="240" cy="89" r="9" fill="#ff5468"/><path d="M232 87q9 -6 16 2M234 94q8 -8 14 -8" stroke="#c93a4c" stroke-width="1.6" fill="none"/><path d="M258 96q2 -14 18 -12q14 2 12 10q-6 4 -10 0q-4 4 -20 2z" fill="#e0bb8e"/><circle cx="268" cy="89" r="2.4" fill="#e8734f"/><circle cx="276" cy="88" r="2.4" fill="#5ed4c4"/>`;
  return s + (look.someone ? person(182, y0 + 2, 1, "#2b2145") : "");
};
const gym: Draw = (look, id) => {
  let s = walls(look, id, ["#f4e2c0", "#dcb583"], ["#e6edf2", "#f3f7fa"], ["#59606e", "#9aa5b4"]);
  s += `<rect x="68" y="20" width="126" height="76" rx="3" fill="#fff"/><rect x="71" y="23" width="120" height="70" fill="${look.light ? "#f7ecd6" : "#dceaf2"}"/><path d="M92 84l34 -54M108 88l30 -46" stroke="#fff" stroke-width="5" opacity=".8"/>`;
  s += (look.light ? glow(id, 132, 4, 60) : "") + `<rect x="92" y="0" width="80" height="5" rx="2" fill="${look.light ? "#fffdf2" : "#b9c3cf"}"/>`;
  s += `<path d="M176 128L186 70h-22" stroke="#3b4560" stroke-width="6" fill="none" stroke-linecap="round" stroke-linejoin="round"/><rect x="156" y="62" width="30" height="12" rx="4" fill="#22304f"/><rect x="161" y="65" width="12" height="6" rx="1" fill="#5ed4c4"/><rect x="98" y="124" width="92" height="10" rx="5" fill="#22304f"/><rect x="104" y="122" width="72" height="4" rx="2" fill="#5b6b88"/>`;
  const weight = (x: number, y: number, c: string) => `<path d="M${x + 6} ${y}h12" stroke="#8a94a8" stroke-width="4"/><rect x="${x}" y="${y - 7}" width="7" height="14" rx="2" fill="${c}"/><rect x="${x + 17}" y="${y - 7}" width="7" height="14" rx="2" fill="${c}"/>`;
  s += `<path d="M218 134V74M298 134V74M214 90h88M214 116h88" stroke="#3b4560" stroke-width="5" stroke-linecap="round"/>` + [0, 1, 2].map((i) => weight(220 + i * 27, 81, ["#e8734f", "#f3b65b", "#5ed4c4"][i]) + weight(220 + i * 27, 107, ["#33457d", "#8c3f4a", "#2f7d78"][i])).join("");
  return s + `<circle cx="206" cy="122" r="13" fill="#5b6cc9"/><path d="M197 116q8 -7 17 -2" stroke="#fff" stroke-width="2" opacity=".5" fill="none"/>` + (look.someone ? person(140, 122, 1, "#2b2145") : "");
};
const wellness: Draw = (look, id) => {
  let s = walls(look, id, ["#f0c489", "#c98a4f"], ["#ead2ae", "#dcb98e"], ["#8a5a3c", "#b98a60"]);
  s += `<path d="${many(15, (i) => `M${20 + i * 20} 0V${B}`)}" stroke="#8a5a3c" stroke-width="1.6" opacity=".28"/>`;
  s += (look.light ? glow(id, 160, 34, 50) : "") + `<rect x="146" y="24" width="28" height="16" rx="3" fill="${look.light ? "#fff0c9" : "#a3764a"}"/><path d="M152 24v16M160 24v16M168 24v16" stroke="#8a5a3c" stroke-width="2"/>`;
  s += `<rect x="84" y="78" width="142" height="9" rx="2" fill="#b5743f"/><path d="M94 87v22M214 87v22" stroke="#99602f" stroke-width="6"/><rect x="84" y="106" width="142" height="9" rx="2" fill="#c28048"/><path d="M94 115v19M214 115v19" stroke="#99602f" stroke-width="6"/><rect x="104" y="66" width="34" height="12" rx="4" fill="#fff"/><path d="M104 72h34" stroke="#5ed4c4" stroke-width="3"/><path d="M176 106q0 -18 3 -18h16q3 0 3 18z" fill="#a87750"/><path d="M177 94h20M177 101h20" stroke="#7a5236" stroke-width="2"/><path d="M194 92l16 -20" stroke="#c9996b" stroke-width="3" stroke-linecap="round"/>`;
  s += `<rect x="248" y="82" width="46" height="52" rx="4" fill="#3b3640"/><path d="M256 96h30M256 106h30M256 116h30" stroke="#57505f" stroke-width="3"/><path d="M246 82q5 -12 12 -6q5 -10 13 -2q8 -8 13 2q8 -4 12 6z" fill="#8b8592"/>`;
  return s + `<path d="M258 66q-8 -10 0 -20t0 -20M272 62q-8 -10 0 -20t0 -22M286 66q-8 -10 0 -20t0 -20" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round" opacity="${look.light || look.someone ? 0.6 : 0.22}"/>`;
};
const pool: Draw = (look, id) => {
  let s = walls(look, id, ["#fbeccb", "#f0d3a0"], ["#e2f2f7", "#f4fafc"]) + pane(96, 20, 128, 56, look.day) + `<path d="M128 20v56M192 20v56" stroke="#fff" stroke-width="2.6"/>`;
  s += `<rect y="100" width="${W}" height="8" fill="#f4efe4"/><rect y="106" width="${W}" height="${H - 106}" fill="${look.light ? "#4fcfe0" : "#3fa9c9"}"/><rect y="106" width="${W}" height="3" fill="#2f7d99" opacity=".4"/><path d="${[118, 130, 142].map((y, r) => many(7, (i) => `M${(i * 52 + r * 24) % 320} ${y}q8 -5 16 0t16 0`)).join("")}" stroke="#fff" stroke-width="2" opacity=".5" fill="none"/>`;
  s += `<path d="M52 98l6 -16 22 -14M50 98h44M92 98V90M54 98" stroke="#c9996b" stroke-width="5" fill="none" stroke-linecap="round"/><path d="M58 88h36l0 -5h-30l20 -16" fill="#fff" stroke="#fff" stroke-width="4" stroke-linejoin="round"/>`;
  s += pendant(id, 264, look.light, 4, 40) + plant(292, "#c56a43", "#3d8a5c").replace(`translate(292 ${y0})`, "translate(292 102)");
  if (look.someone) s += `<g data-someone fill="#2b2145"><circle cx="196" cy="112" r="9"/><path d="M180 128q16 -14 32 0z"/></g><path d="M174 128q8 -5 16 0t16 0t12 0" stroke="#fff" stroke-width="2.4" fill="none" opacity=".8"/>`;
  s += `<circle cx="146" cy="128" r="13" fill="none" stroke="#ff9150" stroke-width="8"/><circle cx="146" cy="128" r="13" fill="none" stroke="#fff" stroke-width="8" stroke-dasharray="10.2 10.2"/>`;
  return s + `<path d="M238 126V92q0 -10 10 -10M254 126V92q0 -10 10 -10M238 108h16M238 118h16" stroke="#dfe8ee" stroke-width="4" fill="none" stroke-linecap="round"/>`;
};
const games: Draw = (look, id) => {
  let s = walls(look, id, ["#f0d5a8", "#cf9a62"], ["#e5ebe6", "#f2f6f2"]) + screen(34, 28, 60, 36, look.screen);
  s += `<rect x="50" y="72" width="28" height="13" rx="6" fill="#33457d"/><circle cx="57" cy="78" r="2.4" fill="#5ed4c4"/><circle cx="71" cy="78" r="2.4" fill="#ff9150"/>`;
  s += `<circle cx="270" cy="50" r="27" fill="#221d2e"/><circle cx="270" cy="50" r="21" fill="#f7f3ea"/>` + many(6, (i) => `<path d="M270 50L${n(270 + 21 * Math.cos(i * 1.047))} ${n(50 + 21 * Math.sin(i * 1.047))}A21 21 0 0 1 ${n(270 + 21 * Math.cos(i * 1.047 + 0.52))} ${n(50 + 21 * Math.sin(i * 1.047 + 0.52))}z" fill="#221d2e"/>`) + `<circle cx="270" cy="50" r="13" fill="none" stroke="#c93a4c" stroke-width="2.6"/><circle cx="270" cy="50" r="4" fill="#c93a4c"/><path d="M272 48l16 -10" stroke="#f3b65b" stroke-width="2.4"/>`;
  s += `<path d="M132 0V22M196 0V22" stroke="#4a3b2a" stroke-width="2"/>` + (look.light ? `<polygon points="122,36 206,36 238,98 88,98" fill="#fff6dd" opacity=".5"/>` : "") + `<path d="M118 36l8 -14h76l8 14z" fill="#2f7d78"/><rect x="118" y="35" width="92" height="4" fill="${look.light ? "#fffdf2" : "#8b84a0"}"/>`;
  if (look.someone) s += person(222, 112, 1, "#2b2145");
  s += `<polygon points="92,92 236,92 252,110 76,110" fill="#2f8a5a"/><path d="M92 92H236L252 110H76z" fill="none" stroke="#6a3d22" stroke-width="5" stroke-linejoin="round"/><rect x="72" y="109" width="184" height="11" rx="3" fill="#7a4a2e"/><path d="M92 120v16M236 120v16M150 120v12" stroke="#5b3520" stroke-width="10"/>`;
  return s + ([[150, 100, "#f3b65b"], [160, 98, "#c93a4c"], [160, 104, "#33457d"], [170, 101, "#ff9150"], [126, 102, "#fff"]] as [number, number, string][]).map(([x, y, c]) => `<circle cx="${x}" cy="${y}" r="3.6" fill="${c}"/>`).join("") + `<path d="M120 103L70 86" stroke="#e0bb8e" stroke-width="3" stroke-linecap="round"/>`;
};
const bar: Draw = (look, id) => {
  let s = walls(look, id, ["#ecbd80", "#bb7645"], ["#efe3d3", "#f6eee3"]) + `<rect x="78" y="14" width="152" height="66" rx="3" fill="#6a452d"/><rect x="83" y="19" width="142" height="26" fill="#4e3120"/><rect x="83" y="49" width="142" height="26" fill="#4e3120"/>`;
  const c = ["#2f7d58", "#8c3f4a", "#f3b65b", "#7fb8a4", "#b5654a", "#33457d"];
  s += many(11, (i) => bottle(87 + i * 12.6, 45, c[(i * 5) % 6])) + many(11, (i) => bottle(87 + i * 12.6, 75, c[(i * 7 + 2) % 6]));
  s += `<rect x="246" y="30" width="58" height="104" rx="3" fill="#5b3a2a"/>` + many(15, (i) => `<circle cx="${256 + (i % 3) * 19}" cy="${42 + Math.floor(i / 3) * 20}" r="7.5" fill="#3a241a"/><circle cx="${256 + (i % 3) * 19}" cy="${42 + Math.floor(i / 3) * 20}" r="4.4" fill="${i % 4 === 1 ? "#3a241a" : "#7a2f43"}"/>`);
  s += pendant(id, 116, look.light, 8, 34) + pendant(id, 192, look.light, 8, 34);
  if (look.someone) s += sitter(154, 98);
  s += `<rect x="76" y="94" width="160" height="40" fill="#7a4a2e"/><path d="M116 98v36M156 98v36M196 98v36" stroke="#6a3d22" stroke-width="2"/><rect x="70" y="88" width="172" height="8" rx="3" fill="#4e2f1e"/><path d="M96 72h12q0 9 -6 10v6M98 88h8" stroke="#dff2fd" stroke-width="2.4" fill="none"/>`;
  return s + [100, 154, 208].map((x) => `<path d="M${x} 112v28M${x - 9} 142h18" stroke="#2b2a33" stroke-width="4"/><rect x="${x - 13}" y="106" width="26" height="8" rx="4" fill="#a8323e"/>`).join("");
};
const attic: Draw = (look, id) => {
  let s = walls(look, id, ["#f6ddaf", "#dca96c"], ["#f1ece2", "#f8f5ee"]) + `<polygon points="0,0 118,0 0,116" fill="#a87750"/><polygon points="320,0 202,0 320,116" fill="#a87750"/><path d="M118 0L0 116M202 0L320 116" stroke="#7a5236" stroke-width="8"/><path d="M80 0L0 78M40 0L0 38M240 0L320 78M280 0L320 38" stroke="#96683f" stroke-width="2.4"/>`;
  s += `<circle cx="160" cy="44" r="27" fill="#fff"/><circle cx="160" cy="44" r="22" fill="${look.day ? "#bfe3f7" : "#101a3a"}"/>${look.day ? `<circle cx="167" cy="37" r="6" fill="#ffe48a"/>` : moon(164, 34, 8)}<path d="M160 22v44M138 44h44" stroke="#fff" stroke-width="3"/>`;
  s += bulb(id, 218, look.light, 34) + box(96, y0, 46, 32) + box(104, y0 - 32, 30, 22);
  s += `<rect x="176" y="98" width="70" height="36" rx="4" fill="#8a4c33"/><path d="M176 98q0 -16 14 -16h42q14 0 14 16z" fill="#a05a3d"/><path d="M190 83v51M232 83v51" stroke="#5b3a2a" stroke-width="5"/><rect x="206" y="94" width="11" height="12" rx="2" fill="#f3b65b"/>`;
  return s + (look.someone ? person(158, y0 + 2, 0.95, "#2b2145") : "");
};
const cellar: Draw = (look, id) => {
  let s = walls(look, id, ["#ecc08f", "#c08658"], ["#dccfc4", "#e8ded5"], ["#6d5a50", "#a3958a"]);
  s += `<path d="${many(8, (r) => `M0 ${r * 17}H320` + many(8, (i) => `M${i * 42 + (r % 2) * 21} ${r * 17}v17`))}" stroke="#8a5d48" opacity=".26" stroke-width="1.6" fill="none"/>`;
  s += bulb(id, 160, look.light) + `<path d="M204 56h96M204 92h96M208 40v94M296 40v94" stroke="#7a5236" stroke-width="5"/>` + ["#c93a4c", "#f3b65b", "#7fb8a4", "#8c3f4a", "#e8734f"].map((c, i) => jar(213 + i * 16, 54, c, 16)).join("") + many(3, (i) => bottle(216 + i * 14, 90, "#2f5a48")) + box(258, 90, 32, 20) + box(216, y0, 40, 26);
  s += `<path d="M96 122l-8 14h92l-8 -14z" fill="#5b3a2a"/><ellipse cx="134" cy="96" rx="52" ry="34" fill="#a05f36"/><ellipse cx="134" cy="96" rx="43" ry="27" fill="#c28048"/><path d="M118 72v48M134 69v54M150 72v48" stroke="#8a5230" stroke-width="2"/><ellipse cx="134" cy="96" rx="52" ry="34" fill="none" stroke="#4a3b3a" stroke-width="4"/><path d="M134 104v9h8" stroke="#f3b65b" stroke-width="4" fill="none"/>`;
  return s + (look.someone ? person(194, y0 + 2, 1, "#2b2145") : "");
};
const pantry: Draw = (look, id) => {
  let s = walls(look, id, ["#fae4b9", "#e6bb7f"], ["#eef1ea", "#f7f9f4"]) + `<rect x="70" y="14" width="186" height="120" rx="3" fill="#fff" opacity=".5"/><path d="M66 46h194M66 82h194M66 118h194M72 12v122M254 12v122" stroke="#a87750" stroke-width="5"/>`;
  s += ["#e8734f", "#f3b65b", "#7fb8a4", "#8c3f4a", "#d9c8a4", "#c93a4c"].map((c, i) => jar(80 + i * 17, 43, c)).join("") + box(192, 43, 48, 22);
  s += `<path d="M80 60h46l-5 19h-36z" fill="#c9996b"/><circle cx="92" cy="60" r="7" fill="#c93a4c"/><circle cx="104" cy="58" r="7" fill="#7cae52"/><circle cx="115" cy="60" r="7" fill="#e8734f"/>` + many(5, (i) => bottle(140 + i * 13, 79, ["#2f7d58", "#f3b65b", "#8c3f4a", "#7fb8a4", "#2f7d58"][i])) + jar(212, 79, "#f3b65b", 20) + jar(230, 79, "#b5654a", 20);
  s += box(120, 115, 44, 24) + `<rect x="172" y="92" width="18" height="23" rx="2" fill="#5b6cc9"/><rect x="194" y="96" width="18" height="19" rx="2" fill="#f7d9a0"/><rect x="216" y="90" width="16" height="25" rx="2" fill="#e8734f"/>`;
  return s + bulb(id, 284, look.light, 26) + (look.someone ? person(276, y0 + 2, 1, "#2b2145") : "");
};
const technical: Draw = (look, id) => {
  let s = walls(look, id, ["#f3e4c3", "#dcc08e"], ["#e6ebf0", "#f3f6f9"], ["#6b7280", "#aab3c0"]) + bulb(id, 160, look.light, 12);
  s += `<rect x="68" y="30" width="74" height="84" rx="4" fill="#fff"/><rect x="74" y="36" width="62" height="22" rx="2" fill="#dfe5ec"/><circle cx="92" cy="47" r="7" fill="#fff" stroke="#5b6b88" stroke-width="2"/><path d="M92 47l4 -4" stroke="#c93a4c" stroke-width="2"/><rect x="106" y="42" width="24" height="10" rx="1" fill="#22304f"/><path d="M110 47h12" stroke="#5ed4c4" stroke-width="3" stroke-dasharray="3 1.6"/>` + many(12, (i) => `<rect x="${76 + (i % 6) * 10}" y="${64 + Math.floor(i / 6) * 22}" width="7" height="16" rx="1.4" fill="#33457d"/><rect x="${77.5 + (i % 6) * 10}" y="${66 + Math.floor(i / 6) * 22}" width="4" height="6" rx="1" fill="${i === 8 ? "#ff9150" : "#e8f6f3"}"/>`);
  s += `<path d="M176 30V0M196 30V0M176 116v18M196 116v18" stroke="#c87a4a" stroke-width="6"/><rect x="160" y="26" width="52" height="92" rx="14" fill="#fff"/><path d="M160 44h52M160 100h52" stroke="#dfe5ec" stroke-width="2"/><circle cx="186" cy="66" r="10" fill="#e6ebf0"/><path d="M186 60q7 8 0 13q-7 -5 0 -13z" fill="#e8734f"/>`;
  return s + `<rect x="236" y="40" width="58" height="94" rx="4" fill="#22283c"/>` + many(6, (i) => `<rect x="241" y="${46 + i * 14}" width="48" height="10" rx="2" fill="#333c58"/><circle cx="247" cy="${51 + i * 14}" r="1.9" fill="#5ed4c4"/><circle cx="254" cy="${51 + i * 14}" r="1.9" fill="${i % 2 ? "#f3b65b" : "#5ed4c4"}"/><path d="M264 ${51 + i * 14}h20" stroke="#4a5474" stroke-width="3"/>`) + (look.someone ? person(150, y0 + 2, 1, "#2b2145") : "");
};
const workshop: Draw = (look, id) => {
  let s = walls(look, id, ["#f6e0b2", "#dcae70"], ["#eceee8", "#f7f8f4"], ["#7b6a58", "#bdb1a2"]) + `<rect x="84" y="14" width="160" height="66" rx="3" fill="#d9b98c"/><path d="${many(4, (r) => many(13, (i) => `M${92 + i * 12} ${22 + r * 16}h1.8v1.8h-1.8z`))}" fill="#a3834f"/>`;
  s += `<path d="M106 28v40" stroke="#8a4c33" stroke-width="5" stroke-linecap="round"/><path d="M94 24h24v10h-24z" fill="#5b6b88"/><path d="M134 24h44v9l-44 19z" fill="#c3ccd8"/><path d="M128 22h14v18h-14z" fill="#b5654a"/><path d="M194 30v38" stroke="#5b6b88" stroke-width="6" stroke-linecap="round"/><path d="M186 22q8 12 16 0" stroke="#5b6b88" stroke-width="6" fill="none"/><path d="M214 24v18" stroke="#e8734f" stroke-width="8" stroke-linecap="round"/><path d="M214 42v26" stroke="#8a94a8" stroke-width="3"/><path d="M230 24v16" stroke="#5ed4c4" stroke-width="8" stroke-linecap="round"/><path d="M230 40v26" stroke="#8a94a8" stroke-width="3"/>`;
  s += pendant(id, 272, look.light, 4, 40) + `<rect x="78" y="94" width="178" height="9" rx="2" fill="#a87750"/><path d="M92 103v31M242 103v31M92 120h150" stroke="#8a5d3c" stroke-width="8"/><rect x="176" y="72" width="46" height="22" rx="3" fill="#c93a4c"/><path d="M188 72v-6h22v6" stroke="#8c2430" stroke-width="4" fill="none"/><path d="M176 82h46" stroke="#8c2430" stroke-width="2"/><rect x="104" y="88" width="62" height="6" rx="1" fill="#e0bb8e"/><path d="M96 94v-14h16M96 84h10" stroke="#3b4560" stroke-width="5"/>`;
  return s + (look.someone ? person(152, y0 + 2, 1, "#2b2145") : "");
};
const conservatory: Draw = (look, id) => {
  let s = outdoors(id, look.day) + tree(96, 112, 0.5, look.day) + `<rect y="${B}" width="${W}" height="${H - B}" fill="${look.day ? "#d9c4a8" : "#8a6a52"}"/>`;
  s += `<path d="M0 34L160 4L320 34M0 34H320M40 26V132M80 19V132M120 12V132M160 4V132M200 12V132M240 19V132M280 26V132M0 88H320" stroke="#fff" stroke-width="3.4" fill="none" opacity=".92"/>`;
  s += plant(66, "#c56a43", "#3d8a5c") + `<g transform="translate(274 ${y0}) scale(1.35)"><rect x="-11" y="-18" width="22" height="18" rx="3" fill="#8a4c33"/><path d="M0 -18q-24 -18 -20 -40q14 8 20 34q-4 -30 4 -46q10 14 2 46q8 -24 22 -28q0 22 -22 36z" fill="#2f7d58"/></g>`;
  s += (look.light ? glow(id, 214, 94, 40) : "") + `<path d="M196 112h36M214 112v22M204 134h20" stroke="#7a5236" stroke-width="4"/><rect x="208" y="96" width="12" height="16" rx="3" fill="${look.light ? "#ffe7b3" : "#8b7a86"}"/>`;
  s += `<path d="M118 134q-8 -62 32 -62t32 62z" fill="#c9996b"/><path d="M128 108q0 -28 22 -28t22 28z" fill="#e8d3b0"/><path d="M124 108h52v12h-52z" fill="#f7f0e0"/><path d="M126 120h48v14h-48z" fill="#b08257"/>`;
  return s + (look.someone ? sitter(150, 116) : "");
};
const terrace: Draw = (look, id) => {
  const { day, light } = look;
  let s = outdoors(id, day) + tree(48, 116, 0.7, day) + `<rect y="118" width="${W}" height="${H - 118}" fill="${day ? "#c9996b" : "#4a3c4a"}"/><path d="M0 126H320M0 135H320M0 144H320" stroke="${day ? "#b08257" : "#3c3040"}" stroke-width="2"/>`;
  s += `<path d="M0 84H320M0 118H320${many(17, (i) => `M${i * 20} 84v34`)}" stroke="${day ? "#fff" : "#55638c"}" stroke-width="3"/>`;
  s += `<path d="M0 30Q80 58 160 36T320 24" stroke="${day ? "#5b6b88" : "#8a93ab"}" stroke-width="1.6" fill="none"/>` + ([[30, 39], [74, 45], [118, 43], [162, 36], [206, 29], [250, 26], [294, 26]] as number[][]).map(([x, y]) => (light ? glow(id, x, y + 5, 18) : "") + `<circle cx="${x}" cy="${y + 5}" r="3.6" fill="${light ? "#ffe9a8" : "#b9c3d8"}"/>`).join("");
  s += `<path d="M168 54V138" stroke="#7a5236" stroke-width="4"/><path d="M104 72q64 -44 128 0z" fill="${day ? "#e8734f" : "#8c4a42"}"/><path d="M146 72q4 -24 22 -23q18 -1 22 23z" fill="${day ? "#f7f3ea" : "#a89aa4"}"/><path d="M128 108h80" stroke="#fff" stroke-width="6" stroke-linecap="round"/><path d="M140 110l-6 28M196 110l6 28" stroke="#dfe5ec" stroke-width="4"/>`;
  const chair = (x: number, k: number) => `<path d="M${x} 94v44M${x} 118h${22 * k}v20" stroke="${day ? "#3b4560" : "#1b2138"}" stroke-width="5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`;
  return s + chair(98, 1) + chair(238, -1) + (look.someone ? sitter(112, 120) : "") + plant(280, "#c56a43", day ? "#3d8a5c" : "#21465a");
};
const driveway: Draw = (look, id) => {
  const { day, light } = look;
  let s = outdoors(id, day) + tree(40, 122, 0.8, day) + tree(290, 124, 0.55, day) + `<path d="M0 120h320v30H0z" fill="${day ? "#8cc49a" : "#101c36"}"/><path d="M140 106h44l66 44H76z" fill="${day ? "#c5cad6" : "#333c5c"}"/><path d="M162 110v8M161 124v10M160 140v10" stroke="${day ? "#eef1f6" : "#4d5880"}" stroke-width="3"/>`;
  const hedge = day ? "#4f9a72" : "#1b3350";
  s += `<rect x="20" y="92" width="92" height="28" rx="11" fill="${hedge}"/><rect x="208" y="92" width="100" height="28" rx="11" fill="${hedge}"/>` + [112, 196].map((x) => `<rect x="${x}" y="72" width="16" height="50" rx="2" fill="${day ? "#b5654a" : "#4a3644"}"/><rect x="${x - 3}" y="67" width="22" height="7" rx="2" fill="${day ? "#e6ddd0" : "#6a6378"}"/>${light ? glow(id, x + 8, 58, 36) : ""}<rect x="${x + 3}" y="52" width="10" height="15" rx="3" fill="${light ? "#fff0c9" : "#8a93ab"}"/>`).join("");
  s += `<path d="M240 134V108" stroke="#7a5236" stroke-width="5"/><rect x="228" y="94" width="26" height="17" rx="6" fill="#33457d"/><path d="M250 94v-9h7v5h-7" fill="#ff5468"/>`;
  return s + (look.someone ? person(166, 136, 0.95, day ? "#2b2145" : "#0a1024") : "");
};
const baby: Draw = (look, id) => {
  let s = walls(look, id, ["#fbe3d0", "#f0c3a4"], ["#fdf0ee", "#fff9f7"], ["#a3806c", "#d9c3b0"]) + pane(26, 28, 64, 48, look.day);
  if (look.closed) s += curtain(20, 24, 76, 64, ["#f0a58d", "#e8947a"], 9);
  s += `<path d="M160 0V22M132 22h56M136 22v14M152 22v20M168 22v14M184 22v20" stroke="#8a7a86" stroke-width="1.8"/><circle cx="136" cy="40" r="5" fill="#f3b65b"/><path d="M152 42l2.4 5 5.4 .6 -4 3.8 1 5.4 -4.8 -2.6 -4.8 2.6 1 -5.4 -4 -3.8 5.4 -.6z" fill="#5ed4c4"/><circle cx="168" cy="40" r="5" fill="#9c8cff"/><path d="M184 46a6 6 0 1 0 5 8a5 5 0 0 1 -5 -8z" fill="#ff9150"/>`;
  s += rug(160, 92, "#9fd0c8") + `<path d="M112 120q48 -16 96 0v8h-96z" fill="#cfe0f5"/><ellipse cx="132" cy="114" rx="13" ry="6" fill="#fff"/><path d="M110 74v60M210 74v60M110 84h100M110 126h100${many(9, (i) => `M${120 + i * 10} 84v42`)}" stroke="#fff" stroke-width="4" stroke-linecap="round"/><circle cx="110" cy="72" r="4" fill="#f3b65b"/><circle cx="210" cy="72" r="4" fill="#f3b65b"/>`;
  s += `<rect x="236" y="90" width="62" height="44" rx="3" fill="#fff"/><path d="M236 112h62" stroke="#ecd9cf" stroke-width="2.4"/><circle cx="267" cy="101" r="2.4" fill="#f0a58d"/><circle cx="267" cy="123" r="2.4" fill="#f0a58d"/><g fill="#c9996b"><circle cx="252" cy="78" r="9"/><circle cx="245" cy="70" r="3.6"/><circle cx="259" cy="70" r="3.6"/><ellipse cx="252" cy="89" rx="8" ry="5"/></g>` + (look.light ? glow(id, 282, 72, 36) : "") + `<path d="M282 90v-10" stroke="#8a7a86" stroke-width="2.4"/><path d="M271 80l5 -15h12l5 15z" fill="${look.light ? "#ffe7b3" : "#d9c8d2"}"/>`;
  return s + (look.someone ? person(224, y0 + 2, 1, "#2b2145") : "");
};
const calm: Draw = (look, id) => {
  let s = walls(look, id, ["#f6e4c2", "#e2c295"], ["#e9f1ea", "#f6faf6"], ["#9a7a5c", "#d6c3a9"]) + `<circle cx="160" cy="62" r="46" fill="${look.light ? "#fff3d6" : "#fff"}" opacity=".75"/><circle cx="160" cy="62" r="46" fill="none" stroke="#c9996b" stroke-width="3"/>` + (look.light ? glow(id, 160, 62, 74) : "");
  s += `<rect x="92" y="132" width="136" height="8" rx="4" fill="#2f7d78"/><g fill="#8b8592"><ellipse cx="72" cy="130" rx="15" ry="6"/><ellipse cx="72" cy="120" rx="11" ry="5"/><ellipse cx="72" cy="112" rx="7" ry="4"/></g>`;
  s += [246, 260, 274].map((x, i) => `<rect x="${x - 5}" y="${[112, 102, 116][i]}" width="10" height="${[22, 32, 18][i]}" rx="2" fill="#f7f0e0"/>` + flame(x, [111, 101, 115][i], look.light)).join("");
  s += `<path d="M298 134V58M306 134V74" stroke="#7cae52" stroke-width="4"/><path d="M298 66q14 -10 18 -4q-6 8 -18 4zM298 82q-16 -10 -20 -4q8 9 20 4zM306 92q12 -10 14 -4q-4 7 -14 4zM298 104q-14 -9 -18 -3q8 8 18 3z" fill="#5c9a4a"/>`;
  return s + (look.someone ? `<g data-someone fill="#2b2145"><circle cx="160" cy="80" r="9"/><path d="M150 92q10 -5 20 0l3 28h-26z"/><path d="M122 130q10 -14 38 -12q28 -2 38 12q-38 6 -76 0z"/></g>` : `<ellipse cx="160" cy="127" rx="28" ry="8" fill="#e8734f"/><ellipse cx="160" cy="124" rx="28" ry="7" fill="#f08a66"/>`);
};
const pets: Draw = (look, id) => {
  let s = walls(look, id, ["#f8e2b8", "#e6b978"], ["#e8f1f0", "#f6faf9"]) + pane(28, 28, 66, 48, look.day);
  if (look.closed) s += curtain(22, 24, 78, 64, ["#7fb8a4", "#6fa893"], 9);
  s += pendant(id, 158, look.light, 2, 60) + rug(160, 100, "#b2584f") + `<g fill="#8a5d48"><ellipse cx="200" cy="44" rx="7" ry="6"/><circle cx="190" cy="36" r="3.2"/><circle cx="197" cy="31" r="3.2"/><circle cx="204" cy="31" r="3.2"/><circle cx="210" cy="36" r="3.2"/></g>`;
  s += `<path d="M104 112q52 -14 104 0l-7 24q-45 6 -90 0z" fill="#a87750"/><path d="M110 112q46 -12 92 0q-46 12 -92 0z" fill="#e8d3b0"/><path d="M122 112q4 -26 38 -24q30 2 32 22q-30 10 -70 2z" fill="#c98f5a"/><circle cx="128" cy="100" r="13" fill="#c98f5a"/><path d="M118 92q-8 4 -6 16q8 0 10 -10zM134 90q8 2 8 12q-6 0 -9 -7z" fill="#8a5a32"/><circle cx="119" cy="104" r="2.6" fill="#3a241a"/><path d="M124 99q3 2 5 0" stroke="#3a241a" stroke-width="1.8" fill="none"/><path d="M104 116q52 14 104 0l-5 20q-47 6 -94 0z" fill="#b5834f"/>`;
  s += `<path d="M262 134V48" stroke="#d9c8a4" stroke-width="11"/><rect x="234" y="126" width="58" height="8" rx="3" fill="#8a5d48"/><rect x="236" y="44" width="52" height="8" rx="4" fill="#8a5d48"/><rect x="246" y="88" width="50" height="8" rx="4" fill="#8a5d48"/><path d="M246 44q-2 -18 14 -18q18 0 18 18z" fill="#4a4658"/><circle cx="250" cy="28" r="9" fill="#4a4658"/><path d="M242 24l1 -10 7 5zM258 24l-1 -10 -7 5z" fill="#4a4658"/><path d="M278 44q8 2 6 14" stroke="#4a4658" stroke-width="4" fill="none" stroke-linecap="round"/>`;
  return s + `<path d="M216 134l4 -11h20l4 11z" fill="#5b6cc9"/>` + (look.someone ? person(228, y0 + 2, 1, "#2b2145") : "");
};
const practice: Draw = (look, id) => {
  let s = walls(look, id, ["#f8ecd2", "#e8cfa4"], ["#e6f3f1", "#f5fbfa"], ["#8a7566", "#c9bdb0"]) + pane(26, 28, 62, 48, look.day);
  if (look.closed) s += curtain(20, 24, 74, 64, ["#8fc7bd", "#80b9af"], 9);
  s += picture(150, 28) + `<rect x="206" y="28" width="26" height="32" rx="2" fill="#fff"/><path d="M211 36h16M211 42h16M211 48h10" stroke="#b9c3cf" stroke-width="2"/>`;
  s += `<rect x="98" y="88" width="124" height="15" rx="7" fill="#2f8f88"/><rect x="100" y="78" width="30" height="14" rx="7" fill="#fff"/><path d="M98 101h124" stroke="#256660" stroke-width="3"/><path d="M116 104l-8 30M204 104l8 30M116 104l88 24M204 104l-88 24" stroke="#8a5d48" stroke-width="4"/>`;
  s += standing(id, 244, look.light) + `<path d="M264 96h38M264 116h38M268 88v42M298 88v42" stroke="#b9c3cf" stroke-width="4"/><rect x="270" y="80" width="9" height="15" rx="2" fill="#5ed4c4"/><rect x="282" y="84" width="9" height="11" rx="2" fill="#f3b65b"/><rect x="270" y="104" width="24" height="11" rx="3" fill="#fff"/>`;
  return s + (look.someone ? person(172, y0 + 2, 1, "#2b2145") : "");
};
/** A room for two, kept discreet: velvet, candles and a mask, and never anybody in it. */
const velvet: Draw = (look, id) => {
  let s = sky(id, look.light ? "#8c2740" : "#571a2b", look.light ? "#551526" : "#38111d") + `<rect y="${B}" width="${W}" height="${H - B}" fill="#240b13"/>`;
  s += `<g fill="none" stroke="#c9996b" stroke-width="1.6" opacity=".55"><rect x="92" y="14" width="56" height="78" rx="2"/><rect x="172" y="14" width="56" height="78" rx="2"/></g>`;
  for (const x of [0, 282]) s += many(6, (i) => `<rect x="${n(x + i * 6.4)}" y="0" width="6.6" height="134" fill="${i % 2 ? "#a02a44" : "#7d1c33"}"/>`);
  s += `<path d="M36 70h-36M284 70h36" stroke="#e0b46a" stroke-width="4"/><g transform="translate(160 46)"><path d="M-30 -8q14 -10 30 2q16 -12 30 -2q0 22 -18 22q-8 0 -12 -8q-4 8 -12 8q-18 0 -18 -22z" fill="#e0b46a"/><path d="M-20 0q8 -5 13 2q-7 6 -13 -2zM20 0q-8 -5 -13 2q7 6 13 -2z" fill="#240b13"/><path d="M24 -10q8 -14 20 -14q-4 14 -14 18z" fill="#c9415d"/></g>`;
  s += rug(160, 100, "#7d1c33") + `<path d="M96 120q-8 -46 8 -52q12 -4 14 14q2 18 22 18h76q12 0 12 12v8z" fill="#2b1620"/><path d="M104 72q10 0 10 14q2 18 26 20h78" stroke="#57303f" stroke-width="3" fill="none"/><rect x="92" y="116" width="140" height="10" rx="5" fill="#1b0d14"/><path d="M104 126v9M220 126v9" stroke="#e0b46a" stroke-width="5" stroke-linecap="round"/><rect x="130" y="92" width="26" height="13" rx="5" fill="#c9415d"/>`;
  s += (look.light ? glow(id, 254, 74, 46) : "") + `<path d="M254 134V92M240 96q0 14 14 14q14 0 14 -14M244 134h20" stroke="#e0b46a" stroke-width="3.4" fill="none"/>` + [240, 254, 268].map((x, i) => `<rect x="${x - 3}" y="${i === 1 ? 76 : 80}" width="6" height="16" rx="1" fill="#f7f0e0"/>` + flame(x, i === 1 ? 75 : 79, look.light)).join("");
  return s;
};

export const SPECIAL: Record<string, Draw> = {
  music, tv, cinema, library, dressing, hobby, gym, wellness, pool, games, bar, attic, cellar, pantry, technical, workshop, conservatory, terrace, driveway, baby, calm, pets, practice, velvet,
};
/** Outdoors, or dark by itself: no blue of the night over it. */
export const ANY_TIME: Draw[] = [terrace, driveway];
