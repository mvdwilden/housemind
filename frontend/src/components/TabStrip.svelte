<script lang="ts" generics="K extends string">
  // A row of tabs (E11.42, E14.15): one part at a time, in Brein and in the Check-up. It stays
  // at the top while the page scrolls; on a phone the row scrolls sideways, the open tab in view.
  import { nextTab } from "../lib/tabs";

  interface Tab {
    id: K;
    label: string;
    count?: string; // a short number after the word; nothing where a number says little
    heavy?: boolean; // something important waits there: the number in the colour for that
  }
  interface Props {
    tabs: Tab[];
    current: K;
    label: string; // what the row is, for a screen reader
    prefix: string; // ids: "<prefix>-tab-<id>" and "<prefix>-panel"
    tour?: string; // where the tour points
    onpick: (id: K) => void;
  }
  let { tabs, current, label, prefix, tour, onpick }: Props = $props();

  let strip = $state<HTMLElement | null>(null);
  // The open tab is in view on a phone, where the row is wider than the screen – also when the
  // page opens on the tab kept from last time, and when a number that came in later makes the
  // row wider.
  $effect(() => {
    void tabs;
    const button = strip?.querySelector<HTMLElement>(`[data-tab="${current}"]`);
    if (!strip || !button) return;
    const { scrollLeft, clientWidth } = strip;
    if (button.offsetLeft < scrollLeft || button.offsetLeft + button.offsetWidth > scrollLeft + clientWidth) {
      strip.scrollTo({ left: Math.max(0, button.offsetLeft - 8) });
    }
  });
  function choose(next: K, focus = false): void {
    onpick(next);
    if (focus) queueMicrotask(() => strip?.querySelector<HTMLElement>(`[data-tab="${next}"]`)?.focus());
  }
  function key(event: KeyboardEvent): void {
    const next = nextTab(tabs.map((t) => t.id), current, event.key);
    if (next === null) return;
    event.preventDefault();
    choose(next, true);
  }
</script>

<div class="tabs" role="tablist" aria-label={label} bind:this={strip} data-tour={tour}>
  {#each tabs as one (one.id)}
    <button role="tab" id="{prefix}-tab-{one.id}" data-tab={one.id} aria-selected={current === one.id}
      aria-controls="{prefix}-panel" tabindex={current === one.id ? 0 : -1} onclick={() => choose(one.id)} onkeydown={key}>
      {one.label}{#if one.count}<span class="count" class:heavy={one.heavy}>{one.count}</span>{/if}
    </button>
  {/each}
</div>

<style>
  .tabs {
    position: sticky; top: 0; z-index: 2; display: flex; gap: 4px; overflow-x: auto; scrollbar-width: none;
    padding: 6px 0; background: var(--tabs-bg, var(--ink)); border-bottom: 1px solid var(--line);
  }
  .tabs::-webkit-scrollbar { display: none; }
  .tabs button {
    flex: none; display: inline-flex; align-items: center; gap: 6px; min-height: 40px; padding: 0 14px;
    border: 1px solid transparent; border-radius: 999px; background: none; color: var(--muted);
    font: inherit; font-size: calc(14px * var(--text-scale)); font-weight: 600; cursor: pointer; white-space: nowrap;
  }
  .tabs button:hover { color: var(--text); }
  .tabs button[aria-selected="true"] { background: var(--surface); border-color: var(--line); color: var(--text); }
  .count { font-family: var(--font-mono); font-size: calc(12px * var(--text-scale)); font-weight: 500; color: var(--muted); }
  .count.heavy { color: var(--important); font-weight: 700; }
</style>
