import { afterEach, describe, expect, it, vi } from "vitest";
import { askSample, geminiCommand, geminiConfig } from "./gemini";

const KEPT = { enabled: true, voice: "v", monthlyBudget: 12, maxBudget: 1000, hasKey: true, consent: true, status: "on", spent: 0, budget: 12, voices: [], example: null };

describe("Vesta's voice from Google Gemini (E10.50)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("starts with what is kept, and never takes the key away by itself", () => {
    expect(geminiConfig(KEPT)).toEqual({ enabled: true, voice: "v", monthlyBudget: 12, forget: false, talk: false, names: false });
    expect(geminiConfig({ ...KEPT, talk: true }).talk).toBe(true);
    expect(geminiConfig(undefined).enabled).toBe(false);
    expect(geminiConfig(undefined).talk).toBe(true); // chosen along with it, one yes for both
    expect(geminiConfig({ ...KEPT, names: true }).names).toBe(true);
    expect(geminiConfig(undefined).names).toBe(false); // names are never chosen beforehand
  });

  it("sends a key only when one was typed", () => {
    const config = geminiConfig(KEPT);
    expect(geminiCommand(config, "  ").key).toBeUndefined();
    expect(geminiCommand(config, " k ").key).toBe("k");
    const gone = geminiCommand({ ...config, forget: true }, "k");
    expect(gone.key).toBeUndefined();
    expect(gone.forget).toBe(true);
  });

  it("has a word for why a voice cannot be heard, also without an answer", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error: "limit" }), { status: 409 })));
    expect(await askSample("v")).toBe("limit");
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 500 })));
    expect(await askSample("v")).toBe("other");
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("gone"); }));
    expect(await askSample("v")).toBe("other");
  });
});
