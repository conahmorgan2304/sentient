# Handover: prompt cache order (1.75.1), then Reflexes

Written 19 Dec 2026, 19:30 UK time, by Claude, for whoever continues (Codex or Claude). Read `CLAUDE.md` first: its rules
apply (generic engine, Settings switch for every optional feature, `strings.json` = `translations/en.json`, British
English, version bump + CHANGELOG + translated What's New, regression tests, replay benchmark, page checks).

## Ground rules from Conah (the owner)

- Merging your own PR once CI is green is approved ("merge as you go"). **Installing on the live house (HACS update,
  restart) is NOT approved for this work**: ask Conah first. Don't change live Home Assistant settings or devices either.
- Another thread is shipping 1.76.0 (PR #438, instant commands) and 1.77.0 (Settings change history with undo:
  `settings_history.py`, `sentient/settings/history` and `/undo`, a "Recent changes" card in `sentient-panel.js`).
  Neither touches `llm_api._prompt` or `conversation_quality`.
- **Version rule:** main is 1.75.0. If #438 hasn't merged when this lands, keep **1.75.1**. If it has, rename to one
  above main (1.76.1, or 1.77.1 if 1.77.0 merged), in `manifest.json`, the `CHANGELOG.md` heading and the `whatsnew.py`
  key. HACS must never see a version go backwards.
- **Update 19 Dec ~20:12 UTC:** #438 (1.76.0) merged to main (506b78a). The other thread's next releases are
  1.77.0 (Settings history with undo) and 1.78.0 (feature health: usage.py, ai.py, sensor.py, websocket
  mind/details, Mind "mfeat" card). So merge main into this branch first and call this at least 1.76.1.

## Where it stands

Branch `claude/project-thread-0t2bor`, merged up to main 1.75.0 (ec385d5). Commits: WIP 92734e7, then the merge and two
changelog fixes. The code, strings, translations and What's New are done. **No new tests yet.**

### What was built

1. **Fixed prompt lines first** (`custom_components/sentient/llm_api.py`, `_prompt`). The prompt is built exactly as
   before. Lines that change from turn to turn are recorded in a set called `live`, and at the end they're moved after
   the fixed lines. Each part keeps its own order.
   - `changing(start)` marks lines as live: the temperature-only line (it follows thermostat state), the clock,
     weather and AI-failing block, a game in play, and goal progress.
   - Everything from `tail` (where `room = …` starts) onwards is live unless `fixed(start)` marks it steady. The steady
     ones are: `voice_id.standing_lines`, the usual bed/up line, the search line, named camera spots, unified evidence,
     "After controlling a device…", learned routines, named routines, Telegram and follow-up guidance.
   - Option `prompt_cache_order` (const `CONF_PROMPT_CACHE_ORDER`, default True) switches the reorder off.
   - Why it matters: Home Assistant builds the system prompt as the agent's own prompt, then Sentient's `api_prompt`,
     then its own date/time line (only when there's no GetDateTime tool), then `extra_system_prompt`. Gemini's implicit
     caching works on a shared opening. Before this change the clock sat about 5,600 characters into Sentient's part.
2. **Same-opening measure.** `llm_api.same_opening(hass, tools, prompt)` keeps the last prompt for each set of tool
   names in `hass.data["sentient_prompt_openings"]` (at most 16 sets). It returns the shared-prefix length, 0 if a tool
   description changed, or None the first time. The result is stored as `TURN` meta `prompt_same_chars` and passed
   through `conversation.py` `_note_quality` into `conversation_quality.record(prompt_same_chars=)`. `_speed()` returns
   `prompt_same`, the median share, using the new `share()` helper (it needs MIN_TURNS turns).
   - Mind page: `frontend/sentient-panel.js`, "How conversations go" row, adds "· N% of its instructions word for word
     the same as the turn before…".
3. **No web search for everyday knowledge** (`search.py`). A new constant `EVERYDAY` is added to both prompt lines,
   and the `sentient_search` tool description in `llm_api.py` is narrowed to current, local or changing things.
   - Live evidence: on 19 Dec at 15:21, "how rabbits keep warm in winter" spent 1.8 s on `search_web` and 0.7 s on a
     second AI pass.
4. **Settings.** `config_flow.py` (beside `CONF_STREAM_VOICE`), `websocket.py` GROUPS (speech group, after
   `CONF_STREAM_VOICE`) and SECTIONS ("Advanced: diagnostics, checks & trials", after `stream_voice_replies`).
   - Strings: title and description for `prompt_cache_order` in strings, en and all 30 translations.
   - The `search_hints` description is rewritten in en. The other languages get one translated sentence appended.
5. **Release text.** `whatsnew.py` key "1.75.1" has 2 notes, in `frontend/i18n/house/*.json` for all 30 languages
   (en.json stays sorted). There's a CHANGELOG entry, and the manifest is at 1.75.1.

Checked so far: the full suite (`pytest -q -n 4`) gave 4,607 passed and 2 failed. Both failures were expected
effects of this change, and both tests were updated and now pass:
- `test_instant` expects the new `prompt_same` key;
- `test_drive_in_voice` no longer assumes a correction line is followed by a newline, because it can now be the last
  line.

After that fix the full suite wasn't re-run. Run it again.

## What's left for 1.75.1 (in order)

1. **Tests.** Add them to `tests/test_prompt_trim.py` or a new `tests/test_prompt_cache_order.py`, using the `_setup`
   and `_prompt` helpers already there:
   - Two prompts a minute apart (freezer), with house rules plus a memory, a watch and a room device. The shared
     opening covers every fixed rule, including the search line, the "After controlling…" or evidence line and named
     routines. The `Local time:` line comes after them and differs.
   - With `prompt_cache_order` False, the line order is exactly as before. Compare it with the first prompt's lines
     re-sorted by the old rule, or just assert that `Local time:` comes before "Named routines" and the search line.
   - Headings stay with their lists: "You are currently keeping an eye on" is followed by its "- " items, and the same
     for "Household routines…" and "Things you know about this household…".
   - Tools are identical between two turns a minute apart (same names and descriptions). If one isn't, find out which
     and fix it.
   - `same_opening`: None the first time, a big number the second, 0 when a tool description changes. Also cover
     `conversation_quality._speed()["prompt_same"]` once there are 10 turns.
   - Search: the companion line contains `EVERYDAY` and still says "Search tools are available (…)". The
     `test_search_alexa.py` assertions still pass.
   - Regression for HA 2026.11 (core PR #188523, which reuses the system prompt for a conversation unless
     `extra_system_prompt` changes). Two turns in the same conversation must give different `extra_system_prompt`,
     because `conversation.py` adds `session.describe()` with `last_activity`. Without that, Sentient's live lines would
     freeze for the whole conversation. Find the existing conversation tests that capture `async_converse` kwargs and
     assert the two turns differ.
2. Run the full suite: `pytest -q -n 4` (about 3 minutes; set up with
   `python3 -m venv /tmp/hav && /tmp/hav/bin/pip install -r requirements_test.txt pytest-xdist`). CI runs plain
   `pytest -q`. Also run `node --test tests/*.test.cjs` and eslint if the repo's CI does (check
   `.github/workflows`).
3. Page checks: open the panel's "How conversations go" row and the Settings "Advanced" group in a browser (see how
   earlier PRs ran page checks).
