<script lang="ts">
  // Home Assistant netjes as a page of its own (E14.1, B-363): in the menu for an administrator
  // on Expert, with room for its long lists – no longer a group in House settings.
  import TidyGroup from "../components/TidyGroup.svelte";
  import type { TidyTab } from "../lib/tidytabs";
  import type { NamingView, TidyView } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    tidy: TidyView | undefined;
    naming: NamingView | undefined;
    lang: string;
    t: T;
    send: (message: Record<string, unknown>) => void;
    tab: string | null; // the open tab (E14.15)
    ontab: (tab: TidyTab) => void;
  }
  let { tidy, naming, lang, t, send, tab, ontab }: Props = $props();
</script>

<h2>{t("tabs.tidy")}</h2>
<TidyGroup {tidy} {naming} {lang} {t} {send} {tab} {ontab} />

<style>
  h2 { margin: 0; font-family: var(--font-display); font-size: calc(20px * var(--text-scale)); }
</style>
