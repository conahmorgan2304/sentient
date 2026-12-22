"""Rooms at a glance: each area's temperature, lights, openings, movement and media."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.glance import rooms, summary


def _put(hass, eid, state, attrs, area):
    reg = er.async_get(hass)
    domain, obj = eid.split(".")
    reg.async_get_or_create(domain, "test", obj, suggested_object_id=obj)
    reg.async_update_entity(eid, area_id=area)
    hass.states.async_set(eid, state, attrs)


async def _house(hass):
    areas = ar.async_get(hass)
    lounge = areas.async_create("Lounge").id
    kitchen = areas.async_create("Kitchen").id
    areas.async_create("Loft")  # nothing in it: not shown
    _put(hass, "sensor.lounge_temp", "20.5", {"device_class": "temperature"}, lounge)
    _put(hass, "sensor.lounge_hum", "48", {"device_class": "humidity"}, lounge)
    _put(hass, "light.lamp", "on", {"friendly_name": "Lamp"}, lounge)
    _put(hass, "light.big", "off", {"friendly_name": "Big light"}, lounge)
    _put(hass, "binary_sensor.lounge_window", "on", {"device_class": "window", "friendly_name": "Lounge window"}, lounge)
    _put(hass, "binary_sensor.lounge_pir", "on", {"device_class": "motion"}, lounge)
    _put(hass, "media_player.tv", "playing", {"friendly_name": "TV", "media_title": "News"}, lounge)
    _put(hass, "sensor.kitchen_temp", "17", {"device_class": "temperature"}, kitchen)
    _put(hass, "binary_sensor.kitchen_pir", "off", {"device_class": "motion"}, kitchen)
    _put(hass, "sensor.kitchen_dead", "unavailable", {"device_class": "temperature"}, kitchen)
    return lounge, kitchen


async def test_rooms_and_summary(hass: HomeAssistant):
    lounge, kitchen = await _house(hass)
    rows = {r["name"]: r for r in rooms(hass, likely=lounge)}
    assert set(rows) == {"Lounge", "Kitchen"}
    lo = rows["Lounge"]
    assert lo["temp"] == 20.5 and lo["humidity"] == 48
    assert lo["lights"] == 2 and lo["lights_on"] == ["Lamp"]
    assert lo["open"] == ["Lounge window"] and lo["moving"] and lo["likely"]
    assert lo["playing"] == ["News (TV)"]
    ki = rows["Kitchen"]
    assert ki["temp"] == 17 and not ki["moving"] and ki["moved_mins"] == 0 and not ki["likely"]
    s = summary(list(rows.values()))
    assert s["warmest"] == {"room": "Lounge", "temp": 20.5} and s["coolest"]["room"] == "Kitchen"
    assert s["lights_on"] == [{"room": "Lounge", "area_id": lounge, "count": 1}]
    assert s["open"] == [{"room": "Lounge", "what": "Lounge window"}]


async def test_a_restart_isnt_movement(hass: HomeAssistant):
    """Every sensor's last change starts again at a restart: only movement that was seen to end counts."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    from custom_components.sentient.presence import ActivityTracker

    _, kitchen = await _house(hass)
    tracker = ActivityTracker(hass, {})
    await tracker.async_start()

    def row():
        return next(r for r in rooms(hass, ended=tracker.ended) if r["area_id"] == kitchen)

    pir = ("binary_sensor.kitchen_pir", {"device_class": "motion"})
    try:
        assert not row()["moving"] and row()["moved_mins"] is None
        for state in ("unavailable", "off"):  # it dropped out and came back
            hass.states.async_set(pir[0], state, pir[1])
            await hass.async_block_till_done()
        assert row()["moved_mins"] is None
        for state in ("on", "off"):
            hass.states.async_set(pir[0], state, pir[1])
            await hass.async_block_till_done()
        assert row()["moved_mins"] == 0
        tracker.ended[pir[0]] = dt_util.utcnow() - timedelta(minutes=95)  # still known after the short history has gone
        assert row()["moved_mins"] == 95
    finally:
        tracker.async_stop()


async def test_a_sensor_that_never_rests_isnt_movement(hass: HomeAssistant):
    lounge, _ = await _house(hass)
    lo = next(r for r in rooms(hass, restless={"binary_sensor.lounge_pir"}) if r["area_id"] == lounge)
    assert not lo["moving"]


