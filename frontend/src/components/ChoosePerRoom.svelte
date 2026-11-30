<script lang="ts">
  // The window that chooses devices per room, from Huisinstellingen (the administrator,
  // 30-11-2026: the long list was "onoverzichtelijk"). Rooms with something chosen – or
  // HouseMind's suggestion – are open, the rest closed; a tick on a room or a series takes all
  // of them; search finds a name or a room. One Bewaren for the whole window: closing without it
  // keeps nothing.
  import Sheet from "./Sheet.svelte";
  import { portal } from "../lib/portal";
  import { rooms, search, shortOf, ticked, toggleAll, type Choice } from "../lib/choose";
  import type { T } from "../lib/ui";

  interface Props {
    title: string;
    note: string;
    items: Choice[];
    chosen: string[];
    t: T;
    onsave: (ids: string[]) => void;
    onclose: () => void;
  }
  let { title, note, items, chosen, t, onsave, onclose }: Props = $props();

  // Only here until Bewaren.
  // svelte-ignore state_referenced_locally
  let picked = $state(new Set(chosen));
  let text = $state("");
  // svelte-ignore state_referenced_locally
  const startOpen = new Set(rooms(items).filter((r) => r.suggested || r.items.some((c) => chosen.includes(c.id))).map((r) => r.area));
  let opened = $state(startOpen);
  // svelte-ignore state_referenced_locally
  let series = $state(new Set(rooms(items).flatMap((r) => r.rows).filter((r) => r.kind === "series" && r.series.items.some((c) => chosen.includes(c.id))).map((r) => (r.kind === "series" ? r.series.key : ""))));

  const shown = $derived(rooms(search(items, text)));
  const searching = $derived(text.trim() !== "");
  const isOpen = (area: string) => searching || opened.has(area);
  const flip = (set: Set<string>, key: string) => { const next = new Set(set); if (next.has(key)) next.delete(key); else next.add(key); return next; };
  const one = (id: string, on: boolean) => { const next = new Set(picked); if (on) next.add(id); else next.delete(id); picked = next; };
  const roomName = (area: string) => area || t("ui.filter.no_room");

  function indeterminate(node: HTMLInputElement, some: boolean) {
    node.indeterminate = some;
    return { update: (v: boolean) => { node.indeterminate = v; } };
  }
</script>

<div use:portal>
  <Sheet {title} closeLabel={t("ui.close")} {onclose} over>
    <p class="muted">{note}</p>
    {#if items.length > 8}
      <input class="find" type="search" placeholder={t("ui.settings.choose.search")} aria-label={t("ui.settings.choose.search")} bind:value={text} />
    {/if}
    {#if !shown.length}<p class="muted">{t("ui.settings.search_none")}</p>{/if}
    {#each shown as room (room.area)}
      {@const all = ticked(room.items, picked)}
      <section class="room" data-room={room.area}>
        <div class="head">
          <input type="checkbox" checked={all === "all"} use:indeterminate={all === "some"}
            aria-label={t("ui.settings.choose.all_in", { room: roomName(room.area) })}
            onchange={() => (picked = toggleAll(room.items, picked))} />
          <button type="button" class="open" aria-expanded={isOpen(room.area)} onclick={() => (opened = flip(opened, room.area))}>
            <span class="name">{roomName(room.area)}</span>
            <span class="count">{t("ui.settings.choose.of", { n: room.items.filter((c) => picked.has(c.id)).length, total: room.items.length })}</span>
            {#if room.suggested}<span class="tag">{t("ui.settings.security.suggested")}</span>{/if}
            <svg class="chev" class:up={isOpen(room.area)} width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
          </button>
        </div>
        {#if isOpen(room.area)}
          <ul class="list">
            {#each room.rows as row (row.kind === "one" ? row.item.id : row.series.key)}
              {#if row.kind === "one"}
                <li><label class="check"><input type="checkbox" checked={picked.has(row.item.id)} onchange={(e) => one(row.item.id, e.currentTarget.checked)} /><span>{shortOf(row.item)}</span></label></li>
              {:else}
                {@const s = row.series}
                {@const st = ticked(s.items, picked)}
                <li class="series">
                  <div class="check">
                    <input type="checkbox" checked={st === "all"} use:indeterminate={st === "some"}
                      aria-label={t("ui.settings.choose.all_of", { name: s.label })} onchange={() => (picked = toggleAll(s.items, picked))} />
                    <button type="button" class="open" aria-expanded={searching || series.has(s.key)} onclick={() => (series = flip(series, s.key))}>
                      <span>{s.label}</span>
                      <span class="count">{t("ui.settings.choose.of", { n: s.items.filter((c) => picked.has(c.id)).length, total: s.items.length })}</span>
                      <svg class="chev" class:up={searching || series.has(s.key)} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
                    </button>
                  </div>
                  {#if searching || series.has(s.key)}
                    <ul class="list inner">
                      {#each s.items as c (c.id)}
                        <li><label class="check"><input type="checkbox" checked={picked.has(c.id)} onchange={(e) => one(c.id, e.currentTarget.checked)} /><span>{shortOf(c)}</span></label></li>
                      {/each}
                    </ul>
                  {/if}
                </li>
              {/if}
            {/each}
          </ul>
        {/if}
      </section>
    {/each}
    <div class="actions">
      <button type="button" onclick={onclose}>{t("ui.settings.choose.cancel")}</button>
      <button type="button" class="primary" onclick={() => { onsave([...picked]); onclose(); }}>{t("ui.settings.choose.save")}</button>
    </div>
  </Sheet>
</div>

<style>
  .muted { color: var(--muted); margin: 0; }
  .find { min-height: 44px; padding: 0 12px; border-radius: 10px; border: 1px solid var(--line); background: var(--raised); color: var(--text); font: inherit; }
  .room { border: 1px solid var(--line); border-radius: 14px; padding: 4px 12px; }
  .head { display: flex; align-items: center; gap: 10px; min-height: 48px; }
  .head input, .check input { width: 22px; height: 22px; accent-color: var(--accent); flex: none; margin: 0; }
  .open { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; min-height: 44px; border: none; background: none; padding: 0; cursor: pointer; text-align: left; }
  .name { font-weight: 600; }
  .count { color: var(--muted); font-size: 0.9em; white-space: nowrap; }
  .tag { font-size: 0.8em; padding: 1px 8px; border-radius: 999px; background: var(--raised); color: var(--muted); }
  .chev { margin-left: auto; color: var(--muted); flex: none; transition: transform 0.15s; }
  .chev.up { transform: rotate(180deg); }
  .list { list-style: none; margin: 0 0 6px 32px; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); column-gap: 16px; }
  .list.inner { margin: 0 0 4px 32px; }
  .series { grid-column: 1 / -1; }
  .check { display: flex; align-items: center; gap: 10px; min-height: 44px; min-width: 0; }
  .check span { min-width: 0; overflow-wrap: anywhere; }
  .actions { display: flex; justify-content: flex-end; gap: 8px; position: sticky; bottom: -20px; background: var(--surface); padding: 10px 0 0; }
  .actions button { min-height: 44px; padding: 0 18px; cursor: pointer; }
  .actions button.primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
</style>
