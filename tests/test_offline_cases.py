"""One long investigation: why does this device keep going offline? Real recorder rows, days of them, and restarts."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient.focus import Focus, current_request
from custom_components.sentient.llm_api import IdeasTool
from custom_components.sentient.offline_cases import FindFaultTool, explain, gaps
from tests.test_personal_assistance import call, setup_entry

HOUR, DAY = 3600, 86400


def drop(start, **found):
    return {"start": start, "end": start + 600, **found}


def many(count=5, every=7 * HOUR, **found):
    return [drop(i * every, **found) for i in range(count)]


@pytest.mark.parametrize(("drops", "cause"), [
    (many(whole_house=True, together=6), "house"), (many(together=6, others=10), "integration"),
    (many(plug="Desk plug"), "plug"), (many(battery=8.0), "battery"), (many(signal=[20.0, "lqi"]), "signal"),
    (many(every=DAY), "schedule"), (many(), None), (many(count=2, battery=5.0), None),
    (many(count=3) + many(count=2, battery=5.0), None),  # not enough of them to blame it
    (many(restart=True), "restart"), (many(restart=True) + many(battery=5.0), "battery"),
    ([], None),
])
def test_a_cause_needs_most_of_the_drop_outs(drops, cause):
    assert explain(drops, dt_util.UTC)["cause"] == cause


def test_drop_outs_are_read_from_the_rows():
    rows = [(0, "on"), (100, "unavailable"), (105, "on"), (200, "unavailable"), (900, "on"), (920, "unavailable"), (1500, "off"),
            (2000, "unknown"), (2100, "unavailable")]
    assert gaps(rows, 2500) == [(200, 1500), (2100, 2500)]  # a five-second blip isn't one; back for 20 seconds is still away


@pytest.mark.parametrize("text", ["Find out why the porch sensor keeps going offline", "why does the hall lamp keep dropping off?",
                                  "Keep an eye on the kettle, it keeps disconnecting", "I've changed the battery in the porch sensor"])
def test_the_question_is_given_the_tool(text):
    assert "sentient_find_fault" in Focus().tools_for(text, None, {"sentient_find_fault", "sentient_devices"})


@pytest.fixture
async def house(recorder_mock, hass, hass_admin_user, freezer):
    """A sensor on a hub with three others, a lamp on another integration, and a smart plug."""
    # Recorder has already started in its fixture; moving the frozen clock backwards
    # used to make the test's evidence predate the actual Recorder run.
    freezer.tick(timedelta(minutes=20))
    hub, other = MockConfigEntry(domain="hub", title="Hub"), MockConfigEntry(domain="wifi", title="Wi-Fi things")
    for entry in (hub, other):
        entry.add_to_hass(hass)
    ids = {}
    for name, entry in (("porch", hub), ("hall", hub), ("loft", hub), ("shed", hub), ("lamp", other)):
        device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(entry.domain, name)}, name=name.title())
        for domain, suffix, options in (("light", "", {}), *((("sensor", " battery", {"original_device_class": "battery"}),) if name == "porch" else ())):
            made = er.async_get(hass).async_get_or_create(domain, entry.domain, name + suffix, config_entry=entry, device_id=device.id,
                                                          suggested_object_id=(name + suffix).replace(" ", "_"), **options)
            ids[name + suffix] = made.entity_id
    ids["plug"] = "switch.plug"

    async def put(name, state, **attrs):
        hass.states.async_set(ids[name], state, {"friendly_name": name.title(), **attrs})

    for name in ids:
        await put(name, "80" if "battery" in name else "on")
    entry = await setup_entry(hass)
    said = []

    class House:
        rt = entry.runtime_data

        @staticmethod
        async def on(hours):
            freezer.tick(timedelta(hours=hours))

        @staticmethod
        async def away(*names, minutes=20, before=()):
            for name, state in before:
                await put(name, state)
            freezer.tick(timedelta(seconds=20))
            for name in names:
                await put(name, "unavailable")
            freezer.tick(timedelta(minutes=minutes))
            for name, _ in before:
                await put(name, "on" if name == "plug" else "8")
            for name in names:
                await put(name, "on")
            freezer.tick(timedelta(seconds=5))
            await hass.async_block_till_done()

        @staticmethod
        async def look():
            await async_wait_recording_done(hass)
            await entry.runtime_data.offline_cases.async_look()

        @staticmethod
        async def restart():
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            House.rt = entry.runtime_data
            House.listen()

        @staticmethod
        def listen():
            async def speak(text, *_args, **_kw):
                said.append(text)
                return type("R", (), {"spoken": True, "reason": "spoken"})()

            entry.runtime_data.speech.async_say = AsyncMock(side_effect=speak)

        @staticmethod
        async def tool(tool=None, yes=False, admin=True, **args):
            await async_wait_recording_done(hass)
            token = current_request.set("yes" if yes else "please")
            try:
                return await call(hass, tool or FindFaultTool(), Context(user_id=hass_admin_user.id) if admin else Context(), **args)
            finally:
                current_request.reset(token)

    House.said = said
    House.hub = hub
    House.listen()
    with patch("custom_components.sentient.offline_cases._exposed", return_value=True):
        yield House
    await async_wait_recording_done(hass)


async def test_what_the_records_already_show_is_answered_straight_away(house):
    for _ in range(4):
        await house.on(7)
        await house.away("porch", before=[("porch battery", "8")])
    out = await house.tool(action="start", device="porch")
    assert "battery" in out["report"] and "4 times" in out["report"] and "8%" in out["report"]
    await house.look()
    assert not house.said  # told once


async def test_it_watches_through_three_restarts_and_reports_once(house):
    out = await house.tool(action="start", device="porch")
    assert "watching" in out and "report" not in out
    for i in range(4):
        await house.on(9)
        await house.away("porch", before=[("plug", "off")])
        if i < 3:
            await house.restart()
        await house.look()
    assert len(house.said) == 1 and "plug" in house.said[0].lower() and "Porch" in house.said[0]
    for _ in range(3):
        await house.on(30)
        await house.look()
    assert len(house.said) == 1
    assert any(house.said[0] in str(row) for row in house.rt.timeline.items)


async def test_with_no_pattern_it_says_it_doesnt_know(house):
    await house.tool(action="start", device="porch")
    for hours in (5, 13, 21, 30):
        await house.on(hours)
        await house.away("porch")
        await house.look()
    assert not house.said
    await house.on(24 * 5)
    await house.look()
    assert len(house.said) == 1 and "don't know" in house.said[0] and "4 times" in house.said[0]
    assert "battery" in house.said[0]  # and what it wasn't


async def test_never_offline_is_said_plainly(hass, house):
    await house.tool(action="start", device="porch")
    await house.on(24 * 7 + 1)
    hass.states.async_set("light.porch", "on", {"friendly_name": "Porch"})  # genuine end-of-week report
    await house.look()
    assert len(house.said) == 1 and "hasn't gone offline" in house.said[0]


async def test_the_hub_is_named_and_a_restart_waits_for_a_yes_then_is_checked_for_a_week(hass, house):
    for _ in range(4):
        await house.on(7)
        await house.away("porch", "hall", "loft", "shed")
    out = await house.tool(action="start", device="porch")
    assert "Hub" in out["report"]
    [idea] = house.rt.ideas.open
    assert "Hub" in idea["change"]
    with patch.object(hass.config_entries, "async_reload", AsyncMock(return_value=True)) as reload:
        await house.tool(IdeasTool(), action="yes", id=idea["id"])
        assert not reload.await_count
        assert (await house.tool(IdeasTool(), yes=True, action="yes", id=idea["id"], confirm=True))["changed"]
        reload.assert_awaited_once_with(house.hub.entry_id)
    await house.on(24 * 6)
    await house.restart()
    await house.look()
    assert not house.said
    await house.on(25)
    hass.states.async_set("light.porch", "on", {"friendly_name": "Porch"})  # genuine end-of-week report
    await house.look()
    assert len(house.said) == 1 and "week" in house.said[0] and "hasn't gone offline" in house.said[0]
    assert house.rt.ideas.done[-1]["outcome"] == "helped"


async def test_a_repair_by_hand_that_didnt_hold_is_said_once(house):
    for _ in range(4):
        await house.on(7)
        await house.away("porch", before=[("porch battery", "8")])
    await house.tool(action="start", device="porch")
    assert "week" in (await house.tool(action="fixed", device="porch"))["checking"]
    await house.on(10)
    await house.away("porch")
    await house.look()
    await house.on(24 * 8)
    await house.look()
    assert len(house.said) == 1 and "again" in house.said[0]


async def test_one_that_never_comes_back_after_a_repair_isnt_called_fixed(hass, house):
    await house.tool(action="start", device="porch")
    hass.states.async_set("light.porch", "unavailable", {"friendly_name": "Porch"})
    await house.on(1)
    await house.tool(action="fixed", device="porch")
    await house.on(1)
    await house.look()
    assert not house.said  # it may still be joining
    await house.on(3)
    await house.look()
    assert len(house.said) == 1 and "hasn't come back" in house.said[0]


async def test_drop_outs_while_home_assistant_starts_arent_blamed_on_the_device(house):
    begun = []
    for _ in range(4):
        await house.on(7)
        begun.append(dt_util.utcnow().timestamp())
        await house.away("porch", before=[("porch battery", "8")])
    with patch("custom_components.sentient.offline_cases._starts", return_value=begun):
        assert "restarting" in (await house.tool(action="start", device="porch"))["report"]


async def test_if_nobody_could_be_told_it_tries_again(house):
    await house.tool(action="start", device="porch")
    house.rt.speech.async_say = AsyncMock(return_value=type("R", (), {"spoken": False, "reason": "quiet hours"})())
    await house.on(24 * 7 + 1)
    await house.look()
    house.listen()
    await house.on(3)
    await house.look()
    await house.on(3)
    await house.look()
    assert len(house.said) == 1


async def test_only_one_device_that_may_be_talked_about(hass, house):
    assert "error" in await house.tool(action="start", device="submarine")
    house.rt.speech.guest_mode = True
    assert "error" in await house.tool(action="start", device="porch")
    house.rt.speech.guest_mode = False
    with patch("custom_components.sentient.offline_cases._exposed", return_value=False):
        assert "error" in await house.tool(action="start", device="porch")


async def test_stop_and_list(house):
    await house.tool(action="start", device="porch")
    assert (await house.tool(action="list"))["looking_into"][0]["device"] == "Porch"
    assert (await house.tool(action="stop", device="porch"))["stopped"]
    await house.on(24 * 8)
    await house.look()
    assert not house.said and not (await house.tool(action="list"))["looking_into"]


async def test_switched_off_it_stops_and_forgets(house):
    await house.tool(action="start", device="porch")
    house.rt.options["offline_cases"] = False
    house.rt.offline_cases.configure()
    assert not house.rt.offline_cases.cases
    assert "error" in await house.tool(action="start", device="porch")


async def test_the_voice_is_given_the_tool_until_its_switched_off(hass, house):
    from homeassistant.helpers import llm

    async def names():
        context = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
        return {t.name for t in (await llm.async_get_api(hass, "sentient", context)).tools}

    assert "sentient_find_fault" in await names()
    house.rt.options["offline_cases"] = False
    assert "sentient_find_fault" not in await names()


async def test_the_tool_uses_nothing_home_assistant_is_dropping(hass, house):
    """27 Dec: Home Assistant 2026.12 warned about how the device list was read."""
    from custom_components.sentient.offline_cases import Reader, entry_ids

    class Device:
        config_entry_id = "one"

        @property
        def config_entries(self):
            raise AssertionError("deprecated")

    assert entry_ids(Device()) == {"one"}
    assert FindFaultTool.acts  # it starts something, so the self-test and outside pages can't
    await house.tool(action="start", device="porch")
    siblings, others, *_ = Reader(hass, house.rt.offline_cases.cases[0]).around()
    assert len(siblings) == 3 and others == ["light.lamp"]


def test_unknown_time_cannot_extend_or_bridge_confirmed_outages():
    assert gaps([(0, "on"), (100, "unavailable"), (105, "unknown"), (1200, "on")], 1300) == []
    assert gaps([(0, "on"), (100, "unavailable"), (200, "unknown"), (210, "on"),
                 (220, "unavailable"), (300, "on")], 350) == [(100, 200), (220, 300)]


@pytest.mark.parametrize("history", [None, []])
async def test_missing_repair_history_is_neutral_not_success_or_failure(hass, house, history):
    for _ in range(4):
        await house.on(7)
        await house.away("porch", "hall", "loft", "shed")
    await house.tool(action="start", device="porch")
    [idea] = house.rt.ideas.open
    with patch.object(hass.config_entries, "async_reload", AsyncMock(return_value=True)):
        await house.tool(IdeasTool(), action="yes", id=idea["id"])
        assert (await house.tool(IdeasTool(), yes=True, action="yes", id=idea["id"], confirm=True))["changed"]
    hass.states.async_set("light.porch", "unknown", {"friendly_name": "Porch"})
    await house.on(24 * 7 + 1)
    with patch("custom_components.sentient.offline_cases.Reader.drops", AsyncMock(return_value=history)), \
         patch.object(house.rt.ideas.freedom, "good") as good, patch.object(house.rt.ideas.freedom, "bad") as bad:
        await house.look()
        await house.look()
        good.assert_not_called()
        bad.assert_not_called()
    case = house.rt.offline_cases.cases[0]
    assert case["state"] == "unverified"
    assert house.rt.ideas.done[-1]["outcome"] == "unverified"
    assert len(house.said) == 1 and "couldn't verify" in house.said[0]


@pytest.mark.parametrize("endpoint", ["unknown", "stale", "restored", "legacy", "replaced"])
async def test_real_recorder_cannot_confirm_unsupported_repair_end(hass, house, endpoint):
    await house.tool(action="start", device="porch")
    await house.tool(action="fixed", device="porch")
    case = house.rt.offline_cases.cases[0]
    if endpoint == "unknown":
        hass.states.async_set("light.porch", "unknown", {"friendly_name": "Porch"})
    elif endpoint == "legacy":
        case.pop("fixed_source")
    elif endpoint == "replaced":
        er.async_get(hass).async_update_entity("light.porch", new_unique_id="new_porch")
        await house.away("porch")  # not the source that was repaired
    await house.on(24 * 7 + 1)
    if endpoint in ("restored", "legacy", "replaced"):
        hass.states.async_set("light.porch", "on", {"friendly_name": "Porch", "restored": endpoint == "restored"})
    await house.look()
    assert case["state"] == "unverified"
    assert len(house.said) == 1 and "couldn't verify" in house.said[0]


async def test_confirmed_recurrence_is_preserved_even_with_other_unknown_coverage(hass, house):
    await house.tool(action="start", device="porch")
    await house.tool(action="fixed", device="porch")
    await house.on(3)
    hass.states.async_set("light.porch", "unknown", {"friendly_name": "Porch"})
    await house.on(3)
    await house.away("porch", minutes=20)
    await house.look()
    assert house.rt.offline_cases.cases[0]["state"] == "came_back"
    assert len(house.said) == 1 and "again" in house.said[0]


async def test_unknown_tail_cannot_turn_brief_blip_into_repair_failure(hass, house):
    await house.tool(action="start", device="porch")
    await house.tool(action="fixed", device="porch")
    await house.on(3)
    hass.states.async_set("light.porch", "unavailable", {"friendly_name": "Porch"})
    await house.on(5 / 3600)
    hass.states.async_set("light.porch", "unknown", {"friendly_name": "Porch"})
    await house.on(24 * 7)
    await house.look()
    assert house.rt.offline_cases.cases[0]["state"] == "unverified"
    assert len(house.said) == 1 and "couldn't verify" in house.said[0]


async def test_recorder_restart_inside_gap_cannot_prove_repair_failure(hass, house):
    await house.tool(action="start", device="porch")
    await house.tool(action="fixed", device="porch")
    await house.on(3)
    during = dt_util.utcnow().timestamp() + 600
    await house.away("porch", minutes=20)
    with patch("custom_components.sentient.offline_cases._starts", return_value=[during]):
        await house.look()
        assert not house.said
        await house.on(24 * 7)
        hass.states.async_set("light.porch", "on", {"friendly_name": "Porch"})
        await house.look()
    assert house.rt.offline_cases.cases[0]["state"] == "unverified"
    assert len(house.said) == 1 and "couldn't verify" in house.said[0]


async def test_retention_shorter_than_repair_window_is_unverified_even_with_live_end(hass, house):
    from homeassistant.components.recorder import get_instance

    await house.tool(action="start", device="porch")
    await house.tool(action="fixed", device="porch")
    recorder = get_instance(hass)
    await house.on(24 * 7 + 1)
    hass.states.async_set("light.porch", "on", {"friendly_name": "Porch"})
    with patch.object(recorder, "auto_purge", True), patch.object(recorder, "keep_days", 2):
        await house.look()
    assert house.rt.offline_cases.cases[0]["state"] == "unverified"
    assert len(house.said) == 1 and "couldn't verify" in house.said[0]


async def test_stopped_case_does_not_learn_from_inflight_history(house):
    await house.tool(action="start", device="porch")
    await house.tool(action="fixed", device="porch")
    case = house.rt.offline_cases.cases[0]
    await house.on(24 * 7 + 1)

    async def stopped(*_):
        house.rt.offline_cases.stop(case)
        return [{"start": dt_util.utcnow().timestamp() - 100, "end": dt_util.utcnow().timestamp()}]

    with patch("custom_components.sentient.offline_cases.Reader.drops", side_effect=stopped):
        await house.look()
    assert not house.rt.offline_cases.cases
    assert not house.said and case["report"] is None
