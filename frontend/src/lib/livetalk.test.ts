import { describe, expect, it } from "vitest";
import { Before, floats, Gate, type Turn } from "./livetalk";
import { livePhase } from "./vesta";

const STEP = 45; // ms of one piece of sound

/** Sound of these loudnesses, one piece after the other; what the gate made of it. */
function run(gate: Gate, levels: number[], turn: Turn = "yours", from = 0): string[] {
  return levels.map((level, i) => gate.hear(level, from + i * STEP, turn));
}
const times = (n: number, level: number) => Array<number>(n).fill(level);

describe("when somebody speaks (B-634)", () => {
  it("lets nothing out while nobody speaks", () => {
    expect(new Set(run(new Gate(), times(200, 0.002)))).toEqual(new Set(["shut"]));
  });

  it("opens at the first loud piece, and shuts a while after the last", () => {
    const gate = new Gate();
    run(gate, times(20, 0.002));
    const heard = run(gate, [...times(10, 0.08), ...times(60, 0.002)], "yours", 1000);
    expect(heard[0]).toBe("opens");
    const shut = heard.indexOf("closes");
    expect((shut - 9) * STEP).toBeGreaterThan(1300); // Google hears that the sentence is over
    expect((shut - 9) * STEP).toBeLessThan(1700);
    expect(heard.slice(shut + 1).every((h) => h === "shut")).toBe(true);
  });

  it("does not shut during a breath between two words", () => {
    const gate = new Gate();
    const heard = run(gate, [...times(8, 0.08), ...times(20, 0.002), ...times(8, 0.08)]);
    expect(heard).not.toContain("closes");
    // What is heard between the words is not sent: silence goes instead, not the television.
    expect(heard.slice(8, 28).filter((h) => h === "tail").length).toBeGreaterThan(10);
    expect(heard[9]).toBe("open"); // the end of a word still is
  });

  it("hears somebody from a distance in a quiet room", () => {
    const gate = new Gate();
    run(gate, times(60, 0.001));
    expect(run(gate, times(3, 0.008), "yours", 5000)[0]).toBe("opens");
  });

  it("learns how loud the room is: a television is no voice, a voice over it is", () => {
    const gate = new Gate();
    // She greets first, and hears the television meanwhile: louder than speaking softly.
    run(gate, times(60, 0.02), "hers");
    expect(run(gate, times(100, 0.02), "yours", 3000)).not.toContain("opens");
    expect(run(gate, times(4, 0.09), "yours", 30000)).toContain("opens");
  });

  it("does not stay open for ever in a noise that goes on", () => {
    const gate = new Gate();
    run(gate, times(20, 0.002));
    expect(run(gate, times(1000, 0.03), "yours", 1000)).toContain("closes");
  });
});

describe("while she talks herself (B-634)", () => {
  it("does not hear her own voice coming back", () => {
    const gate = new Gate();
    expect(run(gate, times(100, 0.05), "hers")).not.toContain("opens");
  });

  it("lets a television that was still heard not cut her short (27-12-2026)", () => {
    const gate = new Gate();
    run(gate, times(200, 0.009)); // on in the background
    expect(run(gate, times(20, 0.09), "yours", 10000)).toContain("open"); // a question
    const thinks = run(gate, times(5, 0.012), "thinks", 11000);
    expect(thinks[0]).toBe("closes");
    const heard = run(gate, times(100, 0.012), "hers", 11300); // she answers, and it goes on
    expect([...thinks, ...heard]).not.toContain("opens");
  });

  it("does not stop for a cough, and does for a sentence", () => {
    const gate = new Gate();
    run(gate, times(20, 0.02), "hers");
    expect(run(gate, [...times(3, 0.2), ...times(10, 0.02)], "hers", 2000)).not.toContain("opens");
    expect(run(gate, times(10, 0.2), "hers", 4000)).toContain("opens");
  });

  it("listens as usual again once she is quiet", () => {
    const gate = new Gate();
    run(gate, times(40, 0.05), "hers"); // she comes back loud on this device
    run(gate, times(40, 0.001), "yours", 4000); // not two seconds later
    expect(run(gate, times(2, 0.015), "yours", 6000)[0]).toBe("opens");
  });
});

describe("the sound itself", () => {
  it("keeps half a second of before, so no first word is cut", () => {
    const before = new Before();
    for (let i = 0; i < 40; i++) before.keep(new Uint8Array([i]).buffer, STEP);
    const kept = before.take().map((b) => new Uint8Array(b)[0]);
    expect(kept.at(-1)).toBe(39);
    expect(kept.length * STEP).toBeGreaterThanOrEqual(500);
    expect(kept.length * STEP).toBeLessThan(600);
    expect(before.take()).toEqual([]);
  });

  it("reads 16-bit sound, also when half a sample hangs at the end", () => {
    const pcm = new Int16Array([0, 16384, -32768]).buffer;
    expect([...floats(pcm)]).toEqual([0, 0.5, -1]);
    expect(floats(pcm.slice(0, 5)).length).toBe(2);
  });

  it("shows whose turn it is", () => {
    expect(livePhase(true, true)).toBe("speaking");
    expect(livePhase(false, true)).toBe("thinking");
    expect(livePhase(false, false)).toBe("listening");
  });
});
