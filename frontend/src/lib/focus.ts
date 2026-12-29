// A window holds the keyboard (QA 2, H-14; WCAG 2.1.1, 2.4.3): when it opens the focus goes in,
// Tab and Shift+Tab stay inside, and when it closes the focus goes back to what opened it. Only
// the window opened last does this, so a question on top of a sheet keeps its own Tab.

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const open: HTMLElement[] = [];
const watching = new Set<(count: number) => void>();

/** Hears how many windows are open, wherever they are drawn: an emergency lies above all of them
 * (E11.3). Returns what stops it. */
export function watchOpen(tell: (count: number) => void): () => void {
  watching.add(tell);
  tell(open.length);
  return () => void watching.delete(tell);
}

function changed(): void {
  for (const tell of watching) tell(open.length);
}

function inside(node: HTMLElement): HTMLElement[] {
  return [...node.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.getClientRects().length > 0);
}

/** The window opened last that is on the screen: one of a page that another page took the place of
 * (E11.2) waits there, as it was. */
function top(): HTMLElement | undefined {
  return [...open].reverse().find((node) => !node.closest("[inert]"));
}

function onkey(event: KeyboardEvent): void {
  const node = top();
  if (event.key !== "Tab" || !node) return;
  // A message that something went wrong lies above every window (audit P2-43): its button comes
  // after the last one of the window, and Tab goes round over both.
  const above = document.querySelector<HTMLElement>("[data-above]");
  const own = inside(node);
  const items = above ? [...own, ...inside(above)] : own;
  const active = document.activeElement;
  const at = items.indexOf(active as HTMLElement);
  const next = at + (event.shiftKey ? -1 : 1);
  if (items.length > own.length && at >= 0 && (at >= own.length || next >= own.length || next < 0)) {
    event.preventDefault();
    items[(next + items.length) % items.length].focus();
    return;
  }
  if (!items.length) {
    event.preventDefault();
    node.focus();
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  if (!node.contains(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  } else if (event.shiftKey && (active === first || active === node)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

/** Whether this window is the one opened last: only that one closes on Escape, so a window
 * on top of a sheet does not close the sheet too. */
export function isTop(node: HTMLElement | undefined): boolean {
  return !!node && top() === node;
}

/** No window is open over the page: then Escape is for the page itself. */
export function noneOpen(): boolean {
  return top() === undefined;
}

/** `use:arrive` on a page that takes the place of another (E11.2): the focus goes to it, and back
 * to the button that opened it when it goes – unless something else has it by then. The menu and
 * the rest of the screen stay in reach, but not while it covers the whole screen (`whole`). */
export function arrive(node: HTMLElement, whole = false): { update: (whole: boolean) => void; destroy: () => void } {
  const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  let held = false;
  const hold = (on: boolean): void => {
    if (on !== held) (on ? enter : leave)(node);
    held = on;
  };
  hold(whole);
  node.focus({ preventScroll: true });
  return {
    update: hold,
    destroy: () => {
      hold(false);
      requestAnimationFrame(() => {
        const now = document.activeElement;
        if ((!now || now === document.body) && opener?.isConnected) opener.focus({ preventScroll: true });
      });
    },
  };
}

function enter(node: HTMLElement): void {
  if (!open.length) document.addEventListener("keydown", onkey, true);
  open.push(node);
  changed();
}

function leave(node: HTMLElement): void {
  open.splice(open.indexOf(node), 1);
  changed();
  if (!open.length) document.removeEventListener("keydown", onkey, true);
}

/** `use:trap` on a window's own element (it needs tabindex="-1"). */
export function trap(node: HTMLElement): { destroy: () => void } {
  const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  enter(node);
  if (!node.contains(document.activeElement)) node.focus();
  return {
    destroy() {
      leave(node);
      // Back to the button that opened it, if it is still there; else to the window below.
      if (opener?.isConnected && opener !== document.body) opener.focus();
      else top()?.focus();
    },
  };
}
