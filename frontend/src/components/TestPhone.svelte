<script lang="ts">
  // The phone in Test het huis (E17.15, design 182.3): a drawn phone with the message that would
  // come in the chosen situation – its words, its buttons, how urgent it is and who gets it. The
  // buttons on it are drawn too: nothing here can be tapped but "Stuur naar mijn telefoon",
  // which sends the first one for real, to whoever tests.
  import type { TestPhone } from "../lib/types";
  import type { T } from "../lib/ui";

  interface Props {
    phone: TestPhone;
    demo: boolean;
    t: T;
    onsend: () => void;
  }
  let { phone, demo, t, onsend }: Props = $props();
</script>

<section aria-labelledby="test-phone">
  <h3 id="test-phone">{t("test.phone.title")}</h3>
  <div class="phone" data-test-phone>
    <div class="bar"><span class="orb" aria-hidden="true"></span><span>{phone.name}</span></div>
    {#if phone.messages.length}
      <ul>
        {#each phone.messages as message, i (i)}
          <li class={message.tone}>
            <div class="balloon">
              <strong>{message.title}</strong>
              <p>{message.text}</p>
            </div>
            {#if message.camera}<span class="button">{t("test.phone.look")}</span>{/if}
            {#each message.buttons as label, n (n)}<span class="button">{label}</span>{/each}
            <span class="who">{message.who}</span>
          </li>
        {/each}
      </ul>
    {:else}
      <p class="none">{phone.none}</p>
    {/if}
  </div>
  {#if demo}
    {#if phone.messages.length}<p class="muted">{t("test.phone.demo")}</p>{/if}
  {:else if phone.sent}
    <p class="muted" role="status">{phone.sent}</p>
  {:else if phone.send}
    <button class="send" onclick={onsend}>{t("test.phone.send")}</button>
    <p class="muted">{t("test.phone.after")}</p>
  {:else if phone.why}
    <p class="muted">{phone.why}</p>
  {/if}
</section>

<style>
  section { display: flex; flex-direction: column; gap: 10px; }
  h3 { margin: 0; font-size: calc(14px * var(--text-scale)); color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; }
  .phone { align-self: center; box-sizing: border-box; width: min(320px, 100%); padding: 14px 12px 20px; border: 6px solid var(--edge); border-radius: 34px; background: var(--ink); color: var(--text); }
  .bar { display: flex; align-items: center; gap: 10px; padding: 2px 4px 12px; border-bottom: 1px solid var(--line); font-weight: 600; }
  .orb { flex: none; width: 26px; height: 26px; border-radius: 50%; background: radial-gradient(circle at 35% 30%, var(--text), var(--accent) 55%); }
  ul { margin: 12px 0 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 14px; }
  li { display: flex; flex-direction: column; gap: 4px; }
  .balloon { padding: 9px 12px; border-radius: 4px 16px 16px; background: var(--raised); font-size: calc(15px * var(--text-scale)); line-height: 1.4; }
  .balloon p { margin: 0; }
  strong { display: block; font-size: calc(14px * var(--text-scale)); color: var(--muted); }
  .emergency strong { color: var(--emergency); }
  .important strong, .learning strong { color: var(--learning); }
  .button { padding: 9px 12px; border-radius: 13px; background: var(--raised); color: var(--accent); font-weight: 600; font-size: calc(15px * var(--text-scale)); text-align: center; }
  .who { padding: 2px 4px 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); line-height: 1.4; }
  .none { margin: 18px 4px 6px; color: var(--muted); text-align: center; }
  .muted { margin: 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); line-height: 1.4; }
  .send { min-height: 48px; padding: 0 18px; border-radius: 24px; border: 1px solid var(--accent); background: transparent; color: var(--accent); font: inherit; font-weight: 600; cursor: pointer; }
</style>
