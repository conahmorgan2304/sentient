"""Read-only Home Assistant grammar through two languages and real Recorder."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import native_evidence
from tests.test_door_history import METER, contact
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_room_heating_history import BED_TEMP, TEMP, configure, register, temperature


@pytest.mark.parametrize(("question", "lang"), [
    ("How many times did the back door and gate open today?", "en"),
    ("How many times did the back door not open today?", "en"),
    ("How many times did the back door open today and turn on the heater?", "en"),
    ("Combien de fois le portail ou la fenêtre s'est ouverte hier ?", "fr"),
    ("Compare the temperature in the living room and the bedroom, then turn on heat", "en"),
    ("Turn on the heating", "en"),
])
def test_does_not_treat_multiple_subjects_negations_or_actions_as_reads(question, lang):
    assert native_evidence.requested(question, lang) is None


async def test_native_counts_dates_comparisons_and_one_scoped_follow_up(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options.update(native_household_questions=True, unified_evidence=True)
    context = Context(user_id=hass_admin_user.id)
    start = dt_util.utcnow()
    for minutes, value in [(1, "off"), (2, "on"), (3, "off"), (4, "unavailable"), (5, "on")]:
        freezer.move_to(start + timedelta(minutes=minutes))
        contact(hass, value)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=6))
    calls = []
    stop = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    answer, listen, cid = await turn("How many times did the back door open today?", context=context)
    assert "1 opening" in answer and "Reconnects aren't counted" in answer
    assert not listen and cid
    provider.assert_not_awaited()
    scoped, _, _ = await turn("And in the last hour?", cid=cid, context=context)
    assert "1 opening" in scoped
    provider.assert_not_awaited()
    date = dt_util.now().date().isoformat()
    ranged, _, _ = await turn(f"How many times did the back door close from {date} to {date}?", context=context)
    assert "1 closing" in ranged
    spoken_date = dt_util.now().strftime("%d %B %Y")
    by_date, _, _ = await turn(f"How many times did the back door close on {spoken_date}?", context=context)
    assert "1 closing" in by_date
    compared, _, _ = await turn("Compare opening reports for the back door today and yesterday", context=context)
    assert "1 opening" in compared and "couldn't verify a count" in compared
    contact(hass, "on", friendly_name="Porte arrière")
    await async_wait_recording_done(hass)
    french, _, _ = await turn("Combien de fois la porte arrière s’est ouverte aujourd'hui ?", context=context, language="fr")
    assert "Recorder a vérifié une ouverture" in french
    freezer.move_to(start + timedelta(minutes=9))
    expired, _, _ = await turn("And yesterday?", cid=cid, context=context)
    assert "Name the contact again" in expired
    assert not calls
    stop()
    provider.assert_not_awaited()


async def test_native_french_room_comparison_rechecks_privacy_and_readings(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    _, bedroom = configure(hass, rt)
    rt.options.update(native_household_questions=True, unified_evidence=True)
    temperature(hass, TEMP, 17)
    temperature(hass, BED_TEMP, 20)
    q = "Compare la température de Living room et de Bedroom"
    context = Context(user_id=hass_admin_user.id)
    answer, _, _ = await turn(q, context=context, language="fr")
    assert "dix-sept degrés" in answer and "vingt degrés" in answer and "trois degrés" in answer
    temperature(hass, TEMP, 35, assumed_state=True)
    assumed, _, _ = await turn(q, context=context, language="fr")
    assert "deux relevés récents et autorisés" in assumed and "trente-cinq degrés" not in assumed
    temperature(hass, TEMP, 17)
    entity_registry.async_get(hass).async_update_entity(TEMP, area_id=bedroom.id)
    answer, _, _ = await turn(q, context=context, language="fr")
    assert "deux relevés récents et autorisés" in answer and "dix-sept degrés" not in answer
    rt.speech.guest_mode = True
    answer, _, _ = await turn(q, context=Context(user_id=hass_admin_user.id), language="fr")
    assert "privée" in answer and "vingt degrés" not in answer
    provider.assert_not_awaited()


async def test_native_count_cannot_read_a_private_room_or_reuse_another_device(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    _, bedroom = configure(hass, rt)
    rt.options.update(native_household_questions=True, unified_evidence=True)
    context = Context(user_id=hass_admin_user.id)
    question = "How many times did the back door open today?"
    register(hass, bedroom, METER, "binary_sensor")
    contact(hass, "on")
    _, _, cid = await turn(question, context=context)
    assert cid
    answer, _, _ = await turn("And yesterday?", context=context, cid=cid, device="other_device")
    assert "private" in answer
    rt.lists["rooms"].upsert({"name": "Private room", "areas": [bedroom.id], "private": True})
    answer, _, _ = await turn(question, context=context)
    assert "authorised contact" in answer
    provider.assert_not_awaited()


@pytest.mark.parametrize(("lang", "name", "question", "expected"), [
    ("en", "Back door", "Compare opening and closing reports for the back door today and yesterday",
     "1 more opening and 1 fewer closing"),
    ("fr", "Porte arrière", "Compare les ouvertures et fermetures de la porte arrière aujourd'hui et hier",
     "une ouverture de plus et une fermeture de moins"),
])
async def test_native_comparison_explains_both_transitions(hass, assist, hass_admin_user, lang, name, question, expected):
    turn, provider, _, _, _, rt = assist
    rt.options.update(native_household_questions=True, unified_evidence=True)
    contact(hass, "on", friendly_name=name)

    def counts(openings, closings):
        return {"sources": {"recorder": {"counts": {"opened": openings, "closed": closings},
                                        "coverage": {"limitations": []}, "available": True}}}

    history = AsyncMock(side_effect=[counts(3, 2), counts(2, 3)])
    with patch.object(native_evidence.scoped_history, "collect", history):
        reply, _, _ = await turn(question, context=Context(user_id=hass_admin_user.id), language=lang)
    assert expected in reply
    assert history.await_count == 2
    provider.assert_not_awaited()


@pytest.fixture(autouse=True)
def older_routes_alone(monkeypatch):
    """These cover the older exact lookups with "Counts and times from the records" switched off."""
    monkeypatch.setattr("custom_components.sentient.household_facts.DEFAULT", False)


async def test_native_explicit_outdoor_temperature_comparison_still_available(hass, assist, hass_admin_user):
    from homeassistant.helpers import area_registry
    from custom_components.sentient.const import CONF_OUTDOOR_AREAS

    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    areas = area_registry.async_get(hass)
    patio = areas.async_get_or_create("Side patio")
    outside_sensor = "sensor.side_patio_temperature"
    register(hass, patio, outside_sensor, "sensor")
    temperature(hass, outside_sensor, 4)
    areas.async_update(patio.id, temperature_entity_id=outside_sensor)
    rt.options.update(native_household_questions=True, unified_evidence=True)
    rt.options[CONF_OUTDOOR_AREAS] = [patio.id]
    temperature(hass, TEMP, 17)
    answer, _, _ = await turn("Compare the temperature in the living room and the side patio",
                              context=Context(user_id=hass_admin_user.id))
    assert "Living room" in answer and "Side patio" in answer
    assert "17.0°C" in answer and "4.0°C" in answer and "13.0°C" in answer
    provider.assert_not_awaited()
