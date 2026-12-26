# HouseMind – quality summary

*For HouseMind 0.5.0, December 2026.*

This is a short, honest summary of how HouseMind is checked and where it stands. It claims
nothing that was not checked, and says what was not.

HouseMind runs every day in the maintainer's own house. Everything below was measured in
invented houses that run the same code; how it does in many other people's houses is not known
yet.

## How every version is checked

Before any version reaches a house, one script checks the exact commit on a clean copy, and the
release on GitHub waits for the same checks:

- **Lint, types and unused code:** ruff, mypy in strict mode and vulture, on all of the backend.
- **2,646 fast tests and 6 slow ones** (Python), written from the user's side: a sensor that
  changes, a screen, a question and its answer, a restart. Each test says in plain words what a
  resident would notice. The slow ones run a whole year in a day and guard the speed.
- **312 tests of the user interface** (Vitest) and a type check of every screen.
- **124 tests in a real browser** (Playwright with axe): phone and computer, light and dark,
  contrast, focus and 44 px touch targets.
- **2 tests with a real Home Assistant**, on GitHub, each for the oldest supported version, the
  current one and the coming one.
- **Demo houses:** six invented houses, from a flat to a house with solar panels, and a large
  house of about 1,750 entities made from them.
- **Things that go wrong:** a lamp that never answers during a fire, a full disk, a damaged
  memory, a broken file of your own, a phone that hangs, a connection that keeps dropping, odd
  values from Home Assistant. Each has its own test.

Only a version that is green on all of this is installed.

## Reviews

Next to the tests, HouseMind had reviews that only read the code and the house:

| When | What | Outcome |
|---|---|---|
| October 2026 | Safety, privacy, honesty, use per level and accessibility, code health, documentation | All high findings fixed in the 0.1 and 0.2 versions. |
| November 2026 | Every screen and every setting: what can go, what is shown twice | Calmer screens in 0.3.26 – 0.3.28. |
| November 2026 | Code: work done twice, unused code, speed | One place per idea, quicker screens and rounds in 0.3.25 – 0.3.33. |
| November 2026 | A security review that tried to break in, with proof scripts | Ten findings, from high to low; all fixed in 0.3.24, each with a test that fails without the fix. |
| December 2026 | Every requirement, one by one, and what happens when a house is different or something breaks | 105 findings, 2 of them critical. In 0.5.0, 95 are solved, 5 partly, and 5 are left for later. Both critical ones are solved. |
| December 2026 | The emergency reactions and the start once more, by a second reviewer who tried to break them | 8 more, all solved in 0.5.0 – such as a relay for the hob that Home Assistant shows as a lamp, which went on with the lamps at smoke |
| December 2026 | Eight weeks of ordinary life played in the old and the new version, order by order | Seven things the new version did worse, all solved before it came out – such as a room that stayed colder after one airing |

The two critical findings of December, in plain words: in a fire, one slow lamp held up the
others; and a garage door that Home Assistant shows as a lamp was not recognised as a door. In
0.5.0 an emergency has its own way that waits for no single device, and a door stays a door
whatever Home Assistant calls it.

Security problems are reported privately and answered within seven days – see
[SECURITY.md](../SECURITY.md).

## Safety in one gate

Every action – from a learned habit, an answer, a house rule or an emergency – passes one safety
gate with an allow-list per kind of device. Some limits can never be loosened, not by a setting,
a file or an AI: HouseMind never turns off an alarm, never opens a lock, a garage door, a gate
or a door, and never turns on an oven or a hob. AI only ever proposes; it never decides while
the house runs.

One thing it cannot know: a door behind a relay with a name that says nothing, and without a
sensor on the door. You can protect such a device yourself in Brain.

## Speed

Measured on a desktop computer; a Raspberry Pi is about four to five times slower.

| What | Demo house (151 entities) | Large house (1,756 entities) |
|---|---|---|
| From sensor to action, in HouseMind itself | 0.5 ms | 3.3 ms |
| A round of thinking (every 30 s) | 0.7 ms | 5.3 ms |
| A screen update on Expert | 3.4 ms | 13 ms |
| From start to ready for an emergency | 1.8 s | 2.6 s |

The reaction your lamp shows is longer: Home Assistant and the lamp itself need time too.

## Privacy

Everything stays in the house. HouseMind works without internet and without AI; it has no
account, no cloud and no telemetry. When an administrator turns AI on, names of people,
addresses and camera images never go out, names HouseMind does not know are replaced, and every
question to an AI is in the Logbook on Expert, word for word.

## Known limits

- Works from Home Assistant 2026.4, on amd64 and aarch64.
- Four languages: English, Dutch, German and French. A fifth is a file, but has not been tried
  by a native speaker yet. Rooms and doors are recognised in more languages.
- An awning moves by itself only after an administrator said once which way is rolled up, and only
  where the house knows how hard the wind blows.
- Prices that Home Assistant only gives through an action were tried with copies of five
  integrations, not with the real ones.
- Home battery and car are shown, not controlled.
- It helps with safety, but does not replace certified smoke, CO or alarm systems.
