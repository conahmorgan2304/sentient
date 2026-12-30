"""Time-independent exact voice scenarios reuse the same guarded native heating lane."""
from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import intent

from custom_components.sentient import heating_scenarios as scenarios
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.heating_schedule import enabled
from tests.test_local_commands import _house, AI_SAID

PHRASE = "I'm watching TV downstairs"
A, B, C = "climate.downstairs", "climate.upstairs", "climate.unselected"
ROWS = [{"phrase": PHRASE, "entity_id": A, "temperature": 20},
        {"phrase": PHRASE, "entity_id": B, "temperature": 16}]
OPTIONS = {"heating_scenarios": True, "heating_scenario_targets": ROWS, "heating_entities": [A, B]}


def test_exact_phrase_not_substrings_questions_or_reply():
    assert scenarios.targets(OPTIONS, "I’m Watching TV DOWNSTAIRS.") == [(A, 20), (B, 16)]
    for text in ("Don't " + PHRASE, PHRASE + "?", PHRASE + " and turn the oven on", "why " + PHRASE,
                 PHRASE + ". What time is it?", "yes", "good morning"):
        assert scenarios.targets(OPTIONS, text) is None
    assert scenarios.targets({**OPTIONS, "heating_scenarios": False}, PHRASE) is None


def test_malformed_configuration_is_not_partially_applied():
    for invalid in (
        {"phrase": PHRASE, "entity_id": A, "temperature": 18},
        {"phrase": PHRASE, "entity_id": C, "temperature": 20},
        {"phrase": PHRASE, "entity_id": B, "temperature": float("nan")},
        {"phrase": PHRASE, "entity_id": B, "temperature": 30},
        {"phrase": PHRASE, "entity_id": "switch.heater", "temperature": 20},
    ):
        assert scenarios.targets({**OPTIONS, "heating_scenario_targets": [ROWS[0], invalid]}, PHRASE) == []


def test_mode_pauses_existing_scheduler_without_deleting_it():
    options = {"heating_schedule": True, "heating_scenarios": True}
    assert not enabled(options)
    assert enabled({**options, "heating_scenarios": False})
    assert not enabled({})
    assert enabled({"heating_schedule": True})


async def setup(hass, **kwargs):
    entry, agent, _ = await _house(hass, **{**OPTIONS, **kwargs})
    attrs = {"temperature": 18, "min_temp": 5, "max_temp": 28, "current_temperature": 17, "hvac_modes": ["heat", "off"]}
    for eid, name in ((A, "Downstairs"), (B, "Upstairs"), (C, "Unselected")):
        hass.states.async_set(eid, "heat", {**attrs, "friendly_name": name})
        async_expose_entity(hass, "conversation", eid, True)
    calls = []
    async def handle(call):
        eid = call.data["entity_id"]
        calls.append((eid, call.data["temperature"]))
        old = hass.states.get(eid)
        hass.states.async_set(eid, old.state, {**old.attributes, "temperature": call.data["temperature"]})
    hass.services.async_register("climate", "set_temperature", handle)
    return entry, agent, calls


async def say(hass, agent, text, user_id=None, conversation_id=None, *, full=False):
    asked = []
    async def model(self, agent, user_input):
        asked.append(user_input.text)
        response = intent.IntentResponse(language="en")
        response.async_set_speech(AI_SAID)
        return conversation.ConversationResult(response=response)
    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch("custom_components.sentient.verify.WINDOW", 0.2), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, text, conversation_id, Context(user_id=user_id), language="en",
                                                   agent_id=agent, device_id="kitchen")
    return (result, asked) if full else (result.response.speech["plain"]["speech"], asked)


async def test_voice_scenario_changes_only_named_zones_without_ai(hass, hass_admin_user):
    _, agent, calls = await setup(hass)
    said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert asked == []
    assert calls == [(A, 20), (B, 16)]
    assert "20 degrees" in said and "16 degrees" in said and "off" not in said.lower()
    assert hass.states.get(C).attributes["temperature"] == 18


async def test_guest_unknown_offline_and_unselected_never_dispatch(hass, hass_admin_user):
    entry, agent, calls = await setup(hass)
    said, asked = await say(hass, agent, PHRASE)
    assert said == scenarios.REFUSED and asked == [] and calls == []
    old = hass.states.get(B)
    hass.states.async_set(B, "unavailable", dict(old.attributes))
    said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert said == scenarios.REFUSED and asked == [] and calls == []


async def test_disabled_or_nonexact_keeps_existing_voice_route(hass, hass_admin_user):
    _, agent, calls = await setup(hass, heating_scenarios=False)
    said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert asked == [PHRASE] and calls == []


def test_settings_schema_and_phrase_validation():
    from custom_components.sentient.websocket import _serialize, group_schema, DEPENDS

    fields = {f["name"]: f for f in _serialize(group_schema("heating"))}
    assert not fields["heating_scenarios"]["default"]
    assert DEPENDS["heating_scenario_targets"] == "heating_scenarios"
    selector = fields["heating_scenario_targets"]["selector"]["object"]
    assert selector["multiple"] and selector["label_field"] == "phrase"
    assert set(selector["fields"]) == {"phrase", "entity_id", "temperature"}
    assert selector["fields"]["entity_id"]["selector"]["entity"]["domain"] == ["climate"]
    clean = group_schema("heating")({"heating_scenarios": True, "heating_scenario_targets": ROWS})
    assert clean["heating_scenario_targets"] == ROWS
    assert scenarios.configuration_valid(OPTIONS)
    assert not scenarios.configuration_valid({**OPTIONS, "heating_scenario_targets": []})
    assert scenarios.configuration_valid({**OPTIONS, "heating_scenario_targets": [], "heating_scenarios": False})
    for text in ("turn on all the lights", "set the heating to 20", "what is the time", "yes please",
                 "no thanks", "can you turn off the heating", "set the heating for 10 minutes"):
        assert not scenarios.phrase_key(text)
        assert not scenarios.configuration_valid({**OPTIONS, "heating_scenario_targets": [{**ROWS[0], "phrase": text}]})
    assert scenarios.phrase_key("Good morning")
    assert scenarios.phrase_key("Goodnight")
    assert scenarios.phrase_key("I'm going to bed")
    assert scenarios.phrase_key("早上好")
    assert scenarios.phrase_key("おはよう")


