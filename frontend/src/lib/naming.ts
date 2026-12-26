// Namen en indeling in Check-up (E14.3): what a person ticked and typed, and the lines under a
// proposal. Nothing changes here; 'Doe maar' sends what is wanted.

import type { NamingItem, NamingView } from "./types";
import type { T } from "./ui";

export type NamingKind = NamingItem["kind"];
export const KINDS: NamingKind[] = ["room", "name", "label", "category"];

/** What a person made of one proposal: ticked or not, and their own name or room. */
export interface Own {
  ticked?: boolean;
  value?: string;
}
export type Owns = Record<string, Own>;

export const can = (item: NamingItem): boolean => item.kind === "name" || item.kind === "room"; // their own choice

/** What it becomes: their own name or room, else the proposal; empty: they still have to say. */
export function valueOf(item: NamingItem, own: Owns): string {
  return (own[item.key]?.value ?? item.value).trim();
}

/** Ticked: by HouseMind or by the person – typing a name or choosing a room ticks it too –
 * and never without knowing what it becomes. */
export function ticked(item: NamingItem, own: Owns): boolean {
  if (!valueOf(item, own)) return false;
  return own[item.key]?.ticked ?? item.ticked;
}

/** The proposals of one kind, or all of them. */
export function shownItems(items: NamingItem[], kind: NamingKind | null): NamingItem[] {
  return kind ? items.filter((item) => item.kind === kind) : items;
}

/** What 'Doe maar' asks for: the ticked ones, with a value only where a person gave one. */
export function wanted(items: NamingItem[], own: Owns): { key: string; value?: string }[] {
  return items
    .filter((item) => ticked(item, own))
    .map((item) => {
      const value = valueOf(item, own);
      return can(item) && value !== item.value ? { key: item.key, value } : { key: item.key };
    });
}

/** One message holds only so much: a long list goes in parts, and HouseMind starts at the last
 * one – so nothing is left out in silence (audit P3-27). */
export const PART = 300;
export function inParts<T>(items: T[]): { items: T[]; more: boolean }[] {
  const parts = [];
  for (let i = 0; i < items.length; i += PART) parts.push({ items: items.slice(i, i + PART), more: i + PART < items.length });
  return parts;
}

/** Tick every proposal in the list, or none of them. */
export function tickAll(items: NamingItem[], own: Owns, on: boolean): Owns {
  const next = { ...own };
  for (const item of items) next[item.key] = { ...next[item.key], ticked: on };
  return next;
}

/** Why HouseMind proposes it. */
export function whyLine(item: NamingItem, style: NamingView["style"], t: T): string {
  if (item.kind === "name" && !item.value) return t("ui.naming.why.name.own");
  const why = item.kind === "name" && item.why === "style" && style === "short" ? "style_short" : item.why;
  return t(`ui.naming.why.${item.kind}.${why}`, item.params);
}

/** The automations that steer the whole room or label it would join. */
export function warnLine(item: NamingItem, lang: string, t: T): string {
  if (!item.warns.length) return "";
  const names = item.warns.map((name) => `‘${name}’`);
  if (item.warnsMore) names.push(t("ui.naming.warn_more", { count: item.warnsMore }));
  const list = new Intl.ListFormat(lang, { type: "conjunction" }).format(names);
  return t(item.kind === "label" ? "ui.naming.warn_label" : "ui.naming.warn_room", { names: list });
}

/** The room it goes to, for 'Het doet dan mee met de regels van …'. */
export function roomOf(item: NamingItem, own: Owns, rooms: NamingView["rooms"]): string {
  const id = valueOf(item, own);
  return rooms.find((room) => room.id === id)?.name ?? item.to;
}
