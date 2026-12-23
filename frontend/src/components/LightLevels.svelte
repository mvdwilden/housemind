<script lang="ts">
  // Standen voor lampen (E5.8, E5.11, E5.12, E5.13, E5.14, E5.17, E5.25, B-413): per stand a brightness that feels like it on
  // this lamp, and a colour as far as the lamp can; Proef on the lamp itself. While this window
  // is open HouseMind keeps off the lamp and a Proef stays on it; Klaar or closing the window
  // puts it back as it was (E5.17). A lamp that only goes on and off has one choice, at Gedimd.
  // At the top one switch (16-12-2026): standen on, and what is set here goes before what
  // HouseMind learned; off, HouseMind goes by what it learned and keeps this for later. Then
  // what HouseMind does with the lamp – by its standen, Altijd aan or Altijd uit (E5.31). All
  // buttons but Proef sit at the bottom; Bewaren says only "Bewaard." at the top (E11.25).
  import DeviceIcon from "./DeviceIcon.svelte";
  import { onDestroy, onMount, untrack } from "svelte";
  import { STANDS, START, START_COLOURS, kelvinCss, tone, type StandColour } from "../lib/stands";
  import type { DeviceRow } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    lamp: DeviceRow;
    t: T;
    onsend: (message: Record<string, unknown>) => void;
  }
  let { lamp, t, onsend }: Props = $props();
  const levels = $derived(lamp.levels!);

  // A copy to change, from what the lamp had when the window opened; Bewaren sends it.
  const first = untrack(() => lamp.levels);
  let pct = $state<number[]>([...(first?.pct ?? START)]);
  let colour = $state<StandColour[]>((first?.colour ?? START_COLOURS).map((c) => ({ ...c })));
  let dim = $state<"keep" | "off">(first?.dim === "off" ? "off" : "keep");
  let rhythm = $state(first?.rhythm?.by === "own" ? first.rhythm.on !== false : true);
  let keep = $state<"stands" | "on" | "off">(first?.keep === "on" || first?.keep === "off" ? first.keep : "stands");
  let keepStand = $state<number>(first?.keepStand ?? 3);
  let on = $state(first?.on === true);
  const KEEPS = ["stands", "on", "off"] as const;
  let trying = $state<number | null>(null);
  // Uit na … zonder beweging (E5.4): what was set, else what the room learned to start from.
  // Like everything in this window it only changes here until Bewaren (E5.18).
  const roomWait = (): number => Math.round(lamp.levels?.offWait?.room ?? 0);
  let wait = $state<number>(untrack(() => lamp.levels?.offWait?.minutes ?? roomWait()));
  let follow: ReturnType<typeof setTimeout> | undefined;
  let holding: ReturnType<typeof setInterval> | undefined;

  const can = $derived(levels.can);
  const colours = $derived(can === "white" || can === "colour");

  function draft(): Record<string, unknown> {
    return { pct: [...pct], colour: colour.map((c) => ({ ...c })), dim, rhythm, keep, keep_stand: keepStand };
  }

  function name(i: number): string {
    return t(`stands.stand.${STANDS[i]}`);
  }

  // Each stand at least as bright as the one before (E5.11): all four may go to 100%. A
  // slider takes its neighbours along – Maximaal lower takes the others down, Gedimd higher
  // takes the others up.
  function setPct(i: number, value: number): void {
    const v = Math.max(1, Math.min(100, Math.round(value)));
    pct[i] = v;
    for (let j = i + 1; j < pct.length; j++) if (pct[j] < v) pct[j] = v;
    for (let j = i - 1; j >= 0; j--) if (pct[j] > v) pct[j] = v;
    if (trying !== null) again();
  }

  function setMode(i: number, mode: "rhythm" | "kelvin" | "name"): void {
    if (mode === "rhythm") colour[i] = { rhythm: true };
    else if (mode === "kelvin") colour[i] = { kelvin: colour[i].kelvin ?? (i === 0 ? levels.kelvin[0] : 2700) };
    else colour[i] = { name: colour[i].name ?? levels.colours[0]?.key ?? "orange" };
    if (trying === i) again();
  }

  function mode(c: StandColour): "rhythm" | "kelvin" | "name" {
    return c.name ? "name" : c.kelvin !== undefined ? "kelvin" : "rhythm";
  }

  // Proef: the lamp itself on this stand, with what the screen shows now (E5.17). It stays so
  // while this window is open (E5.17).
  function put(i: number): void {
    trying = i;
    onsend({ do: "try", id: lamp.id, stand: i, levels: draft() });
  }

  // Proef on the stand that is on the lamp now is Klaar: back as it was.
  function tryStand(i: number): void {
    if (trying === i) done();
    else put(i);
  }

  // A slider moved while its stand is on the lamp: the lamp follows, a moment later.
  function again(): void {
    clearTimeout(follow);
    follow = setTimeout(() => { if (trying !== null) onsend({ do: "try", id: lamp.id, stand: trying, levels: draft() }); }, 400);
  }

  function done(): void {
    trying = null;
    onsend({ do: "back", ids: [lamp.id] });
  }

  // Terug naar startwaarden: the window only, until Bewaren.
  function reset(): void {
    pct = [...START];
    colour = START_COLOURS.map((c) => ({ ...c }));
    dim = "keep";
    rhythm = true;
    keep = "stands";
    keepStand = 3;
    wait = roomWait();
    if (trying !== null) again();
  }

  // The minutes before off count with the standen on, where a sensor can tell nobody is there.
  const waits = $derived(Boolean(levels.offWait?.sensed) && levels.edit && keep !== "on");

  // One Bewaren for the whole window (E5.18): standen on or off, and with them on everything
  // in it – off keeps what was set for later.
  function save(): void {
    onsend({ do: "save", id: lamp.id, on, levels: draft(), ...(on && waits ? { wait } : {}) });
  }

  function setWait(value: number): void {
    wait = Math.max(0, Math.min(levels.offWait?.max ?? 30, Math.round(value)));
  }

  function waitText(minutes: number): string {
    return minutes === 0 ? t("ui.stands.wait.now") : t("ui.stands.wait.minutes", { n: minutes });
  }

  // While this window is open HouseMind keeps off the lamp; it says so again every 20 seconds,
  // so a screen that went away lets go by itself (E5.17).
  onMount(() => {
    const id = lamp.id;
    onsend({ do: "hold", id });
    holding = setInterval(() => onsend({ do: "hold", id }), 20_000);
  });

  onDestroy(() => {
    clearTimeout(follow);
    clearInterval(holding);
    onsend({ do: "release", id: lamp.id }); // closing the window: back as it was, HouseMind again
  });

  const canText = $derived(t(`ui.stands.can.${can}`, { low: levels.kelvin[0], high: levels.kelvin[1] }));
