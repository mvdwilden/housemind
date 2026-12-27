// How a room is drawn as it is now (E11.55): on its card, and in Vesta's window when her question
// is about it (E10.56).
import type { RoomLook } from "./roomparts";
import type { Room } from "./types";

/** How dark the drawing goes for lamps that are dimmed (0 – 1): the room says "licht 15%". A lamp
 * that is only on or off counts as full. */
export function dimmed(room: Room): number {
  const lamps = (room.active ?? []).filter((a) => a.icon === "lamp");
  if (!lamps.length || lamps.some((a) => a.pct == null)) return 0;
  return 1 - Math.max(...lamps.map((a) => Number(a.pct))) / 100;
}

export function lookOf(room: Room, day: boolean): RoomLook {
  const on = room.active ?? [];
  const playing = (...icons: string[]) => on.some((a) => icons.includes(a.icon ?? ""));
  return {
    light: room.lightsOn > 0, someone: room.occupied, closed: room.closed === true, day,
    screen: playing("tv"), music: playing("speaker", "radio"),
  };
}