async def test_through_the_page_and_switched_off(hass: HomeAssistant, hass_ws_client, hass_admin_user):
    await _house(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/glance"})
    out = (await ws.receive_json())["result"]
    assert out["on"] and {r["name"] for r in out["rooms"]} >= {"Lounge", "Kitchen"}
    entry.runtime_data.options = {**entry.runtime_data.options, "rooms_view": False}
    await ws.send_json({"id": 2, "type": "sentient/glance"})
    assert (await ws.receive_json())["result"] == {"on": False, "rooms": [], "summary": None}


def test_on_share_spots_a_sensor_that_never_rests():
    from datetime import timedelta

    from homeassistant.core import State
    from homeassistant.util import dt as dt_util

    from custom_components.sentient.heating import on_share

    t = dt_util.utcnow() - timedelta(hours=10)

    def at(h, s):
        st = State("binary_sensor.x", s)
        st.last_changed = t + timedelta(hours=h)
        return st
    end = t + timedelta(hours=10)
    assert on_share([at(0, "on"), at(9.5, "off"), at(9.6, "on")], end) > 0.9
    assert on_share([at(0, "off"), at(2, "on"), at(3, "off")], end) == 0.1
    assert on_share([], end) == 0.0


async def test_what_it_knows_on_the_mind_tab(hass: HomeAssistant, hass_ws_client, hass_admin_user):
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/inner"})
    knows = (await ws.receive_json())["result"]["knows"]
    assert any("bed" in k["text"] for k in knows)  # still learning when the house sleeps

    entry.runtime_data.speech.guest_mode = True
    for command, forbidden in (
        ("sentient/inner", {"knows", "thoughts"}),
        ("sentient/brain", {"situations", "situation_book", "beliefs", "voice", "by_themselves", "trust"}),
    ):
        await ws.send_json({"id": 10 if command.endswith("inner") else 11, "type": command})
        data = (await ws.receive_json())["result"]
        assert not forbidden.intersection(data)
        if command.endswith("brain"):
            assert "judged" in data["prediction"] and "surprises" not in data["prediction"]
    entry.runtime_data.speech.guest_mode = False
    entry.runtime_data.options = {**entry.runtime_data.options, "knowledge_card": False}
    await ws.send_json({"id": 12, "type": "sentient/inner"})
    assert "knows" not in (await ws.receive_json())["result"]


async def test_a_tablet_screen_isnt_a_light_left_on(hass: HomeAssistant):
    areas = ar.async_get(hass)
    hall = areas.async_create("Hall").id
    reg = er.async_get(hass)
    reg.async_get_or_create("light", "browser_mod", "screen1", suggested_object_id="hall_screen")
    reg.async_update_entity("light.hall_screen", area_id=hall)
    hass.states.async_set("light.hall_screen", "on")
    _put(hass, "light.hall", "on", {"friendly_name": "Hall light"}, hall)
    row = next(r for r in rooms(hass) if r["area_id"] == hall)
    assert row["lights"] == 1 and row["lights_on"] == ["Hall light"]


async def test_a_speaker_or_tablet_light_and_a_zero_humidity_are_left_out(hass: HomeAssistant):
    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry as MCE

    areas = ar.async_get(hass)
    hall = areas.async_create("Landing").id
    cfg = MCE(domain="esphome")
    cfg.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=cfg.entry_id, identifiers={("esphome", "tab")})
    reg = er.async_get(hass)
    for eid in ("light.tablet_screen", "assist_satellite.tablet"):
        domain, obj = eid.split(".")
        reg.async_get_or_create(domain, "esphome", obj, suggested_object_id=obj, device_id=dev.id)
        reg.async_update_entity(eid, area_id=hall)
    hass.states.async_set("light.tablet_screen", "on")
    hass.states.async_set("assist_satellite.tablet", "idle")
    _put(hass, "sensor.landing_hum", "0", {"device_class": "humidity"}, hall)
    _put(hass, "light.landing", "off", {"friendly_name": "Landing light"}, hall)
    row = next(r for r in rooms(hass) if r["area_id"] == hall)
    assert row["lights"] == 1 and row["lights_on"] == [] and row["humidity"] is None


def test_the_day_so_far():
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    from custom_components.sentient.glance import day

    now = dt_util.now().replace(hour=17, minute=30, second=0, microsecond=0)
    at = lambda h, m=0: dt_util.as_utc(now.replace(hour=h, minute=m)).isoformat()  # noqa: E731
    items = [{"time": at(6, 38), "kind": "light", "text": "Hallway light: on"}, {"time": at(3, 51), "kind": "light", "text": "x"},
             {"time": at(16, 4), "kind": "said", "text": "gate"}, {"time": at(16, 7), "kind": "noticed", "text": "Possible route: Gate → Garden"},
             {"time": at(16, 10), "kind": "visitor", "text": "x"}, {"time": at(14, 47), "kind": "voice", "text": "x"},
             {"time": dt_util.as_utc(now - timedelta(days=1)).isoformat(), "kind": "light", "text": "yesterday"}]
    d = day(items, dt_util.as_utc(now))
    assert d["totals"] == {"movement": 2, "spoke": 1, "outside": 2, "you": 1}
    assert d["first_move"] == "06:38" and d["busiest"] == "16:00" and d["hours"][16]["outside"] == 2


