<script lang="ts">
  // The one Bewaren of a window (E5.18, audit P2-46), at the foot of it and always in sight, also
  // halfway a long list. It says when there is something to keep; the button always works, so a
  // number still being typed is kept too. `ask`: what needs a yes first, such as another language
  // for the house (E10.13).
  import type { T } from "../lib/ui";

  interface Props {
    open: boolean; // something changed and is not kept yet
    busy: boolean;
    ask?: string;
    t: T;
    onsave: () => void;
  }
  let { open, busy, ask = "", t, onsave }: Props = $props();
  let asking = $state(false);
  $effect(() => {
    if (!ask || !open) asking = false;
  });
</script>

<div class="save" data-save>
  {#if asking && ask}
    <div class="ask" role="group" aria-label={ask}>
      <p>{ask}</p>
      <button type="button" class="primary" disabled={busy} onclick={() => { asking = false; onsave(); }}>{t("ui.yes")}</button>
      <button type="button" onclick={() => (asking = false)}>{t("ui.no")}</button>
    </div>
  {:else}
    <p role="status">{open ? t("ui.unsaved") : ""}</p>
    <button type="button" class="primary" disabled={busy} aria-busy={busy} onclick={() => (ask ? (asking = true) : onsave())}>{t("ui.save")}</button>
  {/if}
</div>

<style>
  .save { position: sticky; bottom: -20px; z-index: 1; margin: 0 -20px -20px; padding: 10px 20px 14px; display: flex; align-items: center; justify-content: flex-end; gap: 12px; background: var(--surface); border-top: 1px solid var(--line); }
  @media (min-width: 900px) { .save { border-radius: 0 0 21px 21px; } } /* the corners of the window */
  p { margin: 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .ask { flex: 1; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
  .ask p { flex-basis: 100%; color: var(--text); }
  button { min-height: 44px; padding: 0 18px; border-radius: 22px; border: 1px solid var(--edge); background: var(--raised); color: var(--text); cursor: pointer; font: inherit; }
  .primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
  .primary:disabled { opacity: 0.5; cursor: default; }
</style>
