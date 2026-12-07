<script lang="ts">
  // The rooms as cards: a drawing of the room as it is now – with its light, its curtains and
  // someone in it (E11.55) – with its name and one line that says the same in words.
  import type { Room } from "../lib/types";
  import RoomDrawing from "./RoomDrawing.svelte";

  let { rooms, day = true, onopen }: { rooms: Room[]; day?: boolean; onopen: (room: Room) => void } = $props();
</script>

<ul class="cards">
  {#each rooms as room (room.id)}
    {@const on = room.active ?? []}
    <li>
      <button class="room" onclick={() => onopen(room)}>
        <span class="picture">
          <RoomDrawing kind={room.drawing ?? room.role} look={{ light: room.lightsOn > 0, someone: room.occupied, closed: room.closed === true, day, screen: on.some((a) => a.icon === "tv"), music: on.some((a) => a.icon === "speaker" || a.icon === "radio") }} />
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
  @media (min-width: 700px) { .cards { grid-template-columns: repeat(auto-fill, minmax(min(100%, 236px), 1fr)); gap: 16px; } }
  li { display: flex; }
  .room { width: 100%; display: flex; flex-direction: column; text-align: left; padding: 0; border-radius: 18px; background: var(--surface); border: 1px solid var(--card-edge); box-shadow: var(--lift); cursor: pointer; overflow: hidden; }
  .picture { display: block; width: 100%; aspect-ratio: 320 / 150; background: var(--raised); }
  .words { display: flex; flex-direction: column; gap: 2px; min-width: 0; padding: 10px 14px 13px; }
  .words strong { font-family: var(--font-display); font-weight: 600; font-size: calc(16px * var(--text-scale)); overflow-wrap: anywhere; }
  .words span { color: var(--muted); font-size: calc(14px * var(--text-scale)); line-height: 1.35; }
</style>
