// The notices of the phone app (E11.65): the key of the Apple account the app belongs to. It
// goes only to HouseMind itself, and never comes back.
import type { HouseSettings } from "./types";

export interface PhoneAppForm {
  keyId: string;
  teamId: string;
  key: string; // the text of the file, only until Bewaren
  file: string; // its name, to show which one was chosen
  forget: boolean; // the key goes at Bewaren
}

export const phoneAppForm = (kept: HouseSettings["phoneApp"]): PhoneAppForm => ({
  keyId: kept?.keyId ?? "", teamId: kept?.teamId ?? "", key: "", file: "", forget: false,
});

/** Apple writes the number of the key in the name of its file. */
export const keyIdOf = (file: string): string => /AuthKey_([A-Z0-9]{10})/i.exec(file)?.[1]?.toUpperCase() ?? "";

/** The command that keeps it; without another file, the key that is there stays. */
export const phoneAppCommand = (form: PhoneAppForm): { type: string; [field: string]: unknown } =>
  form.forget
    ? { type: "phone_push", forget: true, what: "ui.settings.phone_app.title" }
    : { type: "phone_push", key: form.key || undefined, keyId: form.keyId.trim(), teamId: form.teamId.trim(), what: "ui.settings.phone_app.title" };
