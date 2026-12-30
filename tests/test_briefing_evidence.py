"""Scheduled briefing evidence guards compare safe synthetic facts without a real model or speaker."""
from unittest.mock import patch
import pytest
from tests import test_briefing_language as harness

FACTS = {
    "calendar_next_24h": ["Optician (today at 10:30 until 11:00)"],
    "calendar_coverage": "partial",
    "calendar_note": "I couldn't check all the shared calendars.",
    "reminders_today": ["Take parcel at 2:00pm"],
    "overnight_thoughts": ["The hallway light was on earlier."],
    "overnight_thoughts_note": "Noticed in the night; they may have changed. Say 'overnight' or 'earlier', never 'still', 'remains' or 'now', unless open_now or security says so.",
}
PRIMARY = "Optician is today at 10:30. I couldn't check all the shared calendars. Reminder at 2:00pm: take parcel."
OPTIONS = {"speak_house_language": True, "ai_task_entity": "ai_task.cloud", "ai_routing_enabled": True,
           "ai_routing_alternative": "ai_task.local", "ai_routing_alternative_cost": 0,
           "ai_routing_background_trial": True}

@pytest.mark.parametrize("candidate", [
    "The optician is tomorrow at 10:30. Take parcel at 2:00pm. The calendar check is incomplete.",
    "You have a dentist appointment today at 9:00. I couldn't check all the calendars.",
    "Nothing scheduled today. There are no calendar clashes.",
    "The hallway light remains on. Your optician appointment is at 2:00pm.",
])
async def test_bad_shadow_briefing_records_adverse_factual_evidence(hass, freezer, candidate):
    with patch.object(harness, "FACTS", FACTS):
        run = await harness.scheduled_briefing(hass, freezer, OPTIONS, PRIMARY, house="en", local_reply=candidate)
    assert run.speaker == run.timeline == [PRIMARY]
    assert run.providers == ["ai_task.cloud", "ai_task.local"]
    row = next(r for r in run.trial["readiness"] if r["job"] == "briefing")
    assert row["checks"] == 1 and row["samples"] == 1 and row["valid"] == 1
    assert row["primary_passed"] == 1 and row["candidate_passed"] == 0
    assert row["routing_quality_hold"]
    assert run.usage["replaced"] == 0

async def test_split_briefing_also_has_no_factual_check(hass, freezer):
    with patch.object(harness, "FACTS", FACTS):
        run = await harness.scheduled_briefing(hass, freezer, {**OPTIONS, "speak_house_language": False},
            {"spoken": PRIMARY, "written":"L'appuntamento è oggi alle dieci e mezza. Il controllo del calendario è incompleto."},
            house="it", local_reply={"spoken":"No events today.", "written":"Nessun appuntamento."})
    assert run.speaker == [PRIMARY]
    assert run.providers == ["ai_task.cloud", "ai_task.local"] and run.structures[0]
    row = next(r for r in run.trial["readiness"] if r["job"] == "briefing")
    assert row["checks"] == 0 and not row["routing_quality_hold"]
    assert run.usage["replaced"] == 0

async def test_calibrated_route_holds_previously_wrong_shadow(hass, freezer):
    from homeassistant.core import SupportsResponse
    from custom_components.sentient.speech import SpeechResult
    from tests.test_brain import _setup
    from tests.test_background_trial import finish
    from unittest.mock import AsyncMock

    entry = await _setup(hass, **OPTIONS, ai_routing_primary_cost=.01)
    rt = entry.runtime_data
    hass.config.language = "en"
    hass.states.async_set("ai_task.cloud", "idle")
    hass.states.async_set("ai_task.local", "idle")
    calls = []
    wrong = "Nothing scheduled today. There are no calendar clashes."

    async def service(call):
        calls.append((call.data["task_name"], call.data["entity_id"]))
        return {"data": PRIMARY if call.data["entity_id"] == "ai_task.cloud" else wrong}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    async def speak(message, *args, **kwargs):
        return SpeechResult(True, "mock", message, [])
    with patch("custom_components.sentient.upkeep.gather_briefing", return_value=FACTS), \
            patch.object(rt.speech, "async_say", AsyncMock(side_effect=speak)) as say:
        assert (await rt.upkeep.async_speak_briefing())["message"] == PRIMARY
        await finish(rt.ai)
        assert rt.ai.background_trial.routing_hold({"task_name":"Sentient: briefing"}) == "guard_failed"
        for provider in ("ai_task.cloud", "ai_task.local"):
            for _ in range(24):
                rt.ai._record_outcome({"entity_id":provider, "task_name":"Sentient routing calibration"}, True, 100)
        calls.clear()
        assert (await rt.upkeep.async_speak_briefing())["message"] == PRIMARY
        await finish(rt.ai)
        assert calls == [("Sentient: briefing","ai_task.cloud"), ("Sentient: background trial briefing","ai_task.local")]
        assert say.await_args.args[0] == PRIMARY


