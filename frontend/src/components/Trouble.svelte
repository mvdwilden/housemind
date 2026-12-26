<script lang="ts">
  // What went wrong, above everything (audit P2-43): no connection, or something that was not
  // kept, not done or did not arrive. A message like that must not wait behind the window it is
  // about, so this one lies over every window, on every screen – also the first set-up. On a
  // wall tablet the tablet itself says that the connection is gone (E16.7).
  import Notices from "./Notices.svelte";
  import type { Notice } from "../lib/connection.svelte";
  import type { T } from "../lib/ui";

  interface Props {
    lost: boolean;
    notices: Notice[];
    t: T;
    onclose: (id: number) => void;
  }
  let { lost, notices, t, onclose }: Props = $props();
</script>

<div class="trouble" data-above>
  {#if lost}<p class="offline" role="status">{t("ui.offline")}</p>{/if}
  <Notices {notices} {t} {onclose} urgent />
</div>

<style>
  .trouble { position: fixed; top: calc(env(safe-area-inset-top, 0px) + 8px); left: 50%; transform: translateX(-50%); width: min(560px, calc(100% - 32px)); z-index: 60; display: flex; flex-direction: column; align-items: center; gap: 8px; pointer-events: none; }
  .trouble :global(.stack) { width: 100%; }
  .trouble :global(.notice) { pointer-events: auto; }
  .offline { margin: 0; padding: 6px 12px; border-radius: 10px; background: var(--alert); color: var(--on-alert); font-size: calc(14px * var(--text-scale)); }
</style>
