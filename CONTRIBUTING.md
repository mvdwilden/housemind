# Contributing to HouseMind

HouseMind is made and kept by one maker. The code is open to read, so everyone can see what it
does in their house, but it is not open to changes from others: pull requests are not taken in,
and the licence (PolyForm Strict 1.0.0, see `LICENSE`) does not allow changed copies.

What helps a lot, and is very welcome:

- **A problem.** Open an issue with what you did, what you expected and what happened. Please
  attach the diagnostics package (House settings → "Download the diagnostics package"): versions,
  counts and the last warnings, with every device, room and name replaced by a neutral label.
- **A device HouseMind does not know**, or recognises wrongly: open the issue "A device kind
  HouseMind does not know" and say what Home Assistant calls it.
- **A language**, or better words in one: open the issue "A language".
- **An idea or a question:** in [Discussions](https://github.com/mvdwilden/housemind/discussions).
- **A security problem:** privately, see [SECURITY.md](SECURITY.md).

## For the maker

Code changes: run `uv run pytest`, `uv run ruff check .`, `uv run mypy` and, in `frontend/`,
`npm run check && npm test`. Everything must be green.

Comments say why, in the present tense, with the requirement number when there is one (E5.3,
B-…). How something was found or what it used to do belongs in the commit message and the
changelog, not in the code. A test's docstring says what it checks.

A language is five files with its code as their name, and no code: the texts of the screens in
`knowledge/languages/`, what Vesta says in `knowledge/vesta/`, the names of things with their
articles in `knowledge/names/` (its `grammar` says how a noun gets its article), the manual in
`knowledge/manual/` and "What's new" in `knowledge/news/`. Keep every `{placeholder}`, write plain,
simple language (B1) with the user's informal "you", and no brand names. What is missing comes in
English, and HouseMind says so; `uv run python -m housemind.knowledge.validate` lists it. The few
sentences of the integration are in `integration/custom_components/housemind/translations/`. Device kinds live in
`knowledge/catalog/*.yaml`, in Home Assistant's own terms; a kind may only ever be stricter than
the general one for its domain, and hard limits are in code.

`docs/` is the website (GitHub Pages). Change the texts in `docs/site-src/content.yaml` and run
`python tools/build_site.py`; level names come from the app's language files.
