"""The scoped briefing and local shadow drafts retain source truth."""
from datetime import datetime, timezone

import pytest
from homeassistant.core import SupportsResponse

from custom_components.sentient.briefing_evidence import (
    basic_briefing_clauses, deterministic_basic_briefing, local_basic_briefing_shape,
)
from custom_components.sentient.upkeep import digest_source_lines, digest_local_shape, gather_briefing
from tests.test_brain import _setup
from tests.test_background_fixtures import register_local
from tests.test_background_trial import finish
from tests.test_digest_trial import ready, row


BASIC = {"calendar_coverage": "partial", "calendar_next_24h": ["School pickup (today at 15:30)"],
         "weather": "rainy, 9°C", "unlocked_now": ["Back lock"]}


def test_exact_basic_briefing_has_no_invented_schedule_or_open_state():
    text = deterministic_basic_briefing(BASIC)
    assert text == "It's rainy, 9°C out. School pickup is today at 15:30. The calendar check is incomplete. The Back lock is unlocked."
    shape = local_basic_briefing_shape(BASIC)
    assert shape.decode({key: True for key in shape.structure}) == text
    assert shape.decode({key: key != "include_4" for key in shape.structure}) is None
    assert shape.decode({key: "yes" for key in shape.structure}) is None
    assert shape.decode({"include_999": True}) is None


@pytest.mark.parametrize("facts", [
    {**BASIC, "system": {"fault": "unavailable"}},
    {**BASIC, "calendar_next_24h": ["Invalid (today at 99:99)"]},
    {**BASIC, "weather": "unknown, 9°C"},
    {**BASIC, "reminders_today": ["Collect parcel at 2pm tomorrow"]},
    {**BASIC, "reminders_today": ["Collect parcel at 2pm"]},
    {**BASIC, "open_now": ["Window"], "reminders_today": ["Collect parcel at 2pm today"]},
])
def test_invalid_or_too_many_required_facts_stay_on_ordinary_path(facts):
    assert deterministic_basic_briefing(facts) is None
    assert basic_briefing_clauses(facts) is None


def test_digest_held_window_does_not_invent_timestamp_or_count():
    now = datetime(2026, 12, 31, 16, tzinfo=timezone.utc)
    items = [{"time": "2026-12-29T08:00:00+00:00", "last": "2026-12-31T15:00:00+00:00",
              "kind": "held", "text": "The gate alert was held.", "detail": "held 72 times"},
             {"time": "bad data", "kind": "health", "text": "A device was unavailable."}]
    lines = digest_source_lines(items, 24, now)
    from homeassistant.util import dt as dt_util
    clock = dt_util.as_local(datetime(2026, 12, 31, 15, tzinfo=timezone.utc)).strftime("%H:%M")
    assert lines[0].startswith(f"{clock} [held]")
    assert "total within period unknown" in lines[0] and "72" not in lines[0]
    assert lines[1].startswith("time unknown [health]")
    assert digest_local_shape(lines) is None


async def test_scoped_briefing_filters_entities_and_unsolicited_lists(hass):
    entry = await _setup(hass, briefing_sections=["weather", "open", "system", "todo"],
        notice_entities=["binary_sensor.public_window", "binary_sensor.private_window", "lock.back", "binary_sensor.restored"],
        briefing_system=["sensor.public_temp", "sensor.private_temp"], briefing_todo=["todo.public", "todo.private"])
    rt = entry.runtime_data
    # Reuse the existing runtime options explicitly; no live configuration is changed.
    for name in ("public_window", "private_window", "restored"):
        hass.states.async_set(f"binary_sensor.{name}", "on", {"device_class": "window", "restored": name == "restored"})
    hass.states.async_set("lock.back", "unlocked", {"friendly_name": "Back lock"})
    hass.states.async_set("sensor.public_temp", "21", {"friendly_name": "Public temperature"})
    hass.states.async_set("sensor.private_temp", "55", {"friendly_name": "Private temperature"})
    hass.states.async_set("weather.private", "sunny", {"temperature": 19, "temperature_unit": "°C"})
    hass.states.async_set("weather.public", "rainy", {"temperature": 9, "temperature_unit": "°C"})
    calls = []
    async def todo(call):
        calls.append(call.data["entity_id"])
        return {"todo.public": {"items": [{"summary": "Bins"}]},
                "todo.private": {"items": [{"summary": "Private task"}]}}
    hass.services.async_register("todo", "get_items", todo, supports_response=SupportsResponse.ONLY)
    facts = await gather_briefing(hass, rt, readable=lambda entity: "private" not in entity)
    assert facts["weather"] == "rainy, 9°C"
    assert len(facts["open_now"]) == 1 and "public" in facts["open_now"][0].lower()
    assert facts["unlocked_now"] == ["Back lock"]
    assert facts["system"] == {"Public temperature": "21"}
    assert facts["to_do"] == {"todo.public": ["Bins"]}
    assert calls == [["todo.public"]]
    assert "private" not in str(facts).lower() and "restored" not in str(facts).lower()


