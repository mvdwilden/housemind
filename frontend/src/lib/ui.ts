// Small helpers shared by the screens.

import { text } from "./i18n";
import type { Snapshot } from "./types";

export type T = (key: string, params?: Record<string, string | number>, count?: number) => string;

export function translator(snap: Snapshot | null): T {
  // The voice's name ("Vesta", or the one the administrator gave her) fills {name} wherever a
  // text speaks of her – also in Help – unless a text brings a name of its own.
  return (key, params = {}, count) =>
    snap ? text(snap.texts, snap.fallback, key, { name: snap.vesta?.name ?? "Vesta", ...params }, count) : key;
}

/** At most four tabs, never "More" (E11.2, B-108): Huis, Logboek and Energie from level 2,
 * Brein – with the house rules – from level 3. The level decides how much, not where (E11.2).
 * An administrator on Expert gets a fifth: Home Assistant netjes, a page of its own (E14.1, B-363). */
export function tabsFor(level: number, energy: boolean, admin = false): string[] {
  if (level < 2) return [];
  const tabs = ["home", "logbook", "energy", ...(level >= 3 ? ["brain"] : []), ...(level >= 4 && admin ? ["tidy", "test"] : [])];
  return tabs.filter((tab) => energy || tab !== "energy");
}

/** The tabs in the menu. Where the menu stands on the left, Test het huis is one of the items at
 * its foot, with Help and the settings (E11.2); on a phone, without that foot, it is a tab. */
export function menuTabs(tabs: string[], atTheFoot: boolean): string[] {
  return atTheFoot ? tabs.filter((tab) => tab !== "test") : tabs;
}