4. Replay benchmark: `python scripts/replay.py bench tests/fixtures/replay/*.json --old v1.75.0`. Expect no change,
   because it runs without AI. Report that.
5. Open the PR from `claude/project-thread-0t2bor`. Body: what changed, the live evidence above, tests run, and that it
   still needs a real-device check. Merge when green, then tell Conah. Don't install it.

## After 1.75.1

### Speaker "talk over it" (waiting on Conah)

Living room and kitchen speakers run custom ESPHome firmware (2026.10.2, ESP32-S3, ES7210 mic ADC, ES8311 DAC, TCA9555,
LED ring). History shows the wake word turns **off** from detection until the whole conversation ends, so nothing can
interrupt a 17-second reply. The plan, following the Home Assistant Voice PE firmware:
- `micro_wake_word: stop_after_detection: false`;
- "Hey Jarvis" during a reply runs `voice_assistant.stop` and then starts listening again;
- an internal `stop` model, switched on during replies, just stops the reply.

Conah was asked to paste `livingroom-speaker.yaml` (the ESPHome Device Builder `/edit` endpoint only returns the web
app, so it couldn't be read). Flash the living room speaker first, and only with his go-ahead.

Don't try true barge-in without a wake word yet: it needs echo cancellation, which official ESPHome doesn't offer for
the ES7210.

Other speed facts from that run:
- the mic reopened 1.1 s after the reply finished;
- the reply was 48 words (17 s), with chattiness "very chatty" and style "More detail";
- living room finished-speaking detection is "relaxed" (1.25 s). "default" would save about 0.5 s, but that's Conah's
  setting to change.

### Reflexes, learn-only first (Conah chose this; start after 1.76.0 merges)

Plan doc: https://claude.ai/artifact/HYNU9pZw3UWVJRJuKwk96g

- What a reflex is: a learned local shortcut built from a verified, uncorrected AI voice turn. It records the
  normalised words, the room (plus the person if voice ID is sure), and the tool calls with their targets and values.
- Where it runs: an exact match after the mishear guard and instant answers, before the AI. It goes through the
  `local_commands` checks.
- Corrections rewrite a reflex or pause it.
- Never: locks, alarm, gates, ask-first devices, switching on, timed actions, guests.
- Release 1 is shadow mode only. It records what it would have done and compares that with what the AI actually did.
  It needs a Settings switch (default on, learn-only) and a Mind card showing learned / would-have-matched / agreed.
  It serves nothing.
- Later releases: serve, then corrections and personal reflexes, then an optional embedding paraphrase through the
  `semantic_memory` Ollama hook.

## Live house facts (read-only checks, 19 Dec)

- All 4 satellites use pipeline "sentient voice id" (`01m72qffxe2jgwc8yt9x6demx9`). STT is Sentient Voice Recognition
  wrapping HA Cloud. The agent is SVR, which hands over to `conversation.ai_sentinel_with_backup` (Sentient), then to
  `conversation.google_ai_conversation`. TTS is HA Cloud.
- **Streaming works end to end.** `tts_start_streaming: true`, and the speaker started 0.16 s after the first text.
- To read a run: send the ws command `assist_pipeline/pipeline_debug/list` and then `/get` with that pipeline_id. The
  list is empty after a restart.
