"""Phase 2: how conversations go is counted (never the words), so a change can be judged on it."""
from homeassistant.core import HomeAssistant

from custom_components.sentient.conversation_quality import ConversationQuality, classify


def test_follow_ups_corrections_and_clarifications_are_counted() -> None:
    q = ConversationQuality()
    def record(text, reply, **kwargs):
        q.record(text=text, reply=reply, error=False, link=q.begin(("kitchen", "satellite")),
                 identity=("recognised", "fixture"), conversation_id="talk", result_id="talk", **kwargs)

    record("is everything ok outside?", "All quiet.", carried=False, asked_back=False, ms=900)
    record("what about the shed?", "Nothing near the shed.", carried=True, asked_back=False, ms=800)
    record("no, I meant the garden", "The garden's quiet too.", carried=True, asked_back=False)
    record("make it warmer", "Which room?", carried=True, asked_back=True)
    s = q.summary()
    assert s["turns"] == 4 and s["carried_on"] == 3 and s["follow_ups"] == 3
    assert s["follow_up_kinds"] == {"comparison": 1, "correction": 1, "adjustment": 1}
    assert s["answers_corrected"] == 1 and s["follow_ups_needing_clarification"] == 1
    assert s["clarification_rate"] is None  # too few to give a rate
    assert all("text" not in t and "reply" not in t for t in q.turns)  # no words kept
    assert classify("turn on the kitchen light") is None


async def test_a_carried_on_turn_is_counted_from_the_real_conversation_path(hass: HomeAssistant) -> None:
    from unittest.mock import AsyncMock, patch

    from tests.test_voice_sessions_control import agent, request, response

    obj, rt = agent(hass, {"voice_timing_diagnostics": True, "carry_on_minutes": 5, "persona": "Nova"})
    rt.speech = None
    answers = [response("All quiet outside."), response("Nothing near the shed.")]
    for a in answers:
        a.conversation_id = "talk-1"
    with patch.object(obj, "_async_process_legacy", AsyncMock(side_effect=answers)):
        await obj.async_process(request("is everything ok outside", cid=None))
        await obj.async_process(request("what about the shed", cid=None))
    s = rt.conversation_quality.summary()
    assert s["turns"] == 2 and s["carried_on"] == 1 and s["follow_up_kinds"] == {"comparison": 1}


def test_memory_recall_is_measured_without_keeping_the_memories() -> None:
    q = ConversationQuality()
    q.record(text="when do the bins go out?", reply="The bins go out on Thursday morning.", carried=False,
             asked_back=False, error=False, memories=["The bins go out on Thursday", "Sam takes sugar in tea"])
    q.record(text="who's coming tonight?", reply="I don't know.", carried=False, asked_back=False, error=False,
             memories=["Sam takes sugar in tea"], recalled=True)
    q.record(text="no, that's wrong", reply="Sorry, noted.", carried=True, asked_back=False, error=False, corrected=True)
    m = q.summary()["memory"]
    assert m == {"turns_with_memories": 2, "turns_using_one": 1, "turns_with_one_on_topic": 1, "had_to_search": 1,
                 "corrected": 1, "use_rate": None}
    assert all(isinstance(t["memories_offered"], int) for t in q.turns)


def test_every_memory_says_how_it_is_known() -> None:
    from custom_components.sentient.memory import Memory

    assert Memory("x", source="reflection").basis == "guess"
    assert Memory("x", source="reflection", pinned=True).basis == "confirmed"
    assert Memory("x", source="settings").basis == "told"
    assert Memory("x", source="conversation").basis == "said"
    assert Memory("x", source="reflection", origin="edited").basis == "confirmed"  # put right on the Memories page
    assert Memory("x").as_dict()["basis"] == "said"


async def test_a_correction_sticks_when_the_thing_isnt_said_again(hass: HomeAssistant, freezer) -> None:
    """Phase 2, learning: a thumbs down or shush starts a fortnight's watch; anything said about it counts against it."""
    from datetime import timedelta

    from custom_components.sentient.feedback import Feedback
    from custom_components.sentient.timeline import EVENT_TIMELINE

    fb = Feedback(hass, "t")
    await fb.async_load()
    fb.record("source:appliance", 1.0, "thumbs down")
    fb.record("sensor.kettle", 1.0, "thumbs down")
    hass.bus.async_fire(EVENT_TIMELINE, {"kind": "said", "source": "appliance", "text": "The washer's done."})
    await hass.async_block_till_done()
    freezer.tick(timedelta(days=15))
    s = fb.stuck()
    assert s == {**s, "corrections": 2, "judged": 2, "stuck": 1, "said_again": 1}
    fb.record("sensor.kettle", -1.0, "thumbs up")  # liked after all: not a correction any more
    assert fb.stuck()["corrections"] == 1
    fb.async_stop()


async def test_the_counts_are_kept_over_a_restart_and_cleared_when_switched_off(hass: HomeAssistant, hass_storage, freezer) -> None:
    """16 Nov: several restarts a day wiped the counts each time, so they never built up."""
    q = ConversationQuality(hass, "e1")
    await q.async_load()
    q.record(text="is everything ok outside?", reply="All quiet.", carried=False, asked_back=False, error=False, ms=900)
    q.record(text="what about the shed?", reply="Nothing there.", carried=True, asked_back=False, error=False, ms=800)
    q.async_stop()
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    from datetime import timedelta

    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    saved = hass_storage["sentient.e1.conversation_quality"]["data"]["turns"]
    assert len(saved) == 2 and all("text" not in t and "reply" not in t for t in saved)  # still no words
    again = ConversationQuality(hass, "e1")
    await again.async_load()
    assert again.summary()["turns"] == 2 and again.summary()["carried_on"] == 1
    # "Show voice timings" off: nothing loaded, and the saved copy goes
    off = ConversationQuality(hass, "e1")
    await off.async_load(enabled=False)
    await hass.async_block_till_done()
    assert off.summary()["turns"] == 0 and "sentient.e1.conversation_quality" not in hass_storage