</script>

<div class="levels">
  <p class="sub"><span class="now-lamp" aria-hidden="true"><DeviceIcon name="lamp" size={28} pct={lamp.pct ?? null} /></span>{lamp.area}{lamp.area ? " · " : ""}{canText}</p>

  {#if !levels.edit}
    <!-- A lamp that a group steers follows its group's standen (E3.29). -->
    <p class="note">{t("ui.stands.group_follows", { name: levels.sourceName })}</p>
  {:else}
    <!-- Standen on or off (16-12-2026): on, this window goes before what HouseMind learned. -->
    <label class="use" class:on>
      <span><strong>{t("ui.stands.use.label")}</strong><small>{on ? t("ui.stands.use.on_hint") : t("ui.stands.use.off_hint")}</small></span>
      <input type="checkbox" role="switch" bind:checked={on} aria-label={t("ui.stands.use.label")} />
    </label>
  {/if}

  {#if on && levels.edit}
    <!-- What HouseMind does with this lamp (E5.31): by its standen, always on, or always off. -->
    <fieldset class="keep">
      <legend>{t("ui.stands.keep.legend")}</legend>
      {#each KEEPS as k (k)}
        {@const key = k === "stands" && can === "onoff" ? "auto" : k}
        <label class="choice"><input type="radio" name="keep-{lamp.id}" value={k} bind:group={keep} /> <span>{t(`ui.stands.keep.${key}`)}<small>{t(`ui.stands.keep.${key}_hint`)}</small></span></label>
      {/each}
      {#if keep === "on" && can !== "onoff"}
        <div class="line keep-stand">
          <span class="label">{t("ui.stands.keep.stand_label")}</span>
          <div class="seg" role="group" aria-label={t("ui.stands.keep.stand_label")}>
            {#each STANDS as stand, i (stand)}
              <button type="button" aria-pressed={keepStand === i} onclick={() => (keepStand = i)}>{name(i)}</button>
            {/each}
          </div>
        </div>
      {/if}
      {#if keep !== "stands"}<p class="note">{t("ui.stands.keep.safety")}</p>{/if}
    </fieldset>

    {#if keep === "off"}
      <!-- Altijd uit: no standen to set, HouseMind never puts it on (E5.31). -->
    {:else if can === "onoff"}
      {#if keep === "stands"}
      <fieldset>
        <legend>{t("ui.stands.plain.legend")}</legend>
        <label class="choice"><input type="radio" name="dim-{lamp.id}" value="keep" bind:group={dim} /> <span>{t("ui.stands.plain.keep")}<small>{t("ui.stands.plain.keep_hint")}</small></span></label>
        <label class="choice"><input type="radio" name="dim-{lamp.id}" value="off" bind:group={dim} /> <span>{t("ui.stands.plain.off")}<small>{t("ui.stands.plain.off_hint")}</small></span></label>
      </fieldset>
      {/if}
    {:else}
      <!-- Where the values and the colour come from, in one short block (E5.18). -->
      <div class="from">
        {#if levels.rhythm?.by === "ha"}
          <p>{levels.rhythm.name && levels.rhythm.ours ? t("ui.stands.rhythm_ha_ours", { name: levels.rhythm.name })
            : levels.rhythm.name ? t("ui.stands.rhythm_ha", { name: levels.rhythm.name }) : t("ui.stands.rhythm_ha_none")}</p>
        {:else if levels.rhythm?.by === "own"}
          <label class="check"><input type="checkbox" bind:checked={rhythm} /> <span>{t("ui.stands.rhythm_own")}<small>{t("ui.stands.rhythm_own_hint")}</small></span></label>
        {/if}
        <p>{t("ui.stands.start_note")}</p>
      </div>

      <div class="scale" aria-hidden="true">
        <div class="track"></div>
        {#each pct as p, i (i)}<span class="mark" style="left: {p}%; --fill: {25 * (i + 1)}%"></span>{/each}
        {#each [0, 25, 50, 75, 100] as tick (tick)}<span class="tick" style="left: {tick}%">{tick}</span>{/each}
      </div>
      <p class="note trying" role="status" aria-live="polite">{trying !== null ? t("ui.stands.trying", { name: lamp.name, stand: name(trying) }) : t("ui.stands.proof_note")}</p>

      {#each STANDS as stand, i (stand)}
        <div class="stand" data-stand={stand}>
          <div class="head">
            <!-- The lamp as it is in this stand, with its percentage in it (E11.14). -->
            <span class="stand-lamp" aria-hidden="true"><DeviceIcon name="lamp" size={32} pct={pct[i]} /></span>
            <div class="what"><strong>{name(i)}</strong><span>{t(`ui.stands.what.${stand}`)}</span></div>
            <!-- Proef puts this stand on the lamp; on the stand that is on it, Klaar puts it back. -->
            <button type="button" class="try" aria-label={trying === i ? t("ui.stands.done") : t("ui.stands.try_label", { stand: name(i) })} aria-pressed={trying === i} onclick={() => tryStand(i)}>{trying === i ? t("ui.stands.done") : t("ui.stands.try")}</button>
          </div>
          <label class="line">
            <span class="label">{t("ui.stands.brightness")}</span>
            <input type="range" min="1" max="100" value={pct[i]} oninput={(e) => setPct(i, Number(e.currentTarget.value))} aria-label="{name(i)}: {t('ui.stands.brightness')}" />
            <span class="value">{pct[i]}%</span>
          </label>
          {#if colours}
            <div class="line">
              <span class="label">{t("ui.stands.colour")}</span>
              <div class="seg" role="group" aria-label="{name(i)}: {t('ui.stands.colour')}">
                <button type="button" aria-pressed={mode(colour[i]) === "rhythm"} onclick={() => setMode(i, "rhythm")}>{t("ui.stands.rhythm")}</button>
                <button type="button" aria-pressed={mode(colour[i]) === "kelvin"} onclick={() => setMode(i, "kelvin")}>{t("ui.stands.fixed")}</button>
                {#if can === "colour"}<button type="button" aria-pressed={mode(colour[i]) === "name"} onclick={() => setMode(i, "name")}>{t("ui.stands.named")}</button>{/if}
              </div>
              <span class="value small">{colour[i].kelvin !== undefined ? t(`ui.stands.tone.${tone(colour[i].kelvin!)}`) : ""}</span>
            </div>
            {#if colour[i].kelvin !== undefined}
              <label class="line">
                <span class="label"></span>
                <input class="warm" type="range" min={levels.kelvin[0]} max={levels.kelvin[1]} step="100" value={colour[i].kelvin}
                  style="--from: {kelvinCss(levels.kelvin[0])}; --to: {kelvinCss(levels.kelvin[1])}"
                  oninput={(e) => { colour[i] = { kelvin: Number(e.currentTarget.value) }; if (trying === i) again(); }}
                  aria-label="{name(i)}: {t('ui.stands.colour')}" />
                <span class="value">{colour[i].kelvin} K</span>
              </label>
            {:else if colour[i].name}
              <div class="swatches" role="group" aria-label={t("ui.stands.choose_colour", { stand: name(i) })}>
                {#each levels.colours as c (c.key)}
                  <button type="button" class="swatch" style="background: {c.key}" aria-label={c.name} aria-pressed={colour[i].name === c.key}
                    onclick={() => { colour[i] = { name: c.key }; if (trying === i) again(); }}></button>
                {/each}
              </div>
            {/if}
          {/if}
        </div>
      {/each}
    {/if}

    {#if levels.offWait && keep !== "on"}
      {@const ow = levels.offWait}
      <section class="wait" aria-label={t("ui.stands.wait.title")}>
        <h3>{t("ui.stands.wait.title")}</h3>
        {#if !ow.sensed}
          <p class="note">{t("ui.stands.wait.no_sensor")}</p>
        {:else}
          <label class="line wait-line">
            <span class="label">{t("ui.stands.wait.label")}</span>
            <input type="range" min="0" max={ow.max} step="1" value={wait}
              oninput={(e) => setWait(Number(e.currentTarget.value))} aria-label={t("ui.stands.wait.label")}
              aria-valuetext={waitText(wait)} />
            <span class="value own">{waitText(wait)}</span>
          </label>
          <p class="note">{t("ui.stands.wait.hint")}</p>
          {#if ow.minutes === null}
            <p class="note">{ow.along ? t("ui.stands.wait.along", { minutes: ow.roomText }) : ow.learned ? t("ui.stands.wait.learned", { minutes: ow.roomText }) : t("ui.stands.wait.start", { minutes: ow.roomText })}</p>
          {/if}
          {#if ow.motionOnly}<p class="note warn">{t("ui.stands.wait.motion_only")}</p>{/if}
        {/if}
      </section>
    {/if}
  {/if}

  {#if levels.edit}
    <!-- Every button but Proef at the bottom: Terug naar startwaarden and the one Bewaren. -->
    <div class="buttons">
      {#if on}<button type="button" onclick={reset}>{t("ui.stands.reset")}</button>{/if}
      <button type="button" class="primary" onclick={save}>{t("ui.stands.save")}</button>
    </div>
  {/if}
</div>

<style>
  .stand-lamp { display: inline-flex; flex: none; color: var(--learning); }
  .now-lamp { display: inline-flex; vertical-align: -9px; margin-right: 6px; color: var(--learning); }
  .levels { display: flex; flex-direction: column; gap: 12px; }
  .sub { margin: 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .from { display: flex; flex-direction: column; gap: 4px; padding: 10px 12px; border-radius: 12px; background: var(--raised); color: var(--muted); font-size: calc(13px * var(--text-scale)); }
  .from p { margin: 0; }
  .from .check { padding: 0; border: 0; background: none; }
  /* Standen on or off: one switch at the top (16-12-2026). */
  .use { display: flex; gap: 12px; align-items: center; justify-content: space-between; padding: 12px 14px; border-radius: 14px; border: 1px solid var(--line); background: var(--raised); cursor: pointer; }
  .use.on { border-color: var(--accent); }
  .use small { display: block; color: var(--muted); font-size: calc(13px * var(--text-scale)); margin-top: 2px; }
  .use input { appearance: none; -webkit-appearance: none; flex: none; position: relative; width: 52px; height: 30px; margin: 0; border-radius: 15px; background: var(--line); border: 1px solid var(--edge); cursor: pointer; transition: background 0.15s; }
  .use input::after { content: ""; position: absolute; top: 3px; left: 3px; width: 22px; height: 22px; border-radius: 50%; background: var(--surface); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3); transition: transform 0.15s; }
  .use input:checked { background: var(--accent); border-color: var(--accent); }
  .use input:checked::after { transform: translateX(22px); }
  .use input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button { min-height: 40px; padding: 0 14px; border-radius: 20px; border: 1px solid var(--edge); background: var(--raised); cursor: pointer; }
  button.primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
  .buttons { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; border-top: 1px solid var(--line); padding-top: 12px; }
  .buttons .primary { min-width: 120px; }
  .scale { position: relative; height: 34px; margin: 0 8px; }
  .track { position: absolute; left: 0; right: 0; top: 12px; height: 6px; border-radius: 3px; background: linear-gradient(90deg, var(--line), var(--learning)); }
  .mark { position: absolute; top: 8px; width: 14px; height: 14px; margin-left: -7px; border-radius: 50%; border: 2px solid var(--text); background: color-mix(in srgb, var(--learning) var(--fill), var(--surface)); }
  .tick { position: absolute; top: 24px; transform: translateX(-50%); font-family: var(--font-mono); font-size: calc(11px * var(--text-scale)); color: var(--muted); }
  .stand { border-top: 1px solid var(--line); padding-top: 10px; display: flex; flex-direction: column; gap: 6px; }
  .head { display: flex; gap: 10px; align-items: flex-start; }
  .what { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .what span { color: var(--muted); font-size: calc(13px * var(--text-scale)); }
  .head button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent); }
  .line { display: grid; grid-template-columns: 92px minmax(0, 1fr) 72px; gap: 10px; align-items: center; padding-left: 24px; }
  .label { color: var(--muted); font-size: calc(13px * var(--text-scale)); }
  .value { font-family: var(--font-mono); font-size: calc(14px * var(--text-scale)); text-align: right; }
  .value.small { font-family: var(--font-body); font-size: calc(13px * var(--text-scale)); color: var(--muted); }
  input[type="range"] { width: 100%; accent-color: var(--accent); min-height: 32px; }
  .warm { -webkit-appearance: none; appearance: none; height: 8px; min-height: 8px; border-radius: 4px; background: linear-gradient(90deg, var(--from), var(--to)); border: 1px solid var(--line); }
  .warm::-webkit-slider-thumb { -webkit-appearance: none; width: 22px; height: 22px; border-radius: 50%; background: var(--surface); border: 2px solid var(--text); cursor: pointer; }
  .warm::-moz-range-thumb { width: 18px; height: 18px; border-radius: 50%; background: var(--surface); border: 2px solid var(--text); cursor: pointer; }
  .seg { display: inline-flex; border: 1px solid var(--edge); border-radius: 18px; overflow: hidden; width: max-content; max-width: 100%; }
  .seg button { border: none; border-radius: 0; min-height: 34px; padding: 0 10px; background: transparent; font-size: calc(13px * var(--text-scale)); }
  .seg button[aria-pressed="true"] { background: var(--accent); color: var(--on-accent); font-weight: 600; }
  .swatches { display: flex; gap: 8px; flex-wrap: wrap; padding-left: 126px; }
  .swatch { width: 32px; height: 32px; min-height: 32px; padding: 0; border-radius: 50%; border: 2px solid transparent; }
  .swatch[aria-pressed="true"] { border-color: var(--text); box-shadow: inset 0 0 0 2px var(--surface); }
  .keep { gap: 6px; }
  .keep-stand { padding-left: 0; grid-template-columns: 92px minmax(0, 1fr); }
  fieldset { border: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  legend { font-weight: 600; margin-bottom: 8px; padding: 0; }
  .choice, .check { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border-radius: 14px; border: 1px solid var(--line); background: var(--raised); cursor: pointer; }
  .choice input, .check input { width: 20px; height: 20px; margin-top: 2px; accent-color: var(--accent); flex: none; }
  .choice small, .check small { display: block; color: var(--muted); font-size: calc(13px * var(--text-scale)); }
  .note { margin: 0; color: var(--muted); font-size: calc(13px * var(--text-scale)); }
  /* Uit na … zonder beweging (E5.4) */
  .wait { border-top: 1px solid var(--line); padding-top: 10px; display: flex; flex-direction: column; gap: 8px; }
  .wait h3 { margin: 0; font-size: calc(15px * var(--text-scale)); }
  .wait .wait-line { padding-left: 0; grid-template-columns: 120px minmax(0, 1fr) 96px; }
  .wait .value.own { color: var(--accent); font-weight: 600; }
  .note.warn { color: var(--text); }
  @media (max-width: 460px) {
    .line { grid-template-columns: 74px minmax(0, 1fr) 60px; padding-left: 0; }
    .swatches { padding-left: 0; }
  }
</style>
