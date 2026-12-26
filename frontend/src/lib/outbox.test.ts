import { describe, expect, it } from "vitest";
import { fromPerson, Outbox } from "./outbox";

describe("what this device sent", () => {
  it("gives every command its own answer, once", () => {
    const box = new Outbox();
    const heard: string[] = [];
    const one = box.add(0, true, (ok) => heard.push(`one ${ok}`));
    const two = box.add(0, true, (ok) => heard.push(`two ${ok}`));
    expect(one).not.toBe(two);
    box.done(two, false);
    box.done(one, true);
    box.done(one, true); // a second answer does nothing
    expect(heard).toEqual(["two false", "one true"]);
    expect(box.lost(1)).toBe(false); // nothing was waiting any more
  });

  it("tells when a tap was on its way as the connection fell away", () => {
    const box = new Outbox();
    const heard: boolean[] = [];
    box.add(1000, true, (ok) => heard.push(ok));
    expect(box.lost(2000)).toBe(true);
    expect(heard).toEqual([false]);
    expect(box.lost(3000)).toBe(false);
  });

  it("says nothing for what the screen sent by itself, or what is long ago", () => {
    const box = new Outbox();
    box.add(1000, false);
    box.add(1000, true);
    expect(box.lost(200_000)).toBe(false);
  });
});

describe("what a person did", () => {
  it("is every command, but not what the screen sends by itself", () => {
    for (const type of ["house_setting", "pause", "answer", "scene", "orb_tap", "talk", "a_new_one"]) expect(fromPerson({ type })).toBe(true);
    for (const type of ["hello", "get", "vesta_closed", "ask_shown", "listen_start"]) expect(fromPerson({ type })).toBe(false);
    expect(fromPerson({ type: "set_pref", key: "max_per_day" })).toBe(true);
    expect(fromPerson({ type: "set_pref", key: "brain_tab" })).toBe(false);
    expect(fromPerson({ type: "levels", do: "save" })).toBe(true);
    expect(fromPerson({ type: "levels", do: "release" })).toBe(false);
  });
});
