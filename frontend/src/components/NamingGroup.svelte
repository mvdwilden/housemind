<script lang="ts">
  // Namen en indeling in Check-up (E14.3): names, rooms, labels and categories that could be
  // clearer, each as Nu → Voorstel. Nothing changes until 'Doe maar'; everything can go back.
  import { tick } from "svelte";
  import AskFirst from "./AskFirst.svelte";
  import DeviceIcon from "./DeviceIcon.svelte";
  import Pager from "./Pager.svelte";
  import { listChoice } from "../lib/device.svelte";
  import { pageOf, ROWS } from "../lib/lists";
  import { can, inParts, KINDS, roomOf, shownItems, tickAll, ticked, valueOf, wanted, warnLine, whyLine, type NamingKind, type Owns } from "../lib/naming";
  import type { NamingItem, NamingView } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    naming: NamingView;
    lang: string;
    t: T;
    send: (message: Record<string, unknown>) => void;
  }
  let { naming, lang, t, send }: Props = $props();

  const STYLES = ["keep", "short"] as const;
  let kind = $state<NamingKind | null>(null);
  let own = $state<Owns>({}); // what this person ticked and typed
  let editing = $state<string | null>(null);
  let busy = $state(false);
  let page = $state(1);
  let more = $state(false);
  let list = $state<HTMLElement | null>(null);

  const shown = $derived(shownItems(naming.items, kind));
  const paged = $derived(pageOf(shown, page, listChoice("naming").rows ?? ROWS[0], more));
  const chosen = $derived(wanted(shown, own));
  const number = $derived(new Intl.NumberFormat(lang));
  $effect(() => {
    void naming; // the answer to 'Doe maar' or 'Zet terug' came in
    busy = false;
  });
  const when = (iso: string) => new Date(iso).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
  const act = (message: Record<string, unknown>) => send({ type: "naming", ...message });

  function pick(one: NamingKind): void {
    kind = kind === one ? null : one;
    page = 1;
    more = false;
  }
  function go(): void {
    busy = true;
    editing = null;
    for (const part of inParts(chosen)) act({ do: "apply", ...part });
  }
  function say(item: NamingItem, value: string): void {
    own = { ...own, [item.key]: { value, ticked: value.trim() !== "" } };
  }
  async function edit(item: NamingItem): Promise<void> {
    editing = item.key;
    await tick();
    const field = list?.querySelector<HTMLInputElement>(`[data-edit="${CSS.escape(item.key)}"]`);
    field?.focus();
    field?.select?.();
  }
  // Nobody said yet what it becomes: the field is there at once.
  const open = (item: NamingItem) => can(item) && (editing === item.key || !item.value);
  const now = (item: NamingItem) => item.now || t(`ui.naming.nothing_now.${item.kind}`);
  const to = (item: NamingItem) => (item.kind === "name" ? valueOf(item, own) : item.kind === "room" ? roomOf(item, own, naming.rooms) : item.to);
</script>

