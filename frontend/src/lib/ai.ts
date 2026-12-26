// What the AI settings send (E12.4). Each service has its own address, or none: after switching
// from one to the other, the address of the last one stayed in use without anyone seeing it.
import type { HouseSettings } from "./types";

export type AiConfig = Pick<
  HouseSettings["ai"],
  "enabled" | "provider" | "baseUrl" | "modelRoutine" | "modelStrong" | "monthlyBudget" | "taskModels" | "images"
>;

export const PROVIDERS = ["anthropic", "gemini", "openai", "openrouter", "ollama", "openai_compatible", "home_assistant"];
/** Always at their own place on the internet: there is no field for an address. */
const NO_ADDRESS = new Set(["anthropic", "gemini"]);

export const hasAddress = (provider: string): boolean => !NO_ADDRESS.has(provider);

/** Only what is a choice, and nothing that does not belong to the chosen service. */
export function aiConfig(ai: AiConfig): AiConfig {
  const { enabled, provider, baseUrl, modelRoutine, modelStrong, monthlyBudget, taskModels, images } = ai;
  return {
    enabled, provider, modelRoutine, modelStrong, monthlyBudget, taskModels,
    baseUrl: hasAddress(provider) ? baseUrl : "",
    images: provider === "home_assistant" && images === true,
  };
}

/** Another service chosen: its own address if it was typed in this window already, else empty. */
export function switchTo(ai: AiConfig, provider: string, addresses: Record<string, string>): AiConfig {
  addresses[ai.provider] = ai.baseUrl;
  return aiConfig({ ...ai, provider, baseUrl: addresses[provider] ?? "" });
}
