<script lang="ts">
  // The rooms as cards, per floor of Home Assistant (E11.29): a drawing of the room as it is now
  // – with its light, its curtains and someone in it (E11.55) – with its name, a lamp per lamp
  // that is on with how bright – or "aan" for one that cannot dim (18-12-2026) (E11.14), and one line that says the same in words. Someone there
  // gives the card a bright edge. The floor plan said this too; it is gone (139).
  import type { Floor, Room } from "../lib/types";
  import type { T } from "../lib/ui";
  import DeviceIcon from "./DeviceIcon.svelte";
  import RoomDrawing from "./RoomDrawing.svelte";

  let { rooms, floors, t, day = true, onopen }: { rooms: Room[]; floors: Floor[]; t: T; day?: boolean; onopen: (room: Room) => void } = $props();
  const LAMPS = 3; // more lamps on than this: "+2"

  // A floor with rooms gets a heading; the rooms on no floor come last, under "Other rooms".
  // One group needs no heading.
  const groups = $derived.by(() => {
    const byId = new Map(rooms.map((r) => [r.id, r]));
    const placed = new Set<string>();
    const out: { id: string; name: string; rooms: Room[] }[] = [];
    for (const floor of floors) {
      const here = floor.rooms.flatMap((id) => (byId.has(id) && !placed.has(id) ? [byId.get(id)!] : []));
      here.forEach((r) => placed.add(r.id));
      if (here.length) out.push({ id: floor.id, name: floor.name, rooms: here });
    }
    const loose = rooms.filter((r) => !placed.has(r.id));
    if (loose.length) out.push({ id: "_loose", name: "", rooms: loose });
    return out;
  });
</script>

<div class="floors">
  {#each groups as group (group.id)}
    <section class="floor">
      {#if groups.length > 1}<h3>{group.name || t("ui.rooms_other")}</h3>{/if}
      <ul class="cards">
        {#each group.rooms as room (room.id)}
          {@const on = room.active ?? []}
          {@const lamps = on.filter((a) => a.icon === "lamp")}
          <li>
            <button class="room" class:occupied={room.occupied} onclick={() => onopen(room)}>
              <span class="picture">
                <RoomDrawing kind={room.drawing ?? room.role} look={{ light: room.lightsOn > 0, someone: room.occupied, closed: room.closed === true, day, screen: on.some((a) => a.icon === "tv"), music: on.some((a) => a.icon === "speaker" || a.icon === "radio") }} />
              </span>
              <span class="words">
                <span class="top">
                  <strong>{room.name}</strong>
                  {#if lamps.length || room.lightsOn}
                    <span class="lamps">
                      {#each lamps.slice(0, LAMPS) as lamp, i (i)}
                        <span class="lamp" title={lamp.name}><DeviceIcon name="lamp" size={16} pct={lamp.pct} />{#if lamp.onOff}<span class="mono">{t("ui.room.lamp_on")}</span>{:else if lamp.pct != null}<span class="mono">{lamp.pct}%</span>{/if}</span>
                      {/each}
                      {#if lamps.length > LAMPS}
                        <span class="more mono" title={t("ui.room.more_lamps", { n: lamps.length - LAMPS })}>+{lamps.length - LAMPS}</span>
                      {/if}
                      {#if !lamps.length}<span class="lamp" role="img" aria-label={t("ui.room.lights_on")}><DeviceIcon name="lamp" size={16} pct={100} /></span>{/if}
                    </span>
                  {/if}
                </span>
                <span class="line">{room.summary}</span>
              </span>
            </button>
          </li>
        {/each}
      </ul>
    </section>
  {/each}
</div>

<style>
  .floors { display: flex; flex-direction: column; gap: 18px; }
  .floor { display: flex; flex-direction: column; gap: 8px; }
  h3 { margin: 0; font-size: calc(13px * var(--text-scale)); color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; }
  .cards { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, calc(158px * var(--text-scale))), 1fr)); }
  @media (min-width: 700px) { .cards { grid-template-columns: repeat(auto-fill, minmax(min(100%, 236px), 1fr)); gap: 16px; } }
  li { display: flex; }
  .room { width: 100%; display: flex; flex-direction: column; text-align: left; padding: 0; border-radius: 18px; background: var(--surface); border: 1px solid var(--card-edge); box-shadow: var(--lift); cursor: pointer; overflow: hidden; }
  /* Someone there: a bright edge, as the floor plan had (E11.29). */
  .room.occupied { border-color: var(--accent); box-shadow: var(--lift), inset 0 0 0 1px var(--accent); }
  .picture { display: block; width: 100%; aspect-ratio: 320 / 150; background: var(--raised); }
  .words { display: flex; flex-direction: column; gap: 2px; min-width: 0; padding: 10px 14px 13px; }
  .top { display: flex; align-items: baseline; justify-content: space-between; gap: 4px 8px; flex-wrap: wrap; }
  .top strong { font-family: var(--font-display); font-weight: 600; font-size: calc(16px * var(--text-scale)); overflow-wrap: anywhere; color: var(--text); }
  .lamps { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: calc(13px * var(--text-scale)); }
  .lamp { display: inline-flex; align-items: center; gap: 2px; color: var(--learning); }
  .lamp .mono, .more { color: var(--muted); }
  .mono { font-family: var(--font-mono); }
  .line { color: var(--muted); font-size: calc(14px * var(--text-scale)); line-height: 1.35; }
</style>
