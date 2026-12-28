<script lang="ts">
  // Vesta's name and voice (E10.1, E10.12) – in House settings and when setting up (E13.9): one
  // component, so the setting is in one place. House settings keeps it with the one Bewaren of
  // that window (E5.18); a step of setting up keeps each answer as you give it.
  import type { HouseSettings } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    settings: HouseSettings; // with what was changed here and not kept yet
    name: string; // hers, as it is kept
    t: T;
    setting: (key: string, value: unknown, view: (now: HouseSettings) => HouseSettings, what?: string) => void;
    houseLanguage?: boolean; // House settings: the language of the house can change (E10.13)
  }
  let { settings, name, t, setting, houseLanguage = false }: Props = $props();

  // Vesta's name and voice (E10.1, E10.12): the recommended voice is the one of HouseMind's own
  // Assist pipeline in HA; choosing another one is the administrator's call.
  const vesta = $derived(settings?.vesta);
  type Vesta = NonNullable<HouseSettings["vesta"]>;
  const change = (part: Partial<Vesta>) => (now: HouseSettings): HouseSettings => (now.vesta ? { ...now, vesta: { ...now.vesta, ...part } } : now);
  const voiceNow = $derived(vesta?.chosen ?? vesta?.recommended ?? null);
  const engineNow = $derived(vesta?.engines.find((e) => e.id === voiceNow?.engine));
  function chooseEngine(id: string): void {
    if (!vesta) return;
    const engine = vesta.engines.find((e) => e.id === id);
    // Empty: back to the recommended voice.
    const chosen = id === "" ? null : { engine: id, language: vesta.language, voice: engine?.voices[0]?.id ?? null };
    setting("vesta_voice", chosen, change({ chosen }), "ui.settings.vesta.voice");
  }
  function chooseVoice(id: string): void {
    if (!voiceNow) return;
    const chosen = { engine: voiceNow.engine, language: vesta?.language ?? null, voice: id || null };
    setting("vesta_voice", chosen, change({ chosen }), "ui.settings.vesta.voice");
  }
  function allowNames(id: string, yes: boolean): void {
    const engines = vesta?.engines.map((e) => (e.id === id ? { ...e, names: yes } : e)) ?? [];
    setting("cloud_names", { [id]: yes }, change({ engines }), "ui.settings.vesta.cloud_names");
  }
</script>

{#if vesta}
  <section data-section="vesta">
    <h3>{name}</h3>
    <p class="muted">{t("ui.settings.vesta.hint", { name })}</p>
    <label class="field">{t("ui.settings.vesta.name")}
      <input maxlength="24" value={vesta.name} onchange={(e) => { const typed = e.currentTarget.value.trim(); setting("vesta_name", typed, change({ name: typed }), "ui.settings.vesta.name"); }} />
    </label>
    <label class="field">{t("ui.settings.vesta.engine")}
      <select value={vesta.chosen ? vesta.chosen.engine : ""} onchange={(e) => chooseEngine(e.currentTarget.value)}>
        <option value="">{t("ui.settings.vesta.recommended")}{vesta.recommended ? ` (${vesta.engines.find((x) => x.id === vesta.recommended?.engine)?.name ?? vesta.recommended.engine}${vesta.recommended.voice ? ", " + vesta.recommended.voice : ""})` : ""}</option>
        {#each vesta.engines as engine (engine.id)}
          <option value={engine.id}>{engine.name}</option>
        {/each}
      </select>
    </label>
    {#if vesta.chosen && engineNow?.voices.length}
      <label class="field">{t("ui.settings.vesta.voice")}
        <select value={vesta.chosen.voice ?? ""} onchange={(e) => chooseVoice(e.currentTarget.value)}>
          {#each engineNow.voices as voice (voice.id)}
            <option value={voice.id}>{voice.name}</option>
          {/each}
        </select>
      </label>
    {/if}
    {#each vesta.engines.filter((e) => e.cloud && (e.id === engineNow?.id || e.speaks)) as abroad (abroad.id)}
      <!-- First names and appointments go to that cloud only after this yes (E10.12). -->
      <label class="check"><input type="checkbox" checked={abroad.names ?? false} onchange={(e) => allowNames(abroad.id, e.currentTarget.checked)} /> {t("ui.settings.vesta.cloud_names")}</label>
      <p class="muted">{t("ui.settings.vesta.cloud_names_hint", { name, engine: abroad.name })}</p>
    {/each}
    {#if houseLanguage}
      <p class="muted">{t("ui.settings.vesta.house_language_hint", { name })}</p>
      <label class="field">{t("ui.settings.vesta.house_language")}
        <!-- A yes or no first (E10.13): Bewaren asks it. -->
        <select value={vesta.houseLanguage} onchange={(e) => { const code = e.currentTarget.value; setting("house_language", code, change({ houseLanguage: code }), "ui.settings.vesta.house_language"); }}>
          {#each Object.entries(vesta.languages) as [code, title] (code)}<option value={code}>{title}</option>{/each}
        </select>
      </label>
    {/if}
  </section>
{/if}

<style>
  section { display: flex; flex-direction: column; gap: 8px; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
  h3 { margin: 0; font-size: calc(14px * var(--text-scale)); color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; }
  .muted { margin: 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .field { display: flex; flex-direction: column; gap: 4px; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .check { display: flex; align-items: center; gap: 10px; min-height: 44px; }
  select, input:not([type="checkbox"]) { min-height: 44px; border-radius: 12px; border: 1px solid var(--edge); background: var(--raised); color: var(--text); padding: 0 12px; font: inherit; }
</style>
