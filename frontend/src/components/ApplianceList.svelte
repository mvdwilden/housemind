<script lang="ts">
  // The appliances of Huishouden (E11.64): per appliance its room, what it does now and which
  // messages it gives – and what Home Assistant could tell but keeps off, with one tap to
  // switch that on there (an administrator).
  import DeviceIcon from "./DeviceIcon.svelte";
  import type { ApplianceView } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    items: ApplianceView[];
    t: T;
    send?: (message: Record<string, unknown>) => void;
  }
  let { items, t, send }: Props = $props();
  let asked = $state<string[]>([]);
  function turnOn(id: string): void {
    send?.({ type: "appliance_on", id });
    asked = [...asked, id];
  }
</script>

<ul class="appliances">
  {#each items as item (item.id)}
    <li>
      <span class="icon" aria-hidden="true"><DeviceIcon name={item.icon} size={22} /></span>
      <div class="about">
        <p class="title"><b>{item.name}</b>{#if item.room}<span class="room">{item.room}</span>{/if}</p>
        <p class="status">{item.status}</p>
        <p>{item.tells}</p>
        {#if item.away}<p>{item.away}</p>{/if}
        {#if item.could}
          <p class="could">{item.could}</p>
          {#if item.mayTurnOn && send}
            <button disabled={asked.includes(item.id)} aria-label="{t('ui.appliances.turn_on')}: {item.name}" onclick={() => turnOn(item.id)}>{t("ui.appliances.turn_on")}</button>
          {/if}
        {/if}
      </div>
    </li>
  {/each}
</ul>

<style>
  .appliances { list-style: none; margin: 8px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr)); gap: 8px; }
  li { display: flex; gap: 12px; padding: 12px; border-radius: 12px; background: var(--raised); }
  .icon { flex: none; color: var(--muted); }
  .about { min-width: 0; }
  p { margin: 0; font-size: calc(14px * var(--text-scale)); line-height: 1.5; color: var(--muted); overflow-wrap: anywhere; }
  .title { display: flex; flex-wrap: wrap; gap: 0 8px; font-size: calc(15px * var(--text-scale)); color: var(--text); }
  .room { color: var(--muted); }
  .status { color: var(--text); }
  button { min-height: 44px; margin-top: 6px; padding: 0 16px; border-radius: 999px; border: 1px solid var(--edge); background: transparent; color: var(--text); font: inherit; cursor: pointer; }
  button:disabled { color: var(--muted); cursor: default; }
</style>
