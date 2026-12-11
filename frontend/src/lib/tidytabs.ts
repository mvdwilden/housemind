// The Check-up in tabjes (E14.15, B-536): one part at a time, like Brein (E11.42) – the page had
// grown too long to find your way in. Which tabs there are, which one opens, and the short count
// on a tab.
import { openTab } from "./tabs";
import type { NamingView, TidySystem, TidyView } from "./types";

export type TidyTab = "system" | "broken" | "unused" | "update" | "naming" | "off";

/** Always the same row, in the order the page had: the system first, what HouseMind switched
 * off and what you decided last. An empty part says so on its own tab. */
export const TIDY_TABS: TidyTab[] = ["system", "broken", "unused", "update", "naming", "off"];

/** The tab that opens: a jump's or the one kept for this person, else the system. */
export function openTidyTab(wanted: string | null | undefined): TidyTab {
  return openTab(wanted, TIDY_TABS, "system");
}

/** Where 'Bekijken' on a message of the Check-up lands: "naming", or "tidy:<tab>". Just "tidy"
 * (the overview of the day) keeps the tab the person had. */
export function tidyTabFor(section: string): TidyTab | null {
  if (section === "naming") return "naming";
  const tab = section.startsWith("tidy:") ? section.slice(5) : "";
  return TIDY_TABS.find((t) => t === tab) ?? null;
}

/** What of the system is a reason to act (QA 3): Home Assistant shows backups and storage
 * itself, so a tile is only there when something is wrong. */
export function systemWrong(sys: TidySystem): { backup: boolean; database: boolean; disk: boolean } {
  return {
    backup: sys.backup.state === "old" || sys.backup.state === "none" || Boolean(sys.backup.heavy),
    database: sys.database.state === "grows",
    disk: Boolean(sys.disk.heavy) || (sys.disk.state !== "ok" && sys.disk.state !== "unknown"),
  };
}

/** The things on a tab a person could act on, and whether one is important. Nothing to count
 * gives no number. */
export function tidyCount(tab: TidyTab, tidy: TidyView | undefined, naming: NamingView | undefined): { count: number; heavy: boolean } {
  if (tab === "naming") return { count: naming?.items.length ?? 0, heavy: false };
  if (!tidy) return { count: 0, heavy: false };
  if (tab === "system") {
    const sys = tidy.system;
    if (!sys) return { count: 0, heavy: false };
    const wrong = systemWrong(sys);
    const count = [wrong.backup, wrong.database, wrong.disk, sys.keepAll, sys.loose.length > 0].filter(Boolean).length;
    return { count, heavy: Boolean(sys.backup.heavy || sys.disk.heavy) };
  }
  if (!tidy.checkedAt) return { count: 0, heavy: false };
  if (tab === "broken") return { count: tidy.broken.length, heavy: tidy.broken.some((i) => i.heavy) };
  if (tab === "unused") return { count: tidy.unused.length, heavy: false };
  if (tab === "update") {
    // What no longer works, the automations and scripts with an error since (E14.16), and the
    // changes in a waiting version that touch this house.
    const lost = (tidy.update?.lost ?? []).reduce((n, g) => n + (g.down ? 1 : g.count), 0);
    const errors = tidy.update?.errors?.length ?? 0;
    const coming = tidy.coming?.changes.length ?? 0;
    return { count: lost + errors + coming, heavy: lost + errors > 0 };
  }
  return { count: tidy.off?.length ?? 0, heavy: false };
}