<section class="naming">
  <h3 data-section="naming">{t("ui.naming.title")} <span class="count">{number.format(naming.items.length)}</span></h3>
  <p>{t("ui.naming.intro")}</p>
  <p class="muted">{t("ui.naming.rule")}</p>

  {#if naming.items.length}
    <div class="tiles" role="group" aria-label={t("ui.naming.title")}>
      {#each KINDS as one (one)}
        <button type="button" class="tile" aria-pressed={kind === one} onclick={() => pick(one)}>
          <b>{number.format(shownItems(naming.items, one).length)}</b><span>{t(`ui.naming.kind.${one}`)}</span>
        </button>
      {/each}
    </div>
  {/if}
  <div class="style">
    <span id="naming-style">{t("ui.naming.style")}:</span>
    <span class="seg" role="group" aria-labelledby="naming-style">
      {#each STYLES as style (style)}
        <button type="button" aria-pressed={naming.style === style} onclick={() => naming.style !== style && act({ do: "style", style })}>{t(`ui.naming.${style}`)}</button>
      {/each}
    </span>
    <span class="muted">{t(`ui.naming.${naming.style}_note`)}</span>
  </div>

  {#if !shown.length}
    <p class="muted">{t(naming.items.length ? "ui.naming.none_here" : "ui.naming.none")}</p>
  {:else}
    <ul class="rows" bind:this={list}>
      {#each paged.items as item (item.key)}
        {@const warn = warnLine(item, lang, t)}
        <li>
          <input type="checkbox" checked={ticked(item, own)} disabled={!valueOf(item, own)} aria-label={t("ui.naming.choose", { name: item.name })}
            onchange={(e) => (own = { ...own, [item.key]: { ...own[item.key], ticked: e.currentTarget.checked } })} />
          <div class="body">
            <!-- What it is about: for a name that is the line below, so here only where it is. -->
            <span class="about">{#if item.icon}<span class="ic" aria-hidden="true"><DeviceIcon name={item.icon} size={18} /></span>{/if}{#if item.kind !== "name"}<b>{item.name}</b>{/if}{#if item.room && item.kind !== "room"}<span class="muted">{item.room}</span>{/if}<span class="muted">{t(`ui.naming.kind.${item.kind}`)}</span></span>
            <span class="change">
              <span class="from">{now(item)}</span><span aria-hidden="true">→</span><span class="sr">{t("ui.naming.becomes")}</span>
              {#if open(item) && item.kind === "name"}
                <input type="text" maxlength="60" data-edit={item.key} value={valueOf(item, own) || own[item.key]?.value || ""} aria-label={t("ui.naming.your_name", { name: item.name })}
                  oninput={(e) => say(item, e.currentTarget.value)} />
              {:else if open(item)}
                <select data-edit={item.key} value={valueOf(item, own)} aria-label={t("ui.naming.your_room", { name: item.name })} onchange={(e) => say(item, e.currentTarget.value)}>
                  {#if !item.value}<option value="">{t("ui.naming.pick_room")}</option>{/if}
                  {#each naming.rooms as room (room.id)}<option value={room.id}>{room.name}</option>{/each}
                </select>
              {:else}
                <b>{to(item)}</b>
              {/if}
              {#if item.ai}<span class="from-ai">{t("ui.knowledge.from_ai")}</span>{/if}
              {#if item.helps}<span class="tag">{t("ui.naming.helps")}</span>{/if}
              {#if item.fresh}<span class="tag fresh">{t(`ui.naming.fresh.${item.kind}`)}</span>{/if}
            </span>
            <span class="muted">{whyLine(item, naming.style, t)}{#if item.joins && valueOf(item, own)}{" "}{t("ui.naming.joins", { room: roomOf(item, own, naming.rooms) })}{/if}</span>
            {#if warn}<span class="warn">{warn}</span>{/if}
          </div>
          <div class="side">
            {#if can(item) && !open(item)}<button type="button" class="link" onclick={() => edit(item)}>{t("ui.naming.edit")}</button>{/if}
            <button type="button" class="link" aria-label={t("ui.naming.leave_label", { name: item.name })} onclick={() => act({ do: "leave", key: item.key })}>{t("ui.naming.leave")}</button>
          </div>
        </li>
      {/each}
    </ul>
    <Pager list="naming" page={paged.page} pages={paged.pages} total={shown.length} {more} {lang} {t}
      ongo={(n) => (page = n)} onmore={() => (more = true)} />
    <div class="bar">
      <span class="picked">
        <b aria-live="polite">{t("ui.naming.chosen", {}, chosen.length)}</b>
        <button type="button" class="link" onclick={() => (own = tickAll(shown, own, !chosen.length))}>{t(chosen.length ? "ui.naming.tick_none" : "ui.naming.tick_all")}</button>
      </span>
      <button type="button" class="primary" disabled={!chosen.length || busy} onclick={go}>{t(busy ? "ui.naming.busy" : "ui.naming.go")}</button>
    </div>
  {/if}

  {#if naming.done.length}
    <!-- What HouseMind changed after 'Doe maar': back one by one, or all. -->
    <details>
      <summary>{t("ui.naming.done")} ({number.format(naming.done.length)})</summary>
      <ul class="rows done">
        {#each naming.done as row (row.id)}
          <li>
            <span class="body">
              <b>{row.name}</b>
              <span class="muted">{t("ui.naming.done_line", { kind: t(`ui.naming.kind.${row.kind}`), was: row.was || t(`ui.naming.nothing_now.${row.kind}`), now: row.now })} · {when(row.at)}</span>
            </span>
            <button type="button" class="link" aria-label={t("ui.naming.back_label", { name: row.name })} onclick={() => act({ do: "back", id: row.id })}>{t("ui.naming.back")}</button>
          </li>
        {/each}
      </ul>
      {#if naming.done.length > 1}
        <AskFirst text={t("ui.naming.back_all")} label={t("ui.naming.back_all")} question={t("ui.naming.back_all_ask")} onyes={() => { busy = true; act({ do: "back_all" }); }} {t} />
      {/if}
    </details>
  {/if}
</section>

<style>
  .naming { display: flex; flex-direction: column; gap: 8px; }
  h3 { margin: 12px 0 0; font-size: calc(14px * var(--text-scale)); color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; display: flex; gap: 8px; align-items: center; }
  .count { color: var(--text); border: 1px solid var(--line); border-radius: 999px; padding: 0 8px; font-size: calc(12px * var(--text-scale)); letter-spacing: 0; }
  p { margin: 0; }
  .muted { color: var(--muted); font-size: calc(14px * var(--text-scale)); }
  .tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  .tile { display: flex; flex-direction: column; align-items: flex-start; text-align: left; border: 1px solid var(--line); border-radius: 14px; background: var(--raised); padding: 10px 14px; min-height: 72px; cursor: pointer; }
  .tile[aria-pressed="true"] { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
  .tile b { font-size: calc(22px * var(--text-scale)); line-height: 1.2; }
  .tile span { color: var(--muted); font-size: calc(14px * var(--text-scale)); overflow-wrap: anywhere; }
  .style { display: flex; gap: 6px 10px; align-items: center; flex-wrap: wrap; }
  .seg { display: inline-flex; border: 1px solid var(--edge); border-radius: 22px; overflow: hidden; }
  .seg button { border: 0; border-radius: 0; min-height: 44px; background: transparent; font-size: calc(14px * var(--text-scale)); padding: 0 14px; cursor: pointer; }
  .seg button[aria-pressed="true"] { background: var(--accent); color: var(--on-accent); font-weight: 600; }
  .seg button:focus-visible { outline-offset: -3px; }
  .rows { list-style: none; margin: 0; padding: 0; background: var(--raised); border: 1px solid var(--line); border-radius: 14px; }
  .rows li { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; gap: 2px 12px; align-items: start; padding: 12px 14px; border-top: 1px solid var(--line); }
  .rows li:first-child { border-top: 0; }
  .rows.done li { grid-template-columns: minmax(0, 1fr) auto; align-items: center; }
  .rows input[type="checkbox"] { width: 22px; height: 22px; margin: 1px 0 0; accent-color: var(--accent); cursor: pointer; }
  .rows input[type="checkbox"]:disabled { cursor: default; }
  .body { display: flex; flex-direction: column; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
  .about { display: flex; flex-wrap: wrap; gap: 0 8px; align-items: center; }
  .about .muted + .muted::before { content: "· "; }
  .ic { display: inline-flex; color: var(--muted); }
  .change { display: flex; flex-wrap: wrap; gap: 2px 8px; align-items: center; }
  .from { color: var(--muted); }
  .change input, .change select { min-height: 40px; max-width: 100%; width: 280px; border-radius: 10px; border: 1px solid var(--edge); background: var(--surface); color: var(--text); padding: 0 10px; }
  .tag { padding: 0 7px; border: 1px solid currentColor; border-radius: 999px; color: var(--accent); font-size: calc(12px * var(--text-scale)); font-weight: 600; line-height: 1.5; white-space: nowrap; }
  .tag.fresh { color: var(--learning); }
  .warn { color: var(--learning); font-size: calc(14px * var(--text-scale)); }
  .side { display: flex; gap: 14px; }
  .bar { position: sticky; bottom: 8px; z-index: 2; display: flex; justify-content: space-between; align-items: center; gap: 12px; background: var(--surface); border: 1px solid var(--edge); border-radius: 26px; padding: 6px 6px 6px 16px; }
  .picked { display: flex; flex-wrap: wrap; gap: 0 14px; align-items: center; }
  button.primary { min-height: 44px; padding: 0 20px; border-radius: 22px; background: var(--accent); border: 1px solid var(--accent); color: var(--on-accent); font-weight: 600; cursor: pointer; white-space: nowrap; }
  button.primary:disabled { opacity: 0.5; cursor: default; }
  details > summary { cursor: pointer; min-height: 44px; display: flex; align-items: center; color: var(--accent); font-weight: 600; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  @media (max-width: 560px) {
    .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .rows:not(.done) li { grid-template-columns: 24px minmax(0, 1fr); }
    .side { grid-column: 2; }
  }
</style>
