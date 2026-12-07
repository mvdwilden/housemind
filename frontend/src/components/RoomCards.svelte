<script lang="ts">
  // The rooms as cards: a drawing of the room as it is now (E11.55), its icon (green with someone
  // in it), its name and summary, and small what is on now – lamps with their brightness first,
  // at most three (E11.14).
  import type { Room } from "../lib/types";
  import type { T } from "../lib/ui";
  import DeviceIcon from "./DeviceIcon.svelte";
  import RoomDrawing from "./RoomDrawing.svelte";

  let { rooms, t, day = true, onopen }: { rooms: Room[]; t: T; day?: boolean; onopen: (room: Room) => void } = $props();
  const MOST = 3;
</script>

<ul class="cards">
  {#each rooms as room (room.id)}
    {@const on = room.active ?? []}
    <li>
      <button class="room" onclick={() => onopen(room)}>
        <span class="picture">
          <RoomDrawing kind={room.drawing ?? room.role} look={{ light: room.lightsOn > 0, someone: room.occupied, closed: room.closed === true, day, screen: on.some((a) => a.icon === "tv"), music: on.some((a) => a.icon === "speaker" || a.icon === "radio") }} />
          <span class="tile" class:on={room.occupied} title={t(room.occupied ? "ui.room.occupied" : "ui.room.empty")}>
            <DeviceIcon name={room.icon ?? "room"} size={20} />
          </span>
          {#if on.length}
            <span class="active" aria-hidden="true">
              {#each on.slice(0, MOST) as item, i (i)}
                <span class="item" class:lamp={item.icon === "lamp"} title={item.name}>
                  <DeviceIcon name={item.icon ?? "device"} size={18} pct={item.pct} level={item.level} closed={item.closed} />
                  {#if item.icon === "lamp" && item.pct != null}<span class="pct">{item.pct}%</span>{/if}
                </span>
              {/each}
              {#if on.length > MOST}<span class="more">+{on.length - MOST}</span>{/if}
              {#if on.length > 1}<span class="more small">+{on.length - 1}</span>{/if}
            </span>
          {/if}
        </span>
        <span class="words">
          <strong>{room.name}</strong>
          <span>{room.summary}</span>
        </span>
      </button>
    </li>
  {/each}
</ul>

<style>
  .cards { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, calc(158px * var(--text-scale))), 1fr)); }
  @media (min-width: 700px) { .cards { grid-template-columns: repeat(auto-fill, minmax(min(100%, 220px), 1fr)); gap: 14px; } }
  li { display: flex; container-type: inline-size; }
  .room { width: 100%; display: flex; flex-direction: column; text-align: left; padding: 0; border-radius: 18px; background: var(--surface); border: 1px solid var(--line); cursor: pointer; overflow: hidden; }
  .picture { position: relative; display: block; width: 100%; aspect-ratio: 320 / 150; background: var(--raised); }
  .tile { position: absolute; left: 8px; bottom: -14px; width: 36px; height: 36px; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); display: inline-flex; align-items: center; justify-content: center; color: var(--muted); }
  .tile.on { border-color: var(--accent); color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
  .words { display: flex; flex-direction: column; gap: 2px; min-width: 0; padding: 20px 12px 12px; }
  .words strong { overflow-wrap: anywhere; }
  .words span { color: var(--muted); font-size: calc(14px * var(--text-scale)); line-height: 1.35; }
  .active { position: absolute; right: 8px; bottom: -13px; height: 28px; padding: 0 9px; border-radius: 14px; background: var(--surface); border: 1px solid var(--line); display: flex; gap: 8px; align-items: center; color: var(--accent); }
  .item { display: inline-flex; align-items: center; gap: 3px; }
  .item.lamp { color: var(--learning); }
  .more.small { display: none; }
  /* A narrow card, as on a phone: the first one, and how many more. */
  @container (max-width: 205px) {
    .item:nth-child(n + 2), .more { display: none; }
    .more.small { display: inline; }
  }
  .pct, .more { font-family: var(--font-mono); font-size: calc(12px * var(--text-scale)); color: var(--muted); }
</style>
