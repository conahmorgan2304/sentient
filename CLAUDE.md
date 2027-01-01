# Sentient — working notes

Home Assistant custom integration (domain `sentient`). An evolving AI "brain" shared by every voice assistant and automation in a house.

## Principles
- **Generic engine, house-specific settings.** Never hard-code entity ids, names, rooms or times. Everything about a particular house belongs in the config/options flow, with sensible defaults.
- **Use the AI the user already has.** Talk to models only through Home Assistant: the LLM API for conversation agents, `ai_task` for background jobs. No bundled API keys or SDKs.
- **Cheap by design.** Plain rules run before any model call. Use the smallest capable model and never poll an LLM on a timer when an event will do.
- **One shared brain.** Memory, watches and speech rules live here once and are exposed to every agent through the `sentient` LLM API.
- **Never name the product after the original inspiration.** Persona and name come from the user's setup.

## Layout
- `custom_components/sentient/` — `memory.py` (store), `speech.py` (router and rules), `llm_api.py` (tools and prompt), `config_flow.py`, `sensor.py`, `__init__.py` (runtime and services)
- Learning and repair: `thinker.py` (background look), `adapt.py` (switch-backs), `rehearse.py` (automation against history), `drift.py`, `self_repair.py`; all suggest through `ideas.py`; `freedom.py` (what each type of job has earned), `learned_skills.py` (skills it builds; saved as `shortcuts.py` routines), `teach.py` (a routine learned by watching somebody do it), `lessons.py` (corrections found and enforced), `tastes.py` (levels people choose), `members.py` (people profiles: whose memory is whose, how sure it is who's asking), `writeups.py` (faults written up), `automation_care.py` (clash check, undo and a week's look back for automation changes people ask for), `offline_cases.py` (why a device keeps going offline, over days), `sightlines.py` (what each camera covers, from the 3D layout), `live_people.py` (where Frigate sees somebody now, passed to open 3D house pages; kept in memory only), `lingering.py` (somebody hanging about: Frigate's events added up over a visit, weighed once by plain rules), `story.py` (what was seen, done and why, joined up: "Why?" and the story of your day)
- Answers shown while they're spoken: `show_answers.py` (which screen, what goes on it, visits and "why was it cold?"), `frontend/sentient-show.js` (the player, loaded with every page)
- "Where is …?" by voice: `where_is.py` (the room, no AI; the nearest screen's 3D house goes there)
- Answers from the records: `household_facts.py` (counts, times, how long, temperatures, no AI), `fact_check.py` (figures in an AI reply against what it looked up), `truth.py` (device states in a reply)
- `tests/` — pytest with `pytest-homeassistant-custom-component`; run `pytest -q`
- `docs/ROADMAP.md` — stages; tick items off as they land

## Proving it works (Sentient 2.0)
- No new intelligence component is complete until it receives real inputs, produces a measurable result, is wired into the running integration and passes regression tests. A module nothing feeds isn't a feature; don't add one.
- A change to what Sentient says or does should be checked with the replay benchmark (`scripts/replay.py`) against recorded days, old version against new, including decisions to stay silent.
- Every panel change must pass the page checks (every tab and Settings group opened in a browser).

## Optional features
- Every new optional user-facing feature must have an enable/disable control in Settings, with runtime enforcement and clear descriptions. Disabling it stops its optional work and hides its UI; document whether retained data is cleared. Reliability fixes remain active.

## Conventions
- British English in user-facing strings.
- Keep `strings.json` and `translations/en.json` identical.
- Bump `manifest.json` version for every release; HACS uses GitHub releases/tags.
- GitHub checks: a push run that says "Nothing was tested in this run" stepped aside for the pull request's (or the release's) run of the same commit, so judge a commit by that one's `tests` job. Browser tests are shared between machines test by test (`tests/shard.cjs`), so each test must work without the ones before it in its file.
- Releases: bumping `version` in manifest.json and pushing to main is enough — `.github/workflows/release.yml` runs the reusable validation workflow first, then creates the `v<version>` tag and GitHub release that HACS reads only after all checks pass.
