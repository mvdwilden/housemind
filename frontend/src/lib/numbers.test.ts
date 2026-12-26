import { describe, expect, it } from "vitest";
import { decimals, money, percentage } from "./numbers";
import type { T } from "./ui";

const comma: T = (key) => (key === "format.decimal" ? "," : key);
const point: T = (key) => (key === "format.decimal" ? "." : key);

describe("the decimal sign of the reader's language (E11.20, audit P3-13)", () => {
  it("writes money, sizes and temperatures with it", () => {
    expect([money(0.1, comma), money(1.005, comma), money(-0.1, comma), money(12, comma)]).toEqual(["0,10", "1,00", "-0,10", "12,00"]);
    expect([decimals(18.5, comma), decimals(18, comma), decimals(18.5, point)]).toEqual(["18,5", "18", "18.5"]);
    expect([decimals(20, comma), decimals(100, comma, 0), decimals(3, comma, 1, 1)]).toEqual(["20", "100", "3,0"]);
  });

  it("never writes minus nothing", () => {
    expect([money(-0.001, comma), decimals(-0.04, comma, 1, 1)]).toEqual(["0,00", "0,0"]);
  });

  it("follows the language file in a percentage too, whatever the browser thinks", () => {
    expect(percentage(0.125, "nl", comma).replace(/\s/g, " ")).toBe("12,5%");
    expect(percentage(0.125, "de", point).replace(/\s/g, " ")).toBe("12.5 %");
    expect(percentage(0.5, "nl", comma)).toBe("50%");
  });
});
