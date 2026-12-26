import { describe, expect, it } from "vitest";
import { aiConfig, type AiConfig, PROVIDERS, switchTo } from "./ai";

const OLLAMA: AiConfig = {
  enabled: true, provider: "ollama", baseUrl: "http://192.168.1.5:11434/v1", modelRoutine: "", modelStrong: "", monthlyBudget: 5, taskModels: {}, images: false,
};

describe("switching to another AI service (E12.4)", () => {
  it("leaves the address of the last service behind", () => {
    for (const provider of PROVIDERS.filter((p) => p !== "ollama")) {
      expect(switchTo(OLLAMA, provider, {}).baseUrl, provider).toBe("");
    }
  });

  it("does not send an address that was kept earlier for a service without one", () => {
    expect(aiConfig({ ...OLLAMA, provider: "anthropic" }).baseUrl).toBe("");
    expect(aiConfig({ ...OLLAMA, provider: "gemini" }).baseUrl).toBe("");
    expect(aiConfig(OLLAMA).baseUrl).toBe(OLLAMA.baseUrl);
  });

  it("has the address back when you go back in the same window", () => {
    const addresses = {};
    const there = switchTo(OLLAMA, "anthropic", addresses);
    expect(switchTo(there, "ollama", addresses).baseUrl).toBe(OLLAMA.baseUrl);
  });

  it("takes the yes for camera images only to an AI task of Home Assistant", () => {
    const task = { ...OLLAMA, provider: "home_assistant", baseUrl: "ai_task.local", images: true };
    expect(aiConfig(task).images).toBe(true);
    expect(switchTo(task, "openai", {}).images).toBe(false);
  });

  it("sends only what is a choice", () => {
    const more = { ...OLLAMA, spent: 3, hasKey: true, status: "on" };
    expect(Object.keys(aiConfig(more)).sort()).toEqual(Object.keys(OLLAMA).sort());
  });
});
