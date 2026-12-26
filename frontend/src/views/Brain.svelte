<script lang="ts">
  // Brein (from level 3): how far HouseMind is, the house rules and the rhythm of the house; on
  // Expert also the devices (E11.2, B-110). What it did, the proposals and the house report are
  // in Logboek (E11.34, B-117): one place – also each decision's checks, on Expert. In tabs
  // (E11.42, B-315): one part at a time. No meter, no decision trail and no stream of thoughts
  // (QA 3): HA shows processor and memory, the Logboek every decision.
  import Knowledge from "../components/Knowledge.svelte";
  import { roomIcons } from "../lib/deviceicons";
  import Readiness from "../components/Readiness.svelte";
  import RhythmCard from "../components/RhythmCard.svelte";
  import LaterCard from "../components/Later.svelte";
  import Devices from "./Devices.svelte";
  import Rules from "./Rules.svelte";
  import TabStrip from "../components/TabStrip.svelte";
  import { brainTabs, openTab, tabCount, type BrainTab } from "../lib/braintabs";
  import type { DeviceRow, HouseKnowledgeView, Later, Snapshot } from "../lib/types";
  import type { T } from "../lib/ui";
  import type { Snippet } from "svelte";

  interface Props {
    snap: Snapshot;
    t: T;
    send: (message: Record<string, unknown>) => boolean | void;
    onlimit?: () => void; // an administrator: open "Hoe ver HouseMind mag gaan"
    devices: DeviceRow[] | undefined; // Expert
    why: Record<string, string>;
    onwhynot: (id: string) => void;
    onexclude: (id: string, on: boolean, kept: (ok: boolean) => void) => void;
    later?: Later; // Straks, under Ritme
    ontest?: () => void; // an administrator on Expert: open Test het huis
    tab?: string | null; // the open tab: kept per person, or where a jump lands (B-316)
    ontab: (tab: BrainTab) => void;
    knowledge?: HouseKnowledgeView; // Wat ik weet, an administrator from Betrokken (E11.48)
    get?: (what: string) => void;
    focus?: string | null; // where a jump lands inside a tab ("knowledge:area:music:role")
    onmore?: (id: string) => void; // Lees meer: the manual at that part (QA 3)
    brief?: Snippet; // "Bewaard." in the head of a window of Brein (E11.25)
    foot?: Snippet; // short messages at the foot of a window of Brein (E11.3)
    onsheet?: (open: boolean) => void; // a window of Brein opens or closes
  }
  let { snap, t, send, onlimit, devices, why, onwhynot, onexclude, later, ontest, tab, ontab, knowledge, get, focus = null, onmore, brief, foot, onsheet }: Props =
    $props();
  const tabs = $derived(brainTabs(snap.level, Boolean(snap.rhythm), snap.user.isAdmin));
  const current = $derived(openTab(tab, tabs));
  const LABEL: Record<BrainTab, string> = {
    readiness: "ui.brain.tab.readiness",
    rules: "ui.brain.tab.rules",
    rhythm: "ui.brain.tab.rhythm",
    knowledge: "ui.brain.tab.knowledge",
    devices: "ui.brain.tab.devices",
  };

  // Straks under Ritme: asked while that tab is open – again with a new picture of the house
  // (also after a jump in a demo house), at most every 15 s, and else once a minute.
  let laterAt = 0;
  function askLater(): void {
    laterAt = Date.now();
    send({ type: "get", what: "later" });
  }
  $effect(() => {
    if (current !== "rhythm") return;
    void snap;
    const timer = setTimeout(askLater, Math.max(0, laterAt + 15000 - Date.now()));
    return () => clearTimeout(timer);
  });
  $effect(() => {
    if (current !== "rhythm") return;
    const timer = setInterval(askLater, 60000);
    return () => clearInterval(timer);
  });
</script>

<div class="brain">
  <TabStrip {current} label={t("ui.brain.tabs")} prefix="brain" tour="brain-tabs" onpick={ontab}
    tabs={tabs.map((one) => ({ id: one, label: t(LABEL[one]), count: tabCount(one, snap.readiness, snap.rules, snap.knowledgeWaiting ?? 0) }))} />

  <div class="panel" role="tabpanel" id="brain-panel" aria-labelledby="brain-tab-{current}">
    {#if current === "readiness"}
      <!-- "Klaar voor autonomie?" (E4.27): how far HouseMind is, per part. -->
      <div data-tour="readiness"><Readiness parts={snap.readiness ?? []} others={snap.readinessOther ?? []} lang={snap.language} {t} {onlimit} {send} onmore={onmore ? () => onmore("leren-klaar-voor-autonomie") : undefined} roomIcons={roomIcons(snap.rooms)} /></div>
    {:else if current === "rules"}
      <!-- House rules (E4.30): part of Brein from level 3 (redesign step 3). -->
      <div data-tour="rules"><Rules rules={snap.rules ?? []} heat={snap.ruleDegrees} rooms={snap.rooms ?? []} {t} {send} /></div>
    {:else if current === "rhythm" && snap.rhythm}
      <RhythmCard rhythm={snap.rhythm} lang={snap.language} {t}>
        <LaterCard {later} {t} {ontest} />
      </RhythmCard>
    {:else if current === "knowledge" && get}
      <!-- Wat ik weet (E11.48): what HouseMind knows of the house, everything to take back (E3.22). -->
      <Knowledge view={knowledge} lang={snap.language} {t} {send} {get} {focus} roomIcons={roomIcons(snap.rooms)} waiting={snap.knowledgeWaiting ?? 0} />
    {:else if current === "devices"}
      <section class="col" aria-label={t("tabs.devices")}>
        <Devices {devices} isAdmin={snap.user.isAdmin} lang={snap.language} name={snap.vesta?.name} excluded={[]} {t} {onexclude} {onwhynot} {why}
          onlevels={(message) => send({ type: "levels", ...message })}
          ontemps={(message) => send({ type: "temperatures", ...message })} {brief} {foot} {onsheet} />
      </section>
    {/if}
  </div>
</div>

<style>
  .brain { display: flex; flex-direction: column; gap: 14px; }
  .col { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
</style>
