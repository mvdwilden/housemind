<script lang="ts">
  // The gate's six checks of one decision as a bar (the administrator, 30-11-2026: the list of
  // checks under "De controles" could be "mooier, bijvoorbeeld een balkje met een soort
  // voortgang"). Green: passed; orange with ✕: where it stopped; grey: not reached. No line
  // under it (10-12-2026: "6 van 6 goed" or "Gestopt bij Nu" is what the bar shows already);
  // how far it came is only in its name for a screen reader, and why it stopped is in the line
  // above it, once. A tap on a check says in one sentence what it means. On Expert, as the
  // list was.
  import type { T } from "../lib/ui";

  interface Check { name: string; state: "ok" | "stop" | "none"; means?: string }
  interface Props { checks: Check[]; t: T }
  let { checks, t }: Props = $props();

  let open = $state<number | null>(null);
  const passed = $derived(checks.filter((c) => c.state === "ok").length);
  const stop = $derived(checks.find((c) => c.state === "stop"));
  const summary = $derived(
    stop ? t("ui.logbook.checks_stopped", { step: stop.name }) : t("ui.logbook.checks_of", { n: passed, total: checks.length }),
  );
</script>

<div class="gate" role="group" aria-label={t("ui.logbook.checks_bar", { summary })}>
  <ol class="steps" style="--n: {checks.length}">
    {#each checks as check, i (i)}
      <li class={check.state}>
        <button type="button" aria-pressed={open === i}
          aria-label={`${check.name} – ${t(`ui.logbook.check_${check.state}`)}`}
          onclick={() => (open = open === i ? null : i)}>
          <span class="seg" aria-hidden="true"></span>
          <span class="name" aria-hidden="true">{check.state === "stop" ? `✕ ${check.name}` : check.name}</span>
        </button>
      </li>
    {/each}
  </ol>
  {#if open !== null && checks[open]?.means}
    <p class="means" aria-live="polite"><strong>{checks[open].name}:</strong> {checks[open].means}</p>
  {/if}
</div>

<style>
  .gate { font-size: calc(13px * var(--text-scale)); color: var(--muted); display: flex; flex-direction: column; gap: 4px; margin-top: 2px; }
  .steps { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 4px; max-width: 420px; }
  .steps button { width: 100%; min-height: 36px; padding: 4px 0 0; border: none; background: none; color: inherit; font: inherit; display: flex; flex-direction: column; align-items: stretch; gap: 4px; cursor: pointer; }
  .seg { display: block; height: 6px; border-radius: 3px; background: var(--line); }
  .ok .seg { background: var(--accent); }
  .stop .seg { background: var(--important); }
  .name { text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 0.92em; }
  .ok .name { color: var(--text); }
  .stop .name { color: var(--important); font-weight: 600; }
  .steps button[aria-pressed="true"] .name { text-decoration: underline; text-underline-offset: 3px; }
  .means { margin: 0; }
  .means strong { font-weight: 600; }
</style>