async def test_an_outdoor_area_is_shown_but_not_counted_as_the_house(hass: HomeAssistant):
    lounge, kitchen = await _house(hass)
    hutch = ar.async_get(hass).async_create("Rabbit hutch").id
    _put(hass, "sensor.hutch_temp", "4", {"device_class": "temperature"}, hutch)
    rows = rooms(hass, outdoor={hutch})
    tile = next(r for r in rows if r["area_id"] == hutch)
    assert tile["outdoor"] and tile["temp"] == 4  # still monitored
    s = summary(rows)
    assert s["coolest"]["room"] == "Kitchen" and s["warmest"]["room"] == "Lounge"
    assert s["outside"] == [{"room": "Rabbit hutch", "temp": 4.0}]
    # left empty, every area counts as the house
    assert summary(rooms(hass))["coolest"]["room"] == "Rabbit hutch"


async def test_a_speakers_chip_temperature_isnt_the_room(hass: HomeAssistant):
    """A voice speaker's CPU temperature isn't the kitchen's: it's left out, and so is anything named after a chip."""
    from homeassistant.helpers import device_registry as dr

    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen").id
    cfg = MockConfigEntry(domain="esphome")
    cfg.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=cfg.entry_id, identifiers={("esphome", "sat1")})
    reg = er.async_get(hass)
    for eid in ("assist_satellite.sat1", "sensor.sat1_temperature"):
        domain, obj = eid.split(".")
        reg.async_get_or_create(domain, "esphome", obj, suggested_object_id=obj, device_id=dev.id)
        reg.async_update_entity(eid, area_id=kitchen)
    hass.states.async_set("assist_satellite.sat1", "idle")
    hass.states.async_set("sensor.sat1_temperature", "32.7", {"device_class": "temperature"})
    _put(hass, "sensor.plug_cpu_temperature", "45", {"device_class": "temperature"}, kitchen)
    _put(hass, "light.kitchen", "off", {"friendly_name": "Kitchen light"}, kitchen)
    row = next(r for r in rooms(hass) if r["area_id"] == kitchen)
    assert row["temp"] is None and row["temp_from"] == []
    # a real room sensor is used, and the page can say where it came from
    _put(hass, "sensor.cupboard_temp", "19", {"device_class": "temperature", "friendly_name": "Cupboard temp"}, kitchen)
    row = next(r for r in rooms(hass) if r["area_id"] == kitchen)
    assert row["temp"] == 19 and row["temp_from"] == ["Cupboard temp"] and not row["temp_set"]


async def test_the_areas_chosen_sensors_win(hass: HomeAssistant):
    """The temperature and humidity sensors picked in the area's own settings are the only ones used."""
    lounge, _ = await _house(hass)
    hass.states.async_set("sensor.lounge_other", "23", {"device_class": "temperature", "friendly_name": "Wall thermometer"})
    hass.states.async_set("sensor.lounge_other_hum", "60", {"device_class": "humidity"})
    ar.async_get(hass).async_update(lounge, temperature_entity_id="sensor.lounge_other",
                                    humidity_entity_id="sensor.lounge_other_hum")
    lo = next(r for r in rooms(hass) if r["area_id"] == lounge)
    assert lo["temp"] == 23 and lo["temp_from"] == ["Wall thermometer"] and lo["temp_set"] and lo["humidity"] == 60
    hass.states.async_set("sensor.lounge_other", "unavailable", {"device_class": "temperature"})
    lo = next(r for r in rooms(hass) if r["area_id"] == lounge)
    assert lo["temp"] is None  # never falls back to a guess when one was chosen


def test_what_it_knows_reports_a_wake_time_without_a_bedtime():
    from types import SimpleNamespace
    from custom_components.sentient.glance import knows

    sleep = SimpleNamespace(enabled=True, usual=lambda: {"up": "7:30"},
                            never_rests=list, restless_at_night=list)
    assert knows(SimpleNamespace(sleep=sleep))[0]["text"] == "The house is usually up around 7:30."
