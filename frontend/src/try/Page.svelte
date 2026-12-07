<script lang="ts">
  import ShowHouse from "../components/ShowHouse.svelte";
  import { text } from "../lib/i18n";
  import languages from "./texts.json";

  type Code = keyof typeof languages;
  const codes = Object.keys(languages) as Code[];
  const known = (code: string | null | undefined): code is Code => codes.includes(code as Code);
  // The language someone chose, or the one of their browser, or English.
  const asked = new URLSearchParams(location.search).get("lang");
  const own = navigator.languages?.map((l) => l.slice(0, 2)).find(known);
  const code: Code = known(asked) ? asked : (own ?? "en");
  const t = (key: string, params: Record<string, string | number> = {}, count?: number) => text(languages[code].texts, languages.en.texts, key, { name: languages[code].vesta, ...params }, count);
  document.documentElement.lang = code;
  document.title = `HouseMind – ${t("ui.sheet.show")}`;
</script>

<div class="page">
  <header>
    <a class="brand" href={code === "en" ? "../" : `../${code}/`}><img src="../favicon.svg" alt="" width="34" height="34" /> HouseMind</a>
    <nav aria-label="Language">
      {#each codes as other (other)}<a href="?lang={other}" lang={other} aria-current={other === code ? "page" : undefined}>{languages[other].name}</a>{/each}
    </nav>
  </header>
  <main>
    <h1>{t("ui.sheet.show")}</h1>
    <ShowHouse {t} language={code} name={languages[code].vesta} />
  </main>
  <footer><a href={code === "en" ? "../" : `../${code}/`}>{t("show.more")}</a> <a href="https://github.com/mvdwilden/housemind">GitHub</a></footer>
</div>

<style>
  :global(body) { overflow: auto; }
  .page { --show-ground: var(--ink); max-width: 1500px; margin: 0 auto; padding: 14px 20px 32px; display: grid; gap: 14px; }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 20px; }
  .brand { display: inline-flex; align-items: center; gap: 10px; min-height: 44px; color: var(--text); text-decoration: none; font-family: var(--font-display); font-weight: 600; font-size: 20px; }
  nav { display: flex; flex-wrap: wrap; gap: 0 4px; }
  nav a, footer a { display: inline-flex; align-items: center; min-height: 44px; padding: 0 8px; color: var(--muted); }
  nav a[aria-current] { color: var(--text); font-weight: 600; text-decoration: none; }
  main { display: grid; gap: 14px; min-width: 0; }
  h1 { margin: 0; font-family: var(--font-display); font-size: clamp(22px, 2.4vw, 30px); font-weight: 600; letter-spacing: -0.02em; }
  footer { display: flex; flex-wrap: wrap; gap: 4px 12px; padding-top: 8px; }
  footer a { color: var(--accent); padding-left: 0; }
</style>
