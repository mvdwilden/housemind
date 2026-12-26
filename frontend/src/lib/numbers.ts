// One way to write a number with decimals (E11.20, audit P3-13): the sign comes from the reader's
// language file, also of a language someone made themselves, which the browser does not know.
import type { T } from "./ui";

/** At most `most` decimals, and always at least `least`: 18,5 and 18, or 0,10 for money. */
export function decimals(value: number, t: T, most = 1, least = 0): string {
  let digits = value.toFixed(most);
  if (Number(digits) === 0) digits = digits.replace("-", ""); // never -0,0
  for (let left = most; left > least && digits.endsWith("0"); left--) digits = digits.slice(0, -1);
  return digits.replace(/\.$/, "").replace(".", t("format.decimal"));
}

/** An amount of money, without its sign: always two decimals. */
export const money = (value: number, t: T): string => decimals(value, t, 2, 2);

/** A share as a percentage, the way the language writes it ("12,5 %"), with the same sign. */
export function percentage(share: number, lang: string, t: T, most = 1): string {
  const parts = new Intl.NumberFormat(lang, { style: "percent", maximumFractionDigits: most }).formatToParts(share);
  return parts.map((part) => (part.type === "decimal" ? t("format.decimal") : part.value)).join("");
}
