<script lang="ts">
  import Glyph from "./components/Glyph.svelte";
  import Icon from "./components/Icon.svelte";
  import DayRing from "./components/DayRing.svelte";
  import LivingHouse from "./components/LivingHouse.svelte";
  import Orb from "./lib/Orb.svelte";
  import Sheet from "./components/Sheet.svelte";
  import Notices from "./components/Notices.svelte";
  import WhatsNew from "./components/WhatsNew.svelte";
  import Brief from "./components/Brief.svelte";
  import VestaWindow from "./components/VestaWindow.svelte";
  import Tour from "./components/Tour.svelte";
  import Trouble from "./components/Trouble.svelte";
  import Readiness from "./components/Readiness.svelte";
  import NoticeCard from "./components/NoticeCard.svelte";
  import About from "./sheets/About.svelte";
  import OrbLegend from "./components/OrbLegend.svelte";
  import ShowHouse from "./components/ShowHouse.svelte";
  import Help, { type HelpFocus } from "./sheets/Help.svelte";
  import HouseSettingsSheet from "./sheets/HouseSettings.svelte";
  import Onboarding from "./sheets/Onboarding.svelte";
  import PauseSheet from "./sheets/PauseSheet.svelte";
  import Play from "./sheets/Play.svelte";
  import TestPanel from "./sheets/TestPanel.svelte";
  import Preferences from "./sheets/Preferences.svelte";
  import RoomSheet from "./sheets/RoomSheet.svelte";
  import Setup from "./sheets/Setup.svelte";
  import SafeMode from "./components/SafeMode.svelte";
  import Brain from "./views/Brain.svelte";
  import Energy from "./views/Energy.svelte";
  import Home from "./views/Home.svelte";
  import Logbook from "./views/Logbook.svelte";
  import Tablet from "./views/Tablet.svelte";
  import Tidy from "./views/Tidy.svelte";
  import TidyGroup from "./components/TidyGroup.svelte";
  import { setTabletArea } from "./lib/tablet";
  import { aloud, setAloud, unlockVoice } from "./lib/voice";
  import { tourDue, tourFor, toured, type TourStep } from "./lib/tour";
  import { tabFor, type BrainTab } from "./lib/braintabs";
  import { tidyTabFor, type TidyTab } from "./lib/tidytabs";
  import { watchOpen } from "./lib/focus";
  import { covered, noticePlace, topLayer, tourMayStart, TOUR_QUIET_MS, type Layers } from "./lib/layers";
  import { chartVars } from "./lib/chartcolours";
  import { pickScheme, rememberScheme, restoreScheme, schemeVars, startScheme, VARIABLES } from "./lib/schemes";
  import { device } from "./lib/device.svelte";
  import { canListen } from "./lib/listen";
  import { Connection, type Notice as ShortMessage } from "./lib/connection.svelte";
  import { sceneOf, weatherIcon } from "./lib/livinghouse";
  import { orbLook, shownOrb } from "./lib/orb";
  import { HeldOrb } from "./lib/orbhold.svelte";
  import { menuTabs, tabsFor, translator } from "./lib/ui";
  import { demoNow, demoTime, percent } from "./lib/play";
  import { detectBrowser } from "./lib/michelp";
  import { othersWaiting, type Logbook as LogbookData, type Others } from "./lib/logbook";
  import type { DeviceRow, EnergySettingsView, HouseKnowledgeView, HouseSettings, IntegrationView, Later, MyData, NamingView, Notice, PlayView, ReadyPart, Room, TestView, TidyView, Why } from "./lib/types";

  const conn = new Connection();
  conn.connect();
  // A browser plays sound only after a touch: the first touch anywhere lets her speak later.
  if (typeof window !== "undefined") window.addEventListener("pointerdown", unlockVoice, { once: true });

  type SheetName = "none" | "preferences" | "pause" | "help" | "settings" | "about" | "room" | "readiness" | "orb" | "tidy" | "show";
  let sheet = $state<SheetName>("none");
  // What the buttons at the foot of the menu open is a page of its own, no window over the page
  // (E11.2, the administrator's wish, 29-12-2026): the menu stays, and any tab goes on from there.
  const PAGES: readonly SheetName[] = ["help", "settings", "preferences", "about", "readiness", "tidy"];
  const paged = $derived(PAGES.includes(sheet));
  let pausing = $state(false); // Pauze over such a page, which stays (E11.2)
  let unsaved = $state(false); // on that page something is changed and not kept yet (E5.18)
  let leaving = $state<(() => void) | null>(null); // where to, while HouseMind asks about that
  // A window of Brein itself is open (Standen, Temperaturen): "Bewaard." and short messages go
  // into it, as into the windows here (E11.3, E11.25).
  let innerSheet = $state(false);
  let room = $state<Room | null>(null);
  let activeTab = $state("home");
  let view = $state<"cards" | "network">("cards"); // Huis opens with the cards, on every level (E11.29)

  const snap = $derived(conn.snapshot);
  const level = $derived(snap?.level ?? 1);
  // Not set up yet (E13.4): only the start screen and the steps, on every level.
  const setupPending = $derived(Boolean(snap?.setup && snap.setup.state !== "done"));
  const t = $derived(translator(snap));
  // Each state stays a moment, so a tap shows violet long enough to be seen (E11.11).
  const held = new HeldOrb();
  $effect(() => held.want(shownOrb(snap?.orb ?? "calm", conn.waiting)));
  const orb = $derived(held.state);
  const look = $derived(orbLook(orb, level));
  // Asleep while the alarm is on (E10.3): "Welterusten · beveiligd".
  const secured = $derived(Boolean(snap?.secured) && look.state === "sleeping" && !conn.listening);
  const word = $derived(snap ? t(conn.listening ? "orb.listening" : look.textKey) + (secured ? ` · ${t("orb.secured_short")}` : "") : "");
  // The living house (E11.54): on Huis above the cards, with Vesta beside it; on Ontzorgd behind
  // her one calm screen. Not on a screen that is too low for it, a phone on its side.
  let across = $state(0); // how wide the page itself is, beside the menu and a column
  let high = $state(800);
  // The menu stands on the left where there is room for it: with words beside the icons, or as a
  // narrow strip on a tablet held upright. Elsewhere, on a phone, the tabs are at the bottom.
  let broad = $state(1024);
  const sided = $derived(level >= 2 && broad >= 900);
  const railed = $derived(level >= 2 && !sided && broad >= 600 && high >= 640);
  // Help, the tour, Test het huis and the settings are items at the foot of that menu, with their
  // word (E11.2, the administrator's wish, 29-12-2026); on a phone, which has no menu there, small
  // buttons at the top.
  const calmMenu = $derived(level === 1 && broad >= 600 && high >= 640); // beside her buttons, never over them
  const lowSlim = $derived(railed || (calmMenu && broad < 1000));
  const lowLeft = $derived(sided || railed || calmMenu);
  const house = $derived(snap?.livingHouse ?? null);
  const scene = $derived(sceneOf(house, new Date().getHours()));
  const roomy = $derived(across >= 640);
  const hero = $derived(Boolean(house) && level >= 2 && activeTab === "home" && high >= 560);
  const calmHouse = $derived(Boolean(house) && level === 1 && high >= 560);
  // With room, the house fills the picture, down to the car before it: the cards lie over what is
  // below that. Only a sun or moon high in the sky, or a page that is not wide enough for the words
  // beside it, makes more sky show.
  const highest = $derived(Math.min(scene.sun.on ? scene.sun.y : 999, scene.moon.strength > 0.2 ? scene.moon.y : 999));
  const over = $derived(hero && roomy && Boolean(snap?.mind || snap?.news)); // the first cards over the picture
  const heroFit = $derived(
    roomy ? { top: Math.min(225, highest - 60), bottom: 742, covered: over ? 44 : 0, at: 0.66, least: 1300 } : { top: 160, bottom: 750, covered: snap?.demo ? 173 : 84 },
  );
  const skyAccent = $derived(scene.bright ? look.deep : look.color);
  const tabs = $derived(tabsFor(level, snap?.features.energy ?? false, snap?.user.isAdmin ?? false));
  const openNotices = $derived(snap?.notifications?.length ?? 0);
  const liveRoom = $derived(room ? (snap?.rooms?.find((r) => r.id === room?.id) ?? room) : null);

  // A demo house (E17.3): the bar with the house's own time, running on between pictures.
  const demo = $derived(snap?.demo ?? null);
  // On Ontzorgd the bar has a row of its own where it does not fit beside the name: everything
  // is then lower, so the house is too, and stays below the words.
  const demoBelow = $derived(Boolean(demo) && level === 1 && across < 960);
  let demoAt = $state(Date.now());
  let demoTick = $state(Date.now());
  $effect(() => {
    void demo?.now;
    demoAt = Date.now();
  });
  $effect(() => {
    if (!demo) return;
    const timer = setInterval(() => (demoTick = Date.now()), 1000);
    return () => clearInterval(timer);
  });
  const demoClock = $derived(demo ? demoTime(demoNow(demo, demoAt, demoTick), snap?.language ?? "en") : "");
  // 'Speel het huis' only in a browser on a wide screen, as a column right of the main screen –
  // not in the Home Assistant app, not on a wall tablet (the administrator's wish, B-187).
  let wide = $state(typeof matchMedia !== "undefined" && matchMedia("(min-width: 1200px)").matches);
  if (typeof matchMedia !== "undefined") matchMedia("(min-width: 1200px)").addEventListener("change", (e) => (wide = e.matches));
  const inBrowser = typeof navigator === "undefined" || !detectBrowser(navigator.userAgent).startsWith("ha_");
  const playHere = $derived(Boolean(demo) && wide && inBrowser);
  const demoState = $derived(
    !demo ? "" : !demo.running ? t("play.still")
      : demo.speed > 1 ? t("play.faster", { speed: demo.speed })
      : demo.speed < 1 ? t("play.slower", { speed: Math.round(1 / demo.speed) }) : "",
  );
  // What happened, again when the house changed – at most every 1.5 s.
  let playAt = 0;
  $effect(() => {
    if (!playHere || !snap) return;
    const timer = setTimeout(() => {
      playAt = Date.now();
      conn.get("play");
    }, Math.max(0, playAt + 1500 - Date.now()));
    return () => clearTimeout(timer);
  });
  const playHelp = (): void => openHelp({ kind: "manual", id: "speel-het-huis" });

  // Test het huis (E17.4, B-388): for an administrator on Expert. On a wide screen in a browser
  // it is a column right of the main screen, like Speel het huis (it takes that column's place
  // while open), opened from the foot of the menu (E11.2); elsewhere – a phone, a narrower window, the Home Assistant app – it is a page of
  // its own in the menu.
  const testAside = $derived(wide && inBrowser);
  const testItem = $derived(tabs.includes("test"));
  const menu = $derived(menuTabs(tabs, testAside || lowLeft));
  let testOpen = $state(false);
  const testShown = $derived((testOpen && testAside) || activeTab === "test");
  // The window grew wide while the page was open: the column takes it over.
  $effect(() => {
    if (testAside && activeTab === "test") {
      activeTab = "home";
      testOpen = true;
    }
  });
  function pickTab(tab: string): void {
    if (tab === "test" && testAside) testOpen = !testOpen;
    else leave(() => goTo(tab));
  }
  function goTo(tab: string): void {
    if (paged) closeHelp();
    conn.said = null;
    activeTab = tab;
  }
  /** Another page than the one that is open. What was changed on it and not kept is never gone
   * without a word (E5.18): HouseMind asks first. Close and Escape on the page itself are that
   * choice already. */
  function leave(go: () => void): void {
    if (paged && unsaved) leaving = go;
    else go();
  }
  const testHelp = (): void => openHelp({ kind: "manual", id: "test-het-huis" });
  // The panel follows the house: again when the house changed – at most every 1.5 s.
  let testAt = 0;
  $effect(() => {
    if (!testShown || !snap) return;
    const timer = setTimeout(() => {
      testAt = Date.now();
      conn.get("test");
    }, Math.max(0, testAt + 1500 - Date.now()));
    return () => clearTimeout(timer);
  });

  // What this device shows (E11.21, E11.23): its colour scheme from the files that passed the
  // check (or the device's own light or dark) and text size. A device that never chose starts
  // from the person's earlier choice. Less motion follows only the device itself (E11.22).
  if (typeof document !== "undefined") restoreScheme(document.documentElement);
  let prefersDark = $state(typeof matchMedia === "undefined" || matchMedia("(prefers-color-scheme: dark)").matches);
  if (typeof matchMedia !== "undefined") {
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => (prefersDark = e.matches));
  }
  $effect(() => {
    const prefs = snap?.prefs;
    const root = document.documentElement;
    if (!prefs) return;
    const scheme = pickScheme(snap?.themes ?? [], device.shown.scheme ?? startScheme(prefs.theme), prefersDark);
    for (const variable of [...Object.values(VARIABLES), "--vesta-glow"]) root.style.removeProperty(variable);
    if (scheme) {
      const vars = schemeVars(scheme);
      for (const [variable, value] of Object.entries(vars)) root.style.setProperty(variable, value);
      root.setAttribute("data-theme", scheme.base);
      root.style.colorScheme = scheme.base;
      rememberScheme(vars, scheme.base);
    } else {
      root.removeAttribute("data-theme");
      root.style.removeProperty("color-scheme");
      // No scheme could be read: the page has the colours of app.css, the charts theirs.
      for (const [variable, value] of Object.entries(chartVars({ base: prefersDark ? "dark" : "light", colours: {} }))) root.style.setProperty(variable, value);
    }
    largeText = (device.shown.textSize ?? prefs.textSize) === "large";
    root.classList.toggle("large-text", largeText);
    shownTheme = scheme ? scheme.base : null; // the manual follows it (E18.8)
    root.lang = snap?.language ?? "en";
  });

  $effect(() => {
    if (!tabs.includes(activeTab) && activeTab !== "home") activeTab = "home";
  });
  // Another tab starts at its top, not where the last one was scrolled to.
  let scroller = $state<HTMLElement | null>(null);
  $effect(() => {
    void activeTab;
    scroller?.scrollTo({ top: 0 });
  });

  // "Ja, open het": the screen where a setting is, at that part, lit up for a moment (E10.25).
  // Settings are in groups (E11.50): the sheet opens the group of that part first.
  let focusSection = $state<string | null>(null);
  conn.onopen = (offer) => {
    if (offer.sheet === "readiness") return showReadiness(offer.section);
    if (offer.sheet === "settings" && !snap?.user.isAdmin) return;
    if (offer.section === "tidy" || offer.section === "naming" || offer.section?.startsWith("tidy:")) {
      // At the tab the message is about (E14.15); the overview of the day keeps the person's.
      // Namen en indeling is a part of that page (E14.3).
      showTidy(tidyTabFor(offer.section), offer.section === "naming" ? "naming" : null);
      return;
    }
    open(offer.sheet === "settings" ? "settings" : "preferences", () => {
      focusSection = offer.section;
      spot(offer.section);
    });
  };

  function spot(section: string, tries = 12): void {
    // The part may need a moment: its group opens, or the House settings are still coming in.
    setTimeout(() => {
      const part = document.querySelector<HTMLElement>(`[data-section="${section}"]`);
      if (!part) {
        if (tries > 0) spot(section, tries - 1);
        return;
      }
      const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
      part.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
      part.classList.add("spot");
      setTimeout(() => part.classList.remove("spot"), 2500);
    }, tries === 12 ? 350 : 150);
  }

  // "Klaar voor autonomie?" (E4.27): in Brein from level 3, else as a sheet – lit up for a moment.
  const showReadiness = (section = "readiness"): void => leave(() => toReadiness(section));
  function toReadiness(section: string): void {
    if (tabs.includes("brain")) {
      goTo("brain");
      sheet = "none";
      brainTab = tabFor(section) ?? brainTab; // its own tab in Brein (E11.42, B-316)
      brainFocus = section; // a line inside the tab, such as a room in Wat ik weet (E11.48)
    } else show("readiness");
    spot(section.split(":")[0]);
  }

  // Home Assistant netjes (E14.1, B-363): a page of its own in the menu for an administrator on
  // Expert; on the other levels 'Bekijken' on one of its messages opens it as a sheet.
  const showTidy = (tab: TidyTab | null = null, part: string | null = null): void => leave(() => toTidy(tab, part));
  function toTidy(tab: TidyTab | null, part: string | null): void {
    tidyTab = tab ?? tidyTab;
    if (tabs.includes("tidy")) {
      goTo("tidy");
      sheet = "none";
    } else show("tidy");
    if (part) spot(part);
  }

  // Brein in tabs (E11.42, B-316): the tab this person had open last, also on another device.
  let brainTab = $state<string | null>(null);
  let brainFocus = $state<string | null>(null);
  $effect(() => {
    if (brainTab === null && snap) brainTab = snap.prefs.brainTab ?? null;
  });
  function pickBrainTab(tab: BrainTab): void {
    brainTab = tab;
    conn.send({ type: "set_pref", key: "brain_tab", value: tab });
  }
  // The Check-up in tabs (E14.15, B-536): kept per person in the same way.
  let tidyTab = $state<string | null>(null);
  $effect(() => {
    if (tidyTab === null && snap) tidyTab = snap.prefs.tidyTab ?? null;
  });
  function pickTidyTab(tab: TidyTab): void {
    tidyTab = tab;
    conn.send({ type: "set_pref", key: "tidy_tab", value: tab });
  }

  // Lees meer under Vesta's answer: the manual at that part (E10.26); Help is the manual (E11.4).
  let helpFocus = $state<HelpFocus | null>(null);
  let big = $state(false); // the manual on the whole screen (E18.8)
  let shownTheme = $state<string | null>(null);
  let largeText = $state(false);
  /** Close or Escape on a page. */
  function closePage(): void {
    conn.said = null;
    // Over HouseMind is opened from Mijn voorkeuren, and goes back there.
    if (sheet === "about") open("preferences");
    else closeHelp();
  }
  function closeHelp(): void {
    sheet = "none";
    pausing = false;
    helpFocus = null;
    big = false;
  }
  // Pauze… or Help among Vesta's choices (E10.18).
  conn.onchoose = (what) => open(what === "help" ? "help" : "pause");
  conn.onread = (more) => openHelp({ kind: more.kind, id: more.id });
  const openHelp = (focus: HelpFocus): void => open("help", () => (helpFocus = focus));

  // The tour (E11.5): once per person and level, after the introduction, when nothing else is
  // open; never on a wall tablet. Its own button beside Help starts it again in full (E11.4).
  let touring = $state<TourStep[] | null>(null);

  // One layer at a time (E11.3, B-107): an emergency, then Vesta's window, then a sheet, then the
  // tour, then a short message. A message waits for the window, the introduction or the tour,
  // and sits at the foot of an open sheet.
  // What went wrong does not wait: it lies above every window (audit P2-43). The first set-up, a
  // wall tablet and the screen after a failed update have no place of their own for messages.
  const bare = $derived(Boolean(snap?.safeMode || snap?.tablet) || setupPending);
  const above = (n: ShortMessage): boolean => n.kind === "problem" || (bare && n.kind === "saved");
  const problems = $derived(conn.notices.filter(above));
  const notices = $derived(conn.notices.filter((n) => !above(n) && (level > 1 || n.kind !== "said")));
  const layers: Layers = $derived({
    emergency: snap?.orb === "emergency",
    vesta: conn.vesta.open,
    sheet: (sheet !== "none" && !paged) || (paged && big) || pausing || leaving !== null || (innerSheet && !paged),
    introduction: Boolean(snap?.onboarding.person),
    tour: touring !== null,
    notices: notices.length,
  });
  const noticesAt = $derived(noticePlace(layers));
  // When the last message came or went: the tour starts only after 10 seconds of quiet.
  let lastNoticeAt = $state<number | null>(null);
  let noticeCount = 0;
  $effect(() => {
    if (notices.length !== noticeCount) {
      noticeCount = notices.length;
      lastNoticeAt = Date.now();
    }
  });
  // A short confirmation ("Bewaard") is plain text in the header, next to the buttons (E11.25,
  // wish from a real house): 2 seconds on Normaal, 4 on Langer, until tapped on Lang. Its time
  // starts once it can be seen – it waits for Vesta's window, the introduction or the tour like
  // every short message (E11.3); with a sheet open it is in the sheet's head.
  let header = $state<HTMLElement | null>(null); // the part of it with the buttons
  let headerSeen = $state(true);
  $effect(() => {
    if (!header || !scroller || typeof IntersectionObserver === "undefined") return;
    const watch = new IntersectionObserver(([entry]) => (headerSeen = entry.isIntersecting), { root: scroller });
    watch.observe(header);
    return () => watch.disconnect();
  });
  // An emergency of the house lies above whatever is open (E11.3; final audit, R3-P2-42), and is
  // there too when the card on Huis is out of sight: on another page, or scrolled down. A wall
  // tablet has a red screen of its own for smoke, carbon monoxide, gas and a break-in; what it
  // says besides, such as a leak, comes here when something is open.
  let windows = $state(0); // every window that is open, wherever it is drawn
  $effect(() => watchOpen((count) => (windows = count)));
  const cardShown = $derived(Boolean(snap?.tablet) || (headerSeen && !paged && (level === 1 || activeTab === "home")));
  const dangers = $derived(
    (covered(layers, Boolean(snap?.safeMode) || setupPending) || windows > 0 || !cardShown) && !snap?.tablet?.alarm
      ? (snap?.notifications ?? []).filter((n) => n.kind === "emergency")
      : [],
  );
  const briefShown = $derived(conn.brief !== null && noticesAt !== "wait");
  $effect(() => {
    const brief = conn.brief;
    const ms = conn.timing.briefMs;
    if (!brief || noticesAt === "wait" || ms === null) return;
    const timer = setTimeout(() => {
      if (conn.brief?.round === brief.round) conn.brief = null;
    }, ms);
    return () => clearTimeout(timer);
  });

  // An emergency goes before the tour: it stops, and comes back later when it is still due.
  $effect(() => {
    if (layers.emergency && touring) touring = null;
  });

  $effect(() => {
    if (!snap || touring || snap.tablet) return;
    const seen = snap.prefs.tour ?? [];
    const due = tourDue({ level, seen, tablet: false, introducing: Boolean(snap.onboarding.person) || setupPending, busy: topLayer(layers) !== null || paged });
    if (!due) return;
    const steps = tourFor(level, snap.user.isAdmin, seen);
    const quiet = lastNoticeAt === null ? 0 : lastNoticeAt + TOUR_QUIET_MS - Date.now();
    const timer = setTimeout(() => {
      if (!tourMayStart(layers, lastNoticeAt, Date.now())) return;
      if (steps.length) touring = steps;
      else conn.send({ type: "set_pref", key: "tour", value: toured(level, seen) });
    }, Math.max(1500, quiet));
    return () => clearTimeout(timer);
  });
  function endTour(): void {
    touring = null;
    conn.send({ type: "set_pref", key: "tour", value: toured(level, snap?.prefs.tour ?? []) });
  }
  function startTour(): void {
    leave(() => {
      closeHelp();
      touring = tourFor(level, Boolean(snap?.user.isAdmin), [], true);
    });
  }
  // Her voice for a text of the tour or the introduction, when it is on for this device.
  function readAloud(key: string): void {
    if (aloud()) conn.send({ type: "vesta_read", key });
  }
  let voiceOn = $state(true);
  $effect(() => {
    voiceOn = aloud();
  });

  // Vesta waits with a question while another screen is open (E10.28).
  $effect(() => {
    conn.setBusy(sheet !== "none" || Boolean(snap?.onboarding?.person) || touring !== null || setupPending);
  });

  $effect(() => {
    if (activeTab === "brain" && level >= 4 && brainTab === "devices") conn.get("devices"); // when its tab opens; then it follows by itself (E11.49)
  });
  $effect(() => {
    if (activeTab !== "tidy") return;
    conn.get("tidy"); // Home Assistant netjes, when its page opens (E14.1)
    conn.get("naming"); // and Namen en indeling on it (E14.3)
  });

  // Logboek (E11.34): the lines when it opens, and again when the house changed – at most once
  // every few seconds, however busy the house is.
  let logAt = 0;
  let logPeriod = $state({ period: "recent", day: "" }); // the period chosen in Logboek (E11.36)

  // Why Vesta has her colour (E10.4): what else waits for you, as Huis counts it, and a tap
  // that opens Logboek at it – or, without Logboek (Ontzorgd), her window, where she says it.
  const waiting = $derived(
    snap ? othersWaiting(snap.level >= 3 ? snap.proposals ?? [] : [], snap.notifications ?? [], snap.why) : 0,
  );
  let logFocus = $state<Why | null>(null);
  function showWhy(why: Why | null): void {
    if (!tabs.includes("logbook")) {
      conn.send({ type: "orb_tap" });
      return;
    }
    sheet = "none";
    activeTab = "logbook";
    logFocus = why;
  }
  // What someone else did (E11.38) comes from Home Assistant, only while it is asked for; the
  // lines of another period never stay on the screen.
  let logOthers = $state(false);
  function showOthers(on: boolean): void {
    logOthers = on;
    delete conn.data.logbook_others;
    if (on) getLog();
  }
  function getLog(): void {
    logAt = Date.now();
    const { period, day } = logPeriod;
    conn.get("logbook", period === "recent" ? {} : { period, day });
    if (logOthers) conn.get("logbook_others", { period, day });
  }
  $effect(() => {
    if (activeTab !== "logbook" || !snap) return;
    const timer = setTimeout(getLog, Math.max(0, logAt + 3000 - Date.now()));
    return () => clearTimeout(timer);
  });
  // A conversation with Vesta ends up in Logboek: fetch it when her window closes.
  let vestaWasOpen = false;
  $effect(() => {
    const open = conn.vesta.open;
    if (vestaWasOpen && !open && activeTab === "logbook") setTimeout(getLog, 400);
    vestaWasOpen = open;
  });

  function open(name: SheetName, then?: () => void): void {
    if (name === "pause" && paged) {
      pausing = true; // the page under it stays, with what was changed on it
      return;
    }
    const go = (): void => {
      show(name);
      then?.();
    };
    if (name === sheet) go();
    else leave(go);
  }
  function show(name: SheetName): void {
    sheet = name;
    pausing = false;
    helpFocus = null;
    big = false;
    focusSection = null;
    conn.said = null;
    if (name === "readiness") conn.get("readiness");
    if (name === "settings") {
      conn.get("settings");
      conn.get("energy_settings");
      conn.get("integration");
    }
    if (name === "tidy") {
      conn.get("tidy");
      conn.get("naming");
    }
  }

  const named = (shown: string, name: string): string => (name.toLowerCase().includes(shown.toLowerCase()) ? name : `${shown}, ${name}`);
  function titleOf(name: SheetName): string {
    if (name === "room" && liveRoom) return liveRoom.name;
    return name === "help" ? t("ui.manual.title") : t(`ui.sheet.${name}`);
  }

  function talk(text: string): boolean {
    return conn.send({ type: "talk", text });
  }

  function answer(proposal: number, code: string): void {
    conn.send({ type: "answer", proposal, answer: code });
  }

  function noticeAction(notice: Pick<Notice, "id" | "proposal">, action: string, extra: Record<string, unknown> = {}): void {
    const own = ["snooze", "dismiss", "mute", "unmute"]; // Later, Klaar, Niet meer tonen, Weer tonen (E10.40)
    if (notice.proposal !== null && !own.includes(action)) answer(notice.proposal, action);
    else conn.send({ type: "notification", id: notice.id, action, ...extra });
    if (activeTab === "logbook") setTimeout(getLog, 400);
  }

  function pause(minutes: number | null, domain: string | null): void {
    conn.send({ type: "pause", minutes, domain });
    if (pausing) pausing = false;
    else sheet = "none";
  }

  // Kept meanwhile (Bewaren on a slow line): then there is nothing to ask any more.
  $effect(() => {
    if (leaving && !unsaved) goOn();
  });
  function goOn(): void {
    const go = leaving;
    leaving = null;
    unsaved = false;
    go?.();
  }

  function whyNot(entity: string): void {
    conn.send({ type: "why_not", entity });
  }
