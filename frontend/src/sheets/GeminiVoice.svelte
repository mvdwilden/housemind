<script lang="ts">
  // Vesta's voice from Google Gemini (E10.50, E12.22, E15.12): the key and the amount per month,
  // kept with the one Bewaren of House settings (E5.18). Then one yes, with what goes to Google
  // of an example; only after it the key is used, and a voice can be chosen and heard.
  import { askSample, type GeminiConfig, geminiConfig } from "../lib/gemini";
  import { money } from "../lib/numbers";
  import { SILENT } from "../lib/voice";
  import type { HouseSettings } from "../lib/types";
  import type { T } from "../lib/ui";
  import { untrack } from "svelte";

  interface Props {
    settings: HouseSettings; // as kept now
    chosen: GeminiConfig; // chosen in this window, not kept yet
    chosenKey: string;
    onedit: (config: GeminiConfig, key: string) => void; // the window keeps it
    name: string; // hers
    t: T;
    send: (message: Record<string, unknown>) => void;
    get: (what: string) => void;
  }
  let { settings, chosen, chosenKey, onedit, name, t, send, get }: Props = $props();
  const kept = $derived(settings.gemini);
  let form = $state<GeminiConfig>(untrack(() => ({ ...geminiConfig(settings.gemini), ...$state.snapshot(chosen) })));
  let key = $state(untrack(() => chosenKey));
  let busy = $state(false);
  let error = $state("");
  let sound: HTMLAudioElement | undefined = $state();
  let playing = "";
  const voices = $derived(kept?.voices ?? []);
  const usable = $derived(kept?.consent === true && kept.hasKey && !form.forget && !key.trim());
  const edited = () => onedit($state.snapshot(form), key);

  async function listen(): Promise<void> {
    const voice = form.voice || voices[0]?.id;
    if (!voice || busy) return;
    [busy, error] = [true, ""];
    if (sound) {
      // Inside the tap itself, so an iPhone lets the sample play when it arrives.
      sound.src = SILENT;
      sound.play().catch(() => undefined);
    }
    const answer = await askSample(voice);
    busy = false;
    if (typeof answer === "string") {
      error = answer;
      return;
    }
    URL.revokeObjectURL(playing);
    playing = URL.createObjectURL(answer);
    if (sound) {
      sound.src = playing;
      await sound.play().catch((why: unknown) => {
        if ((why as Error)?.name !== "AbortError") error = "silent"; // it came, and cannot be heard here
      });
    }
  }
  $effect(() => () => URL.revokeObjectURL(playing));
  function agree(): void {
    send({ type: "voice_consent" });
    setTimeout(() => get("settings"), 300);
  }
  let confirmRestart = $state(false);
  $effect(() => {
    // Home Assistant is getting ready for the voice: the window says it by itself when it is.
    if (kept?.status !== "soon" && kept?.status !== "restart") return;
    const look = setInterval(() => get("settings"), 8000);
    return () => clearInterval(look);
  });
</script>