@pytest.mark.parametrize("reply", ["Nobody was home.", "I opened the door.", "There were 99 visitors.", ""])
async def test_bad_primary_digest_cannot_be_cached_or_presented_as_fact(hass, reply):
    rt = await ready(hass, trial=False)
    rt.timeline.add("visitor", "A visitor arrived at the door.")
    calls = []
    async def service(call):
        calls.append(call.data["entity_id"])
        return {"data": reply}
    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_digest(owner="admin")
    assert result == {"digest": "The daily digest could not be verified. The timeline still contains recorded entries.", "entries": 1}
    assert rt.upkeep._digest_receipt is None
    # One provider call per explicit request; no automatic repair call.
    assert len(calls) == 1


async def test_known_local_ollama_selects_digest_facts_without_serving_them(hass):
    rt = (await _setup(hass)).runtime_data
    register_local(hass, rt)
    rt.ai.refresh_provider_identities()
    rt.timeline.add("visitor", "A visitor arrived at the door.")
    rt.timeline.add("health", "The camera was unavailable.")
    primary = "A visitor arrived at the door. The camera was unavailable."
    calls = []
    async def service(call):
        calls.append(dict(call.data))
        if call.data["entity_id"] == "ai_task.main":
            return {"data": primary}
        return {"data": {key: True for key in call.data["structure"]}}
    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_digest()
    await finish(rt.ai)
    assert result["digest"] == primary
    assert [call["entity_id"] for call in calls] == ["ai_task.main", "ai_task.local"]
    assert set(calls[1]["structure"]) == {"include_1", "include_2"}
    assert row(rt)["samples"] == row(rt)["candidate_passed"] == 1
    assert not row(rt)["eligible_to_serve"]


async def test_local_briefing_draft_uses_exact_fields_but_custom_speech_stays_primary(hass):
    from unittest.mock import AsyncMock, patch
    from custom_components.sentient.speech import SpeechResult
    rt = (await _setup(hass, house_rules="Use a natural greeting in each briefing.")).runtime_data
    register_local(hass, rt)
    rt.ai.refresh_provider_identities()
    hass.config.language = "en"
    primary = "Good morning. It's rainy, 9°C out. School pickup is today at 15:30. The calendar check is incomplete. The Back lock is unlocked."
    calls = []
    async def service(call):
        calls.append(dict(call.data))
        if call.data["entity_id"] == "ai_task.main":
            return {"data": primary}
        return {"data": primary}
    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    async def speak(message, *args, **kwargs):
        return SpeechResult(True, "mock", message, [])
    with patch("custom_components.sentient.upkeep.gather_briefing", return_value=BASIC), \
         patch.object(rt.speech, "async_say", AsyncMock(side_effect=speak)) as said:
        assert (await rt.upkeep.async_speak_briefing())["message"] == primary
        await finish(rt.ai)
        assert said.await_args.args[0] == primary
    assert [call["entity_id"] for call in calls] == ["ai_task.main", "ai_task.local"]
    assert "Use a natural greeting" in calls[1]["instructions"]
    assert "structure" not in calls[1]
    result = next(r for r in rt.ai.background_trial.report()["readiness"] if r["job"] == "briefing")
    assert result["samples"] == 1 and result["checks"] == 0 and not result["eligible_to_serve"]


