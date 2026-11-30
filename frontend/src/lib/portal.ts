// A window opened from inside a sheet goes to the page itself: in the sheet it would be held by
// the sheet's own box (a container query box holds fixed windows) and stay under it. The focus
// goes into the window again after the move.

/** `use:portal` on the element around a window. */
export function portal(node: HTMLElement): { destroy: () => void } {
  document.body.append(node);
  const dialog = node.querySelector<HTMLElement>("[role=dialog]");
  if (dialog && !dialog.contains(document.activeElement)) dialog.focus();
  return { destroy: () => node.remove() };
}
