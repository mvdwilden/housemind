import { describe, expect, it } from "vitest";
import { keyIdOf, phoneAppCommand, phoneAppForm } from "./phone_app";

describe("the key for notices of the phone app (E11.65)", () => {
  it("reads the number of the key from the name of the file", () => {
    expect(keyIdOf("AuthKey_ABC123DEF4.p8")).toBe("ABC123DEF4");
    expect(keyIdOf("AuthKey_abc123def4 (1).p8")).toBe("ABC123DEF4");
    expect(keyIdOf("something.p8")).toBe("");
  });

  it("starts from what is kept, never with the key", () => {
    const kept = { status: "on", hasKey: true, keyId: "ABC123DEF4", teamId: "TEAM123456", phones: 1, mine: 1, list: [] };
    expect(phoneAppForm(kept)).toEqual({ keyId: "ABC123DEF4", teamId: "TEAM123456", key: "", file: "", forget: false });
    expect(phoneAppForm(undefined).keyId).toBe("");
    expect(phoneAppForm(null).teamId).toBe("");
  });

  it("sends the key only when another file was chosen", () => {
    const form = { keyId: " ABC123DEF4 ", teamId: "TEAM123456", key: "", file: "", forget: false };
    expect(phoneAppCommand(form)).toMatchObject({ type: "phone_push", keyId: "ABC123DEF4", key: undefined });
    expect(phoneAppCommand({ ...form, key: "PEM" }).key).toBe("PEM");
    expect(phoneAppCommand({ ...form, key: "PEM", forget: true })).toEqual({ type: "phone_push", forget: true, what: "ui.settings.phone_app.title" });
  });
});
