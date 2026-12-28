// Vesta's voice from Google Gemini (E10.50): what the settings send, and trying a voice before
// it is kept. The key goes only to HouseMind itself, and never comes back.
import type { HouseSettings } from "./types";

type Gemini = NonNullable<HouseSettings["gemini"]>;
export interface GeminiConfig extends Pick<Gemini, "enabled" | "voice" | "monthlyBudget"> {
  talk: boolean; // a flowing conversation too (E10.52)
  names: boolean; // first names go along, so she says them (E10.51)
  forget: boolean; // the key goes at Bewaren
}

export const geminiConfig = (kept: Gemini | undefined): GeminiConfig => ({
  enabled: kept?.enabled ?? false, voice: kept?.voice ?? "", monthlyBudget: kept?.monthlyBudget ?? 10, forget: false,
  // Chosen along with the voice in a house that has neither yet: one yes for both.
  talk: kept?.enabled ? (kept.talk ?? false) : true,
  names: kept?.names ?? false, // never chosen beforehand: names are somebody's own
});

/** The command that keeps it; without a key typed, the one that is there stays. */
export const geminiCommand = ({ forget, ...config }: GeminiConfig, key: string): { type: string; [field: string]: unknown } => ({
  type: "voice_config", config, key: forget ? undefined : key.trim() || undefined, forget: forget || undefined, what: "ui.settings.gemini.title",
});

/** One voice to listen to, as sound; or a word for why not. Only after the yes. */
export async function askSample(voice: string): Promise<Blob | string> {
  try {
    const response = await fetch("api/voice", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ voice }) });
    if (response.ok) return await response.blob();
    return response.status === 409 ? ((await response.json()) as { error: string }).error : "other";
  } catch {
    return "other";
  }
}
