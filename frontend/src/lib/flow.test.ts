import { describe, expect, it } from "vitest";
import { flowKind, reasonLine, storySteps } from "./flow";

const t = (key: string) => key;

describe("one decision as a stream (E11.12, E11.27, E11.30)", () => {
  it("flows when done, waits for you when asked, stops otherwise", () => {
    expect(flowKind("executed")).toBe("done");
    expect(flowKind("proposed")).toBe("wait");
    expect(flowKind("observed")).toBe("stop");
    expect(flowKind("refused")).toBe("stop");
  });

  it("tells saw → thought → did, and how it ended", () => {
    const done = { outcome: "executed", text: "x", saw: ["beweging", "donker"], thought: "licht bij binnenkomen", did: "licht aan" };
    expect(storySteps(done, t)).toEqual([
      { label: "ui.mind.saw", text: "beweging · donker" },
      { label: "ui.mind.thought", text: "licht bij binnenkomen" },
      { label: "ui.mind.did", text: "licht aan" },
    ]);
    const asked = { ...done, outcome: "proposed", did: "gevraagd: licht aan", effect: "Licht aan" };
    expect(storySteps(asked, t).at(-1)).toEqual({ label: "ui.flow.you_decide", text: "Licht aan" });
    const left = { ...done, outcome: "observed", text: "Ik wilde het licht aanzetten, maar ik kijk nog mee." };
    expect(storySteps(left, t).at(-1)).toEqual({ label: "ui.flow.not_done", text: left.text });
  });

  it("says when, whether it only asked or left it, and why, in one line", () => {
    const item = { at: "19:42", outcome: "executed", text: "x", cause: "beweging in de hal" };
    expect(reasonLine(item, t)).toBe("19:42 · Beweging in de hal");
    expect(reasonLine({ ...item, outcome: "proposed" }, t)).toBe("19:42 · ui.flow.asked · Beweging in de hal");
    expect(reasonLine({ ...item, outcome: "observed" }, t)).toBe("19:42 · ui.flow.not_done · Beweging in de hal");
    expect(reasonLine({ outcome: "executed", text: "x" }, t)).toBe("");
  });
});
