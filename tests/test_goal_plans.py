"""Goals Sentient works at itself: a thermostat in a made-up house, driven through hours of five-minute looks."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import thermal
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.goal_plans import affordable, in_hours, minutes
from custom_components.sentient.llm_api import HouseGoalTool

HEATER, LIGHT, OUTSIDE = "climate.main", "light.hall", "sensor.outside_temperature"
ROOM = thermal.Room(loss=0.03, gain=1.2, own_gain=0, steady=0, hours=300, error=0.3, nothing=0.9, checks=60)
OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.lounge"], "default_speaker": "assist_satellite.lounge",
           "quiet_start": "22:00:00", "quiet_end": "07:00:00", "voice_agent": "conversation.ai", "heating_entities": [HEATER],
           "house_model": True, "goal_plans": True, "heating_burn_kw": 10, "heating_energy_price_kwh": 0.10}


class House:
    """A thermostat and the air it measures. The test house's clock starts at 12:00 on a Wednesday."""

    def __init__(self, hass: HomeAssistant, freezer, temp: float = 18.0, target: float = 16.0, outside: float = 5.0) -> None:
        self.hass, self.freezer, self.temp, self.target, self.outside = hass, freezer, temp, target, outside
        self.asked: list[float] = []
        self.deaf = False
        hass.services.async_register("climate", "set_temperature", self._set)
        hass.services.async_register("light", "turn_on", self._light)
        hass.states.async_set(LIGHT, "off", {"friendly_name": "Hall light"})
        hass.states.async_set(OUTSIDE, str(outside), {"device_class": "temperature", "unit_of_measurement": "°C"})
        hass.states.async_set("assist_satellite.lounge", "idle", {"supported_features": 3})
        self.show()

    async def _set(self, call: ServiceCall) -> None:
        self.asked.append(call.data["temperature"])
        if not self.deaf:
            self.target = call.data["temperature"]
            self.show(call.context)

    async def _light(self, call: ServiceCall) -> None:
        self.hass.states.async_set(LIGHT, "on", {"friendly_name": "Hall light"}, context=call.context)

    def show(self, context=None) -> None:
        self.hass.states.async_set(HEATER, "heat", {"current_temperature": round(self.temp, 2), "temperature": self.target,
                                                    "min_temp": 5, "max_temp": 30, "hvac_modes": ["heat", "off"],
                                                    "friendly_name": "Heating"}, context=context)

    async def run(self, plans, hours: float) -> None:
        for _ in range(round(hours * 12)):
            on = 1.0 if self.temp < self.target else 0.0
            self.temp += ROOM.change(self.temp, self.outside, on) / 12
            self.freezer.tick(timedelta(minutes=5))
            self.show()
            await plans.async_look()
            await self.hass.async_block_till_done()


async def _setup(hass: HomeAssistant, freezer, house: dict | None = None, **options):
    await async_setup_component(hass, "homeassistant", {})
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    home = House(hass, freezer, **(house or {}))
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **options})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for entity in (HEATER, LIGHT):
        async_expose_entity(hass, "conversation", entity, True)
    rt = entry.runtime_data
    rt.house_model.zones = {HEATER: {"model": ROOM.dump(), "why": "learned"}}
    rt.speech.async_say = AsyncMock()
    return entry, home


def said(entry) -> list[str]:
    return [c.args[0] for c in entry.runtime_data.speech.async_say.await_args_list]


async def _start(entry, **asked):
    plans = entry.runtime_data.goal_plans
    goal, words = await plans.async_prepare({"title": "keep us warm", "kind": "comfort", **asked})
    assert goal, words
    plans.add(goal)
    await entry.runtime_data.goal_plans.hass.async_block_till_done()
    return goal, words


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("custom_components.sentient.plans.VERIFY_SECONDS", 0)


def test_the_sums() -> None:
    assert minutes("19:00") == 1140 and minutes("7") is None and minutes("25:00") is None and minutes(None) is None
    assert in_hours(420, 1320, 700) and not in_hours(420, 1320, 1330) and in_hours(1320, 420, 30)
    level, needs = affordable(ROOM, 18, lambda _h: 5, 20, 15, lambda _h: True, 10, 24)
    assert level == 20 and 4 < needs < 7
    lower, less = affordable(ROOM, 18, lambda _h: 5, 20, 15, lambda _h: True, 10, needs - 1)
    assert 15 < lower < 20 and less <= needs - 1
    assert affordable(ROOM, 18, lambda _h: 5, 20, 15, lambda _h: True, 10, 0)[0] == 15


