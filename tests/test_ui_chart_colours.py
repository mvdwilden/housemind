"""Every part of a chart can be seen on every colour scheme (E11.24, audit P3-19), in a real
browser: the energy plan, the clock of today and the ring of the disk had fixed colours, and on
Licht seven of the ten did not reach 3:1 (WCAG 1.4.11). The ring: tests/test_ui_system_ring.py.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_chart_colours.py`` (needs a built frontend and
``uv run playwright install chromium`` once)."""

from __future__ import annotations

import json

import pytest

from housemind.runtime import HouseMind
from tests.test_ui import DIST, house, playwright  # noqa: F401
from tests.test_ui_access import _browser, _page

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

# The coloured parts of every chart on the page, each as it really shows (with what makes it
# see-through), against what it lies on. A hollow part counts by its line.
PARTS = """() => {
  const nums = (c) => (c.match(/[\\d.]+/g) ?? []).map(Number);
  const over = (c, ground, part) => { const [r, g, b, a = 1] = nums(c); const k = a * part;
    return [r, g, b].map((v, i) => v * k + ground[i] * (1 - k)); };
  const lum = (c) => { const [r, g, b] = c.map((v) => { v /= 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
    return (x + 0.05) / (y + 0.05); };
  const ground = (el) => { for (let e = el; e; e = e.parentElement) {
    const c = nums(getComputedStyle(e).backgroundColor);
    if (c.length && (c[3] ?? 1) > 0) return c.slice(0, 3); } return [255, 255, 255]; };
  const cls = (el) => el.className.baseVal.replace(/ ?svelte-\\w+/, '').trim();
  const found = {};
  const note = (name, r) => {
    found[name] = Math.min(found[name] ?? 99, Math.round(r * 100) / 100); };
  // A tint behind the bars that says nothing by itself, and the middle of a ring.
  const skip = /^(neg-band|past-band|middle|ring)$/;
  for (const svg of document.querySelectorAll('.wrap > svg, .clock > svg, .ring > svg')) {
    const at = ground(svg);
    for (const el of svg.querySelectorAll('rect, path')) {
      const name = cls(el);
      if (skip.test(name)) continue;
      const s = getComputedStyle(el); const through = Number(s.opacity);
      const solid = through * Number(s.fillOpacity);
      const fill = s.fill === 'none' ? 1 : ratio(over(s.fill, at, solid), at);
      const line = s.stroke === 'none' ? 1 : ratio(over(s.stroke, at, through), at);
      note(name || cls(el.parentElement), Math.max(fill, line));
    }
    for (const word of svg.querySelectorAll('g.block text')) {
      const box = getComputedStyle(word.closest('g.block').querySelector('rect'));
      const on = over(box.fill, at, Number(box.opacity) * Number(box.fillOpacity));
      note('word on ' + cls(word.parentElement),
        ratio(over(getComputedStyle(word).fill, on, 1), on) / 1.5); // words: 4.5 instead of 3
    }
  }
  for (const el of document.querySelectorAll('.legend i')) {
    const s = getComputedStyle(el); const at = ground(el.parentElement);
    const fill = ratio(over(s.backgroundColor, at, Number(s.opacity)), at);
    const edge = parseFloat(s.borderTopWidth) > 0;
    const line = edge ? ratio(over(s.borderTopColor, at, Number(s.opacity)), at) : 1;
    note('legend ' + el.className, Math.max(fill, line));
  }
  return found;
}"""


@pytest.mark.parametrize("scheme", ["licht", "diep", "contrast", "nacht"])
async def test_the_energy_charts_can_be_seen_on(
    house: tuple[str, HouseMind],  # noqa: F811
    scheme: str,
) -> None:
    """The plan and the clock for an expert, who sees the most: every bar, block, part of the
    clock and square in the legend."""
    url, _ = house
    async with playwright.async_playwright() as p:
        browser = await _browser(p)
        store = {"housemind.device": json.dumps({"scheme": scheme})}
        page = await _page(browser, url, "user-4", (1280, 900), **store)
        await page.locator('[data-tour="tab-energy"]:visible').first.click()
        await page.wait_for_selector(".wrap > svg rect.house")
        found = await page.evaluate(PARTS)
        assert len(found) >= 12, found  # the charts are really there
        assert {what: r for what, r in found.items() if r < 3} == {}
        await browser.close()
