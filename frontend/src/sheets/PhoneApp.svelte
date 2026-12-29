<script lang="ts">
  // Notices while the phone app is closed (E11.65, design 180.5): the key of the Apple account
  // the app belongs to, kept with the one Bewaren of House settings (E5.18), and one to try.
  import { keyIdOf, type PhoneAppForm, phoneAppForm } from "../lib/phone_app";
  import type { HouseSettings } from "../lib/types";
  import type { T } from "../lib/ui";
  import { untrack } from "svelte";

  interface Props {
    settings: HouseSettings; // as kept now
    chosen: PhoneAppForm; // chosen in this window, not kept yet
    onedit: (form: PhoneAppForm) => void; // the window keeps it
    t: T;
    send: (message: Record<string, unknown>) => void;
    get: (what: string) => void;
    lang: string;
  }
  let { settings, chosen, onedit, t, send, get, lang }: Props = $props();
  const kept = $derived(settings.phoneApp);
  let form = $state<PhoneAppForm>(untrack(() => ({ ...phoneAppForm(settings.phoneApp), ...$state.snapshot(chosen) })));
  let picker: HTMLInputElement | undefined = $state();
  let trying = $state(false);
  const edited = () => onedit($state.snapshot(form));

  async function read(): Promise<void> {
    const file = picker?.files?.[0];
    if (!file) return;
    form.key = (await file.text()).slice(0, 4000);
    form.file = file.name;
    form.keyId = keyIdOf(file.name) || form.keyId;
    form.forget = false;
    edited();
  }
  function tryOut(): void {
    trying = true;
    send({ type: "phone_push_try" });
    setTimeout(() => (trying = false), 4000);
  }
  let removing = $state(""); // which phone, until a yes
  function remove(person: string, phone: string): void {
    send({ type: "phone_push_remove", person, phone });
    removing = "";
    setTimeout(() => get("settings"), 300);
  }
  const day = (at: string | null) => (at ? new Date(at).toLocaleDateString(lang, { day: "numeric", month: "long" }) : "–");
</script>

{#if kept}
  <section data-section="phone_app">
    <p class="muted" data-status={kept.status}>{t(`ui.settings.phone_app.status.${kept.status}`, { count: kept.phones })}</p>
    <p>{t("ui.settings.phone_app.about")}</p>
    <p class="muted">{t("ui.settings.phone_app.who")}</p>
    <div class="field">
      <span>{t("ui.settings.phone_app.file")} {kept.hasKey && !form.forget && !form.file ? `(${t("ui.settings.phone_app.saved")})` : ""}</span>
      <input class="hidden" type="file" accept=".p8" bind:this={picker} onchange={read} tabindex="-1" aria-hidden="true" />
      <button onclick={() => picker?.click()}>{t("ui.settings.phone_app.choose")}</button>
      {#if form.file}<span>{t("ui.settings.phone_app.chosen", { name: form.file })}</span>{/if}
    </div>
    <p class="muted">{t("ui.settings.phone_app.file_hint")}</p>
    <label class="field">{t("ui.settings.phone_app.key_id")}
      <input type="text" bind:value={form.keyId} maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" onchange={edited} />
    </label>
    <p class="muted">{t("ui.settings.phone_app.key_id_hint")}</p>
    <label class="field">{t("ui.settings.phone_app.team_id")}
      <input type="text" bind:value={form.teamId} maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" onchange={edited} />
    </label>
    <p class="muted">{t("ui.settings.phone_app.team_id_hint")}</p>
    {#if kept.list.length}
      <h3>{t("ui.settings.phone_app.phones")}</h3>
      <ul>
        {#each kept.list as one (one.person + one.phone)}
          <li>
            <span>{t("ui.settings.phone_app.phone_seen", { name: one.name || t("ui.settings.phone_app.phone_unknown"), date: day(one.seen) })}</span>
            {#if removing === one.person + one.phone}
              <button class="link" onclick={() => remove(one.person, one.phone)}>{t("ui.yes")}</button>
              <button class="link" onclick={() => (removing = "")}>{t("ui.no")}</button>
            {:else}
              <button class="link" onclick={() => (removing = one.person + one.phone)}>{t("ui.settings.phone_app.phone_remove")}</button>
            {/if}
          </li>
        {/each}
      </ul>
      <p class="muted">{t("ui.settings.phone_app.phone_lost")}</p>
    {/if}
    {#if form.forget}<p class="warn">{t("ui.settings.phone_app.removed")}</p>
    {:else if kept.hasKey}
      <button onclick={tryOut} disabled={trying}>{t(trying ? "ui.settings.phone_app.trying" : "ui.settings.phone_app.try")}</button>
      <button class="link" onclick={() => { form = { ...phoneAppForm(kept), forget: true }; edited(); }}>{t("ui.settings.phone_app.remove")}</button>
    {/if}
  </section>
{/if}

<style>
  section { display: flex; flex-direction: column; gap: 8px; padding-bottom: 8px; }
  p, ul { margin: 0; }
  h3 { margin: 8px 0 0; font-size: calc(14px * var(--text-scale)); color: var(--muted); font-weight: 600; }
  ul { padding: 0; list-style: none; }
  li { display: flex; flex-wrap: wrap; gap: 4px 16px; align-items: center; justify-content: space-between; min-height: 44px; border-bottom: 1px solid var(--line); }
  .muted { color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .field { display: flex; flex-direction: column; gap: 4px; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .hidden { display: none; }
  input { min-height: 44px; border-radius: 12px; border: 1px solid var(--edge); background: var(--raised); color: var(--text); padding: 0 12px; font: inherit; }
  button { min-height: 44px; align-self: flex-start; padding: 0 16px; border-radius: 22px; border: 1px solid var(--line); background: var(--raised); color: var(--text); cursor: pointer; font: inherit; }
  .link { border: none; background: none; color: var(--accent); font-weight: 600; padding: 0; }
  .warn { color: var(--error); font-weight: 600; }
</style>