{#if kept}
  <section data-section="gemini">
    <h3>{t("ui.settings.gemini.title")}</h3>
    <p class="muted" data-status={kept.status}>{t(`ui.settings.gemini.status.${kept.status}`, { name })}</p>
    {#if kept.status === "restart"}
      {#if confirmRestart}
        <p>{t("ui.integration.restart_confirm")}</p>
        <div class="row">
          <button class="primary" onclick={() => { send({ type: "integration", do: "restart", yes: true }); confirmRestart = false; }}>{t("ui.yes")}</button>
          <button onclick={() => (confirmRestart = false)}>{t("ui.no")}</button>
        </div>
      {:else}
        <button onclick={() => (confirmRestart = true)}>{t("ui.integration.restart")}</button>
      {/if}
    {/if}
    {#if kept.enabled && kept.hasKey && (!kept.consent || (kept.talk && !kept.talkConsent) || (kept.names && !kept.namesConsent))}
      <!-- What goes to Google: her words, and in a conversation someone's own voice (E15.12). -->
      <div class="consent">
        {#if !kept.consent}
          <p>{t("ui.settings.gemini.consent", { name })}</p>
          {#if kept.example}<p class="muted">{t("ui.settings.gemini.example", kept.example)}</p>{/if}
        {/if}
        {#if kept.talk && !kept.talkConsent}<p>{t("ui.settings.gemini.talk_consent", { name })}</p>{/if}
        {#if kept.names && !kept.namesConsent}<p>{t("ui.settings.gemini.names_consent", { name })}</p>{/if}
        <p class="muted">{t("ui.settings.gemini.terms")}</p>
        <button class="primary" onclick={agree}>{t("ui.settings.ai_agree")}</button>
      </div>
    {/if}
    <label class="check"><input type="checkbox" bind:checked={form.enabled} onchange={edited} /> {t("ui.settings.gemini.enable", { name })}</label>
    <p class="muted">{t("ui.settings.gemini.hint")}</p>
    {#if form.enabled}
      <label class="field">{t("ui.settings.gemini.key")} {kept.hasKey && !form.forget ? `(${t("ui.settings.ai_key_saved")})` : ""}
        <input type="password" bind:value={key} autocomplete="off" onchange={() => { form.forget = false; edited(); }} />
      </label>
      <p class="muted">{t("ui.settings.gemini.key_where")} {t("ui.settings.gemini.key_shared")}</p>
      {#if form.forget}<p class="warn">{t("ui.settings.gemini.removed")}</p>
      {:else if kept.hasKey}<button class="link" onclick={() => { form.forget = true; key = ""; edited(); }}>{t("ui.settings.gemini.remove_key")}</button>{/if}
      {#if voices.length && usable}
        <div class="field">
          <label for="gemini-voice">{t("ui.settings.gemini.voice")}</label>
          <div class="row">
            <select id="gemini-voice" bind:value={form.voice} onchange={edited}>
              {#each voices as voice, at (voice.id)}
                <option value={at === 0 ? "" : voice.id}>{at === 0 ? t("ui.settings.gemini.recommended", { voice: voice.name }) : voice.name}</option>
              {/each}
            </select>
            <button onclick={listen} disabled={busy}>{t(busy ? "ui.settings.gemini.listening" : "ui.settings.gemini.listen")}</button>
          </div>
        </div>
        <audio bind:this={sound}></audio>
        {#if error}<p class="warn" role="alert">{t(error === "budget" ? "ui.settings.gemini.status.budget" : `ui.settings.gemini.error.${error}`, { name })}</p>{/if}
      {:else if !usable}
        <p class="muted">{t("ui.settings.gemini.no_voices")}</p>
      {/if}
      <label class="check"><input type="checkbox" bind:checked={form.talk} onchange={edited} /> {t("ui.settings.gemini.talk", { name })}</label>
      <p class="muted">{t("ui.settings.gemini.talk_hint", { name })}</p>
      <label class="check"><input type="checkbox" bind:checked={form.names} onchange={edited} /> {t("ui.settings.gemini.names", { name })}</label>
      <p class="muted">{t("ui.settings.gemini.names_hint", { name })}</p>
      <label class="field">{t("ui.settings.gemini.budget")} ({settings.currency})<input type="number" min="0" max={kept.maxBudget} step="0.5" bind:value={form.monthlyBudget} onchange={edited} /></label>
      <p class="muted">{t("ui.settings.gemini.spent", { spent: money(kept.spent, t), budget: money(kept.budget, t) })}</p>
      <p class="muted">{t("ui.settings.gemini.fallback", { name })}</p>
    {/if}
  </section>
{/if}

<style>
  section { display: flex; flex-direction: column; gap: 8px; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
  h3 { margin: 0; font-size: calc(14px * var(--text-scale)); color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; }
  p { margin: 0; }
  .muted { color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .field { display: flex; flex-direction: column; gap: 4px; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .row { display: flex; gap: 8px; flex-wrap: wrap; }
  .row select { flex: 1 1 200px; min-width: 0; }
  select, input:not([type="checkbox"]) { min-height: 44px; border-radius: 12px; border: 1px solid var(--edge); background: var(--raised); color: var(--text); padding: 0 12px; font: inherit; }
  .check { display: flex; gap: 10px; align-items: center; min-height: 44px; }
  .check input { width: 22px; height: 22px; accent-color: var(--accent); flex: none; }
  button { min-height: 44px; padding: 0 16px; border-radius: 22px; border: 1px solid var(--line); background: var(--raised); color: var(--text); cursor: pointer; font: inherit; }
  .primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
  .link { align-self: flex-start; border: none; background: none; color: var(--accent); font-weight: 600; padding: 0; }
  .consent { display: flex; flex-direction: column; gap: 8px; padding: 12px; border-radius: 14px; border: 1px solid var(--learning); }
  .warn { color: var(--error); font-weight: 600; }
</style>
