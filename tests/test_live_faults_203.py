"""Faults found on a live house on 24 December: follow-ups, wrong marks, cut-off replies and half translations."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.sentient import phrases
from custom_components.sentient.conversations import CUT_OFF
from custom_components.sentient.reflection import BY_ITSELF
from custom_components.sentient.reliability import EVIDENCE_NAMES
from custom_components.sentient.sessions import is_conversation_end
from custom_components.sentient.voice_locale import ANSWERS, answer, ending
from tests.test_voice_sessions_control import agent, request, response

LANGS = sorted(p.stem for p in phrases.DIR.glob("*.json") if p.stem != "en")


# ----- the voice ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "ends"), [
    ("Stop listening. Not over emails.", True),
    ("Okay, stop listening. She said so yesterday.", True),
    ("Stop listening. Turn off the kitchen light.", False),
    ("Stop listening. What's the weather tomorrow?", False),
])
def test_stop_listening_first_is_the_whole_request(text, ends) -> None:
    assert is_conversation_end(text, "", cues=True) is ends


async def test_a_bare_no_with_nothing_before_it_isnt_a_correction(hass: HomeAssistant) -> None:
    _, rt = agent(hass, {"conversation_sessions": True, "contextual_followups": True})
    session = rt.sessions.get(request(""))
    rt.sessions.begin(session, "No, over by the shed")
    assert (session.follow_up_context or {}).get("kind") != "correction"


async def test_a_follow_up_nobody_can_make_out_stops_the_microphone(hass: HomeAssistant) -> None:
    obj, rt = agent(hass, {"conversation_sessions": True, "contextual_followups": True})
    session = rt.sessions.get(request(""))
    session.goal = "Heating"
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("?"))) as model:
        replies = [await obj.async_process(request(t)) for t in ("Make that 20 degrees", "Yes", "Yes")]
    said = [r.response.speech["plain"]["speech"] for r in replies]
    assert said == ["Which device should I change?"] * 2 + ["Sorry, I didn't catch that."]
    assert [r.continue_conversation for r in replies] == [True, True, False]
    model.assert_not_awaited()


def test_a_cut_off_marker_isnt_a_reply() -> None:
    assert CUT_OFF.fullmatch("Error: satellite_abort")
    assert not CUT_OFF.fullmatch("Error: the oven door is open.")


def test_a_web_search_or_a_briefing_counts_as_looking() -> None:
    assert {"search_web", "briefing"} <= set(EVIDENCE_NAMES)


@pytest.mark.parametrize(("text", "claims"), [
    ("The lounge heater turned itself on around nine last night.", True),
    ("The kettle came on by itself twice.", True),
    ("The lounge heater was on for an hour last night.", False),
])
def test_a_thought_never_says_a_device_did_it_by_itself(text, claims) -> None:
    assert bool(BY_ITSELF.search(text)) is claims


def test_a_summary_with_no_threat_level_still_has_the_key(hass: HomeAssistant) -> None:
    from custom_components.sentient.clipwatch import ClipWatch

    from homeassistant.util import dt as dt_util

    watcher = ClipWatch(hass, "test", {}, lambda: None)
    watcher.items = [{"time": dt_util.utcnow().isoformat(), "camera": "gate",
                      "summary": "A van passed.", "kind": "vehicle"}]
    out = watcher.summaries()
    assert out["latest"]["gate"]["threat"] is None and "threat" in out["recent"][0]
    assert "thumbnail" not in out["recent"][0]  # no proven source-bound event


# ----- translations -------------------------------------------------------------------------------------------------
WHOLE = ["Rain's on the way in the next hour, and the zqx is open.",
         "Rain's on the way in the next hour, and the zqx and wvb are open.",
         "I've turned on the zqx.", "The zqx is now off.", "The zqx was already reporting on.", "The zqx is still off.",
         "I tried to turn on the zqx, but it didn't work.",
         "I sent the request, but couldn't confirm the zqx turned off.",
         "Shall I turn on the zqx?", "Okay, I'll turn off the zqx.", "Okay, I'll keep asking."]
ENGLISH = {"rain's", "way", "hour", "turned", "now", "already", "reporting", "still", "tried", "turn", "work",
           "request", "shall", "keep", "asking", "and", "the", "are", "off"}


@pytest.mark.parametrize("lang", LANGS)
def test_results_offers_and_rain_are_translated_whole(lang: str) -> None:
    phrases.load(lang)
    for text in WHOLE:
        out = phrases.translate(text, lang)
        assert out != text, text
        left = {w.strip(".?!:") for w in out.lower().split()} & ENGLISH
        assert not left, (text, out)
        assert ("zqx" in out) == ("zqx" in text) and ("wvb" in out) == ("wvb" in text)


@pytest.mark.parametrize("text", [
    "Okay, I'll put the kettle on.",
    "I have a suggestion. Shall I turn the lamp off earlier?",
    "I tried to turn on the lamp and turn off the heater, but it didn't work.",
    "I've turned on the lamp at 30%.",
])
def test_a_sentence_that_isnt_known_whole_is_left_for_the_ai(text: str) -> None:
    phrases.load("fr")
    assert phrases.translate(text, "fr") == text


def test_several_known_sentences_are_translated_together_or_not_at_all() -> None:
    phrases.load("de")
    assert phrases.translate("I've turned on the lamp. The fan is still off.", "de") == (
        "Ich habe lamp eingeschaltet. fan ist immer noch aus.")
    mixed = "I've turned on the lamp. The goblin is dancing."
    assert phrases.translate(mixed, "de") == mixed


def test_more_ways_to_answer_and_no_yes_that_is_also_a_no() -> None:
    assert answer("Ja, bitte!", "de") == "yes" and answer("no, gracias", "es") == "no"
    assert ending("dat is alles", "nl") and answer("dat is alles", "nl") is None
    assert ending("det var alt", "no")
    for code, said in ANSWERS.items():
        assert said["yes"] and said["no"] and said["end"], code
        assert not said["yes"] & (said["no"] | said["end"]), code


def test_settings_labels_are_labels_not_the_help_text() -> None:
    folder = phrases.DIR.parents[2] / "translations"
    for path in folder.glob("*.json"):
        step = json.loads(path.read_text(encoding="utf-8"))["options"]["step"]["settings"]
        if path.stem != "en":
            for key in ("camera_wake", "camera_wake_cameras", "camera_wake_seconds"):
                assert "camera that" not in step["data"][key] and "Seconds to" not in step["data"][key], path.stem
                assert not step["data"][key].startswith(("Actions that", "Empty:")), path.stem
        assert "30" in step["data_description"]["house_language_text"] or "ثلاثين" in step["data_description"]["house_language_text"], path.stem