def test_digest_full_clock_and_negation_are_not_invented():
    from custom_components.sentient.upkeep import digest_evidence_check
    check = digest_evidence_check(["09:05 [health] The camera was unavailable.",
        "11:15 [held] The gate alert was held.", "08:30 [health] The sensor was unavailable.",
        '08:35 [said] A visitor said "I didn’t open the door".'])
    assert check("The camera was unavailable at 9:05.")
    assert check('A visitor said "I didn’t open the door".')
    assert check("I didn't open the door.")
    assert not check("The camera was unavailable at 11:30.")
    assert not check("I opened the door.")
    assert not digest_evidence_check(["11:15 [held] The gate alert was held."])("The assistant announced the gate alert.")
    assert digest_evidence_check(["11:15 [held] The gate alert was held."])("The gate alert was not announced.")
    mixed = digest_evidence_check(["11:15 [held] The gate alert was held.", "11:20 [said] The kettle is ready."])
    assert not mixed("The gate alert was announced.")
    assert mixed("The kettle alert was announced.")


async def test_read_only_service_cannot_see_unreadable_todo_or_opaque_history(hass, hass_read_only_user, monkeypatch):
    from homeassistant.core import Context
    from homeassistant.exceptions import ServiceValidationError
    from custom_components.sentient.const import DOMAIN
    from unittest.mock import patch
    rt = (await _setup(hass, briefing_sections=["todo"], briefing_todo=["todo.private", "todo.public"])).runtime_data
    policy = type(hass_read_only_user.permissions)
    original = policy.check_entity
    monkeypatch.setattr(policy, "check_entity", lambda self, eid, perm: False if eid == "todo.private" else original(self, eid, perm))
    async def todo(call):
        return {"todo.private": {"items":[{"summary":"Private data"}]}, "todo.public": {"items":[{"summary":"Bins"}]}}
    hass.services.async_register("todo", "get_items", todo, supports_response=SupportsResponse.ONLY)
    ctx = Context(user_id=hass_read_only_user.id)
    with patch.object(rt.night_watch, "overnight", return_value=["Private household history"]):
        facts = await hass.services.async_call(DOMAIN, "briefing", {"speak": False}, blocking=True, return_response=True, context=ctx)
    assert facts["to_do"] == {"todo.public": ["Bins"]}
    assert "Private" not in str(facts) and "unusual_overnight" not in facts
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "briefing", {"speak": True}, blocking=True, return_response=True, context=ctx)


async def test_unsettled_lock_and_hidden_sequence_dont_become_briefing_facts(hass):
    from custom_components.sentient.watches import Watch
    from homeassistant.util import dt as dt_util
    from datetime import timedelta
    rt=(await _setup(hass, briefing_sections=["open", "watches"], notice_entities=["lock.back"])).runtime_data
    hass.states.async_set("lock.back", "unlocked", {"assumed_state": True, "friendly_name":"Back lock"})
    rt.watches.watches.append(Watch(what="Private sequence", kind="sequence", entity_id="binary_sensor.public", sequence=["binary_sensor.public", "binary_sensor.private"], until=(dt_util.utcnow()+timedelta(hours=1)).isoformat()))
    facts=await gather_briefing(hass,rt,readable=lambda eid: eid!="binary_sensor.private",include_history=False)
    assert "unlocked_now" not in facts and "keeping_an_eye_on" not in facts


async def test_empty_italian_digest_has_localised_verification_fallback(hass):
    rt=await ready(hass,trial=False)
    hass.config.language="it"
    rt.timeline.add("visitor","A visitor arrived at the door.")
    async def service(call): return {"data":""}
    hass.services.async_register("ai_task","generate_data",service,supports_response=SupportsResponse.ONLY)
    response=await rt.upkeep.async_digest()
    assert response["entries"]==1 and response["digest"].startswith("Non è stato possibile verificare")