async def test_inaccurate_ordinary_briefing_uses_plain_facts(hass, freezer):
    from custom_components.sentient.upkeep import plain_briefing
    wrong = "Nothing scheduled today. No calendar clashes."
    with patch.object(harness, "FACTS", FACTS):
        run = await harness.scheduled_briefing(hass, freezer, {"speak_house_language": True}, wrong, house="en")
    assert run.speaker == run.timeline == [plain_briefing(FACTS, "en")]
    assert len(run.providers) == 1


@pytest.mark.parametrize("text,expected", [
    ("Optician is today at 10:30. I couldn't check all the shared calendars.", True),
    ("The optician is at 10:30 today. The calendar check is incomplete.", True),
    ("Optician is tomorrow at 10:30. The calendar check is incomplete.", False),
    ("Optician is today at 2:00pm. The calendar check is incomplete.", False),
    ("Dentist appointment today at 9:00. The calendar check is incomplete.", False),
    ("Nothing scheduled today.", False),
    ("No calendar clashes.", False),
    ("No appointments have changed.", None),
    ("The appointment time might be 9:00.", None),
    ("If nothing scheduled today, check the list.", None),
    ("I couldn't check all the shared calendars.", None),
    ("Optician appointment today.", None),
    ("Optician today at 10:30 and take parcel at 2:00pm. The calendar check is incomplete.", None),
    ("Reminder at 2:00pm: take parcel.", True),
    ("Reminder at 10:30: take parcel.", False),
    ("Take parcel at 10:30.", None),
    ("The optician is at ten thirty.", None),
])
def test_precisely_checkable_claims(text, expected):
    from custom_components.sentient.briefing_evidence import check
    assert check(text, FACTS) is expected


async def test_shadow_device_claim_checks_only_settled_current_device(hass, freezer):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component
    from datetime import timedelta
    from homeassistant.core import SupportsResponse
    from custom_components.sentient.speech import SpeechResult
    from tests.test_brain import _setup
    from tests.test_background_trial import finish
    from unittest.mock import AsyncMock

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **OPTIONS)
    rt = entry.runtime_data
    hass.config.language = "en"
    hass.states.async_set("ai_task.cloud", "idle")
    hass.states.async_set("ai_task.local", "idle")
    hass.states.async_set("light.hallway_light", "off", {"friendly_name":"Hallway light"})
    async_expose_entity(hass, "conversation", "light.hallway_light", True)
    freezer.tick(timedelta(minutes=5))
    async def service(call):
        return {"data": PRIMARY if call.data["entity_id"] == "ai_task.cloud" else "The hallway light remains on."}
    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    async def speak(message, *args, **kwargs):
        return SpeechResult(True, "mock", message, [])
    with patch("custom_components.sentient.upkeep.gather_briefing", return_value=FACTS), \
         patch.object(rt.speech, "async_say", AsyncMock(side_effect=speak)):
        assert (await rt.upkeep.async_speak_briefing())["message"] == PRIMARY
        await finish(rt.ai)
    assert rt.ai.background_trial.routing_hold({"task_name":"Sentient: briefing"}) == "guard_failed"

def test_complete_nonappointment_calendar_event_is_not_a_missed_appointment():
    from custom_components.sentient.briefing_evidence import check
    facts = {"calendar_coverage": "complete", "calendar_next_24h": ["Bin collection (today, all day)"]}
    assert check("No appointments today.", facts) is None
    assert check("Nothing scheduled today.", facts) is False
    assert check("No calendar clashes.", facts) is None
