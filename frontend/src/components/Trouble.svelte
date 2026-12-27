<script lang="ts">
  // An emergency in the house, above every window that is open (E11.3; final audit, R3-P2-42):
  // someone who is setting something, or reading, must not find out about smoke afterwards. It
  // goes when the emergency is over, or for this screen with a tap – then the page behind it
  // still shows it.
  // And what went wrong, above everything (audit P2-43): no connection, or something that was not
  // kept, not done or did not arrive. A message like that must not wait behind the window it is
  // about, so this one lies over every window, on every screen – also the first set-up. On a
  // wall tablet the tablet itself says that the connection is gone (E16.7).
  import Notices from "./Notices.svelte";
  import Glyph from "./Glyph.svelte";
  import type { Notice } from "../lib/connection.svelte";
  import { ORB_LOOKS } from "../lib/orb";
  import type { Notice as HouseNotice } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    lost: boolean;
    notices: Notice[];
    dangers?: HouseNotice[]; // the emergencies of the house, while something lies over the page
    t: T;
    onclose: (id: number) => void;
  }
  let { lost, notices, dangers = [], t, onclose }: Props = $props();
  const look = ORB_LOOKS.emergency;
  // Put away on this screen: by what it says, so that it is back when that changes – a tap that
  // did not close after all.
  let away = $state<string[]>([]);
  const told = (n: HouseNotice): string => `${n.id} ${n.text}`;
  const shown = $derived(dangers.filter((n) => !away.includes(told(n))));
</script>

<div class="trouble" data-above>
  {#if shown.length}
    <div class="dangers" role="alert">
      {#each shown as danger (danger.id)}
        <div class="danger" data-danger>
          <p class="what"><Glyph shape={look.shape} color="currentColor" deep="currentColor" /> {t("ui.notifications.kind.emergency")} · {danger.at}</p>
          <p>{danger.text}</p>
          <button onclick={() => (away = [...away, told(danger)])}>{t("ui.ok")}</button>
        </div>
      {/each}
    </div>
  {/if}
  {#if lost}<p class="offline" role="status">{t("ui.offline")}</p>{/if}
  <Notices {notices} {t} {onclose} urgent />
</div>

<style>
  .trouble { position: fixed; top: calc(env(safe-area-inset-top, 0px) + 8px); left: 50%; transform: translateX(-50%); width: min(560px, calc(100% - 32px)); z-index: 60; display: flex; flex-direction: column; align-items: center; gap: 8px; pointer-events: none; }
  .trouble :global(.stack) { width: 100%; }
  .trouble :global(.notice) { pointer-events: auto; }
  .dangers { width: 100%; max-height: 60dvh; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; pointer-events: auto; }
  .danger { padding: 14px 16px; border-radius: 16px; background: #B3261E; color: #fff; border: 2px solid #fff; display: flex; flex-direction: column; gap: 6px; }
  .danger p { margin: 0; white-space: pre-line; font-size: calc(17px * var(--text-scale)); }
  .danger .what { display: flex; align-items: center; gap: 6px; font-weight: 600; font-size: calc(14px * var(--text-scale)); }
  .danger button { align-self: flex-end; min-height: 44px; padding: 0 20px; border-radius: 22px; border: 0; background: #fff; color: #B3261E; font: inherit; font-weight: 600; cursor: pointer; }
  .danger button:focus-visible { outline: 3px solid #fff; outline-offset: 2px; }
  .offline { margin: 0; padding: 6px 12px; border-radius: 10px; background: var(--alert); color: var(--on-alert); font-size: calc(14px * var(--text-scale)); }
</style>
