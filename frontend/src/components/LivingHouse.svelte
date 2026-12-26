<script lang="ts">
  // The living house (E11.54): the drawing of the house as it is now – the sky, the sun or the
  // moon, the weather, lit windows, and the energy it has. Only to look at: the words beside it
  // say the same, so a screen reader gets one short sentence or nothing.
  import {
    CLOUD, CLOUDS, cloudStrength, extentOf, Falling, flowsOf, frontSvg, GABLE, GROUND, houseSvg, LEFT, mix, moonPath, numbersOf, SIZE, STARS, windowAt, type Scene,
  } from "../lib/livinghouse";
  import type { T } from "../lib/ui";

  interface Props {
    scene: Scene;
    // The part of the scene that shows: from this height to that, as wide as the place is, and
    // always with the whole house and everything it has. `at`: how far to the right the middle of
    // the house is, beside words; without it, it is in the middle. `covered`: how much of the
    // place, at the bottom, something lies over. `wide` and `least`: at most and at least so wide.
    fit: { top: number; bottom: number; at?: number; covered?: number; wide?: number; least?: number };
    vesta: string; // her colour now, in the round window
    t?: T; // for the small numbers: how the reader writes them
    numbers?: number; // how large the small numbers are; 0: none
    label?: string; // for a screen reader; without it the drawing is only decoration
    moving?: boolean; // false: nothing moves (the screen is dark)
    did?: { window: string; at: string } | null; // what Vesta just switched: her light goes there
    from?: HTMLElement | null; // where Vesta is on the screen; else her window in the house
  }
  let { scene, fit, vesta, t, numbers = 0, label, moving = true, did = null, from = null }: Props = $props();

  const uid = $props.id();
  const id = `${uid}-`;
  const pal = $derived(scene.palette);
  const l = $derived(scene.daylight);
  const snow = $derived(scene.weather.snow > 0);
  const snowy = (colour: string, much: number) => (snow ? mix(colour, mix("#32426f", "#f3f8fd", l), much) : colour);
  const house = $derived(houseSvg(scene, id));
  const front = $derived(frontSvg(scene, id));
  const flows = $derived(flowsOf(scene));
  const pills = $derived(numbers && t ? numbersOf(scene, t) : []);
  const gold = $derived(mix("#ffd65c", "#f0a51c", l * 0.8));
  const haze = $derived(scene.weather.fog ? 0.35 + 0.6 * l : snow ? 0.12 : 0);

  let el: HTMLElement | undefined = $state();
  let canvas: HTMLCanvasElement | undefined = $state();
  let top: SVGSVGElement | undefined = $state();
  let width = $state(0);
  let height = $state(0);
  let seen = $state(true);
  const HOUSE = 915; // the middle of the house in the scene, and the top of its roof
  const ROOF = 295;
  const lower = $derived(Math.max(0, fit.top - 100)); // the clouds, where little sky shows above the house
  const view = $derived.by(() => {
    const [first, last] = extentOf(scene);
    const [across, high, covered] = [width || 1280, height || 800, fit.covered ?? 0];
    // How much of the scene goes in one pixel. Beside words the house has a little over half.
    const enough = (fit.bottom - fit.top) / Math.max(1, high - covered);
    const least = Math.max(fit.least ?? 0, fit.at ? (last + 30 - first) / 0.54 : last - first + 40);
    const scale = Math.max(Math.min(enough, (fit.wide ?? Infinity) / across), least / across);
    const [w, h, low] = [across * scale, high * scale, fit.bottom + covered * scale];
    const left = fit.at ? Math.max(last + 30 - w, HOUSE - w * fit.at) : (first + last - w) / 2;
    let top = h < low - fit.top ? (fit.top + low - h) / 2 : low - h;
    // A house that takes more room than the screen is wide: smaller, its roof where it was, so the
    // words above it and the buttons below it stay clear of it.
    if (scale > enough && !fit.at && !covered) top = ROOF - ((ROOF - fit.top) / (fit.bottom - fit.top)) * h;
    return [left, top, w, h].map((v) => Math.round(v)).join(" ");
  });

  $effect(() => {
    if (!el || typeof IntersectionObserver === "undefined") return;
    const watch = new IntersectionObserver((found) => (seen = found[found.length - 1].isIntersecting));
    watch.observe(el);
    return () => watch.disconnect();
  });

  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const falling = new Falling();
  $effect(() => {
    const c = canvas?.getContext("2d");
    const weather = scene.weather;
    const [w, h] = [width, height];
    if (!canvas || !c || !w || !h) return;
    canvas.width = w;
    canvas.height = h;
    if (!weather.rain && !weather.snow) return;
    falling.draw(c, w, h, weather, 0, 0);
    if (!moving || !seen || still()) return;
    let frame = 0;
    let last = 0;
    const step = (ms: number) => {
      frame = requestAnimationFrame(step);
      if (ms - last < 32) return; // thirty pictures a second is enough for rain
      falling.draw(c, w, h, weather, Math.min(0.06, (ms - last) / 1000), ms / 1000);
      last = ms;
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  });

  // Vesta switches something: a small light goes from her to that window, once.
  let spark = $state<{ path: string; x: number; y: number } | null>(null);
  let shown: string | null = null;
  let first = true;
  $effect(() => {
    const now = did;
    if (first) {
      first = false;
      shown = now?.at ?? null; // what happened before this screen opened stays still
      return;
    }
    if (!now || now.at === shown) return;
    shown = now.at;
    if (!moving || !top || still()) return;
    let start: [number, number] = [...GABLE];
    const matrix = top.getScreenCTM();
    if (from && matrix) {
      const r = from.getBoundingClientRect();
      const p = new DOMPoint(r.left + r.width / 2, r.top + r.height / 2).matrixTransform(matrix.inverse());
      start = [p.x, p.y];
    }
    const end = windowAt(now.window);
    const d = `M${start[0]} ${start[1]}Q${(start[0] + end[0]) / 2} ${Math.min(start[1], end[1]) - 90} ${end[0]} ${end[1]}`;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
    line.setAttribute("d", d);
    const length = line.getTotalLength();
    let frame = 0;
    let begin = 0;
    const step = (ms: number) => {
      begin ||= ms;
      const f = Math.min(1, (ms - begin) / 1600);
      const p = line.getPointAtLength(length * f * f * (3 - 2 * f));
      spark = f < 1 ? { path: d, x: p.x, y: p.y } : null;
      if (f < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(frame); spark = null; };
  });
</script>

<div class="world" class:moving bind:this={el} bind:clientWidth={width} bind:clientHeight={height} style:--vesta={vesta}
  role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : "true"}>
  <svg viewBox={view} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs>
      <linearGradient id="{id}sky" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="640"><stop stop-color={scene.sky[0]} /><stop offset=".52" stop-color={scene.sky[1]} /><stop offset="1" stop-color={scene.sky[2]} /></linearGradient>
      <radialGradient id="{id}sun"><stop stop-color="#fff6d8" stop-opacity=".95" /><stop offset=".3" stop-color="#ffd98a" stop-opacity=".45" /><stop offset="1" stop-color="#ffb066" stop-opacity="0" /></radialGradient>
    </defs>
    <rect x="-3000" y="-1500" width="8000" height="2800" fill="url(#{id}sky)" />
    <g fill="#e6edff" opacity={scene.height < -3 ? Math.min(1, (-3 - scene.height) / 9) * (1 - scene.weather.cloud) : 0}>
      {#each STARS as [x, y, r, o], i (i)}<circle cx={x} cy={y} {r} opacity={o} />{/each}
    </g>
    {#if scene.sun.on}
      <path d={scene.arc} fill="none" stroke="#fff" stroke-width="3" stroke-dasharray="0 13" stroke-linecap="round" opacity={0.42 * scene.sun.strength} />
      <g data-sun transform="translate({scene.sun.x} {scene.sun.y})" opacity={scene.sun.strength}><circle r="170" fill="url(#{id}sun)" /><circle r="38" fill={scene.sun.colour} /></g>
    {:else if scene.moon.strength > 0}
      <g data-moon transform="translate({scene.moon.x} {scene.moon.y})" opacity={scene.moon.strength}>
        <circle r="92" fill="url(#{id}sun)" opacity=".28" /><circle r="34" fill="#f6efd9" opacity=".1" /><path d={moonPath(scene.moon.phase)} fill="#f6efd9" transform="rotate(-18)" />
      </g>
    {/if}
  </svg>
  {#each [0, 1] as layer (layer)}
    <svg class="clouds" class:slow={layer} viewBox={view} preserveAspectRatio="xMidYMid slice" fill={scene.cloudColour} aria-hidden="true">
      {#each CLOUDS as [x, y, k, at], i (i)}
        {#if i % 2 === layer}<path d={CLOUD} transform="translate({x} {y + lower}) scale({k})" opacity={cloudStrength(scene, at)} />{/if}
      {/each}
    </svg>
  {/each}
  <svg bind:this={top} viewBox={view} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs>
      <linearGradient id="{id}lit" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#ffe9b8" /><stop offset="1" stop-color="#ffc163" /></linearGradient>
      <linearGradient id="{id}soft" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#d99a5a" /><stop offset="1" stop-color="#b8733f" /></linearGradient>
      <radialGradient id="{id}warm"><stop stop-color="#ffd98a" stop-opacity=".95" /><stop offset=".45" stop-color="#ffb84d" stop-opacity=".35" /><stop offset="1" stop-color="#ffb84d" stop-opacity="0" /></radialGradient>
      <linearGradient id="{id}fog" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#e8eef2" stop-opacity="0" /><stop offset=".6" stop-color="#e8eef2" stop-opacity=".85" /><stop offset="1" stop-color="#e8eef2" stop-opacity=".5" /></linearGradient>
    </defs>
    <path d="M-3000 560H-900C-600 600 -500 600 -300 548S250 516 520 560S950 612 1250 606S1700 560 2000 570H5000V1300H-3000z" fill={snowy(mix(pal.field, scene.sky[2], 0.58), 0.6)} />
    <path d="M-3000 610H-600C0 566 400 606 800 624S1400 618 2000 596H5000V1300H-3000z" fill={snowy(mix(pal.field, scene.sky[2], 0.26), 0.8)} />
    <path d="M-3000 650H-400q440 -26 900 -12t760 -4t740 6H5000V1300H-3000z" fill={snowy(pal.grass, 0.96)} />
    {#if scene.windows.garage || scene.energy.charger}<path d={scene.windows.garage ? "M1122 640H1244L1450 1100H930z" : "M1000 640H1126L1300 1100H900z"} fill={snowy(mix(pal.path, pal.roof2, 0.22), 0.72)} />{/if}
    <path d="M906 640h39q-2 60 -60 110t-96 130l-70 220h-130l76 -220q30 -90 120 -140t121 -100z" fill={snowy(pal.path, 0.55)} />
    <polygon points={scene.shadow.points} opacity={scene.shadow.strength} />
    {#if scene.weather.rain > 0}
      <g fill={mix(scene.sky[2], "#dcebf7", 0.4 * l)} opacity=".6">
        {#each [[690, 700, 60], [840, 772, 80], [1180, 790, 70], [560, 690, 44], [300, 740, 90]] as [x, y, w] (x)}<ellipse cx={x} cy={y} rx={w} ry={w * 0.13} />{/each}
      </g>
    {/if}
    <!-- Only numbers and colours from lib/livinghouse, never a text from the house. -->
    <g data-house transform="translate({LEFT} {GROUND - 240 * SIZE}) scale({SIZE})">{@html house}</g>
    <g>{@html front}</g>
    <g class="flows" fill="none" stroke-width="6" stroke-linecap="round" stroke-dasharray="0 15">
      {#each flows as flow (flow.path)}<path data-flow={flow.from} d={flow.path} stroke={flow.from === "sun" ? gold : "#5ed4c4"} />{/each}
    </g>
    {#if haze}
      <g opacity={haze}><rect x="-3000" y="330" width="8000" height="970" fill="url(#{id}fog)" /><g fill="#fff" opacity=".4"><ellipse cx="500" cy="560" rx="420" ry="36" /><ellipse cx="1050" cy="610" rx="460" ry="40" /><ellipse cx="780" cy="690" rx="520" ry="44" /></g></g>
    {/if}
    {#each pills as pill (pill.x)}
      {@const w = pill.text.length * 11.4 + 34}
      <g data-number transform="translate({pill.x} {pill.y}) scale({numbers}) translate({-w / 2} 0)">
        <rect width={w} height="40" rx="20" fill="#0a1226" fill-opacity=".84" /><text x={w / 2} y="27" text-anchor="middle" font-weight="600" font-size="21" fill="#fff">{pill.text}</text>
      </g>
    {/each}
    {#if spark}
      <path d={spark.path} fill="none" stroke={vesta} stroke-width="3" stroke-dasharray="0 12" stroke-linecap="round" opacity=".75" />
      <circle cx={spark.x} cy={spark.y} r="24" fill={vesta} opacity=".35" /><circle data-spark cx={spark.x} cy={spark.y} r="10" fill="#fff" />
    {/if}
    {#if scene.weather.storm}
      <g class="storm"><path d="M1120 130l-46 130h40l-34 120 92 -152h-44l40 -98z" fill="#fff8dc" /><rect x="-3000" y="-1500" width="8000" height="2800" fill="#eef3ff" opacity=".28" /></g>
    {/if}
  </svg>
  <canvas bind:this={canvas}></canvas>
</div>

<style>
  .world { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
  svg, canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  text { font-family: var(--font-body); }
  .storm { opacity: 0; }
  /* The clouds drift as a whole layer, so a wall tablet draws them once. */
  .moving .clouds { animation: drift 70s ease-in-out infinite alternate; will-change: transform; }
  .moving .clouds.slow { animation-duration: 110s; animation-direction: alternate-reverse; }
  .moving .flows path { animation: flow 1s steps(12) infinite; }
  .moving .storm { animation: storm 17s linear infinite; }
  .clouds { left: -4%; width: 108%; }
  @keyframes drift { from { transform: translateX(-3.4%); } to { transform: translateX(3.4%); } }
  @keyframes flow { to { stroke-dashoffset: -15; } }
  /* One flash now and then, far below three a second (WCAG 2.3.1). */
  @keyframes storm { 0%, 60% { opacity: 0; } 60.4% { opacity: 1; } 63% { opacity: 0; } 100% { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .moving .clouds, .moving .flows path, .moving .storm { animation: none; } }
</style>