async def test_calendar_permission_revoked_while_service_waits(hass, hass_read_only_user, monkeypatch, freezer):
    from homeassistant.core import Context
    from custom_components.sentient.const import DOMAIN
    freezer.move_to("2026-12-31T09:00:00+00:00")
    rt=(await _setup(hass, briefing_sections=["calendar"], briefing_calendars=["calendar.private", "calendar.public"], calendar_clashes=True)).runtime_data
    allowed = True
    policy=type(hass_read_only_user.permissions)
    original=policy.check_entity
    monkeypatch.setattr(policy,"check_entity",lambda self,eid,perm: False if eid=="calendar.private" and not allowed else original(self,eid,perm))
    async def service(call):
        nonlocal allowed
        assert "calendar.private" in call.data["entity_id"]
        allowed=False
        return {"calendar.private":{"events":[{"summary":"Secret meeting", "start":"2026-12-31T12:00:00+00:00", "end":"2026-12-31T13:00:00+00:00"}]},
                "calendar.public":{"events":[{"summary":"Public meeting", "start":"2026-12-31T12:30:00+00:00", "end":"2026-12-31T13:30:00+00:00"}]}}
    hass.services.async_register("calendar", "get_events", service, supports_response=SupportsResponse.ONLY)
    facts=await hass.services.async_call(DOMAIN,"briefing",{"speak":False},blocking=True,return_response=True,context=Context(user_id=hass_read_only_user.id))
    assert facts == {"briefing":"Access changed while preparing the briefing. Please ask again."}
    assert "Secret" not in str(facts)


async def test_forget_recent_during_digest_fallback_does_not_recreate_deleted_record(hass):
    from unittest.mock import patch
    from custom_components.sentient.privacy import forget_recent
    rt=await ready(hass,trial=False)
    hass.config.language="it"
    rt.timeline.add("visitor","A private visit was recorded.")
    async def service(call): return {"data":""}
    hass.services.async_register("ai_task","generate_data",service,supports_response=SupportsResponse.ONLY)
    async def load(hass, lang):
        forget_recent(rt)
    with patch("custom_components.sentient.phrases.async_load",side_effect=load):
        response=await rt.upkeep.async_digest()
    assert response == {"skipped":"digest changed while waiting; nothing was published"}
    assert not rt.timeline.since(1,["digest","visitor"])
    assert rt.upkeep._digest_receipt is None


async def test_assumed_lock_is_unsettled_in_both_briefing_and_security(hass):
    from custom_components.sentient.security import check
    rt=(await _setup(hass, briefing_sections=["open","security"], notice_entities=["lock.back"])).runtime_data
    hass.states.async_set("lock.back","unlocked",{"assumed_state":True,"friendly_name":"Back lock"})
    hass.states.async_set("binary_sensor.frontdoor","off",{"device_class":"door"})
    facts=await gather_briefing(hass,rt)
    assert "unlocked_now" not in facts
    assert "Back lock is unlocked" not in facts["security"] and "No settled reading from Back lock" in facts["security"]
    report=check(hass)
    assert not report["unlocked"] and report["secure"] is None
    assert report["unknown"][0]["entity_id"] == "lock.back"


def test_digest_distinguishes_back_and_side_with_time_qualifier_and_supported_quotes():
    from custom_components.sentient.upkeep import digest_evidence_check
    records=["09:00 [health] The sensor was unavailable.", "11:15 [held] The back-gate alert was held.", "11:20 [said] The side gate opened.", "11:25 [said] The kettle is ready.", '08:35 [said] A visitor said "I opened the door".']
    check=digest_evidence_check(records)
    assert check("The sensor was unavailable at 9am.")
    assert check("A visitor said ‘I opened the door’.")
    assert not check("The back gate alert was announced.")
    assert not check("The assistant announced the back-gate alert this morning.")
    assert check("The side gate alert was announced.")
    assert check("The kettle alert was announced this morning.")
