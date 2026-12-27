<script lang="ts">
  // The wall tablet (E11.6): the house itself over the whole screen as it is now (E11.54), Vesta
  // beside it, the clock and the weather, and below it the room it hangs in, Ask and Pause.
  // Awake when someone is in the room or just touched it; nearly dark at night.
  import { trap } from "../lib/focus";
  import Orb from "../lib/Orb.svelte";
  import Glyph from "../components/Glyph.svelte";
  import LivingHouse from "../components/LivingHouse.svelte";
  import ProposalCard from "../components/ProposalCard.svelte";
  import { cover, fullscreen, keepAwake, kioskWanted, uncover, type KioskWindow } from "../lib/kiosk";
  import { doorbellToShow } from "../lib/doorbell";
  import { openMoreInfo } from "../lib/openha";
  import { sceneOf } from "../lib/livinghouse";
  import { orbLook } from "../lib/orb";
  import type { Snapshot } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    snap: Snapshot;
    orb?: string; // what the Orb shows now (thinking while a question is answered)
    t: T;
    said: string | null;
    send: (message: Record<string, unknown>) => void;
    onpause: () => void;
    onanswer: (proposal: number, answer: string) => void;
    onexit: () => void;
    speaking?: boolean;
    listening?: boolean;
    online?: boolean; // connected with HouseMind (audit P2-43)
    // In the example (E11.56): at a time someone chooses, in a frame on the page instead of over
    // the whole screen – so no kiosk mode, and no Stop. onfull: show it over the whole screen.
    at?: Date;
    framed?: boolean;
    full?: boolean;
    onfull?: () => void;
  }
  let { snap, orb, t, said, send, onpause, onanswer, onexit, speaking = false, listening = false, online = true, at, framed = false, full = false, onfull }: Props = $props();
  const tablet = $derived(snap.tablet!);
  const orbState = $derived(orb ?? snap.orb);
  const look = $derived(orbLook(orbState, Math.max(1, snap.level)));
  let clockNow = $state(new Date());
  const now = $derived(at ?? clockNow);
  let touched = $state(0);
  $effect(() => {
    const timer = setInterval(() => (clockNow = new Date()), 15000);
    return () => clearInterval(timer);
  });
  // Kiosk mode (E11.6): only HouseMind on the screen, and the screen kept on.
  let storage: Storage | undefined;
  try {
    storage = window.localStorage;
  } catch {
    storage = undefined;
  }
  // svelte-ignore state_referenced_locally
  const kiosk = !framed && kioskWanted(storage);
  $effect(() => {
    if (!kiosk) return;
    const win = window as unknown as KioskWindow;
    cover(win);
    let release: (() => void) | null = null;
    const awake = async () => {
      release?.();
      release = await keepAwake(navigator as unknown as Parameters<typeof keepAwake>[0]);
    };
    void awake();
    const again = () => { if (document.visibilityState === "visible") void awake(); };
    document.addEventListener("visibilitychange", again);
    return () => {
      document.removeEventListener("visibilitychange", again);
      release?.();
      uncover(win);
    };
  });
  // The doorbell (E9.24): its camera for 30 seconds, only in kiosk mode; ringing again starts
  // the 30 seconds over. The live image comes straight from Home Assistant, never through
  // HouseMind, and nothing is kept. Only looking: no door opens, no camera controls.
  let closedAt = $state<string | null>(null);
  let doorbellLeft = $state(0);
  const ring = $derived(doorbellToShow(kiosk, tablet.doorbell, closedAt));
  $effect(() => {
    const bell = ring;
    if (!bell) {
      doorbellLeft = 0;
      return;
    }
    const until = Date.now() + bell.left * 1000;
    doorbellLeft = bell.left;
    touched = Date.now(); // the screen wakes up
    const timer = setInterval(() => (doorbellLeft = Math.max(0, (until - Date.now()) / 1000)), 250);
    return () => clearInterval(timer);
  });
  // The alarm or a fire (E9.17): red over everything while it goes on, the screen awake.
  const alarm = $derived(tablet.alarm ?? null);
  $effect(() => {
    if (alarm) touched = Date.now();
  });
  const recently = $derived(clockNow.getTime() - touched < 60000);
  const awake = $derived(tablet.awake || recently);
  const clock = $derived(now.toLocaleTimeString(snap.language, { hour: "2-digit", minute: "2-digit" }));
  const date = $derived(now.toLocaleDateString(snap.language, { weekday: "long", day: "numeric", month: "long" }));
  // The house itself (E11.54). Asleep at night the screen is black: nothing is drawn.
  const scene = $derived(sceneOf(snap.livingHouse, now.getHours() + now.getMinutes() / 60));
  const black = $derived(tablet.night && !awake);
  const asks = $derived(Boolean(snap.proposals?.length) && !tablet.night);
  const glyph = $derived(scene.bright && awake && !tablet.night ? look.deep : look.color);
  let orbAt: HTMLElement | undefined = $state();
  // The place it has: the whole screen, or its frame. The sizes follow from that, not from the
  // window: 1% of the width, less when it is not high.
  let high = $state(window.innerHeight);
  let across = $state(window.innerWidth);
  const upright = $derived(high > across);
  const unit = $derived(upright ? Math.min(across * 0.0139, high * 0.0093) : Math.min(across * 0.01, high * 0.016));
  // As large as the screen allows: 200 on a tablet of 1280 by 800, smaller on a small one.
  const orbSize = $derived(Math.round(Math.max(90, Math.min(210, high * 0.25, across * 0.27)) * (awake && !asks ? 1 : 0.62)));
  function touch() {
    touched = Date.now();
    clockNow = new Date();
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="tablet" class:alarming={alarm !== null} class:asleep={!awake} class:night={tablet.night} class:asks class:framed class:upright class:low={!upright && high <= 900} class:lower={!upright && high <= 680}
  bind:clientHeight={high} bind:clientWidth={across} style:--u="{unit}px" style:--w="{across / 100}px" style:--h="{high / 100}px"
  style:--words={scene.words} style:--veil={scene.veil} style:--ground={scene.ground} onpointerdown={touch} onkeydown={touch}>
  {#if !black}
    <div class="scene" data-scene>
      <LivingHouse {scene} fit={upright ? { top: framed ? -200 : -120, bottom: framed ? 940 : 1020 } : { top: 96, bottom: 896, wide: 1280, at: 0.715 }} vesta={look.color} {t} numbers={awake ? 1 : 0}
        did={snap.livingHouse?.did} from={orbAt} />
    </div>
    <div class="veil"></div>
  {/if}

  <div class="page">
  {#if !online}{@render lost()}{/if}
  <header>
    <div class="when">
      <span class="clock">{clock}</span>
      <span class="date">{date}</span>
      {#if tablet.weather}<span class="weather">{tablet.weather}</span>{/if}
      {#if awake && snap.livingHouse?.sun?.text}<span class="sun">{snap.livingHouse.sun.text}</span>{/if}
    </div>
    {#if awake}
      <div class="corner">
        {#if framed}
          {#if onfull}<button class="exit" onclick={onfull}>{full ? t("ui.close") : t("ui.tablet.fullscreen")}</button>{/if}
        {:else}
          <button class="exit" onclick={() => fullscreen(window as unknown as KioskWindow)}>{t("ui.tablet.fullscreen")}</button>
          <button class="exit" onclick={() => { uncover(window as unknown as KioskWindow); onexit(); }}>{t("ui.tablet.exit")}</button>
        {/if}
      </div>
    {/if}
  </header>

  <!-- In the example it is a part of a page that has its own main part and its own title. -->
  <svelte:element this={framed ? "div" : "main"} class="middle">
    <div class="vesta">
      <span class="orb-at" style:--o="{orbSize}px" bind:this={orbAt}>
        <Orb state={orbState} level={Math.max(1, snap.level)} size={orbSize} {speaking} {listening} label="{t(look.textKey)}. {t('orb.tap_hint')}"
          ontap={() => send({ type: "orb_tap" })} onhold={onpause} />
      </span>
      {#if awake}
        <div class="words">
          <svelte:element this={framed ? "p" : "h1"} class="state"><Glyph shape={look.shape} color={glyph} deep={glyph} size={20} /> {t(look.textKey)}</svelte:element>
          {#if said}<p class="said" role="status">{said}</p>{:else if snap.line}<p class="line">{snap.line}</p>{/if}
        </div>
      {/if}
    </div>
    {#if awake && asks}
      <div class="question"><ProposalCard proposal={snap.proposals![0]} {t} onanswer={(a) => onanswer(snap.proposals![0].id, a)} /></div>
    {/if}
  </svelte:element>

  {#if awake}
    <footer>
      <p class="room"><strong>{tablet.name}</strong> <span>{tablet.summary}</span></p>
      {#if tablet.scenes.length}
        <div class="chips" role="group" aria-label={t("ui.scenes.title")}>
          {#each tablet.scenes as scene (scene.id)}
            <button class="chip" onclick={() => send({ type: "scene", area: tablet.area, id: scene.id })}>{scene.name}</button>
          {/each}
        </div>
      {/if}
      <div class="actions">
        <button class="pill" onclick={onpause}>{t("ui.pause")}</button>
        <button class="pill ask" onclick={() => send({ type: "orb_tap" })}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
          {t("ui.ask_vesta")}
        </button>
      </div>
    </footer>
  {/if}
  </div>

  {#if alarm}
    <div class="alarm" class:fire={alarm.kind !== "burglary"} role="alertdialog" aria-modal="true" aria-label={alarm.title} tabindex="-1" use:trap data-alarm>
      {#if !online}{@render lost()}{/if}
      <h2>{alarm.title}</h2>
      <p class="where">{alarm.where ? `${alarm.where} · ` : ""}{alarm.at}</p>
      {#if alarm.url}<img src={alarm.url} alt={alarm.title} />{/if}
      <p class="advice">{alarm.advice}</p>
      {#if alarm.alarm}<button class="pill" onclick={() => openMoreInfo(alarm.alarm!)}>{t("ui.tablet.alarm.open")}</button>{/if}
    </div>
  {:else if ring && doorbellLeft > 0}
    <div class="doorbell" role="dialog" aria-modal="true" aria-label={t("ui.tablet.doorbell")} tabindex="-1" use:trap data-doorbell>
      {#if !online}{@render lost()}{/if}
      <h2>{t("ui.tablet.doorbell")}{ring.where ? ` · ${ring.where}` : ""}</h2>
      {#if ring.url}<img src={ring.url} alt={t("ui.tablet.doorbell")} />{:else}<p class="none">{t("ui.tablet.doorbell_no_image")}</p>{/if}
      <div class="bar" style="--left: {doorbellLeft / ring.seconds}"></div>
      <button class="pill" onclick={() => (closedAt = ring.at)}>{t("ui.tablet.doorbell_close")}</button>
    </div>
  {/if}
</div>

<!-- What it shows may be old, and a tap does not arrive (audit P2-43, E16.7): also over an alarm,
     and at night as quiet as the rest. -->
{#snippet lost()}<p class="offline" role="status">{t("ui.offline")}</p>{/snippet}

<style>
  /* One size for everything, --u: worked out above from the place it has. --w and --h are 1% of
     its width and height. */
  .tablet { position: relative; isolation: isolate; overflow: hidden; height: 100vh; height: 100dvh; background: var(--ground); color: var(--words); transition: color 0.6s; }
  .tablet.framed { height: 100%; }
  .tablet.night { transition: none; } /* woken at night its words are readable at once */
  .page { height: 100%; overflow: hidden auto; display: flex; flex-direction: column; gap: calc(1.2 * var(--u)); padding: calc(2.6 * var(--u)) calc(2.8 * var(--u)) calc(2.2 * var(--u)); }
  .page > :global(*) { flex-shrink: 0; }
  .scene { position: absolute; inset: 0; z-index: -2; transition: filter 1.2s, opacity 1.2s; }
  .veil { position: absolute; inset: 0; z-index: -1; pointer-events: none; transition: background 0.6s; background: linear-gradient(90deg, color-mix(in srgb, var(--veil) 62%, transparent), color-mix(in srgb, var(--veil) 57%, transparent) 46%, color-mix(in srgb, var(--veil) 40%, transparent) 50%, color-mix(in srgb, var(--veil) 18%, transparent) 55%, color-mix(in srgb, var(--veil) 5%, transparent) 60%, transparent 64%); }
  header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; padding-left: calc(2.2 * var(--u)); }
  .offline { align-self: center; margin: 0; padding: 8px 18px; border-radius: 22px; background: #fff; color: #06122e; font-size: calc(max(16px, 1.6 * var(--u)) * var(--text-scale)); font-weight: 600; }
  .night .page .offline { background: #0b0e16; color: #9099b0; box-shadow: inset 0 0 0 1.5px #2a3145; }
  .when { display: flex; flex-direction: column; }
  .clock { font-family: var(--font-display); font-weight: 600; font-size: calc(max(60px, 10.2 * var(--u)) * var(--text-scale)); line-height: 1; letter-spacing: -0.045em; font-variant-numeric: tabular-nums; margin-left: -0.04em; }
  .date { font-size: calc(max(17px, 2.05 * var(--u)) * var(--text-scale)); margin-top: 0.4em; }
  .weather { font-size: calc(max(17px, 2.05 * var(--u)) * var(--text-scale)); font-weight: 600; }
  .sun { font-size: calc(max(16px, 1.7 * var(--u)) * var(--text-scale)); }
  .corner { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
  .exit { min-height: 44px; padding: 0 14px; border-radius: 22px; border: none; background: color-mix(in srgb, var(--veil) 62%, transparent); color: inherit; font-size: calc(15px * var(--text-scale)); cursor: pointer; }
  .middle { flex: 1 0 auto; display: flex; flex-direction: column; justify-content: center; gap: calc(1.4 * var(--u)); width: min(100%, calc(43 * var(--w))); min-width: 320px; }
  .vesta { display: flex; align-items: center; gap: calc(1.4 * var(--u)); padding: calc(1.6 * var(--u)) 0 0 calc(2 * var(--u)); }
  .orb-at { flex: none; display: grid; margin: calc(var(--o) * -0.16); }
  .words { min-width: 0; }
  .state { margin: 0; font-family: var(--font-display); font-weight: 600; font-size: calc(max(24px, 2.9 * var(--u)) * var(--text-scale)); line-height: 1.12; letter-spacing: -0.02em; display: flex; align-items: center; gap: 10px; }
  .line, .said { margin: 0.35em 0 0; font-size: calc(max(17px, 1.8 * var(--u)) * var(--text-scale)); line-height: 1.35; text-wrap: balance; }
  .question { --vesta-ring: initial; max-width: 540px; padding-left: calc(2.2 * var(--u)); color: var(--text); }
  .question :global(> *) { box-shadow: 0 18px 50px rgba(0, 0, 0, 0.28); }
  footer { display: flex; flex-wrap: wrap; align-items: center; gap: calc(1 * var(--u)); padding: calc(1.2 * var(--u)) calc(1.4 * var(--u)) calc(1.2 * var(--u)) calc(2.2 * var(--u)); border-radius: calc(2.4 * var(--u)); background: rgba(9, 14, 28, 0.84); color: #fff; box-shadow: inset 0 0 0 1.5px rgba(255, 255, 255, 0.14); }
  .room { margin: 0; flex: 1 1 220px; min-width: 0; font-size: calc(max(16px, 1.55 * var(--u)) * var(--text-scale)); color: #d4ddf0; }
  .room strong { display: block; font-family: var(--font-display); font-weight: 600; font-size: calc(max(19px, 2 * var(--u)) * var(--text-scale)); color: #fff; }
  .chips, .actions { display: flex; flex-wrap: wrap; gap: calc(0.9 * var(--u)); }
  .chip, .pill { min-height: max(52px, calc(4.6 * var(--h))); padding: 0 calc(1.9 * var(--u)); border-radius: 32px; border: 1.5px solid rgba(255, 255, 255, 0.36); background: rgba(255, 255, 255, 0.08); color: inherit; font-size: calc(max(16px, 1.6 * var(--u)) * var(--text-scale)); font-weight: 600; white-space: nowrap; cursor: pointer; }
  .ask { display: inline-flex; align-items: center; gap: 10px; background: #5ed4c4; border-color: #5ed4c4; color: #06201d; }
  /* A tablet that hangs upright: the sky with the words above, the house below. */
  .upright .veil { background: linear-gradient(180deg, color-mix(in srgb, var(--veil) 62%, transparent), color-mix(in srgb, var(--veil) 57%, transparent) 36%, color-mix(in srgb, var(--veil) 44%, transparent) 41%, color-mix(in srgb, var(--veil) 22%, transparent) 47%, color-mix(in srgb, var(--veil) 7%, transparent) 53%, transparent 59%); }
  .upright .middle { width: 100%; min-width: 0; justify-content: flex-start; }
  .upright .room { flex-basis: 100%; }
  .upright .actions { flex: 1; }
  .upright .actions .pill { flex: 1; justify-content: center; }
  .upright .actions .ask { flex: 2; }
  /* A question on a screen that is not high: the time smaller, so all of it stays in sight. */
  .low.asks:not(.asleep) .when { display: grid; grid-template-columns: auto auto; column-gap: calc(1.8 * var(--u)); align-items: center; }
  .low.asks:not(.asleep) .clock { grid-row: 1 / 4; font-size: calc(max(48px, 6.4 * var(--u)) * var(--text-scale)); }
  .low.asks:not(.asleep) .date { margin: 0; }
  .low.asks .corner { flex-direction: row; }
  .low.asks .vesta { padding-top: 0; }
  .lower.asks .middle { width: calc(56 * var(--w)); }
  .lower.asks .question :global(.note) { display: none; }
  /* Nobody there: the house stays to look at, dimmed, with the time. */
  .asleep { --words: #fff !important; background: #000; color: #fff; }
  .asleep .scene { filter: brightness(0.5); }
  .asleep .veil { opacity: 0; }
  .night.asleep { color: #555; }
  .night.asleep .middle { opacity: 0.2; }
  .night.asleep header { opacity: 0; }
  /* At night less light, but text that stays readable (M-25, WCAG 1.4.3): black, the house only
     just there, softer text that still reaches 4.5:1, and the Orb itself dimmed. */
  .night:not(.asleep) { --text: #b4bccf; --muted: #9099b0; --surface: #0b0e16; --line: #2a3145; --edge: #5d6884; background: #000; color: #b4bccf; }
  .night:not(.asleep) .scene { opacity: 0.4; }
  .night:not(.asleep) .veil { display: none; }
  .night:not(.asleep) :global(.orb) { filter: brightness(0.6); }
  .night:not(.asleep) footer { background: #0b0e16; color: #b4bccf; box-shadow: inset 0 0 0 1.5px #2a3145; }
  .night:not(.asleep) .room, .night:not(.asleep) .exit { color: #9099b0; }
  .night:not(.asleep) .room strong { color: #b4bccf; }
  .night:not(.asleep) .exit { background: #0b0e16; }
  .night:not(.asleep) :is(.chip, .pill) { background: none; border-color: #5d6884; color: #b4bccf; }
  /* An alarm or a fire: the whole tablet above Vesta's window and the pause sheet (E11.3). */
  .tablet.alarming { z-index: 45; }
  .alarm { position: fixed; inset: 0; z-index: 30; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; padding: 24px; background: #B3261E; color: #fff; text-align: center; }
  .alarm h2 { margin: 0; font-size: calc(34px * var(--text-scale)); }
  .alarm .where { margin: 0; font-size: calc(22px * var(--text-scale)); }
  .alarm .advice { margin: 0; max-width: 34ch; font-size: calc(20px * var(--text-scale)); }
  .alarm img { max-width: 100%; max-height: 50dvh; border-radius: 16px; background: #000; }
  .alarm .pill { background: #fff; color: #B3261E; border: 0; font-weight: 600; }
  .doorbell { position: fixed; inset: 0; z-index: 20; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px; padding: 24px; background: var(--ink); color: var(--text); }
  .doorbell .pill { border-color: var(--edge); background: var(--surface); }
  .doorbell h2 { margin: 0; font-size: calc(26px * var(--text-scale)); }
  .doorbell img { max-width: 100%; max-height: 70dvh; border-radius: 16px; background: #000; }
  .doorbell .none { color: var(--muted); font-size: calc(18px * var(--text-scale)); }
  .bar { width: min(560px, 100%); height: 6px; border-radius: 3px; background: var(--accent); transform-origin: left; transform: scaleX(var(--left)); transition: transform 0.25s linear; }
</style>