async def test_permission_guest_window_and_off_mode_block_whole_scenario(hass, hass_admin_user, hass_read_only_user):
    entry, agent, calls = await setup(hass)
    said, asked = await say(hass, agent, PHRASE, hass_read_only_user.id)
    assert said == scenarios.REFUSED and asked == [] and calls == []
    entry.runtime_data.speech.guest_mode = True
    said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert said == scenarios.REFUSED and asked == [] and calls == []
    entry.runtime_data.speech.guest_mode = False
    with patch.object(type(entry.runtime_data.window_heat), "holding", lambda _self, eid: eid == B):
        said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert said == scenarios.REFUSED and asked == [] and calls == []
    st = hass.states.get(B)
    hass.states.async_set(B, "off", dict(st.attributes))
    said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert said == scenarios.REFUSED and asked == [] and calls == []


async def test_guarded_scenario_requires_confirmation_and_rechecks_configuration(hass, hass_admin_user):
    from custom_components.sentient.sessions import GUARDED_API

    entry, agent, calls = await setup(hass, guarded_control=True,
                                     heating_scenario_targets=[{**ROWS[0], "temperature": 23}, ROWS[1]])
    provider = hass.config_entries.async_entries("openai_conversation")[0]
    hass.config_entries.async_update_entry(provider, options={"llm_hass_api": [GUARDED_API]})
    result, asked = await say(hass, agent, PHRASE, hass_admin_user.id, full=True)
    assert asked == [] and calls == []
    assert result.continue_conversation
    assert "Shall I" in result.response.speech["plain"]["speech"]
    said, asked = await say(hass, agent, "yes", hass_admin_user.id, result.conversation_id)
    assert asked == [] and calls == [(A, 23), (B, 16)]
    assert "reported" in said or "verified" in said

    # A new configured action requiring confirmation is not still authorised if
    # the saved scenario changes before the answer.
    old = hass.states.get(A)
    hass.states.async_set(A, "heat", {**old.attributes, "temperature": 18})
    result, asked = await say(hass, agent, PHRASE, hass_admin_user.id, full=True)
    assert result.continue_conversation and not asked
    entry.runtime_data.options = {**entry.runtime_data.options, "heating_scenarios": False}
    said, asked = await say(hass, agent, "yes", hass_admin_user.id, result.conversation_id)
    assert calls == [(A, 23), (B, 16)] and not asked


async def test_timed_programme_paused_and_preheat_report_reflects_mode(hass):
    from homeassistant.util import dt as dt_util

    entry, _agent, calls = await setup(hass, heating_schedule=True, preheat=True)
    rt = entry.runtime_data
    assert not rt.heating.report()["preheat"]
    assert await rt.heat_prog.async_run([(A, "on", 21, "test")], dt_util.now()) == []
    assert not calls


async def test_unknown_temperature_and_auto_cooling_cannot_be_used(hass, hass_admin_user):
    _entry, agent, calls = await setup(hass)
    st = hass.states.get(B)
    hass.states.async_set(B, "heat", {**st.attributes, "current_temperature": None})
    assert (await say(hass, agent, PHRASE, hass_admin_user.id))[0] == scenarios.REFUSED
    hass.states.async_set(B, "auto", {**st.attributes, "hvac_modes": ["auto", "heat", "cool"]})
    assert (await say(hass, agent, PHRASE, hass_admin_user.id))[0] == scenarios.REFUSED
    assert not calls


async def test_guest_change_after_first_action_stops_the_remaining_actions(hass, hass_admin_user):
    entry, agent, calls = await setup(hass)
    async def handle(call):
        eid = call.data["entity_id"]
        calls.append((eid, call.data["temperature"]))
        old = hass.states.get(eid)
        hass.states.async_set(eid, old.state, {**old.attributes, "temperature": call.data["temperature"]})
        entry.runtime_data.speech.guest_mode = True
    hass.services.async_register("climate", "set_temperature", handle)
    said, asked = await say(hass, agent, PHRASE, hass_admin_user.id)
    assert not asked and calls == [(A, 20)]
    assert "stopped before sending the rest" in said
    assert "Upstairs" not in said

async def test_real_assist_source_and_exact_greeting_scenarios(hass):
    # Assist pipelines typically have a satellite/device rather than a signed-in
    # HA user. Exercise the same actual entrypoint with the pipeline source flag.
    rows = [*ROWS, {"phrase": "Good morning", "entity_id": A, "temperature": 21},
            {"phrase": "I'm going to bed", "entity_id": B, "temperature": 18},
            {"phrase": "Goodnight", "entity_id": A, "temperature": 16}]
    _entry, agent, calls = await setup(hass, heating_scenario_targets=rows)
    with patch("custom_components.sentient.conversation._from_assist", return_value=True):
        for phrase in (PHRASE, "Good morning", "I'm going to bed", "Goodnight"):
            said, asked = await say(hass, agent, phrase)
            assert not asked, (phrase, said)
    assert calls == [(A, 20), (B, 16), (A, 21), (B, 18), (A, 16)]