async def test_warm_all_day_then_handed_back(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    plans = entry.runtime_data.goal_plans
    _, words = await _start(entry, temperature=20)
    assert words == "I'll keep the heating at 20° from 07:00 to 22:00 for 7 days."
    assert home.asked == [20] and plans.holding(HEATER)
    await home.run(plans, 9)
    assert home.temp == pytest.approx(20, abs=0.2) and home.asked == [20]  # set once, checked, left alone
    await home.run(plans, 1.5)  # past 22:00
    assert home.asked == [20, 16] and not plans.holding(HEATER)  # back to what it was
    await home.run(plans, 9)
    assert home.asked == [20, 16, 20]  # and up again at 07:00


async def test_a_money_limit_is_kept_and_said_once_a_day(hass: HomeAssistant, freezer) -> None:
    hass.config.currency = "GBP"
    entry, home = await _setup(hass, freezer)
    plans = entry.runtime_data.goal_plans
    goal, words = await _start(entry, temperature=21, max_cost=4)  # £1 an hour: four hours of heating
    assert "stay under £4.00 a day" in words and "that limit allows about" in words
    await home.run(plans, 11.8)
    assert plans.today["hours_on"] <= 4.1
    assert home.asked[0] < 21 and home.temp > 16.5  # turned down in good time, not run flat out and then cut off
    lines = said(entry)
    assert len(lines) == 1 and lines[0].startswith("To stay under £4.00 today I've set the heating to")
    await home.run(plans, 1)
    assert goal["days"][0]["hours_on"] <= 4.1
    assert "days with incomplete readings left out" in plans.progress(goal)  # this house started at noon
    assert "within the limit" not in plans.progress(goal)
    await home.run(plans, 24)
    assert goal["days"][1]["hours_on"] > 4.08  # even the night minimum costs heat
    assert "estimated within the limit on 0 of 1 days" in plans.progress(goal)


async def test_a_limit_is_refused_when_the_cost_isnt_known(hass: HomeAssistant, freezer) -> None:
    entry, _home = await _setup(hass, freezer, heating_burn_kw=0)
    plans = entry.runtime_data.goal_plans
    goal, why = await plans.async_prepare({"kind": "comfort", "title": "warm", "temperature": 20, "max_cost": 4})
    assert goal is None and "isn't known" in why and "hours of heating" in why
    goal, words = await plans.async_prepare({"kind": "comfort", "title": "warm", "temperature": 20, "max_hours": 6})
    assert goal and "under 6 hours of heating a day" in words
    entry.runtime_data.house_model.zones = {}
    goal, why = await plans.async_prepare({"kind": "comfort", "title": "warm", "temperature": 20, "max_hours": 6})
    assert goal is None and "learned" in why


async def test_a_person_wins(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    plans = entry.runtime_data.goal_plans
    await _start(entry, temperature=20)
    await home.run(plans, 1)
    home.target = 17
    home.show()
    await home.run(plans, 2.5)
    assert home.asked == [20] and home.target == 17 and not plans.holding(HEATER)
    assert "after a change by hand" in plans.listing()[0]["progress"]
    await home.run(plans, 1)
    assert home.asked == [20, 20]  # three hours on, the goal takes it up again
    home.target = 23
    home.show()
    assert (await plans.async_end("warm"))["title"] == "keep us warm"
    assert home.asked == [20, 20] and home.target == 23  # stopping doesn't undo what a person set


async def test_a_thermostat_that_doesnt_listen(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    home.deaf = True
    plans = entry.runtime_data.goal_plans
    await _start(entry, temperature=20)
    await home.run(plans, 0.9)
    assert home.asked == [20, 20, 20]  # three tries, then an hour's rest
    assert any("didn't take 20°" in i["text"] for i in entry.runtime_data.timeline.items)


async def test_ready_by_a_time(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    plans = entry.runtime_data.goal_plans
    _, words = await _start(entry, kind="ready", title="ready for guests", temperature=20, by="19:00",
                            steps=[{"action": "light.turn_on", "target": "Hall light"}])
    assert words.startswith("I'll have the heating at 20° by 19:00 and keep it there for 3 hours, starting at about 14:")
    assert words.endswith("turn on the hall light at 19:00.")
    await home.run(plans, 2)
    assert home.asked == []  # 14:00: too early
    await home.run(plans, 4.9)
    assert home.asked == [20] and home.temp > 19.4 and hass.states.get(LIGHT).state == "off"
    await home.run(plans, 0.2)
    assert hass.states.get(LIGHT).state == "on"
    [line] = said(entry)
    assert line.startswith("The house is ready: the heating says ") and "hall light" in line
    await home.run(plans, 3)
    assert plans.goals == [] and home.asked == [20, 16]


async def test_not_ready_is_said_plainly(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer, {"temp": 14.0})
    plans = entry.runtime_data.goal_plans
    _, words = await _start(entry, kind="ready", title="ready", temperature=21, by="13:00")
    assert "may not get there in time" in words and home.asked == [21]
    await home.run(plans, 1.1)
    assert said(entry)[0].endswith("not 21° yet.")


async def test_a_restart_carries_on_and_a_missed_time_isnt_done_late(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    await _start(entry, kind="ready", title="ready", by="14:00", steps=[{"action": "light.turn_on", "target": "Hall light"}])
    await _start(entry, temperature=20)
    await entry.runtime_data.goal_plans._store.async_save({"goals": entry.runtime_data.goal_plans.goals,
                                                           "control": entry.runtime_data.goal_plans.control, "today": {}, "paused": None})
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(hours=3))
    home.show()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    plans = entry.runtime_data.goal_plans
    entry.runtime_data.speech.async_say = AsyncMock()
    await plans.async_look()
    assert hass.states.get(LIGHT).state == "off" and "wasn't running" in said(entry)[0]
    assert plans.holding(HEATER) and home.asked == [20]


async def test_switched_off_hands_the_heating_back(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    plans = entry.runtime_data.goal_plans
    await _start(entry, temperature=20)
    hass.config_entries.async_update_entry(entry, options={**entry.data, "goal_plans": False})
    await hass.async_block_till_done()
    assert home.asked == [20, 16] and plans.goals == [] and not plans.holding(HEATER)


async def test_the_schedule_waits_and_gets_it_back(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer, heating_schedule=True)
    rt = entry.runtime_data
    rt.heat_prog.items.items["p"] = {"id": "p", "name": "Days", "enabled": True, "heaters": [HEATER],
                                    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                                    "periods": [{"on": "06:00", "off": "23:00", "temp": 18}]}
    await _start(entry, temperature=20)
    assert rt.heat_prog.held(HEATER, dt_util.utcnow())
    assert rt.heat_prog.reconcile(dt_util.now()) == []
    await rt.goal_plans.async_end("keep us warm")
    assert home.asked == [20, 18] and not rt.goal_plans.holding(HEATER)  # to the schedule, not to what it was


@pytest.mark.parametrize(("why", "options"), [("never", {"never_entities": [HEATER]}), ("ask", {}), ("hidden", {}), ("two", {"heating_entities": [HEATER, "climate.other"]})])
async def test_heating_it_may_not_touch(hass: HomeAssistant, freezer, why, options) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    entry, home = await _setup(hass, freezer, **options)
    if why == "hidden":
        async_expose_entity(hass, "conversation", HEATER, False)
    with patch("custom_components.sentient.ask_label.asks_first", return_value=why == "ask"):
        goal, reason = await entry.runtime_data.goal_plans.async_prepare({"kind": "comfort", "title": "warm", "temperature": 20})
    assert goal is None and reason and home.asked == []


async def _call(hass: HomeAssistant, **args):
    tool = HouseGoalTool()
    return await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=tool.parameters(args)),
                                 llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None))


async def test_nothing_starts_without_a_yes(hass: HomeAssistant, freezer) -> None:
    entry, home = await _setup(hass, freezer)
    asked = {"action": "start", "kind": "comfort", "title": "Warm week", "temperature": 20}
    session = type("Session", (), {"id": "s", "turn": 1})()
    with patch("custom_components.sentient.readback.current", return_value=session):
        out = await _call(hass, **asked)
        assert out["read_back"].endswith("Shall I?") and entry.runtime_data.goal_plans.goals == []
        assert "Wait for them" in (await _call(hass, **asked, confirmed=True))["error"]  # its own yes doesn't count
        session.turn = 2
        assert "details changed" in (await _call(hass, **{**asked, "temperature": 23}, confirmed=True))["error"]
        assert (await _call(hass, **asked, confirmed=True))["goal"] == "Warm week"
    await hass.async_block_till_done()
    assert home.asked == [20]
    assert (await _call(hass, action="list"))["goals"][0]["title"] == "Warm week"
    assert "Warm week" in entry.runtime_data.goal_plans.prompt_line()
    assert (await _call(hass, action="stop", title="warm week"))["stopped"] == "Warm week"
    assert home.asked == [20, 16]


async def test_limit_does_not_claim_an_unconfirmed_change(hass, freezer):
    entry, home = await _setup(hass, freezer)
    home.deaf = True
    goal, words = await _start(entry, temperature=21, max_cost=4)
    assert home.asked and not any("I've set" in text or "I've turned" in text for text in said(entry))
    assert "estimate" in words and goal.get("lowered") is None


async def test_a_missing_price_does_not_remove_a_limit_or_an_offline_thermostat_get_a_command(hass, freezer, monkeypatch):
    entry, home = await _setup(hass, freezer)
    rt = entry.runtime_data
    goal, _ = await _start(entry, temperature=21, max_cost=4)
    sent = list(home.asked)
    assert sent and sent[0] < 21
    monkeypatch.setattr(rt.house_model, "heating_cost_an_hour", lambda _: (None, "unknown"))
    freezer.tick(timedelta(hours=2))
    await rt.goal_plans.async_look()
    assert home.asked == sent and "no longer known" in rt.goal_plans.progress(goal)
    hass.states.async_set(HEATER, "unavailable")
    rt.goal_plans.control.clear()
    goal["max_cost"] = None
    await rt.goal_plans.async_look()
    assert home.asked == sent and "incomplete" in rt.goal_plans.progress(goal)
