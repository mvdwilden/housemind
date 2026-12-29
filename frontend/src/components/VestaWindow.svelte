<script lang="ts">
  // The Vesta window (E10.16, E10.17, B-85), as the administrator chose it on 26-12-2026 ("Kamer
  // boven", E10.56): Vesta on the left, and on the right the room it is about as it is now, her
  // words, and her buttons with a sign each. On a phone the same, below each other. While she
  // listens: the beating ring, "Ik luister…", a meter that moves with your voice, the seconds
  // running down, and Klaar and Stop. The same window on every level, for talking and for typing
  // (E10.15). Nothing behind it is blurred: that made a wall tablet stutter (B-616).
  import Orb from "../lib/Orb.svelte";
  import { trap } from "../lib/focus";
  import { canListen, meter } from "../lib/listen";
  import type { Scene } from "../lib/livinghouse";
  import { orbLook } from "../lib/orb";
  import { dimmed, lookOf } from "../lib/roomlook";
  import type { Room } from "../lib/types";
  import { voiceLevel } from "../lib/voice";
  import { doing, signOf, type VestaChoice, type VestaWindow } from "../lib/vesta";
  import type { T } from "../lib/ui";
  import LivingHouse from "./LivingHouse.svelte";
  import RoomDrawing from "./RoomDrawing.svelte";

  interface Props {
    vesta: VestaWindow;
    orb: string;
    level: number;
    name: string;
    speaking: boolean;
    t: T;
    onclose: () => void;
    onfinish: () => void;
    oncancel: () => void;
    onretry: () => void;
    ontype: (text: string) => boolean | void; // false: it did not go out, the words stay
    ontyping: (at: boolean) => void; // in the typing field: she stops listening, the window stays
    onanswer: (yes: boolean, word: string) => void;
    onask: (action: string, word: string) => void;
    onopen: () => void;
    ondecline: (word: string) => void;
    onmore: (more: import("../lib/vesta").VestaMore) => void;
    aloud: boolean; // her voice on this device
    onaloud: (on: boolean) => void;
    houseMode?: string; // the one-tap buttons Vacation and Guests, or Home (E3.40)
    onmode?: (mode: string) => void;
    listenMs?: number; // the person's time to talk (E11.26)
    onmoretime?: () => void; // "Nog even": the time starts again
    onchoice?: (choice: VestaChoice) => void; // one of her choices (E10.18)
    ai?: boolean; // an AI is on: you may also answer her question in your own words (E10.18)
    ontalk?: () => void; // a tap on her in the window: she listens (E10.30)
    canlisten?: boolean; // this device can listen
    room?: Room | null; // the room it is about, as it is now
    scene?: Scene | null; // else the house itself
    day?: boolean;
    onundo?: (word: string) => void; // Ongedaan maken after your yes (E10.56)
  }
  let { vesta, orb, level, name, speaking, t, onclose, onfinish, oncancel, onretry, ontype, ontyping, onanswer, onask, onopen, ondecline, onmore, aloud, onaloud, houseMode = "home", onmode, listenMs = 6000, onmoretime, onchoice, ai = false, ontalk, canlisten = false, room = null, scene = null, day = true, onundo }: Props = $props();
  const away = $derived(houseMode === "vacation" || houseMode === "guests");

  // The words on the buttons under her question: the same as in the notification list.
  function word(action: string): string {
    const own = vesta.ask?.words?.[action];
    if (own) return own; // Dimmen, Half dicht: what the device can (E10.56)
    if (action === "why") return t("ui.vesta.why_ask"); // Waarom? under a proposal (E10.18)
    if (action.startsWith("later_")) return t(`ui.notice.later.${action.slice(6)}`); // how long (E10.41)
    const kind = vesta.ask?.kind;
    if (kind === "proposal") return t(`notify.answer.${action}`);
    if (action === "later") return t("notify.answer.later"); // "Nog niet" (E4.9)
    if (kind === "automation" || kind === "restore" || kind === "vacation" || kind === "rule_suggest") {
      return t(`ui.${action}`);
    }
    if (kind === "unusual") return t(action === "yes" ? "notify.answer.turn_off" : "notify.answer.keep_on");
    if (kind === "knowledge") return t(`ui.knowledge.${action}`); // Klopt, Klopt niet (B-360)
    return t(`ui.notifications.${action}`);
  }

  // Typing to her: the field under the conversation. After a typed question the focus moves
  // here, so the next words go to her and not to the bar behind the window.
  let typed = $state("");
  let field = $state<HTMLInputElement | null>(null);
  $effect(() => {
    if (vesta.typed && vesta.phase !== "listening" && field && document.activeElement !== field) field.focus();
  });
  // A tap on her (E10.30): she listens; a device that cannot listen goes to the typing field.
  function tapped(): void {
    if (canlisten) ontalk?.();
    else field?.focus();
  }
  function type(event: SubmitEvent): void {
    event.preventDefault();
    const text = typed.trim();
    if (!text) return;
    if (ontype(text) !== false) typed = "";
  }

  // A clock for the meter and the bar while she listens, and for her movement while she
  // speaks (a frame at a time).
  let now = $state(0);
  $effect(() => {
    if (vesta.phase !== "listening" && !speaking) return;
    let frame = requestAnimationFrame(function tick(at) {
      now = at;
      frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  });
  const listening = $derived(vesta.phase === "listening");
  const left = $derived(listening ? Math.max(0, 1 - (now - vesta.listenStart) / listenMs) : 0);
  const voice = $derived(speaking ? voiceLevel(now) : 0);
  // Five bars: your voice while she listens, hers while she speaks.
  const bars = $derived(meter(listening ? vesta.level : voice / 8, now));
  const last = $derived([...vesta.turns].reverse().find((turn) => turn.who === "vesta"));
  // What was said before her words of now: it scrolls by itself, with the newest in sight, while
  // she, the room and her answer stay where they are (E10.56). What you just asked is in it at
  // once, also while she still thinks.
  const before = $derived(vesta.turns.filter((turn) => turn !== last));
  let log = $state<HTMLElement | null>(null);
  $effect(() => {
    if (before.length) log?.scrollTo({ top: 0 }); // it is laid out from the bottom: 0 is the newest
  });
  // An emergency shows also while she thinks.
  const shown = $derived(
    (vesta.phase === "thinking" || vesta.phase === "hearing") && orb !== "emergency" ? "thinking" : orb,
  );
  const look = $derived(orbLook(shown, level));
  // What she does now, in words next to her name (E10.4): the same as her Orb shows.
  const doingWords = $derived(t(`ui.vesta.now.${doing(shown, vesta.phase, speaking)}`));
  // Her own buttons are always there, also while she listens (E10.30).
  const hers = $derived(Boolean(vesta.ask || vesta.offer || vesta.confirm || (vesta.choices && onchoice)));
  const seconds = $derived(Math.ceil((left * listenMs) / 1000));
  const HOUSE = { top: 215, bottom: 742 }; // the part of the drawn house that shows
</script>

{#snippet sign(path: string)}
  <svg class="sign" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={path} /></svg>
{/snippet}

<!-- svelte-ignore a11y_click_events_have_key_events -->
<div class="backdrop" role="presentation" onclick={onclose}>
  <div
    class="window"
    class:pictured={room || scene}
    role="dialog"
    aria-modal="true"
    aria-label={name}
    tabindex="-1"
    style:--hers={look.color}
    style:--deep={look.deep}
    use:trap
    onclick={(e) => e.stopPropagation()}
    onkeydown={(e) => {
      if (e.key !== "Escape") return;
      e.preventDefault(); // it was for this window, not for the page under it
      onclose();
    }}
  >
    <!-- Close and her voice: big enough to see and to hit at a glance (B-379). -->
    <button class="close" aria-label={t("ui.close")} onclick={onclose}>
      <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
    </button>
    <!-- Her voice off or on for this device, in one tap (E10.20) – only where you can answer
         her: a device with a microphone (E10.49). -->
    {#if canListen()}
    <button class="speaker" aria-pressed={!aloud} aria-label={aloud ? t("ui.vesta.mute") : t("ui.vesta.unmute")} title={aloud ? t("ui.vesta.mute") : t("ui.vesta.unmute")} onclick={() => onaloud(!aloud)}>
      {#if aloud}
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9H4z" /><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11" /></svg>
      {:else}
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9H4z" /><path d="M17 9l5 6M22 9l-5 6" /></svg>
      {/if}
    </button>
    {/if}

    <section class="her">
      <div class="orb">
        <Orb state={shown} level={Math.max(level, 2)} size={176} {speaking} {voice} {listening} label="{name} · {doingWords}. {t('orb.tap_hint')}" ontap={tapped} />
      </div>
      <div class="state">
        <p class="name">{name} <span class="doing">· {doingWords}</span></p>
        {#if listening}
          <p class="status" role="status">{t("ui.vesta.listening")}</p>
        {:else if vesta.phase === "hearing"}
          <p class="status" role="status">{t("ui.vesta.hearing")}</p>
        {:else if vesta.phase === "thinking" && !last}
          <p class="status" role="status">{t("orb.thinking")}</p>
        {/if}
        {#if listening || speaking}
          <div class="meter" aria-hidden="true">
            {#each bars as bar, i (i)}
              <span style:transform="scaleY({bar})"></span>
            {/each}
          </div>
        {/if}
        {#if vesta.live}
          <!-- You talk freely with her (E10.52): no seconds that run down, one way to stop, and
               where your voice goes as long as it lasts (E15.12). -->
          <p class="hint">{t("ui.vesta.live")}</p>
          <div class="ends"><button onclick={oncancel}>{t("ui.vesta.hang_up")}</button></div>
          <p class="hint google">{t("ui.vesta.live_google")}</p>
        {:else if listening}
          <div class="time" role="progressbar" aria-valuemin="0" aria-valuemax={listenMs / 1000} aria-valuenow={seconds} aria-label={t("ui.vesta.seconds", { n: seconds })}>
            <span style:transform="scaleX({left})"></span>
          </div>
          <p class="seconds">{t("ui.vesta.seconds", { n: seconds })}</p>
          <div class="ends">
            <!-- With her own buttons only Stop: the rest would be more buttons than answers. -->
            {#if !hers}
              <button class="primary" onclick={onfinish}>{t("ui.vesta.done")}</button>
              {#if onmoretime}<button onclick={onmoretime}>{t("ui.vesta.more_time")}</button>{/if}
            {/if}
            <button onclick={oncancel}>{t("ui.vesta.stop")}</button>
          </div>
        {/if}
        {#if !speaking && vesta.phase === "idle" && canlisten && !vesta.noMic}
          <!-- She listens after a tap (E10.30): this tells how. -->
          <p class="hint again">{t(vesta.ask || vesta.confirm || vesta.offer ? "ui.vesta.answer_hint" : "orb.tap_hint")}</p>
        {/if}
      </div>
    </section>

    <section class="about">
      {#if room}
        <!-- The room as it is now: after your answer you see there what it did. Its words say the
             same, so the drawing itself is only to look at. -->
        <div class="picture" data-room={room.id}>
          <RoomDrawing kind={room.drawing ?? room.role} look={lookOf(room, day)} lamps />
          <span class="dim" style:opacity={dimmed(room) * 0.55} aria-hidden="true"></span>
          <p class="where"><strong>{room.name}</strong>{room.summary ? ` · ${room.summary}` : ""}</p>
        </div>
      {:else if scene}
        <div class="picture house" data-room=""><LivingHouse {scene} fit={HOUSE} vesta={look.color} {t} moving={false} /></div>
      {/if}
      <div class="talk">
        {#if last}
          <!-- An AI's answer as it is written grows here; her answer replaces it (E10.19). -->
          <p class="subtitle" class:partial={last.partial} class:long={last.text.length > 140} aria-live={last.partial ? "off" : "polite"}>{last.text}</p>
          {#if last.ai}<p class="via">{t("ui.vesta.via_ai")}</p>{/if}
          {#if last.more}
            <button class="read" onclick={() => last.more && onmore(last.more)}>{t("ui.vesta.more")}</button>
          {/if}
        {/if}

        {#if vesta.ask}
          {#if vesta.ask.actions.includes("why")}
            <!-- No answer but a question back (E10.18): small, beside hers. -->
            <button class="why" onclick={() => onask("why", word("why"))}>{@render sign(signOf("why"))}<span>{word("why")}</span></button>
          {/if}
          <div class="buttons">
            {#each vesta.ask.actions.filter((a) => a !== "why") as action, i (action)}
              <button class:primary={i === 0} onclick={() => onask(action, word(action))}>{@render sign(signOf(action, vesta.ask.softer))}<span>{word(action)}</span></button>
            {/each}
          </div>
        {/if}
        {#if vesta.offer}
          <div class="buttons">
            <button class="primary" onclick={onopen}>{@render sign(signOf("yes"))}<span>{t("ui.vesta.open")}</span></button>
            <button onclick={() => ondecline(t("ui.no"))}>{@render sign(signOf("no"))}<span>{t("ui.no")}</span></button>
          </div>
        {/if}
        {#if vesta.confirm}
          <div class="buttons">
            <button class="primary" onclick={() => onanswer(true, t("ui.yes"))}>{@render sign(signOf("yes"))}<span>{t("ui.yes")}</span></button>
            <button onclick={() => onanswer(false, t("ui.no"))}>{@render sign(signOf("no"))}<span>{t("ui.no")}</span></button>
          </div>
        {/if}
        {#if vesta.undo && onundo}
          <div class="buttons">
            <button onclick={() => onundo(t("ui.undo"))}>{@render sign(signOf("undo"))}<span>{t("ui.undo")}</span></button>
          </div>
        {/if}
        {#if vesta.choices && onchoice}
          <!-- Her choices (E10.18): after a tap without an AI, or the AI asking back. -->
          <div class="modes" role="group" aria-label={t("ui.vesta.choices")}>
            {#each vesta.choices as choice (choice.id)}
              <button class="mode" onclick={() => onchoice?.(choice)}>{choice.text}</button>
            {/each}
          </div>
        {/if}
        {#if onmode && !listening && !vesta.ask && !vesta.offer && !vesta.confirm && !vesta.undo}
          <div class="modes" role="group" aria-label={t("ui.vesta.modes")}>
            {#if away}
              <button class="mode" onclick={() => onmode?.("home")}>{t("ui.vesta.mode.home")}</button>
            {:else}
              <button class="mode" onclick={() => onmode?.("vacation")}>{t("ui.vesta.mode.vacation")}</button>
              <button class="mode" onclick={() => onmode?.("guests")}>{t("ui.vesta.mode.guests")}</button>
            {/if}
          </div>
        {/if}
        {#if vesta.noMic && vesta.micHelp}
          {@const help = vesta.micHelp}
          <div class="mic" role="status">
            <p class="micTitle">{t("ui.mic.title")}</p>
            <p>{t(`ui.mic.${help.problem}`)}</p>
            {#if help.problem === "denied"}
              <p class="steps">{t(`ui.mic.steps.${help.browser}`)}</p>
            {:else if help.problem === "insecure"}
              <!-- At home the HA app often uses the plain http address: say how to switch to https. -->
              <p class="steps">{t(help.browser === "ha_ios" || help.browser === "ha_android" ? `ui.mic.insecure_${help.browser}` : "ui.mic.insecure_browser")}</p>
            {/if}
            <p class="hint">{t("ui.mic.assist")}</p>
            {#if help.problem !== "insecure" && help.problem !== "no_device"}
              <button class="retry" onclick={onretry}>{t("ui.mic.retry")}</button>
            {/if}
          </div>
        {:else if vesta.noMic}
          <p class="hint">{t("ui.mic.short")}</p>
        {/if}
      </div>
      {#if before.length}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div class="log" role="log" aria-live="off" aria-label={t("ui.vesta.conversation")} tabindex="0" bind:this={log}>
          <ol class="turns">
            {#each before as turn, i (i)}
              <li class:you={turn.who === "you"}>
                <strong>{turn.who === "you" ? t("ui.vesta.you") : name}</strong>
                {turn.who === "you" ? `“${turn.text}”` : turn.text}
              </li>
            {/each}
          </ol>
        </div>
      {/if}
    </section>

    <!-- Typing is always there, also while she listens: a tap in the field stops her listening,
         and the window stays open while you are at it (E10.15: no separate talk bar any more). -->
    <!-- While she asks, her buttons are enough without an AI; with an AI you may also answer
         in your own words (E10.18). -->
    {#if (!vesta.confirm && !vesta.ask && !vesta.offer) || ai}
      <form class="type" onsubmit={type}>
        <label class="sr" for="vesta-type">{t("ui.vesta.type")}</label>
        <input id="vesta-type" bind:this={field} bind:value={typed} placeholder={t("ui.vesta.type")} maxlength="500" autocomplete="off" enterkeyhint="send"
          onfocus={() => ontyping(true)} oninput={() => ontyping(true)} onblur={() => { if (!typed.trim()) ontyping(false); }} />
        <button type="submit" aria-label={t("ui.send")} disabled={!typed.trim()}>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12h15M13 6l6 6-6 6" /></svg>
        </button>
      </form>
    {/if}
  </div>
</div>

<style>
  .backdrop { position: fixed; inset: 0; z-index: 40; display: flex; align-items: center; justify-content: center; padding: 12px; background: rgba(6, 9, 17, 0.8); }
  .window { position: relative; width: min(520px, 100%); max-height: calc(100dvh - 24px); overflow: auto; display: grid; grid-template-columns: minmax(0, 1fr); border-radius: 28px; background: var(--surface); border: 1px solid var(--line); box-shadow: 0 30px 90px rgba(0, 0, 0, 0.55); outline: none; }
  .close, .speaker { position: absolute; z-index: 2; top: 14px; width: 52px; height: 52px; border-radius: 26px; border: 1px solid var(--line); background: var(--raised); color: var(--text); display: grid; place-items: center; cursor: pointer; }
  .close { right: 14px; }
  .speaker { left: 14px; }
  .speaker[aria-pressed="true"] { color: var(--accent); }

  /* Vesta: her own light behind her, calmer on a light screen. */
  .her { min-width: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; padding: 14px 16px; text-align: center; background: var(--raised); background: radial-gradient(circle at 50% 36%, light-dark(color-mix(in srgb, var(--hers) 26%, var(--surface)), color-mix(in srgb, var(--deep) 88%, var(--ink))) 0%, light-dark(var(--raised), var(--ink)) 92%); }
  .orb { display: grid; margin: -14px 0 -8px; }
  .orb :global(button) { zoom: 0.55; }
  .state { min-width: 0; width: 100%; display: flex; flex-direction: column; align-items: center; gap: 8px; }
  .name { margin: 0; color: var(--text); font-weight: 600; font-size: calc(14px * var(--text-scale)); letter-spacing: 0.04em; text-transform: uppercase; }
  .doing { font-weight: 400; font-size: calc(15px * var(--text-scale)); letter-spacing: normal; text-transform: none; }
  .status { margin: 0; font-family: var(--font-display); font-size: calc(20px * var(--text-scale)); font-weight: 600; }
  .meter { display: flex; gap: 6px; align-items: center; height: 34px; }
  .meter span { display: block; width: 7px; height: 34px; border-radius: 4px; background: var(--accent); transform-origin: center; }
  .time { width: min(200px, 70%); height: 5px; border-radius: 3px; background: var(--line); overflow: hidden; }
  .time span { display: block; height: 100%; background: var(--accent); transform-origin: left; }
  .ends { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
  .ends button { min-height: 44px; padding: 0 18px; border-radius: 22px; border: 1px solid var(--edge); background: var(--surface); color: var(--text); font: inherit; font-size: calc(15px * var(--text-scale)); cursor: pointer; }
  .ends .primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 600; }

  /* What it is about, in a drawing, and what she says. */
  .about { min-width: 0; display: flex; flex-direction: column; }
  .picture { position: relative; flex: none; height: 150px; overflow: hidden; background: var(--raised); }
  .picture::after { content: ""; position: absolute; inset: auto 0 0; height: 34%; background: linear-gradient(transparent, var(--surface)); pointer-events: none; }
  .dim { position: absolute; inset: 0; background: #070b18; transition: opacity 0.8s; }
  .where { position: absolute; z-index: 1; left: 16px; bottom: 6px; max-width: calc(100% - 32px); margin: 0; padding: 5px 13px; border-radius: 16px; background: rgba(10, 14, 25, 0.86); color: #e7ebf6; font-size: calc(14px * var(--text-scale)); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .where strong { font-weight: 600; }
  .talk { min-width: 0; display: flex; flex-direction: column; gap: 12px; padding: 16px 18px 18px; }
  .subtitle { margin: 0; font-family: var(--font-display); font-weight: 600; font-size: calc(21px * var(--text-scale)); line-height: 1.35; letter-spacing: -0.01em; text-wrap: pretty; overflow-wrap: anywhere; }
  .subtitle.long { font-family: var(--font-body); font-weight: 400; font-size: calc(18px * var(--text-scale)); line-height: 1.5; letter-spacing: normal; }
  .subtitle.partial { color: var(--muted); }
  .via { margin: -4px 0 0; color: var(--ai); font-size: calc(12px * var(--text-scale)); letter-spacing: 0.03em; }
  .buttons { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .buttons button { min-width: 0; min-height: 54px; padding: 8px 14px; border-radius: 18px; border: 1.5px solid var(--edge); background: var(--raised); color: var(--text); font: inherit; font-weight: 500; font-size: calc(16px * var(--text-scale)); line-height: 1.25; text-align: left; display: flex; align-items: center; gap: 11px; cursor: pointer; }
  .buttons span { min-width: 0; overflow-wrap: anywhere; }
  .sign { flex: none; }
  .why { align-self: flex-start; min-height: 44px; margin: -4px 0; padding: 0 16px 0 12px; border-radius: 22px; border: 1px solid var(--line); background: transparent; color: var(--accent); font: inherit; font-weight: 600; font-size: calc(15px * var(--text-scale)); display: flex; align-items: center; gap: 8px; cursor: pointer; }
  .buttons .primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 600; }
  .modes { display: flex; flex-wrap: wrap; gap: 8px; }
  .mode { min-height: 46px; padding: 0 18px; border-radius: 23px; border: 1.5px solid var(--edge); background: var(--surface); color: var(--text); cursor: pointer; font: inherit; font-size: calc(15px * var(--text-scale)); }
  /* The conversation: laid out from the bottom, so the newest words are in sight by themselves. */
  .log { min-width: 0; margin: 0 18px; border-top: 1px solid var(--line); outline-offset: -2px; }
  .turns { list-style: none; margin: 0 0 auto; padding: 12px 0; display: flex; flex-direction: column; gap: 6px; }
  .turns li { align-self: flex-start; max-width: 88%; padding: 8px 14px; border-radius: 16px 16px 16px 5px; background: var(--raised); font-size: calc(15px * var(--text-scale)); overflow-wrap: anywhere; }
  .turns li.you { align-self: flex-end; border-radius: 16px 16px 5px 16px; background: transparent; border: 1px solid var(--line); font-style: italic; }
  .turns strong { display: block; font-size: calc(12px * var(--text-scale)); color: var(--muted); font-style: normal; }
  .hint { margin: 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .her .hint { color: var(--text); }
  .her .google { color: var(--muted); font-size: calc(13px * var(--text-scale)); }
  .mic { padding: 14px 16px; border-radius: 16px; background: var(--raised); display: flex; flex-direction: column; gap: 6px; }
  .mic p { margin: 0; font-size: calc(15px * var(--text-scale)); line-height: 1.45; }
  .mic .micTitle { font-weight: 600; font-size: calc(16px * var(--text-scale)); }
  .steps { padding: 8px 10px; border-radius: 10px; border: 1px solid var(--line); }
  .retry { align-self: flex-start; min-height: 44px; padding: 0 18px; border-radius: 22px; border: 1px solid var(--accent); background: transparent; color: var(--accent); font-size: calc(15px * var(--text-scale)); cursor: pointer; margin-top: 4px; }
  .read { align-self: flex-start; min-height: 44px; padding: 0 18px; border-radius: 22px; border: 1px solid var(--accent); background: transparent; color: var(--accent); font-size: calc(15px * var(--text-scale)); cursor: pointer; }
  .type { min-width: 0; display: flex; gap: 8px; align-items: center; margin: 0 18px 18px; border: 1px solid var(--edge); border-radius: 26px; padding: 3px 3px 3px 18px; background: var(--surface); }
  .type:focus-within { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .type input { flex: 1; min-width: 0; height: 44px; border: none; background: transparent; color: var(--text); font: inherit; font-size: calc(16px * var(--text-scale)); outline: none; }
  .type input::placeholder { color: var(--muted); }
  .type button { width: 44px; height: 44px; border-radius: 22px; border: none; background: var(--accent); color: var(--on-accent); display: grid; place-items: center; cursor: pointer; flex: none; }
  .type button:disabled { background: var(--raised); color: var(--muted); cursor: default; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  .seconds { display: none; margin: 0; font-size: calc(14px * var(--text-scale)); }

  /* High enough to keep her, the room and her answer in place: only the conversation scrolls.
     On a lower screen – a phone on its side – the window scrolls as a whole. */
  @media (min-height: 600px), (min-width: 840px) and (min-height: 480px) {
    .window { overflow: hidden; grid-template-rows: auto minmax(0, 1fr) auto; }
    .about { min-height: 0; }
    .talk { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
    .about:has(.log) .talk { flex-grow: 0; }
    .log { flex: 1 1000 auto; min-height: 92px; overflow-y: auto; overscroll-behavior: contain; display: flex; flex-direction: column-reverse; }
  }
  /* A phone: her choices on one row each to swipe, so they and the talk both fit; on a smaller
     phone she and the room are smaller too, from the start, so nothing jumps while you talk. */
  @media (max-width: 839.98px) and (min-height: 600px) {
    .window:has(.log) { height: min(900px, 100dvh - 24px); } /* it does not grow line by line */
    .picture { height: 140px; }
    .about:has(.log) .modes { flex: none; flex-wrap: nowrap; overflow-x: auto; margin: 0 -18px; padding: 0 18px; scrollbar-width: none; }
    .about:has(.log) .mode { flex: none; }
  }
  @media (max-width: 839.98px) and (min-height: 600px) and (max-height: 799.98px) {
    .picture { height: 100px; }
    .orb :global(button) { zoom: 0.4; }
    .about:has(.log) .talk { gap: 8px; padding: 10px 18px 12px; }
    .log { min-height: 76px; }
  }

  /* With room: Vesta on the left, the room on the right (the administrator's choice). */
  @media (min-width: 840px) and (min-height: 480px) {
    .window { width: min(1120px, 100%); height: min(680px, 100dvh - 24px); overflow: hidden; border-radius: 36px; grid-template-columns: minmax(270px, 32%) minmax(0, 1fr); grid-template-rows: minmax(0, 1fr) auto; }
    .window::before { content: ""; grid-area: 1 / 1 / 3 / 2; background: var(--raised); background: radial-gradient(circle at 50% 40%, light-dark(color-mix(in srgb, var(--hers) 26%, var(--surface)), color-mix(in srgb, var(--deep) 88%, var(--ink))) 0%, light-dark(var(--raised), var(--ink)) 92%); transition: background 0.6s; }
    .her { grid-area: 1 / 1; background: none; padding: 70px 18px 10px; gap: 14px; }
    .orb { margin: -20px 0; }
    .orb :global(button) { zoom: 1; }
    .status { font-size: calc(23px * var(--text-scale)); }
    .about { grid-area: 1 / 2 / 3 / 3; }
    .type { grid-area: 2 / 1; margin: 8px 22px 24px; background: light-dark(var(--surface), rgba(10, 14, 25, 0.55)); }
    .picture { height: clamp(150px, 43%, 300px); }
    .where { left: 30px; font-size: calc(15px * var(--text-scale)); }
    .talk { gap: 16px; padding: 20px 32px 28px; }
    .about:has(.log) .talk { padding-bottom: 18px; }
    .log { margin: 0 32px 16px; }
    .window:not(.pictured) .talk { padding-top: 84px; }
    .subtitle { font-size: calc(27px * var(--text-scale)); }
    .subtitle.long { font-size: calc(19px * var(--text-scale)); }
    .buttons { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: auto; }
    .buttons button { min-height: 60px; padding: 8px 18px; border-radius: 20px; font-size: calc(17px * var(--text-scale)); }
  }
  @media (prefers-reduced-motion: reduce) {
    .meter, .time { display: none; }
    .seconds { display: block; } /* the countdown as a number, nothing moving (17.13) */
  }
</style>
