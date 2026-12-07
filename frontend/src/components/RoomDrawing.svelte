<script lang="ts">
  // A drawing of a room as it is now (E11.55). Only to look at: its words say the same.
  import { ROOM_H, ROOM_W, roomSvg, type RoomLook } from "../lib/roomdrawing";

  let { kind, look }: { kind: string; look: RoomLook } = $props();
  const uid = $props.id();
  const drawing = $derived(roomSvg(kind, look, `${uid}-`));
</script>

<!-- Only shapes and colours from lib/roomdrawing, never a text from the house. -->
<svg class="drawing" viewBox="0 0 {ROOM_W} {ROOM_H}" preserveAspectRatio="xMidYMax slice" aria-hidden="true" data-kind={kind} data-light={look.light} data-day={look.day}>{@html drawing}</svg>

<style>
  .drawing { display: block; width: 100%; height: 100%; }
</style>