async def test_setup_loads_the_saved_counts(hass: HomeAssistant, hass_storage) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.const import DOMAIN

    hass_storage[f"{DOMAIN}.saved1.conversation_quality"] = {"version": 1, "key": "x", "data": {"turns": [
        {"time": "2026-11-16T10:00:00+00:00", "carried": True, "kind": None, "asked_back": False, "error": False,
         "ms": 700}]}}
    entry = MockConfigEntry(domain=DOMAIN, entry_id="saved1", title="Nova", unique_id=DOMAIN,
                            data={"persona": "Nova", "voice_timing_diagnostics": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.conversation_quality.summary()["turns"] == 1
    from custom_components.sentient.conversation_quality import of

    assert of(entry.runtime_data) is entry.runtime_data.conversation_quality



def test_corrections_do_not_cross_session_speaker_or_endpoint(freezer):
    from datetime import timedelta

    q = ConversationQuality()

    def record(text, *, endpoint=("kitchen",), identity=("voice", "one"), cid="talk", result="talk"):
        return q.record(text=text, reply="A full answer", carried=True, asked_back=False, error=False,
                        link=q.begin(endpoint), identity=identity, conversation_id=cid, result_id=result)

    original = record("What is the weather?")
    unrelated = record("How is the garden?", endpoint=("hallway",))
    record("No, I meant the front door")
    assert original.get("corrected") is True
    assert not unrelated.get("corrected")
    other = record("Is the shed open?")
    record("No, I meant the gate", identity=("voice", "two"))
    assert not other.get("corrected")
    other = record("Is the shed open?")
    record("No, I meant the gate", identity=None)
    record("No, I meant the garden")
    assert not other.get("corrected")  # the unknown turn broke the chain
    other = record("Is the shed open?")
    record("No, I meant the gate", cid="different", result="different")
    assert not other.get("corrected")
    other = record("Is the shed open?")
    freezer.tick(timedelta(seconds=91))
    record("No, I meant the gate")
    assert not other.get("corrected")


def test_overlapping_requests_do_not_reorder_correction_receipts():
    q = ConversationQuality()
    endpoint, identity = ("kitchen",), ("voice", "one")

    def finish(text, link):
        return q.record(text=text, reply="The answer", carried=True, asked_back=False, error=False,
                        link=link, identity=identity, conversation_id="talk", result_id="talk")

    first = finish("Is it on?", q.begin(endpoint))
    older = q.begin(endpoint)
    newer = q.begin(endpoint)
    latest = finish("What about the shed?", newer)
    finish("No, I meant the garden", older)
    assert not first.get("corrected")
    finish("No, I meant the gate", q.begin(endpoint))
    assert latest.get("corrected") is True


def test_correction_links_are_not_in_saved_rows_and_are_cleared():
    q = ConversationQuality()
    endpoint = ("unique-private-endpoint",)
    identity = ("voice", "unique-private-speaker")
    one = q.record(text="Is it on?", reply="The lamp is on.", carried=False, asked_back=False, error=False,
                   link=q.begin(endpoint), identity=identity, conversation_id="unique-private-session",
                   result_id="unique-private-session")
    saved = repr(q._data())
    assert "unique-private" not in saved and "identity" not in one and "link" not in one
    q.clear()
    assert not q._links


async def test_linked_correction_from_actual_agent_turn(hass: HomeAssistant):
    from unittest.mock import AsyncMock, patch
    from dataclasses import replace
    from types import SimpleNamespace
    from tests.test_voice_sessions_control import agent, request, response

    obj, rt = agent(hass, {"voice_timing_diagnostics": True, "carry_on_minutes": 5, "voice_id": True})
    rt.speech = None

    async def answer_for_input(user_input):
        a = response("Answer from the house.")
        a.conversation_id = user_input.conversation_id or "new"
        return a

    one = SimpleNamespace(speaker_id="fixture-one", display_name="First")
    two = SimpleNamespace(speaker_id="fixture-two", display_name="Second")
    # Same physical satellite but actual turn lookup is distinct on every utterance.
    def spoken(text, cid="talk", device="kitchen"):
        return replace(request(text, cid=cid, device=device), satellite_id="assist_satellite." + device)

    with patch("custom_components.sentient.voice_id.lookup", side_effect=[one, two, one, one, None, one]), \
            patch.object(obj, "_async_process_legacy", AsyncMock(side_effect=answer_for_input)):
        await obj.async_process(spoken("Is the gate open?"))
        await obj.async_process(spoken("Is the shed open?", cid="different", device="hallway"))
        await obj.async_process(spoken("No, I meant the back door"))
        await obj.async_process(spoken("Is the shed open?"))
        await obj.async_process(spoken("No, I meant the gate"))
        await obj.async_process(spoken("No, I meant the front door"))
    rows = list(rt.conversation_quality.turns)
    assert len(rows) == 6
    assert rows[0].get("corrected") is True
    assert not rows[1].get("corrected")
    assert not rows[3].get("corrected")  # unmatched speaker cannot be linked
    assert not rows[4].get("corrected")
    assert rt.conversation_quality.summary()["answers_corrected"] == 1