</script>

<svelte:window bind:innerHeight={high} bind:innerWidth={broad} />

{#if snap?.safeMode}
  <!-- After a failed update (E13.13): only this screen; the emergency reactions keep working. -->
  <SafeMode reason={snap.safeMode} admin={snap.user.isAdmin} {t} />
{:else if snap && setupPending}
  <!-- Not set up yet (E13.4): only the start screen and the steps, on every level and on a
       wall tablet; Help stays. -->
  <Setup {snap} settings={conn.data.settings as HouseSettings | undefined} integration={conn.data.integration as IntegrationView | undefined}
    preview={conn.data.ai_preview as string | undefined}
    {t} send={(m) => conn.send(m)} get={(w) => conn.get(w)} onhelp={() => open("help")}
    onread={readAloud} onspeak={canListen() ? (step) => void conn.listenFor(step) : undefined}
    heard={conn.introHeard} listening={conn.introListening} />
  {#if sheet === "help"}
    <Sheet title={t("ui.manual.title")} closeLabel={t("ui.close")} wide full whole={big} onclose={closeHelp}>
      <Help {t} manual={snap.manual} lang={snap.language} theme={shownTheme} large={largeText}
        name={snap.vesta?.name ?? "Vesta"} focus={helpFocus} bind:big onclose={closeHelp} />
    </Sheet>
  {/if}
{:else if snap?.tablet}
  <Tablet {snap} {orb} {t} online={conn.online} speaking={conn.speaking} listening={conn.listening} said={conn.said?.text ?? null} send={(m) => conn.send(m)} onpause={() => open("pause")}
    onanswer={answer} onexit={() => { setTabletArea(null); location.reload(); }} />
  {#if sheet === "pause"}
    <Sheet title={t("ui.sheet.pause")} closeLabel={t("ui.close")} onclose={() => (sheet = "none")}>
      <PauseSheet {snap} {t} onpause={pause} />
    </Sheet>
  {/if}
{:else}
<div class="app" class:carefree={level === 1} class:sided class:railed>
  {#if !snap}
    <main class="loading" aria-busy="true"><p>HouseMind…</p></main>
  {:else}
    {#if sided || railed}
      <!-- Where there is room the menu is on the left: icon and word, like the tab bar, and at its
           foot Help, the tour, Test het huis and the settings (E11.2). -->
      <nav class="side" data-tour="tabs" aria-label={t("ui.menu")}>
        <span class="brand">{t("app.name")}</span>
        {#each menu as tab (tab)}
          <button data-tour="tab-{tab}" aria-current={activeTab === tab && !paged ? "page" : undefined} onclick={() => pickTab(tab)}
            aria-label={tab === "logbook" && openNotices ? `${t(`tabs.${tab}`)}, ${openNotices}` : undefined}>
            <Icon name={tab} /><span class="label">{t(`${railed ? "tabs_short" : "tabs"}.${tab}`)}</span>
            {#if tab === "logbook" && openNotices}<span class="count">{openNotices}</span>{/if}
          </button>
        {/each}
        <div class="foot">{@render items(railed)}</div>
      </nav>
    {/if}

    <div class="column" class:roomy class:calm-house={calmHouse} bind:clientWidth={across} style:--sky-words={scene.words} style:--sky-veil={scene.veil} style:--sky-ground={scene.ground} style:--sky-accent={skyAccent}>
      {#if calmHouse && !paged}
        <div class="backdrop" class:whole={demoBelow && high < 800} data-scene><LivingHouse {scene} fit={{ top: demoBelow && high < 1000 ? -860 : -589, bottom: 840 }} vesta={look.color} did={house?.did} /><div class="veil"></div></div>
      {/if}
      <!-- The page scrolls in its own area above Vraag Vesta and the tabs: nothing ever lies
           half under them (redesign step 3; WCAG 2.5.8 and 2.4.11). -->
      <!-- Scrolled down, the header is out of sight: the confirmation stays at the top right. -->
      {#if briefShown && noticesAt === "screen" && !headerSeen && !paged}{@render brief(true)}{/if}
      <div class="stage">
      <div class="scroller" class:behind={paged} inert={paged} bind:this={scroller}>
      <!-- The same header on every screen and device: Vesta – and on a phone, without a menu on the
           left, also Help, the tour, House settings and My preferences (E11.2, B-108, E11.4). -->
      <div class="top" class:hero>
      {#if hero}
        <div class="picture" data-scene><LivingHouse {scene} fit={heroFit} vesta={look.color} {t} numbers={roomy ? 1.1 : 0} did={house?.did} /><div class="veil"></div></div>
      {/if}
      <header class:stacked={level >= 2} class:with-demo={Boolean(demo)} class:demo-below={demoBelow} class:on-sky={calmHouse || (hero && roomy)}>
        {#if hero && !roomy && house && (house.weatherText || house.sun?.text)}
          <p class="sky">{#if house.weatherText}<strong>{house.weatherText}</strong>{/if}{#if house.sun?.text}<span>{house.sun.text}</span>{/if}</p>
        {/if}
        {#if level === 1}
          <span class="name">{t("app.name")}</span>
        {:else}
          <div class="status" data-tour="vesta">
            <Orb state={orb} {level} size={hero ? (across >= 900 ? 124 : roomy ? 104 : 62) : 40} speaking={conn.speaking} listening={conn.listening} label="{word}. {t('orb.tap_hint')}"
              ontap={() => conn.send({ type: "orb_tap" })} onhold={() => open("pause")} />
            <div class="words">
              <!-- A tap on her word explains her colours (E11.11). -->
              <h1><button class="word" aria-label="{word}. {t('ui.orb_legend.open')}" onclick={() => open("orb")}>{#if !(hero && roomy)}<Glyph shape={look.shape} color={look.color} deep={look.deep} />{/if} {word}</button></h1>
              {@render line()}
              {#if hero && roomy && house?.weatherText}<p class="weather"><Icon name={weatherIcon(house.weather, scene.height)} size={22} /> {house.weatherText}</p>{/if}
            </div>
          </div>
        {/if}
        {#if demo}
          <!-- Only in a demo house, next to the name (E17.3, B-187; the administrator's wish):
               'Demohuis', its own time, and whether it stands still or runs slower or faster. A
               real house shows only the name. Under Vesta's status on levels 2–4, and on a phone
               in a row of its own. -->
          <div class="demo">
            <span class="demo-tag">{t("play.bar")}</span>
            <span class="demo-time">{[demoClock, demoState, demo.busy ? `${percent(demo.busy.done)}%` : ""].filter(Boolean).join(" · ")}</span>
            <!-- The example of the wall tablet (E11.56): on every level and every device. -->
            <button class="demo-try" onclick={() => open("show")}>{t("show.open")}</button>
          </div>
        {/if}
        {#if snap.tests?.length}
          <!-- A testkwartier runs (E17.8): every screen of an administrator on Expert says so,
               with Stop, which ends every test and puts everything back. -->
          <div class="testing" role="status">
            <span class="testing-tag">{t("test.bar", { count: snap.tests.length, at: snap.tests[snap.tests.length - 1].until }, snap.tests.length)}</span>
            <button onclick={() => conn.send({ type: "test", do: "stop_all" })}>{t("test.bar.stop")}</button>
          </div>
        {/if}
        <div class="corner" bind:this={header}>
          {#if briefShown && noticesAt === "screen" && headerSeen}{@render brief()}{/if}
          {#if !lowLeft}{@render buttons()}{/if}
        </div>
      </header>
      </div>

      {#if level === 1}
        <main class="calm" class:on-sky={calmHouse}>
          <div class="ringed" data-tour="vesta">
            <DayRing dots={snap.dayRing ?? []} size={250} {t} />
            <Orb state={orb} {level} size={180} speaking={conn.speaking} listening={conn.listening} label="{word}. {t('orb.tap_hint')}"
              ontap={() => conn.send({ type: "orb_tap" })} onhold={() => open("pause")} />
          </div>
          <div class="calm-words">
            <h1><button class="word" aria-label="{word}. {t('ui.orb_legend.open')}" onclick={() => open("orb")}><Glyph shape={look.shape} color={look.color} deep={look.deep} size={18} /> {word}</button></h1>
            {@render line()}
            {#if snap.mind?.length}
              <!-- What it did last, one sentence (E11.30) -->
              <p class="mind">{snap.mind[0].at} · {snap.mind[0].text}</p>
            {/if}
            {#if snap.totalAreas}
              <p class="dots" role="img" aria-label={t("status.active_rooms", {}, snap.activeAreas)}>
                {#each Array(snap.totalAreas) as _, i (i)}<span class:on={i < snap.activeAreas}></span>{/each}
              </p>
            {/if}
            <p class="hint" role="status">{conn.said?.text ?? t("orb.tap_hint")}</p>
          </div>
          {#each snap.notifications ?? [] as notice (notice.id)}
            <!-- Only an emergency card can come with the calm screen (E11.27). -->
            <div class="emergency-card"><NoticeCard {notice} {t} onaction={(a, extra) => noticeAction(notice, a, extra)} /></div>
          {/each}
          <div class="actions">
            <!-- The same "Vraag Vesta" as on the other levels (E10.15, E11.27). -->
            <button class="pill ask-vesta" data-tour="ask" onclick={() => conn.send({ type: "orb_tap" })}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
              {t("ui.ask_vesta")}
            </button>
            <button class="pill" data-tour="pause" onclick={() => open("pause")}>{t("ui.pause")}</button>
          </div>
        </main>
      {:else}
        <main class="levelled" class:over>
          {#if snap.news}
            <WhatsNew news={snap.news} {t} onread={() => conn.send({ type: "set_pref", key: "seen_version", value: snap?.version })} />
          {/if}
          {#if activeTab === "home"}
            <Home {snap} {t} {view} onview={(v) => (view = v)} onroom={(r) => { room = r; open("room"); }} onanswer={answer}
              onnotice={noticeAction} onlogbook={() => (activeTab = "logbook")} {orb} />
          {:else if activeTab === "logbook"}
            <Logbook {snap} log={conn.data.logbook as LogbookData | undefined} {t} send={(m) => conn.send(m)}
              onnotice={noticeAction} onchanged={getLog}
              period={logPeriod.period} day={logPeriod.day} onperiod={(period, day) => { logPeriod = { period, day }; delete conn.data.logbook_others; getLog(); }}
              withothers={logOthers} others={conn.data.logbook_others as Others | undefined} onothers={showOthers}
              focus={logFocus} onfocused={() => (logFocus = null)} />
          {:else if activeTab === "energy" && snap.energy}
            <Energy energy={snap.energy} {level} {t} onmore={(id) => { helpFocus = { kind: "manual", id }; open("help"); }}
              ontidy={snap.user.isAdmin ? showTidy : undefined} />
          {:else if activeTab === "brain"}
            <Brain {snap} {t} send={(m) => conn.send(m)} onmore={(id) => { helpFocus = { kind: "manual", id }; open("help"); }}
              onlimit={snap.user.isAdmin ? () => conn.onopen?.({ sheet: "settings", section: "max_step" }) : undefined}
              devices={conn.data.devices as DeviceRow[] | undefined} why={conn.why} onwhynot={whyNot}
              later={conn.data.later as Later | undefined}
              ontest={tabs.includes("test") ? () => { if (testAside) testOpen = true; else activeTab = "test"; } : undefined}
              tab={brainTab} ontab={pickBrainTab}
              brief={briefShown && noticesAt === "sheet" && innerSheet ? brief : undefined}
              foot={noticesAt === "sheet" && innerSheet && notices.length ? noticeStack : undefined}
              onsheet={(opened) => (innerSheet = opened)}
              knowledge={conn.data.house_knowledge as HouseKnowledgeView | undefined} get={(w) => conn.get(w)} focus={brainFocus}
              onexclude={(id, on, kept) => conn.send({ type: "house_setting", key: "excluded", value: { [id]: on } }, (ok) => { kept(ok); conn.get("devices"); })} />
          {:else if activeTab === "tidy"}
            <Tidy tidy={conn.data.tidy as TidyView | undefined} naming={conn.data.naming as NamingView | undefined} lang={snap.language} {t} send={(m) => conn.send(m)}
              tab={tidyTab} ontab={pickTidyTab} />
          {:else if activeTab === "test"}
            <TestPanel view={conn.data.test as TestView | undefined} demo={Boolean(demo)} {t} send={(m) => conn.send(m)} onhelp={testHelp} />
          {/if}
        </main>
      {/if}
      </div>
      {#if paged && !snap.onboarding.person}
        {#key sheet}
          <Sheet page title={titleOf(sheet)} closeLabel={t("ui.close")} full={sheet === "help"} whole={sheet === "help" && big} onclose={closePage}
            foot={noticesAt === "sheet" && big && notices.length ? noticeStack : undefined}
            brief={briefShown && (noticesAt === "screen" || big) ? brief : undefined}>{@render inside()}</Sheet>
        {/key}
      {/if}
      </div>
      {#if level === 1 && lowLeft}<div class="low side" class:slim={lowSlim} class:behind={paged} inert={paged}>{@render items(lowSlim)}</div>{/if}
      {#if level >= 2}
        <!-- Talking goes through Vesta (E10.15, B-111): one button opens her window, where you
             talk or type; earlier conversations are in Logboek. -->
        <div class="dock">
          <button class="ask" data-tour="talk" onclick={() => conn.send({ type: "orb_tap" })}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
            {t("ui.ask_vesta")}
          </button>
          <!-- Pause with one tap on every level, also with a keyboard (QA 2, H-13; E4.33). -->
          <button class="dock-pause" data-tour="pause" aria-pressed={snap.paused.active} onclick={() => open("pause")}>{t("ui.pause")}</button>
        </div>
        {#if !sided && !railed}
        <nav class="tabs" data-tour="tabs" aria-label={t("ui.menu")} style:--cols={menu.length}>
          {#each menu as tab (tab)}
            <button data-tour="tab-{tab}" aria-current={activeTab === tab && !paged ? "page" : undefined} onclick={() => pickTab(tab)}
              aria-label={tab === "logbook" && openNotices ? `${t(`tabs_short.${tab}`)}, ${openNotices}` : undefined}>
              <span class="icon"><Icon name={tab} />{#if tab === "logbook" && openNotices}<span class="count">{openNotices}</span>{/if}</span>
              <span class="label">{t(`tabs_short.${tab}`)}</span>
            </button>
          {/each}
        </nav>
        {/if}
      {/if}
    </div>

    {#if testOpen && testAside}
      <!-- Test het huis right of the main screen (E17.4): you see the house while you test. -->
      <aside class="play-column" aria-label={t("test.open")}>
        <TestPanel view={conn.data.test as TestView | undefined} demo={Boolean(demo)} {t} send={(m) => conn.send(m)}
          onhelp={testHelp} onclose={() => (testOpen = false)} />
      </aside>
    {:else if playHere && demo}
      <!-- 'Speel het huis' right of the main screen (E17.3, B-187): you see the house and the
           panel at the same time. -->
      <aside class="play-column" aria-label={t("play.open")}>
        <Play view={conn.data.play as PlayView | undefined} live={demo} language={snap.language} {t} send={(m) => conn.send(m)}
          onhelp={playHelp} onreadiness={() => showReadiness()}
          onlogbook={tabs.includes("logbook") ? () => pickTab("logbook") : undefined} />
      </aside>
    {/if}

    {#if pausing && paged}
      <Sheet over title={titleOf("pause")} closeLabel={t("ui.close")} onclose={() => (pausing = false)}
        foot={noticesAt === "sheet" && notices.length ? noticeStack : undefined}><PauseSheet {snap} {t} onpause={pause} /></Sheet>
    {/if}
    {#if leaving}
      <Sheet over title={t("ui.unsaved")} closeLabel={t("ui.close")} onclose={() => (leaving = null)}>
        <p class="leave">{t("ui.leave_text")}</p>
        <div class="leave-row">
          <button class="pill stay" onclick={() => (leaving = null)}>{t("ui.leave_back")}</button>
          <button class="pill" onclick={goOn}>{t("ui.leave_go")}</button>
        </div>
      </Sheet>
    {/if}
    {#if snap.onboarding.person}
      <Sheet title={t("ui.intro.title")} closeLabel={t("ui.intro.later")} onclose={() => conn.send({ type: "set_pref", key: "onboarded", value: true })}>
        <Onboarding {snap} settings={conn.data.settings as HouseSettings | undefined} {t} send={(m) => conn.send(m)} get={(w) => conn.get(w)}
          onread={readAloud} onspeak={canListen() ? (step) => void conn.listenFor(step) : undefined}
          heard={conn.introHeard} listening={conn.introListening} />
      </Sheet>
    {:else if sheet !== "none" && !paged}
      <Sheet title={titleOf(sheet)} closeLabel={t("ui.close")} whole={sheet === "show"} onclose={() => { conn.said = null; closeHelp(); }}
        foot={noticesAt === "sheet" && notices.length ? noticeStack : undefined}
        brief={briefShown && noticesAt === "sheet" ? brief : undefined}>{@render inside()}</Sheet>
    {/if}
  {/if}
  {#snippet inside()}
    {#if snap}
        {#if sheet === "preferences"}
          <Preferences {snap} {t} send={(m, answered) => conn.send(m, answered)} onkept={() => conn.kept(t("ui.saved"))} onabout={() => open("about")} focus={focusSection} onunsaved={(on) => (unsaved = on)}
            myData={conn.data.my_data as MyData | undefined} />
        {:else if sheet === "pause"}
          <PauseSheet {snap} {t} onpause={pause} />
        {:else if sheet === "help"}
          <Help {t} manual={snap.manual} lang={snap.language} theme={shownTheme} large={largeText}
            name={snap.vesta?.name ?? "Vesta"} focus={helpFocus} bind:big onclose={closeHelp}
            onask={(text) => talk(text)} onlisten={canListen() ? () => conn.send({ type: "orb_tap" }) : undefined} />
        {:else if sheet === "settings"}
          <HouseSettingsSheet settings={conn.data.settings as HouseSettings | undefined} energy={conn.data.energy_settings as EnergySettingsView | null | undefined}
            preview={conn.data.ai_preview as string | undefined}
           
            integration={conn.data.integration as IntegrationView | undefined}
            muted={conn.data.muted as { key: string; text: string }[] | undefined}
            {level} lang={snap.language} {t} send={(m, answered) => conn.send(m, answered)} onkept={() => conn.kept(t("ui.saved"))} get={(w) => conn.get(w)} onreadiness={() => showReadiness()}
            onknowledge={() => showReadiness("knowledge")} focus={focusSection} onunsaved={(on) => (unsaved = on)} />
        {:else if sheet === "tidy"}
          <TidyGroup tidy={conn.data.tidy as TidyView | undefined} naming={conn.data.naming as NamingView | undefined} lang={snap.language} {t} send={(m) => conn.send(m)}
            tab={tidyTab} ontab={pickTidyTab} />
        {:else if sheet === "readiness"}
          <Readiness parts={(conn.data.readiness as ReadyPart[] | undefined) ?? snap.readiness ?? []} lang={snap.language} {t} compact={!tabs.includes("brain")}
            onlimit={snap.user.isAdmin ? () => conn.onopen?.({ sheet: "settings", section: "max_step" }) : undefined}
            send={(m) => { conn.send(m); setTimeout(() => conn.get("readiness"), 400); }} />
        {:else if sheet === "orb"}
          <OrbLegend {t} now={orb} />
        {:else if sheet === "show"}
          <ShowHouse {t} language={snap.language} name={snap.vesta?.name ?? "Vesta"} note={t("show.nothing")} />
        {:else if sheet === "about"}
          <About version={snap.version} {t} speech={snap.speech} languages={snap.languageNames} haOldest={snap.haOldest ?? ""} name={snap.vesta?.name ?? "Vesta"} reaction={snap.reaction} />
        {:else if sheet === "room" && liveRoom}
          <RoomSheet room={liveRoom} {t} {level} onwhynot={whyNot} why={conn.why} send={(m) => conn.send(m)} />
        {/if}
    {/if}
  {/snippet}
  <!-- At the foot of the menu, as the items above them. ``short``: under the icon, on a narrow strip. -->
  {#snippet items(short: boolean)}
    {#if snap}
      <div class="two" data-tour="help">
        {@render item("help", short ? t("tabs_short.help") : t("ui.help"), t("ui.help"), () => open("help"), sheet === "help")}
        {@render item("tour", short ? t("tabs_short.tour") : t("ui.tour.start"), t("ui.tour.start"), startTour, false)}
      </div>
      {#if testItem}
        <!-- On a wide screen in a browser it opens and closes the column on the right, and is lit
             while that is open (E17.4); elsewhere it is a page. -->
        <button data-tour="tab-test" aria-label={named(t(short ? "tabs_short.test" : "tabs.test"), t("tabs.test"))} aria-pressed={testAside ? testOpen : undefined} aria-current={!testAside && activeTab === "test" && !paged ? "page" : undefined}
          onclick={() => pickTab("test")}><Icon name="test" /><span class="label">{t(short ? "tabs_short.test" : "tabs.test")}</span></button>
      {/if}
      {#if snap.user.isAdmin}
        <div data-tour="settings">{@render item("settings", short ? t("tabs_short.settings") : t("ui.house_settings"), t("ui.house_settings"), () => open("settings"), sheet === "settings")}</div>
      {/if}
      <div data-tour="prefs">{@render item("person", short ? t("tabs_short.preferences") : t("ui.my_preferences"), t("ui.my_preferences"), () => open("preferences"), sheet === "preferences" || sheet === "about")}</div>
    {/if}
  {/snippet}
  <!-- Its name for a screen reader begins with the word you see, for who works by voice. -->
  {#snippet item(icon: string, shown: string, name: string, act: () => void, here: boolean)}
    <button aria-label={named(shown, name)} aria-current={here ? "page" : undefined} onclick={act}><Icon name={icon} /><span class="label">{shown}</span></button>
  {/snippet}
  {#snippet buttons()}
    {#if snap}
      <!-- Help opens the manual; beside it the tour, lit up together in the tour (E11.4). -->
      <span class="pair" data-tour="help">
        <button class="round" aria-label={t("ui.help")} title={t("ui.help")} aria-current={sheet === "help" ? "page" : undefined} onclick={() => open("help")}><Icon name="help" size={20} /></button>
        <button class="round" aria-label={t("ui.tour.start")} title={t("ui.tour.start")} onclick={startTour}><Icon name="tour" size={20} /></button>
      </span>
      {#if snap.user.isAdmin}
        <button class="round" data-tour="settings" aria-label={t("ui.house_settings")} title={t("ui.house_settings")} aria-current={sheet === "settings" ? "page" : undefined} onclick={() => open("settings")}><Icon name="settings" size={20} /></button>
      {/if}
      <button class="round" data-tour="prefs" aria-label={t("ui.my_preferences")} title={t("ui.my_preferences")} aria-current={sheet === "preferences" || sheet === "about" ? "page" : undefined} onclick={() => open("preferences")}><Icon name="person" size={20} /></button>
    {/if}
  {/snippet}
  <!-- One stack for every short message (they go away by themselves): on the screen, at the
       foot of an open sheet, or waiting while Vesta's window, the introduction or the tour is
       open – never over something else (E11.3). -->
  {#if noticesAt === "screen"}
    <div class="notices" class:low={level === 1}>{@render noticeStack()}</div>
  {/if}
  <!-- What the short confirmation says, for a screen reader – wherever it shows (E11.25). -->
  <p class="sr" role="status">{briefShown ? conn.brief?.text : ""}</p>
</div>
{/if}
{#if snap}<Trouble lost={!conn.online && !snap.tablet} notices={problems} {dangers} {t} onclose={(id) => conn.dismiss(id)} />{/if}
{#snippet brief(floating = false)}
  {#if conn.brief}
    <Brief text={conn.brief.text} {floating} tappable={conn.timing.briefMs === null} onclose={() => (conn.brief = null)} />
  {/if}
{/snippet}
{#snippet line()}
  <!-- Why she has her colour, instead of the calm line (E10.4): a tap opens it in Logboek; on
       Ontzorgd, without Logboek, she says it. "+2": what else waits, as on Huis. -->
  {#if snap?.why}
    <p class="line why">
      <button class="reason" onclick={() => showWhy(snap?.why ?? null)}>{snap.why.text}</button>{#if waiting}<span aria-hidden="true"> · </span><button class="more" aria-label={t("ui.attention_more", {}, waiting)} onclick={() => showWhy(null)}>+{waiting}</button>{/if}
    </p>
  {:else}
    <p class="line">{snap?.line}</p>
  {/if}
{/snippet}

{#snippet noticeStack()}
  <Notices {notices} {t}
    onclose={(id) => conn.dismiss(id)}
    onconfirm={(n, yes) => { conn.send({ type: "confirm_rule", token: n.confirm, yes }); conn.dismiss(n.id); }}
    onwhy={(n) => conn.send({ type: "why", id: n.action })}
    onundo={(n) => { conn.send({ type: "undo", id: n.action }); conn.dismiss(n.id); }} />
{/snippet}
{#if conn.vesta.open && snap}
  <VestaWindow vesta={conn.vesta} {orb} level={snap.level} name={snap.vesta?.name ?? "Vesta"} speaking={conn.speaking} {t}
    onclose={() => conn.closeVesta()} onfinish={() => conn.finishListening()} oncancel={() => conn.stopTalking()}
    onretry={() => conn.retryMic()} ontype={talk} ontyping={(at) => conn.typingToVesta(at)} onanswer={(yes, word) => conn.answerVesta(yes, word)} onask={(action, word) => conn.answerAsk(action, word)}
    onopen={() => conn.openSetting()} ondecline={(word) => conn.declineOffer(word)}
    onmore={(more) => conn.readMore(more)} aloud={voiceOn} onaloud={(on) => { setAloud(on); voiceOn = on; if (!on) conn.silenced(); }}
    houseMode={snap.houseMode} onmode={(mode) => conn.send({ type: "house_mode", mode })}
    listenMs={conn.timing.listenMs} onmoretime={() => conn.moreTime()}
    onchoice={(choice) => conn.choose(choice)} ai={snap.features?.ai === "on"}
    ontalk={() => conn.talkAgain()} canlisten={conn.canListenNow}
    room={snap.rooms?.find((r) => r.id === conn.vesta.area) ?? null} scene={house ? scene : null} day={(house?.sun?.height ?? 10) > -2}
    onundo={(word) => conn.undoAnswer(word)} />
{/if}
{#if touring && snap}
  <Tour steps={touring} {t} onread={readAloud} onend={endTour} />
{/if}

<style>
  :global(section.spot) { outline: 2px solid var(--accent); outline-offset: 6px; border-radius: 12px; }
  .notices { position: fixed; left: 50%; transform: translateX(-50%); bottom: calc(env(safe-area-inset-bottom, 0px) + 150px); width: min(560px, calc(100% - 32px)); z-index: 30; pointer-events: none; }
  .notices :global(.notice) { pointer-events: auto; }
  .notices.low { bottom: calc(env(safe-area-inset-bottom, 0px) + 16px); }
  .corner, .pair { display: flex; gap: 8px; flex: none; }
  .count { min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--accent); color: var(--on-accent); font-size: calc(11px * var(--text-scale)); font-weight: 700; line-height: 18px; text-align: center; }
  /* The app and its scroll area are the frame for what is placed absolutely inside them
     (the hidden screen-reader words): otherwise those count against the whole page, which
     then becomes taller than the screen and slides up into black (found in a real house). */
  .app { position: relative; height: 100vh; height: 100dvh; display: flex; overflow: hidden; }
  .column { position: relative; flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  .stage { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .scroller.behind { visibility: hidden; } /* it keeps its place, for when the page over it goes */
  .scroller { position: relative; flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; }
  header { position: relative; display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 14px 16px 6px; max-width: var(--page); width: 100%; margin: 0 auto; }
  /* The living house (E11.54): on Huis the page starts with it. On a phone Vesta and her words are
     on the page below the picture; with more room they are in the sky, with a soft veil behind
     them so they can always be read. */
  .top { position: relative; flex: none; isolation: isolate; }
  .picture { position: absolute; inset: 0; z-index: -1; overflow: hidden; }
  .backdrop { position: absolute; inset: 0; z-index: -1; overflow: hidden; }
  .column { isolation: isolate; }
  /* Under the drawing the colour of its sky, so the words on it are always readable. */
  .calm-house, .top.hero { background: var(--sky-ground); }
  .veil { position: absolute; inset: 0; pointer-events: none; background: linear-gradient(180deg, color-mix(in srgb, var(--sky-veil) 60%, transparent), color-mix(in srgb, var(--sky-veil) 57%, transparent) 70px, transparent 130px); }
  .roomy .hero .veil { background: linear-gradient(90deg, color-mix(in srgb, var(--sky-veil) 62%, transparent), color-mix(in srgb, var(--sky-veil) 57%, transparent) 38%, color-mix(in srgb, var(--sky-veil) 44%, transparent) 44%, color-mix(in srgb, var(--sky-veil) 22%, transparent) 51%, color-mix(in srgb, var(--sky-veil) 7%, transparent) 58%, transparent 64%); }
  .backdrop .veil { background: linear-gradient(180deg, color-mix(in srgb, var(--sky-veil) 62%, transparent), color-mix(in srgb, var(--sky-veil) 57%, transparent) 54%, color-mix(in srgb, var(--sky-veil) 40%, transparent) 60%, color-mix(in srgb, var(--sky-veil) 16%, transparent) 67%, transparent 75%); }
  .hero header { display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-rows: auto minmax(0, 1fr); align-items: start; min-height: 312px; padding-bottom: 0; }
  .hero .sky { grid-column: 1; grid-row: 1; color: var(--sky-words); }
  .hero .corner { grid-column: 2; grid-row: 1; }
  .sky { margin: 0; display: flex; flex-direction: column; font-size: calc(14px * var(--text-scale)); line-height: 1.3; min-width: 0; }
  .sky strong { font-size: calc(16px * var(--text-scale)); }
  .hero .status { grid-column: 1 / -1; align-self: end; margin: 0 -16px; padding: 0 16px; min-height: 84px; background: var(--ink); border-radius: 26px 26px 0 0; gap: 2px; }
  .hero .status :global(.orb) { flex: none; margin: -34px -2px -8px -12px; }
  .hero .status h1 { font-size: calc(23px * var(--text-scale)); }
  .column:not(.roomy) .hero header.with-demo { row-gap: 0; min-height: 400px; }
  .hero .demo, .hero .testing { grid-column: 1 / -1; margin: 0 -16px; padding: 4px 16px; background: var(--ink); }
  /* With room: one picture over the whole width, and the first cards over its lower edge. */
  .roomy header { padding: 16px 24px 6px; }
  .roomy .hero header { min-height: clamp(340px, 49vh, 470px); padding-bottom: 56px; }
  .roomy .hero .status { grid-row: 2; align-self: center; background: none; margin: 0; padding: 0; max-width: 47%; border-radius: 0; }
  .roomy .hero .status :global(.orb) { margin: -20px 6px -20px -18px; }
  .roomy .hero .status h1 { font-size: calc(32px * var(--text-scale)); }
  .roomy .hero .line, .weather { font-size: calc(17px * var(--text-scale)); }
  .weather { margin: 6px 0 0; display: flex; align-items: center; gap: 8px; font-weight: 600; color: var(--sky-words); }
  .roomy .hero .demo, .roomy .hero .testing { grid-column: 1; grid-row: 1; margin: 0; padding: 4px 10px; border-radius: 14px; justify-self: start; }
  .roomy .levelled { padding: 10px 24px 24px; }
  .roomy .levelled.over { position: relative; margin-top: -44px; padding-top: 0; }
  .on-sky .status, .on-sky .name, .calm.on-sky .calm-words { --text: var(--sky-words); --muted: var(--sky-words); color: var(--sky-words); }
  .on-sky .line.why button { text-decoration-color: currentColor; }
  .on-sky:not(.stacked) :is(.demo, .testing) { padding: 4px 10px; border-radius: 26px; background: var(--ink); }
  .on-sky :is(.status, .calm-words) :global(.glyph) { color: var(--sky-accent) !important; }
  .calm.on-sky .ringed { --line: color-mix(in srgb, var(--sky-words) 40%, transparent); --accent: var(--sky-accent); }
  .calm.on-sky .dots { --edge: var(--sky-words); --accent: var(--sky-accent); }
  .on-sky .name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  /* A small phone: no room for the sun's line beside the buttons, and Vesta's words reach the house. */
  @media (max-width: 359px) { .sky span { display: none; } }
  .backdrop.whole .veil { background: color-mix(in srgb, var(--sky-veil) 62%, transparent); }
  @media (max-height: 700px) { .backdrop .veil { background: color-mix(in srgb, var(--sky-veil) 62%, transparent); } }
  .calm.on-sky { justify-content: flex-start; }
  .calm.on-sky .actions { margin-top: auto; }
  .name { font-family: var(--font-display); font-weight: 600; font-size: calc(17px * var(--text-scale)); padding: 6px 4px; }
  .status { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .words { min-width: 0; }
  h1 { font-family: var(--font-display); font-weight: 600; font-size: calc(20px * var(--text-scale)); margin: 0; display: flex; align-items: center; gap: 8px; letter-spacing: -0.01em; }
  h1 .word { text-align: left; display: inline-flex; align-items: center; gap: 8px; padding: 0; border: none; background: none; font: inherit; color: inherit; letter-spacing: inherit; cursor: pointer; min-height: 32px; }
  .line { margin: 0; color: var(--muted); font-size: calc(15px * var(--text-scale)); }
  .round { flex: none; width: 44px; height: 44px; border-radius: 22px; border: 1px solid var(--edge); background: var(--surface); color: var(--muted); display: grid; place-items: center; cursor: pointer; }
  .round[aria-current="page"] { color: var(--accent); border-color: var(--accent); background: var(--raised); box-shadow: inset 0 0 0 1px var(--accent); }
  .loading { flex: 1; display: grid; place-items: center; color: var(--muted); }
  .calm { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 22px; padding: 20px; text-align: center; }
  .calm h1 { font-size: calc(30px * var(--text-scale)); justify-content: center; }
  .calm .line { color: var(--text); opacity: 0.85; font-size: calc(16px * var(--text-scale)); }
  /* The reason under her word (E10.4): the same line, but a button to it; one line, with "…". */
  /* At most two lines, then "…": on a phone the header is narrow. */
  .line.why { display: flex; align-items: flex-end; gap: 0; min-width: 0; color: var(--text); }
  .line.why button { all: unset; cursor: pointer; text-decoration: underline; text-decoration-color: var(--line); text-underline-offset: 3px; }
  .line.why button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .line.why .reason { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; min-width: 0; }
  .line.why .more { flex: none; white-space: nowrap; }
  .ringed { position: relative; display: flex; align-items: center; justify-content: center; width: 250px; height: 250px; }
  .calm-words { display: flex; flex-direction: column; gap: 8px; align-items: center; }
  .dots { display: flex; gap: 6px; margin: 4px 0 0; }
  /* Empty rooms a ring, rooms with someone a full dot: not colour alone (M-23, WCAG 1.4.1). */
  .dots { align-items: center; }
  .dots span { width: 8px; height: 8px; border-radius: 50%; border: 1.5px solid var(--edge); }
  .dots span.on { width: 10px; height: 10px; border-color: var(--accent); background: var(--accent); box-shadow: 0 0 8px var(--accent); }
  .hint { margin: 0; color: var(--muted); max-width: 420px; }
  .mind { margin: 0; color: var(--muted); max-width: 420px; font-size: calc(14px * var(--text-scale)); line-height: 1.4; }
  .actions { display: flex; gap: 14px; }
  .pill { height: 52px; padding: 0 24px; border-radius: 26px; border: 1px solid var(--line); background: var(--surface); cursor: pointer; font-weight: 500; }
  .pill.ask-vesta { display: inline-flex; align-items: center; gap: 8px; }
  .emergency-card { width: min(100%, 420px); }
  .levelled { flex: 1; padding: 10px 16px 16px; display: flex; flex-direction: column; gap: 16px; max-width: var(--page); width: 100%; margin: 0 auto; }
  .dock { flex: none; padding: 8px 16px 10px; display: flex; justify-content: center; gap: 10px; border-top: 1px solid var(--line); }
  .dock-pause { min-height: 52px; padding: 0 20px; border-radius: 26px; border: 1px solid var(--edge); background: var(--surface); color: var(--text); font: inherit; font-weight: 500; cursor: pointer; }
  .dock-pause[aria-pressed="true"] { border-color: var(--text); font-weight: 600; }
  .ask { display: inline-flex; align-items: center; gap: 10px; min-height: 52px; padding: 0 24px; border-radius: 26px; border: 1px solid var(--accent); background: var(--accent); color: var(--on-accent); font: inherit; font-weight: 600; cursor: pointer; }
  .tabs { flex: none; display: grid; grid-template-columns: repeat(var(--cols), minmax(0, 1fr)); border-top: 1px solid var(--line); background: var(--surface); padding-bottom: env(safe-area-inset-bottom); }
  .tabs button { min-height: 60px; border: none; border-radius: 0; background: none; color: var(--muted); cursor: pointer; font-size: calc(12px * var(--text-scale)); padding: 6px 2px 4px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; min-width: 0; }
  .tabs .icon { position: relative; display: grid; place-items: center; }
  .tabs .icon .count { position: absolute; top: -6px; left: 14px; }
  .tabs .label { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tabs button[aria-current="page"] { color: var(--accent); font-weight: 600; }
  .side { display: flex; flex-direction: column; gap: 4px; width: 230px; flex: none; padding: 18px 12px; padding-bottom: calc(18px + env(safe-area-inset-bottom, 0px)); border-right: 1px solid var(--line); background: var(--surface); overflow-y: auto; }
  .side .brand { font-family: var(--font-display); font-weight: 600; font-size: calc(20px * var(--text-scale)); padding: 4px 14px 16px; }
  .side button { position: relative; flex: none; width: 100%; font: inherit; text-align: left; min-height: 46px; padding: 0 14px; border-radius: 14px; border: none; background: none; color: var(--muted); cursor: pointer; display: flex; align-items: center; gap: 12px; }
  .side .label { flex: 1; min-width: 0; overflow-wrap: anywhere; hyphens: auto; }
  .side button[aria-current="page"] { background: var(--accent); color: var(--on-accent); font-weight: 600; }
  .side button[aria-pressed="true"] { background: var(--raised); color: var(--accent); font-weight: 600; } /* its column is open */
  .side button[aria-current="page"] .count { background: var(--on-accent); color: var(--accent); }
  /* At the foot of the menu (E11.2). */
  .side .foot { margin-top: auto; padding-top: 24px; }
  .side .foot, .side .two { display: flex; flex-direction: column; gap: 4px; }
  /* A tablet held upright: a narrow strip, with the word under the icon. */
  .railed .side { width: 96px; padding: 14px 6px; align-items: stretch; }
  .railed .side .brand { display: none; }
  :is(.railed .side, .low.slim) button { flex-direction: column; justify-content: center; gap: 4px; min-height: 60px; padding: 6px 2px; font-size: calc(12px * var(--text-scale)); }
  :is(.railed .side, .low.slim) .label { flex: none; max-width: 100%; text-align: center; line-height: 1.2; }
  .railed .side .count { position: absolute; top: 4px; right: 14px; }
  /* Ontzorgd has no menu: the same items at the bottom left of its one calm screen. */
  .low.side { position: absolute; left: 16px; bottom: calc(16px + env(safe-area-inset-bottom, 0px)); width: auto; padding: 6px; border: 1px solid var(--line); border-radius: 18px; }
  .low.slim { left: 8px; width: 92px; padding: 4px; }
  .low.behind { visibility: hidden; }
  .leave { margin: 0; line-height: 1.45; }
  .leave-row { display: flex; flex-wrap: wrap; gap: 10px; }
  .leave-row .stay { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
  header.with-demo { flex-wrap: wrap; row-gap: 8px; }
  .demo { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; font-size: calc(14px * var(--text-scale)); margin-right: auto; }
  :is(header.stacked, header.demo-below) .demo { order: 3; flex-basis: 100%; }
  @media (max-width: 599px) { .demo { order: 3; flex-basis: 100%; } }
  .testing { display: flex; align-items: center; gap: 8px; font-size: calc(14px * var(--text-scale)); }
  header.stacked .testing { order: 3; }
  .testing-tag { padding: 2px 10px; border-radius: 11px; border: 1px solid var(--accent); color: var(--accent); font-weight: 600; line-height: 18px; }
  .testing button { min-height: 32px; padding: 0 12px; border-radius: 16px; border: 1px solid var(--edge); background: var(--raised); color: var(--text); cursor: pointer; }
  .demo-tag { padding: 2px 10px; border-radius: 11px; border: 1px solid var(--learning); color: var(--learning); font-weight: 600; line-height: 18px; }
  .demo-time { color: var(--muted); font-variant-numeric: tabular-nums; }
  .demo-try { min-height: 44px; padding: 0 16px; border-radius: 22px; border: 1px solid var(--edge); background: var(--surface); color: var(--text); font-size: inherit; font-weight: 600; cursor: pointer; }
  .play-column { flex: none; width: 420px; min-height: 0; overflow-y: auto; padding: 18px 16px 28px; border-left: 1px solid var(--line); background: var(--surface); }
</style>
