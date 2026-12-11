import { describe, expect, it } from "vitest";
import { openTidyTab, systemWrong, TIDY_TABS, tidyCount, tidyTabFor } from "./tidytabs";
import type { NamingView, TidyItem, TidySystem, TidyView } from "./types";

const system = (over: Partial<TidySystem> = {}): TidySystem =>
  ({
    backup: { state: "ok" },
    database: { state: "ok" },
    disk: { state: "ok" },
    keepAll: false,
    loose: [],
    ...over,
  }) as TidySystem;
const item = (heavy = false) => ({ key: `k${Math.random()}`, heavy }) as unknown as TidyItem;
const view = (over: Partial<TidyView> = {}): TidyView => ({
  checkedAt: "2026-12-10T10:00:00Z",
  startsAt: null,
  count: 0,
  broken: [],
  unused: [],
  system: system(),
  update: null,
  coming: null,
  history: [],
  off: [],
  decided: [],
  marks: [],
  ...over,
});

describe("The Check-up in tabjes (E14.15)", () => {
  it("has one row in the order the page had, and opens the kept tab or the system", () => {
    expect(TIDY_TABS).toEqual(["system", "broken", "unused", "update", "naming", "off"]);
    expect(openTidyTab("update")).toBe("update");
    expect(openTidyTab(null)).toBe("system");
    expect(openTidyTab("rules")).toBe("system"); // a tab of Brein, or one that is gone
  });

  it("lands 'Bekijken' on the tab the message is about; the overview keeps the person's", () => {
    expect(tidyTabFor("naming")).toBe("naming");
    expect(tidyTabFor("tidy:update")).toBe("update");
    expect(tidyTabFor("tidy:unused")).toBe("unused");
    expect(tidyTabFor("tidy")).toBeNull();
    expect(tidyTabFor("tidy:nonsense")).toBeNull();
  });

  it("counts what a person could act on, and marks what is important", () => {
    const tidy = view({
      broken: [item(), item(true)],
      unused: [item()],
      update: { lost: [{ down: true, count: 4 }, { down: false, count: 2 }] } as TidyView["update"],
      off: [{ target: "a", name: "A", kind: "entity", reason: "x", at: "" }],
      system: system({ backup: { state: "old", days: 9, heavy: true }, keepAll: true }),
    });
    const naming = { items: [{}, {}, {}] } as unknown as NamingView;
    expect(tidyCount("broken", tidy, naming)).toEqual({ count: 2, heavy: true });
    expect(tidyCount("unused", tidy, naming)).toEqual({ count: 1, heavy: false });
    // An integration that is down counts once, the entities of the other one each.
    expect(tidyCount("update", tidy, naming)).toEqual({ count: 3, heavy: true });
    expect(tidyCount("naming", tidy, naming)).toEqual({ count: 3, heavy: false });
    expect(tidyCount("off", tidy, naming)).toEqual({ count: 1, heavy: false });
    // An automation with an error since the update, and a change in the next version that
    // touches this house, count too (E14.16); only what broke is important.
    const after = view({
      update: { lost: [], errors: [{}] } as unknown as TidyView["update"],
      coming: { changes: [{}, {}] } as unknown as TidyView["coming"],
    });
    expect(tidyCount("update", after, naming)).toEqual({ count: 3, heavy: true });
    const before = view({ coming: { changes: [{}] } as unknown as TidyView["coming"] });
    expect(tidyCount("update", before, naming)).toEqual({ count: 1, heavy: false });
    // The system: an old backup and Home Assistant keeping every backup.
    expect(tidyCount("system", tidy, naming)).toEqual({ count: 2, heavy: true });
  });

  it("gives no number where all is well or nothing was looked at yet", () => {
    const calm = view();
    for (const tab of TIDY_TABS) expect(tidyCount(tab, calm, undefined).count).toBe(0);
    const before = view({ checkedAt: null, broken: [item()] });
    expect(tidyCount("broken", before, undefined).count).toBe(0);
    expect(tidyCount("system", undefined, undefined).count).toBe(0);
  });

  it("shows a tile of the system only when something there is wrong", () => {
    expect(systemWrong(system())).toEqual({ backup: false, database: false, disk: false });
    expect(systemWrong(system({ backup: { state: "none" } }))).toMatchObject({ backup: true });
    expect(systemWrong(system({ database: { state: "grows" } }))).toMatchObject({ database: true });
    expect(systemWrong(system({ disk: { state: "unknown" } }))).toMatchObject({ disk: false });
    expect(systemWrong(system({ disk: { state: "filling" } }))).toMatchObject({ disk: true });
  });
});
