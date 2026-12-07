<script lang="ts">
  // What the brain thought (E11.30), on Huis the last two things: what, and why in a line under
  // it (E11.28). A tick is done, a question mark was asked, a dash was left; a word for a screen
  // reader says the same. "Meer in Logboek" opens the whole story – saw · thought · did per
  // level, with Why? and Undo – in Logboek (E11.34, B-117).
  import { flowKind, reasonLine } from "../lib/flow";
  import type { MindItem } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    items: MindItem[];
    t: T;
    onmore?: () => void;
    rhythm?: string; // Informed: the rhythm of the house in one sentence (E3.42)
  }
  let { items, t, onmore, rhythm }: Props = $props();
  const MARK = { done: "M6.4 12.4l3.8 3.8 7.2-7.8", wait: "M9.6 9.4a2.5 2.5 0 1 1 3.6 2.3c-.8.4-1.2.9-1.2 1.7M12 16.4v.1", stop: "M7.5 12h9" };
</script>

<section class="card mind" data-tour="mind" aria-label={t("ui.mind.title")}>
  <div class="head">
    <h2>{t("ui.mind.title")}</h2>
    {#if onmore}<button class="link" onclick={onmore}>{t("ui.mind.in_logbook")}</button>{/if}
  </div>
  {#if items.length === 0}
    <p class="why">{t("ui.mind.none")}</p>
  {:else}
    <ul>
      {#each items.slice(0, 2) as item, i (i)}
        {@const kind = flowKind(item.outcome)}
        <li>
          <span class="mark {kind}" aria-hidden="true"><svg viewBox="0 0 24 24"><path d={MARK[kind]} /></svg></span>
          <div>
            <strong>{item.title ?? item.effect ?? item.text}</strong>
            <p class="why">{reasonLine(item, t)}</p>
          </div>
        </li>
      {/each}
    </ul>
  {/if}
  {#if rhythm}<p class="why rhythm">{rhythm}</p>{/if}
</section>

<style>
  .card { container-type: inline-size; background: var(--surface); border: 1px solid var(--card-edge); border-radius: 20px; padding: 14px 20px 18px; box-shadow: var(--lift); }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 0 12px; flex-wrap: wrap; margin-bottom: 8px; }
  h2 { margin: 0; font-family: var(--font-display); font-weight: 600; font-size: calc(18px * var(--text-scale)); }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 14px 28px; }
  /* Without a question beside it the card is wide: the two next to each other. */
  @container (min-width: 700px) { ul { grid-template-columns: 1fr 1fr; } }
  li { display: flex; gap: 12px; min-width: 0; }
  li > div { min-width: 0; overflow-wrap: anywhere; }
  strong { display: block; font-weight: 600; font-size: calc(16px * var(--text-scale)); line-height: 1.35; }
  .why { margin: 0; color: var(--muted); font-size: calc(15px * var(--text-scale)); line-height: 1.4; }
  .rhythm { margin-top: 12px; }
  .mark { flex: none; width: 24px; height: 24px; border-radius: 50%; background: var(--accent); color: var(--on-accent); }
  .mark.wait { background: var(--learning); color: var(--surface); }
  .mark.stop { background: none; color: var(--muted); box-shadow: inset 0 0 0 1.5px var(--edge); }
  .mark svg { display: block; width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 2.6; stroke-linecap: round; stroke-linejoin: round; }
  .link { border: none; background: none; color: var(--accent); font-weight: 600; cursor: pointer; min-height: 40px; padding: 0; }
</style>
