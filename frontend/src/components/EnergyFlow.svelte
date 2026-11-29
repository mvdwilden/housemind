<script lang="ts">
  // Where the power of the house flows now (E11.30, E8.17, E8.21, design 52): what comes in on
  // the left (sun, grid, a battery that gives), the house in the middle, what goes out on the
  // right (the car, a battery that charges, the grid). Each battery and each car has its own
  // box, with how full it is; what stands still is dashed, so you see it is there. Only shown:
  // HouseMind steers neither the battery nor the car (E8.4). A line flows while more than 50 W
  // goes that way.
  import DeviceIcon from "./DeviceIcon.svelte";
  import { kw } from "../lib/energyplan";
  import { powerFlow, type Power } from "../lib/dayview";
  import type { EnergyLive } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    live: EnergyLive;
    t: T;
  }
  let { live, t }: Props = $props();
  const flow = $derived(powerFlow(live));
  // A box with a battery or a car has a second line (and a bar): all boxes grow with it.
  const rich = $derived([...flow.into, ...flow.out].some((p) => p.key === "battery" || p.key === "car"));
  // On a phone a name may take two lines rather than be cut off: every box gets that room.
  let width = $state(720);
  const narrow = $derived(width < 480);
  const ROW = $derived((rich ? 70 : 52) + (narrow ? 16 : 0));
  const GAP = 8;
  const rows = $derived(Math.max(flow.into.length, flow.out.length, 1));
  const height = $derived(rows * ROW + (rows - 1) * GAP);
  const mid = (i: number) => i * (ROW + GAP) + ROW / 2;
  // The boxes of the flow as icons (E11.14): the sun, the grid, a battery, the car.
  const FLOW_ICONS: Record<string, string> = { solar: "solar", from_grid: "grid", to_grid: "grid", grid: "grid", battery: "battery", car: "car", house: "home" };
  const name = (p: Power) => p.name ?? t(`ui.energy.now.${p.key}`);
  function value(p: Power): string {
    if (p.watts === null) return "";
    const power = kw(Math.abs(p.watts), t);
    return p.about ? t("ui.energy.now.about", { kw: power }) : power;
  }
  // What a battery or the car does ("laadt"), and how full it is ("62 %").
  const doing = (p: Power) => (p.state && (p.key === "battery" || p.state !== "idle") ? t(`ui.energy.now.${p.state}`) : "");
  const pct = (p: Power) => (p.pct !== null && p.pct !== undefined ? `${p.pct} %` : "");
  const key = (p: Power, i: number) => `${p.key}-${p.name ?? ""}-${i}`;
</script>

{#snippet box(p: Power)}
  <div class="box" class:sun={p.key === "solar"} class:idle={!p.active}>
    <span class="muted name"><span class="ic" class:warm={p.key === "solar"}><DeviceIcon name={FLOW_ICONS[p.key] ?? "energy"} size={14} level={p.key === "battery" ? (p.pct ?? null) : null} /></span><span class="label">{name(p)}</span></span>
    <b class="mono">{value(p)}{#if pct(p)}<span class="detail">{value(p) ? " · " : ""}{pct(p)}</span>{/if}</b>
    {#if rich}<span class="state">{doing(p)}</span>{/if}
    {#if p.key === "battery" && p.pct !== null && p.pct !== undefined}<span class="bar" aria-hidden="true"><i style:width="{p.pct}%"></i></span>{/if}
  </div>
{/snippet}

<div class="flow" class:ends={!flow.out.length} style:height="{height}px" style:--row="{ROW}px" bind:clientWidth={width}>
  <div class="side">
    {#each flow.into as p, i (key(p, i))}{@render box(p)}{/each}
  </div>
  <svg width="56" height={height} viewBox="0 0 56 {height}" preserveAspectRatio="none" aria-hidden="true">
    {#each flow.into as p, i (key(p, i))}<path d="M0 {mid(i)} C28 {mid(i)} 28 {height / 2} 56 {height / 2}" class="line" class:on={p.active} class:sun={p.key === "solar"} />{/each}
  </svg>
  <div class="house box"><span class="muted name"><span class="ic"><DeviceIcon name="home" size={14} /></span><span class="label">{t("ui.energy.now.house")}</span></span><b class="mono">{live.house === null ? "" : kw(live.house, t)}</b></div>
  {#if flow.out.length}
    <svg width="56" height={height} viewBox="0 0 56 {height}" preserveAspectRatio="none" aria-hidden="true">
      {#each flow.out as p, i (key(p, i))}<path d="M0 {height / 2} C28 {height / 2} 28 {mid(i)} 56 {mid(i)}" class="line" class:on={p.active} />{/each}
    </svg>
    <div class="side">
      {#each flow.out as p, i (key(p, i))}{@render box(p)}{/each}
    </div>
  {/if}
</div>

<style>
  .ic { display: inline-flex; vertical-align: -2px; margin-right: 5px; color: var(--muted); }
  .ic.warm { color: var(--learning); }
  .flow { --link: 56px; display: grid; grid-template-columns: minmax(0, 1fr) var(--link) minmax(0, 1fr) var(--link) minmax(0, 1fr); align-items: center; }
  .flow.ends { grid-template-columns: minmax(0, 1fr) var(--link) minmax(0, 1fr); }
  .flow svg { width: 100%; }
  .flow path { vector-effect: non-scaling-stroke; }
  /* On a phone the lines are shorter, so the words in the boxes fit. */
  @media (max-width: 520px) { .flow { --link: 22px; } .box { padding: 4px 7px; } }
  .side { display: flex; flex-direction: column; gap: 8px; height: 100%; }
  .box { height: var(--row, 52px); box-sizing: border-box; display: flex; flex-direction: column; justify-content: center; gap: 1px; padding: 4px 10px; border-radius: 14px; background: var(--raised); border: 1px solid var(--line); font-size: calc(13px * var(--text-scale)); min-width: 0; }
  .box span, .box b { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  /* The icon beside the name, the name over at most two lines rather than cut off. */
  .box .name { display: flex; align-items: flex-start; gap: 5px; white-space: normal; line-height: 1.2; }
  .box .name .ic { flex: none; margin: 1px 0 0; }
  .box .label { min-width: 0; white-space: normal; overflow-wrap: break-word; hyphens: auto; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
  .box.sun { border-color: var(--learning); }
  /* What stands still: dashed and softer, so you see it is there (E8.17). */
  .box.idle { border-style: dashed; border-color: var(--muted); background: transparent; }
  .box.idle b, .box.idle .name { color: var(--muted); }
  .detail { font-weight: 400; color: var(--muted); }
  .state { color: var(--muted); font-size: calc(12px * var(--text-scale)); min-height: 1.2em; }
  .bar { display: block; height: 5px; margin-top: 3px; border-radius: 3px; background: var(--line); overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--accent); }
  .house { align-self: center; }
  .line { fill: none; stroke: var(--line); stroke-width: 2; }
  .line.on { stroke: var(--accent); stroke-width: 2.5; stroke-dasharray: 6 4; animation: flow 1s linear infinite; }
  .line.on.sun { stroke: var(--learning); }
  @keyframes flow { to { stroke-dashoffset: -20; } }
  @media (prefers-reduced-motion: reduce) { .line.on { animation: none; } }
</style>
