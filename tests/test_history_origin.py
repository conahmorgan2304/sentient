"""Defensive origin policy through Assist and the unified evidence API."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import Context
from homeassistant.helpers import area_registry, device_registry, entity_registry, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import door_history, room_heating_history as heating, scoped_history
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import current_request
from custom_components.sentient.llm_api import UnifiedEvidenceTool
from tests.test_door_history import COUNT, contact
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_room_heating_history import QUESTION as HEAT, LIVING, TEMP, configure, morning, temperature, thermostat
from tests.test_scoped_history import QUESTION as SCOPED, CAMERA_QUESTION


@pytest.fixture
async def registered_speaker(hass, assist):
    """Synthetic HA registry records with device and satellite in a known area."""
    entry, = hass.config_entries.async_loaded_entries(DOMAIN)
    area = area_registry.async_get(hass).async_create("Study")
    device = device_registry.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "history-speaker")}, name="Study speaker",
    )
    device_registry.async_get(hass).async_update_device(device.id, area_id=area.id)
    satellite = entity_registry.async_get(hass).async_get_or_create(
        "assist_satellite", "test", "study-speaker", device_id=device.id, suggested_object_id="study",
    )
    hass.states.async_set(satellite.entity_id, "idle", {"friendly_name": "Study speaker"})
    return device.id, satellite.entity_id, area.id


def enabled(rt):
    rt.options.update(instant_answers=True, unified_evidence=True, room_heating_history=True)


ROUTES = [
    (COUNT, door_history, "read_contact_history"),
    (SCOPED, scoped_history, "_recorder_rows"),
    (CAMERA_QUESTION, scoped_history, "_detections"),
    (HEAT, heating, "_read"),
]


@pytest.mark.parametrize("question,module,source", ROUTES)
@pytest.mark.parametrize("origin", ["registered", "device_only", "satellite_only", "unregistered", "none"])
async def test_history_needs_signed_in_user_not_speaker_metadata(hass, assist, registered_speaker, question, module, source, origin):
    turn, provider, actions, _, _, rt = assist
    enabled(rt)
    configure(hass, rt)
    contact(hass, "off")
    device, satellite, _ = registered_speaker
    place = {
        "registered": (device, satellite),
        "device_only": (device, None),
        "satellite_only": (None, satellite),
        "unregistered": ("test_speaker", None),
        "none": (None, None),
    }[origin]
    with patch.object(module, source) as read:
        said, listen, _ = await turn(question, context=Context(), device=place[0], satellite=place[1])
        assert said == door_history.SIGNED_OUT and not listen
        read.assert_not_called()
    assert not actions
    provider.assert_not_awaited()


@pytest.mark.parametrize("question", [COUNT, SCOPED, HEAT])
async def test_signed_in_registered_speaker_preserves_local_recorder_answer(
    hass, assist, registered_speaker, recorder_mock, freezer, hass_admin_user, question,
):
    turn, provider, actions, _, _, rt = assist
    enabled(rt)
    configure(hass, rt)
    start = morning(freezer)
    contact(hass, "off")
    thermostat(hass, LIVING, 16, 20, "idle")
    temperature(hass, TEMP, 16)
    freezer.move_to(start + timedelta(minutes=1))
    contact(hass, "on")
    thermostat(hass, LIVING, 16, 20, "heating")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=2))
    device, satellite, _ = registered_speaker
    said, listen, _ = await turn(question, context=Context(user_id=hass_admin_user.id),
                                 device=device, satellite=satellite)
    if question == COUNT:
        assert "1 verified opening" in said
    elif question == SCOPED:
        assert "contact opened" in said
    else:
        assert "reported heating action" in said and "16.0°C" in said
    assert not listen and not actions
    provider.assert_not_awaited()


@pytest.mark.parametrize("question,module,source", ROUTES)
@pytest.mark.parametrize("restriction", ["guest", "private_satellite", "unmatched_voice"])
async def test_signed_in_history_respects_voice_privacy(hass, assist, registered_speaker, hass_admin_user,
                                                       question, module, source, restriction):
    turn, provider, actions, _, _, rt = assist
    enabled(rt)
    configure(hass, rt)
    contact(hass, "off")
    _, satellite, area = registered_speaker
    if restriction == "guest":
        rt.speech.guest_mode = True
    elif restriction == "private_satellite":
        rt.profiles.for_area = lambda area_id: {"private": True} if area_id == area else None
    else:
        rt.options.update(voice_id=True, voice_id_unknown=True)
    # A satellite-only private-room origin must be honoured even for an account.
    with patch.object(module, source) as read:
        said, listen, _ = await turn(question, context=Context(user_id=hass_admin_user.id),
                                     device=None, satellite=satellite)
        assert "private" in said.lower() and not listen
        read.assert_not_called()
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("scoped", [True, False])
@pytest.mark.parametrize("account", ["signed_out", "inactive", "active"])
async def test_unified_tool_requires_active_user(hass, assist, registered_speaker, hass_admin_user, scoped, account):
    _, _, _, _, _, rt = assist
    enabled(rt)
    contact(hass, "off")
    device, _, _ = registered_speaker
    if account == "inactive":
        hass_admin_user.is_active = False
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id if account != "signed_out" else None),
                         language="en", assistant="conversation", device_id=device)
    token = current_request.set(SCOPED)
    try:
        with (patch.object(scoped_history, "_recorder_rows", new_callable=AsyncMock, return_value=(None, None, None)) as recorder,
              patch("custom_components.sentient.llm_api.TimelineTool.async_call", new_callable=AsyncMock, return_value={}) as timeline):
            result = await UnifiedEvidenceTool().async_call(hass, llm.ToolInput("sentient_evidence", {"scoped": scoped}), ctx)
            data = getattr(result, "data", result)
            if account == "active":
                assert "error" not in data
                assert recorder.await_count == int(scoped)
                assert timeline.await_count == int(not scoped)
            else:
                assert "error" in data and "sources" not in data
                if account == "signed_out":
                    assert data == {"error": door_history.SIGNED_OUT}
                recorder.assert_not_awaited()
                timeline.assert_not_awaited()
    finally:
        current_request.reset(token)


@pytest.mark.parametrize("change", ["account", "permissions", "guest", "option"])
async def test_generic_evidence_rechecks_account_and_privacy_before_delivery(hass, assist, hass_admin_user, change):
    _, _, _, _, _, rt = assist
    enabled(rt)
    rt.options["house_ledger"] = True
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id),
                         language="en", assistant="conversation", device_id=None)

    async def timeline(*args, **kwargs):
        if change == "account":
            hass_admin_user.is_active = False
        elif change == "permissions":
            hass_admin_user.groups = []
        elif change == "guest":
            rt.speech.guest_mode = True
        else:
            rt.options["unified_evidence"] = False
        return {"events": [{"what": "synthetic observation"}]}

    with (patch("custom_components.sentient.llm_api.TimelineTool.async_call", side_effect=timeline),
          patch("custom_components.sentient.llm_api.HistoryTool.async_call", new_callable=AsyncMock) as ledger,
          patch.object(rt.brain, "on", return_value=True)):
        result = await UnifiedEvidenceTool().async_call(hass, llm.ToolInput("sentient_evidence", {}), ctx)
        ledger.assert_not_awaited()
    data = getattr(result, "data", result)
    assert "error" in data and "sources" not in data


@pytest.mark.parametrize("question,module,source", [ROUTES[0], ROUTES[1], ROUTES[3]])
@pytest.mark.parametrize("change", ["account", "private_satellite"])
async def test_signed_in_history_revalidates_origin_privacy_and_read_access_after_read(
    hass, assist, registered_speaker, recorder_mock, freezer, hass_admin_user, question, module, source, change,
):
    turn, provider, actions, _, _, rt = assist
    enabled(rt)
    configure(hass, rt)
    start = morning(freezer)
    contact(hass, "off")
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=2))
    _, satellite, area = registered_speaker

    async def read(*args, **kwargs):
        if change == "account":
            hass_admin_user.is_active = False
        else:
            rt.profiles.for_area = lambda area_id: {"private": True} if area_id == area else None
        return (None, None, None) if module is scoped_history else None

    with patch.object(module, source, side_effect=read) as query:
        said, listen, _ = await turn(question, context=Context(user_id=hass_admin_user.id),
                                     device=None, satellite=satellite)
        assert query.await_count >= 1
    expected = module.PRIVATE if change == "private_satellite" else (
        module.NO_ACCESS if module is door_history else module.ACCESS
    )
    assert said == expected and not listen and not actions
    provider.assert_not_awaited()


async def test_private_satellite_area_is_retained_for_the_generic_assist_tool(
    hass, assist, registered_speaker, hass_admin_user,
):
    from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS

    turn, provider, actions, _, _, rt = assist
    enabled(rt)
    _, satellite, area = registered_speaker
    rt.profiles.for_area = lambda area_id: {"private": True} if area_id == area else None
    # A broader question uses the ordinary model tool route, rather than the
    # exact timed history path. The same room policy still applies.
    with patch("custom_components.sentient.llm_api.TimelineTool.async_call", new_callable=AsyncMock) as read:
        _, _, cid = await turn("What happened today?", [llm.ToolInput("sentient_evidence", {"hours": 1})],
                              "I can't share history for this request.", context=Context(user_id=hass_admin_user.id),
                              device=None, satellite=satellite)
        read.assert_not_awaited()
    assert provider.await_count == 2 and not actions
    results = [row.tool_result for row in hass.data[DATA_CHAT_LOGS][cid].content
               if getattr(row, "role", "") == "tool_result" and row.tool_name == "sentient_evidence"]
    assert results == [{"error": "Household evidence is private for this request"}]


# --- Opt-in: history answers from the house's own voice speakers (1.60.0) --------------------------------

def from_speakers(rt):
    enabled(rt)
    rt.options["history_from_speakers"] = True


@pytest.mark.parametrize("question", [COUNT, SCOPED, HEAT])
@pytest.mark.parametrize("origin", ["registered", "device_only", "satellite_only"])
async def test_opted_in_speaker_answers_history_without_an_account(
    hass, assist, registered_speaker, recorder_mock, freezer, question, origin,
):
    turn, provider, actions, _, _, rt = assist
    from_speakers(rt)
    configure(hass, rt)
    start = morning(freezer)
    contact(hass, "off")
    thermostat(hass, LIVING, 16, 20, "idle")
    temperature(hass, TEMP, 16)
    freezer.move_to(start + timedelta(minutes=1))
    contact(hass, "on")
    thermostat(hass, LIVING, 16, 20, "heating")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=2))
    device, satellite, _ = registered_speaker
    place = {"registered": (device, satellite), "device_only": (device, None), "satellite_only": (None, satellite)}[origin]
    said, listen, _ = await turn(question, context=Context(), device=place[0], satellite=place[1])
    if question == COUNT:
        assert "1 verified opening" in said
    elif question == SCOPED:
        assert "contact opened" in said
    else:
        assert "reported heating action" in said and "16.0°C" in said
    assert not listen and not actions
    provider.assert_not_awaited()


@pytest.mark.parametrize("question,module,source", ROUTES)
async def test_opted_in_history_still_refuses_requests_with_no_account_and_no_speaker(
    hass, assist, question, module, source,
):
    turn, provider, actions, _, _, rt = assist
    from_speakers(rt)
    configure(hass, rt)
    contact(hass, "off")
    with patch.object(module, source) as read:
        said, listen, _ = await turn(question, context=Context(), device=None, satellite=None)
        assert said == door_history.SIGNED_OUT and not listen
        read.assert_not_called()
    assert not actions
    provider.assert_not_awaited()


@pytest.mark.parametrize("question,module,source", ROUTES)
@pytest.mark.parametrize("restriction", ["guest", "private_satellite", "unmatched_voice"])
async def test_opted_in_speaker_history_respects_voice_privacy(
    hass, assist, registered_speaker, question, module, source, restriction,
):
    turn, provider, actions, _, _, rt = assist
    from_speakers(rt)
    configure(hass, rt)
    contact(hass, "off")
    _, satellite, area = registered_speaker
    if restriction == "guest":
        rt.speech.guest_mode = True
    elif restriction == "private_satellite":
        rt.profiles.for_area = lambda area_id: {"private": True} if area_id == area else None
    else:
        rt.options.update(voice_id=True, voice_id_unknown=True)
    with patch.object(module, source) as read:
        said, listen, _ = await turn(question, context=Context(), device=None, satellite=satellite)
        assert "private" in said.lower() and not listen
        read.assert_not_called()
    provider.assert_not_awaited()
    assert not actions


async def test_history_origin_is_off_unless_the_setting_is_on(hass, registered_speaker):
    ctx = Context()
    device, satellite, _ = registered_speaker
    on = {"history_from_speakers": True}
    assert not door_history.history_origin({}, ctx, device, satellite, hass=hass)
    assert door_history.history_origin(on, ctx, device, None, hass=hass)
    assert door_history.history_origin(on, ctx, None, satellite, hass=hass)
    assert not door_history.history_origin(on, ctx, None, None, hass=hass)
    assert door_history.history_origin({}, Context(user_id="someone"), hass=hass)

@pytest.mark.parametrize("speaker_option", [False, True])
@pytest.mark.parametrize("has_speaker", [False, True])
async def test_unified_tool_accepts_an_opted_in_speaker_only(hass, assist, registered_speaker, speaker_option, has_speaker):
    _, _, _, _, _, rt = assist
    enabled(rt)
    rt.options["history_from_speakers"] = speaker_option
    contact(hass, "off")
    device, _, _ = registered_speaker
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation",
                         device_id=device if has_speaker else None)
    token = current_request.set(SCOPED)
    try:
        with (patch.object(scoped_history, "_recorder_rows", new_callable=AsyncMock, return_value=(None, None, None)) as recorder,
              patch("custom_components.sentient.llm_api.TimelineTool.async_call", new_callable=AsyncMock, return_value={}) as timeline):
            result = await UnifiedEvidenceTool().async_call(hass, llm.ToolInput("sentient_evidence", {"scoped": False}), ctx)
            data = getattr(result, "data", result)
            if speaker_option and has_speaker:
                assert "error" not in data and timeline.await_count == 1
            else:
                assert data == {"error": door_history.SIGNED_OUT}
                timeline.assert_not_awaited()
            recorder.assert_not_awaited()
    finally:
        current_request.reset(token)


@pytest.fixture(autouse=True)
def older_routes_alone(monkeypatch):
    """These cover the older exact lookups with "Counts and times from the records" switched off."""
    monkeypatch.setattr("custom_components.sentient.household_facts.DEFAULT", False)


async def test_scoped_lookup_for_a_question_it_does_not_fit_uses_the_ordinary_one(hass, assist, registered_speaker, hass_admin_user):
    """27 Dec self-test: the AI set scoped for "Has anyone been seen on the doorbell camera…?" and only got an error."""
    _, _, _, _, _, rt = assist
    enabled(rt)
    device, _, _ = registered_speaker
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id), language="en",
                         assistant="conversation", device_id=device)
    token = current_request.set("Has anyone been seen on the doorbell camera in the last two hours?")
    try:
        with patch("custom_components.sentient.llm_api.TimelineTool.async_call", new_callable=AsyncMock, return_value={}) as timeline:
            result = await UnifiedEvidenceTool().async_call(hass, llm.ToolInput("sentient_evidence", {"scoped": True}), ctx)
            data = getattr(result, "data", result)
            assert "error" not in data and data["sources"]["timeline"]["available"]
            timeline.assert_awaited_once()
            ctx.context = Context()  # nobody signed in: still refused
            result = await UnifiedEvidenceTool().async_call(hass, llm.ToolInput("sentient_evidence", {"scoped": True}), ctx)
            assert getattr(result, "data", result) == {"error": door_history.SIGNED_OUT}
    finally:
        current_request.reset(token)
