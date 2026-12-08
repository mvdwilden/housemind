<script lang="ts">
  // The example of the wall tablet (E11.56), in the demo house and on HouseMind's web page: the
  // real wall tablet in a frame, and beside it the time, the weather, what the house has and
  // what Vesta does. Only a picture: nothing is sent and no house changes.
  import { untrack } from "svelte";
  import DeviceIcon from "./DeviceIcon.svelte";
  import Tablet from "../views/Tablet.svelte";
  import { dateOf, dayColours, HAS, HAS_ICONS, lampsSentence, livingHouseAt, questionOf, roomName, SKIES, SKY_ICONS, snapshotAt, START, type ShowHouse } from "../lib/show";
  import type { LivingHouseView } from "../lib/types";
  import type { T } from "../lib/ui";

  // note: one more sentence under the explanation.
  let { t, language, name = "Vesta", note }: { t: T; language: string; name?: string; note?: string } = $props();

  let house = $state<ShowHouse>({ ...START, has: { ...START.has } });
  let orb = $state<string | null>(null);
  let said = $state<string | null>(null);
  let listening = $state(false);
  let speaking = $state(false);
  let asks = $state(false);
  let did = $state<LivingHouseView["did"]>(null);
  let playing = $state(false);

  const view = $derived(livingHouseAt(house, t));
  const question = $derived(asks ? questionOf(view, t) : null);
  const snap = $derived(snapshotAt(house, t, language, { orb, question, did }));
  const at = $derived(dateOf(house));
  const clock = $derived(at.toLocaleTimeString(language, { hour: "2-digit", minute: "2-digit" }));

  // What Vesta does goes in steps, one after the other; the next thing stops the one before.
  let timer: ReturnType<typeof setTimeout> | undefined;
  type Step = { orb?: string; said?: string | null; listening?: boolean; speaking?: boolean; for: number; do?: () => void };
  function quiet() {
    clearTimeout(timer);
    orb = null;
    said = null;
    listening = speaking = false;
  }
  function run(steps: Step[]) {
    quiet();
    const [now, ...rest] = steps;
    if (!now) return;
    orb = now.orb ?? null;
    said = now.said ?? null;
    listening = now.listening ?? false;
    speaking = now.speaking ?? false;
    now.do?.();
    timer = setTimeout(() => run(rest), now.for);
  }
  /** A small light goes from her to that window; when it is there, it happens. */
  function goes(window: string, then: () => void): Step[] {
    return [{ orb: "thinking", for: 1650, do: () => (did = { window, at: String(Date.now()) }) }, { for: 0, do: then }];
  }
  function ask() {
    asks = false;
    run([
      { listening: true, said: t("show.asked"), for: 2600 },
      { orb: "thinking", said: t("show.looking"), for: 1500 },
      { speaking: true, said: lampsSentence(view, t), for: 5200 },
    ]);
  }
  function lamp() {
    asks = false;
    const on = !view.windows.kitchen.light;
    run([...goes("kitchen", () => (house.lamps = { ...house.lamps, kitchen: on ? 2 : 0 })), { said: t(on ? "show.lamp_on" : "show.lamp_off"), for: 5200 }]);
  }
  function wants() {
    quiet();
    asks = true;
  }
  function answer(_id: number, how: string) {
    const close = !view.windows.living.closed;
    asks = false;
    if (how === "do" || how === "from_now") {
      run([...goes("living", () => (house.curtains = close)), { said: t(how === "do" ? (close ? "show.closed" : "show.opened") : "show.from_now"), for: 5200 }]);
    } else run([{ said: t(how === "never" ? "show.never" : "show.not_now"), for: 3800 }]);
  }
  function send(message: Record<string, unknown>) {
    if (message.type === "orb_tap") ask();
    else if (message.type === "scene") {
      const dim = message.id === "movie";
      asks = false;
      const what = t("scenes.said.done", { name: t(`scenes.name.${message.id}`), area: roomName("living", t) });
      run([...goes("living", () => { house.lamps = { ...house.lamps, living: dim ? 1 : 2 }; if (dim) house.curtains = true; }), { said: what, for: 4600 }]);
    }
  }

  // The time: another hour puts the lamps and the curtains back to what that hour has.
  function setTime(minutes: number) {
    if (house.curtains !== null) house.curtains = null;
    if (Object.keys(house.lamps).length) house.lamps = {};
    house.minutes = minutes;
  }
  $effect(() => {
    if (!playing) return;
    untrack(() => { quiet(); asks = false; });
    let frame = 0;
    let last = 0;
    const step = (ms: number) => {
      frame = requestAnimationFrame(step);
      last ||= ms;
      if (ms - last < 60) return; // a whole day in three quarters of a minute
      setTime((house.minutes + Math.min(8, ((ms - last) / 1000) * 30)) % 1440);
      last = ms;
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  });
  $effect(() => () => clearTimeout(timer));

  // The frame: the tablet is laid out as on a real one, and made smaller to fit. On a phone it
  // stands upright.
  let room = $state(900);
  const box = $derived(room < 480 ? [540, 810] : [1180, 740]);
  let screen: HTMLElement | undefined = $state();
  let full = $state(false);
  const canFull = typeof document !== "undefined" && document.fullscreenEnabled;
  function toggleFull() {
    if (full) void document.exitFullscreen();
    else void screen?.requestFullscreen().catch(() => undefined);
  }
</script>

<svelte:document onfullscreenchange={() => (full = Boolean(screen) && document.fullscreenElement === screen)} />

<div class="show"><div class="grid">
  <section class="stage" aria-label={t("show.frame")}>
    <div class="frame">
      <div class="screen" bind:this={screen} bind:clientWidth={room} style:aspect-ratio="{box[0]} / {box[1]}">
        <div class="glass" class:full style:width="{box[0]}px" style:height="{box[1]}px" style:transform="scale({room / box[0]})">
          <Tablet {snap} {t} {said} {send} {speaking} {listening} {at} framed {full} onfull={canFull ? toggleFull : undefined}
            onpause={() => { asks = false; run([{ orb: "paused", said: t("show.paused"), for: 4200 }]); }} onanswer={answer} onexit={() => undefined} />
        </div>
      </div>
    </div>
  </section>

  <div class="panel">
    <p class="intro">{t("show.intro")}{note ? ` ${note}` : ""}</p>
    <div class="group" role="group" aria-labelledby="show-time">
      <h3 id="show-time">{t("show.time")} <span class="clock">{clock}</span></h3>
      <input type="range" min="0" max="1435" step="5" value={Math.round(house.minutes / 5) * 5} aria-labelledby="show-time" aria-valuetext={clock} style:background={dayColours(house.sky)}
        oninput={(e) => { playing = false; setTime(Number(e.currentTarget.value)); }} />
      <button class="chip play" aria-pressed={playing} onclick={() => (playing = !playing)}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d={playing ? "M7 5h4v14H7zM13 5h4v14h-4z" : "M8 5l11 7-11 7z"} /></svg>
        {playing ? t("show.stop") : t("show.play")}
      </button>
    </div>
    <div class="group" role="group" aria-labelledby="show-weather">
      <h3 id="show-weather">{t("show.weather")}</h3>
      <div class="chips">
        {#each SKIES as sky (sky)}
          <button class="chip" aria-pressed={house.sky === sky} onclick={() => (house.sky = sky)}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={SKY_ICONS[sky]} /></svg>
            {t(`show.sky.${sky}`)}
          </button>
        {/each}
      </div>
    </div>
    <div class="group" role="group" aria-labelledby="show-has">
      <h3 id="show-has">{t("show.has")}</h3>
      <div class="chips">
        {#each HAS as part (part)}
          <button class="chip" aria-pressed={house.has[part]} onclick={() => (house.has[part] = !house.has[part])}><DeviceIcon name={HAS_ICONS[part] ?? part} /> {t(`show.part.${part}`)}</button>
        {/each}
      </div>
    </div>
    <div class="group" role="group" aria-labelledby="show-vesta">
      <h3 id="show-vesta">{t("show.vesta", { name })}</h3>
      <div class="chips">
        <button class="chip" onclick={() => { playing = false; ask(); }}>{t("show.ask")}</button>
        <button class="chip" onclick={() => { playing = false; lamp(); }}>{t("show.lamp")}</button>
        <button class="chip" onclick={() => { playing = false; wants(); }}>{t("show.question")}</button>
      </div>
    </div>
  </div>
</div></div>

<style>
  .show { container: show / inline-size; }
  .grid { display: grid; gap: 20px; align-items: start; }
  .stage { display: grid; justify-items: center; min-width: 0; }
  /* As wide as there is room for, and never so high that the buttons go out of sight. */
  .frame { width: min(100%, (100vh - 130px) * 1.56); box-sizing: border-box; padding: 12px; border-radius: 30px; background: #05070d; box-shadow: 0 0 0 1.5px #2b3450, 0 24px 60px rgba(0, 0, 0, 0.35); }
  .screen { position: relative; overflow: hidden; border-radius: 19px; background: #070c1c; }
  .glass { position: absolute; left: 0; top: 0; transform-origin: 0 0; }
  .glass.full { width: 100% !important; height: 100% !important; transform: none !important; }
  .panel { display: grid; gap: 16px; }
  .intro { margin: 0; color: var(--muted); text-wrap: pretty; }
  .group { display: grid; gap: 10px; justify-items: start; min-width: 0; }
  h3 { margin: 0; width: 100%; font-family: var(--font-display); font-size: calc(16px * var(--text-scale)); font-weight: 600; display: flex; justify-content: space-between; gap: 12px; }
  .clock { font-variant-numeric: tabular-nums; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px 7px; }
  .chip { min-height: 44px; padding: 0 13px; border-radius: 22px; border: 1px solid var(--edge); background: var(--surface); color: var(--text); font-size: calc(15px * var(--text-scale)); font-weight: 500; display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
  .chip[aria-pressed="true"] { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
  input[type="range"] { appearance: none; -webkit-appearance: none; width: 100%; height: 30px; margin: 0; border-radius: 15px; border: 1px solid var(--edge); cursor: pointer; }
  input[type="range"]::-webkit-slider-thumb { -webkit-appearance: none; width: 32px; height: 32px; border-radius: 16px; background: #fff; border: 3px solid #0a0e19; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.4); }
  input[type="range"]::-moz-range-thumb { width: 26px; height: 26px; border-radius: 16px; background: #fff; border: 3px solid #0a0e19; }
  /* Beside the tablet when there is room: you see the house while you change something. */
  @container show (min-width: 980px) {
    .grid { grid-template-columns: minmax(0, 1fr) 350px; gap: 28px; }
  }
  @container show (min-width: 620px) and (max-width: 979px) {
    .panel { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 22px 28px; align-items: start; }
    .intro { grid-column: 1 / -1; }
    .frame { width: min(100%, max(520px, (100vh - 260px) * 1.56)); }
  }
  /* On a phone the tablet stays in sight while you go through the buttons below it. */
  @container show (max-width: 619px) {
    .stage { position: sticky; top: 0; z-index: 2; margin: 0 -20px; padding: 4px 20px 12px; background: var(--show-ground, var(--surface)); }
    .frame { width: min(100%, (100vh - 330px) * 0.66); min-width: min(100%, 220px); padding: 8px; border-radius: 24px; }
    .screen { border-radius: 17px; }
  }
</style>
