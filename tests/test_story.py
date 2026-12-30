"""What was seen, said and why, put together: for "Why?" on the 3D house and the story it plays back. The timeline entries
have the shape of ones from a real house."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import story as stories
from custom_components.sentient.const import DOMAIN, HOUSE_PARTS
from custom_components.sentient.dashboard import clean_plan
from custom_components.sentient.security_reasoning import weigh
from tests.household_day import at

BELL, PORCH, FRONT, BACK, GATE = "binary_sensor.bell", "binary_sensor.porch_person", "binary_sensor.front_door", "binary_sensor.back_door", "binary_sensor.back_gate"
NAMES = {BELL: "Doorbell press", PORCH: "Porch person", FRONT: "Front door", BACK: "Back door", GATE: "Back gate"}
PLAN = clean_plan({
    "floors": [{"id": "g", "name": "Ground"}],
    "rooms": [{"id": "in", "name": "House", "f": 0, "r": [0, 0, 6, 6], "kind": "plain"},
              {"id": "back", "name": "Garden", "f": 0, "r": [0, 6, 6, 26], "kind": "garden", "out": 1}],
    "openings": [{"id": "o1", "name": "Front door", "room": "in", "side": "N", "at": .5, "w": 1, "door": 1, "sensor": FRONT},
                 {"id": "o2", "name": "Back door", "room": "in", "side": "S", "at": .5, "w": 1, "door": 1, "sensor": BACK},
                 {"id": "o3", "name": "Back gate", "room": "back", "side": "S", "at": .5, "w": 1, "door": 1, "sensor": GATE}],
    "stairs": [], "items": [],
    "places": {"camera.yard": {"room": "back", "p": [.5, .4], "aim": 180, "h": 2, "wide": 70, "far": 13}},
})


@pytest.fixture
async def home(recorder_mock, hass: HomeAssistant, hass_ws_client, hass_admin_user, freezer):
    """Friday the 18th: Sam goes out at 10:00 and is back at 12:30, and the day happens meanwhile."""
    freezer.move_to(at(18, "06:00"))
    for entity, name in NAMES.items():
        hass.states.async_set(entity, "off", {"friendly_name": name, "device_class": "door" if "door" in entity or "gate" in entity else "occupancy"})
    for camera in ("porch", "yard"):
        hass.states.async_set(f"camera.{camera}", "idle", {"friendly_name": camera.title()})
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        "persona": "Nova", "sentient_dashboard": True, "sentient_dashboard_house": True, "sentient_dashboard_house_plan": PLAN,
        "door_camera": "camera.porch", "door_triggers": [BELL], "doorstep_sensors": [PORCH], "ai_task_entity": "ai_task.any"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    rt.announcements.items.upsert({"name": "Doorbell", "entity": BELL, "also_entities": [PORCH], "skip_entity": FRONT, "messages": "Someone is at the front door."})
    rt.announcements.items.upsert({"name": "Gate", "entity": GATE, "skip_entity": BACK, "messages": "Someone has opened the gate."})

    def then(clock: str, *does) -> None:
        freezer.move_to(at(18, clock))
        for do in does:
            do()

    def flip(entity: str, state: str):
        return lambda: hass.states.async_set(entity, state, hass.states.get(entity).attributes)

    def row(kind: str, text: str, detail: str | None = None, **more):
        return lambda: rt.timeline.add(kind, text, detail, **more)

    began = at(18, "11:02").timestamp() + 0.25
    then("10:00", flip("person.sam", "not_home"))
    then("10:20", row("appliance", "Kettle finished", "ran 3 min (usually 3 min)"), row("said", "Kettle's finished.", "Kitchen", source="appliance:finished"))
    then("11:02", flip(PORCH, "on"), row("said", "Someone is at the front door.", "Hall", source="announce:Doorbell", priority="urgent",
                                         why="the 'Doorbell' announcement was due", phoned="Announcement"))
    then("11:03", flip(PORCH, "off"), row("visitor", "a courier waits by the door", "delivery"))
    then("11:05", row("clip", "Porch 11:02 — a courier in a red coat leaves a parcel by the door.", "clip watched", camera="porch", event=f"{began}-abc123"))
    then("11:40", flip(BACK, "on"))
    then("11:41", flip(BACK, "off"), flip(GATE, "on"), row("noticed", "Gate: not announced", "Back door had just opened — someone coming or going"))
    then("11:42", flip(GATE, "off"))
    then("12:00", flip(BACK, "on"), row("held", "Rain's on the way in the next hour, and the back door is open.", "held back: quiet hours · 3 times, last at 12:20",
                                        source="rain", why="rain was on the way"))
    then("12:01", flip(BACK, "off"))
    then("12:30", flip("person.sam", "home"))
    then("13:00")
    await async_wait_recording_done(hass)
    sign_in = await hass.auth.async_create_refresh_token(hass_admin_user, "https://test/")  # on the clock of the made-up day
    client, count = await hass_ws_client(hass, hass.auth.async_create_access_token(sign_in)), 0

    async def ask(kind: str, **more):
        nonlocal count
        count += 1
        await client.send_json({"id": count, "type": f"sentient/house/{kind}", **more})
        return await client.receive_json()

    return SimpleNamespace(ask=ask, rt=rt, entry=entry, hass=hass, freezer=freezer, client=client)


async def test_the_story_of_an_outing_joins_up_what_belongs_together(home) -> None:
    told = (await home.ask("story"))["result"]
    assert [(row["id"], row.get("name")) for row in told["periods"]][0] == ("out0", "Sam")
    assert told["period"] == "out0" and told["periods"][0]["start"].startswith("2026-12-18") and not told["worded"]
    courier, gate, rain = told["moments"]
    assert (courier["kind"], courier["camera"], courier["event"].endswith("-abc123")) == ("visitor", "camera.porch", True)
    assert courier["at"] == at(18, "11:02").isoformat() and courier["saw"] == "A courier in a red coat leaves a parcel by the door."
    assert courier["did"] == [{"kind": "said", "text": "Someone is at the front door.", "where": "Hall"}, {"kind": "phoned"}]
    assert courier["say"] == "A courier in a red coat leaves a parcel by the door. I said: “Someone is at the front door.”"
    assert courier["why"] == "Doorbell press or Porch person set off the 'Doorbell' announcement, and Front door hadn't just opened, which would have meant somebody from the house"
    assert gate["opened"] == ["Back door", "Back gate"] and "kept quiet: back door had just opened" in gate["say"]
    assert gate["camera"] == "camera.yard", "the camera placed to look at the gate"
    assert rain["did"][0]["kind"] == "held" and "quiet hours" in rain["say"] and rain["opened"] == ["Back door"]
    assert told["counts"] == {"visitors": 1, "spoken": 2, "quiet": 2, "openings": 3}
    assert not any("ettle" in row["say"] for row in told["moments"]), "the kettle isn't news"


async def test_the_ai_words_it_once_and_only_from_the_record(home, monkeypatch) -> None:
    asked = []

    async def answer(_hass, data, *_args, **_more):
        asked.append(data)
        return {"data": {"moment_1": "A courier left you a parcel, and I let everyone know", "moment_2": "Somebody popped out at 9:15.", "moment_3": ""}}

    monkeypatch.setattr(stories, "async_generate", answer)
    first = (await home.ask("story", words=True))["result"]
    again = (await home.ask("story", words=True))["result"]
    assert len(asked) == 1 and first["moments"] == again["moments"] and first["worded"]
    says = [row["say"] for row in first["moments"]]
    assert says[0] == "A courier left you a parcel, and I let everyone know."
    assert "9:15" not in says[1] and "kept quiet" in says[1], "a figure that isn't in the record is never said"
    assert says[2].startswith("I kept this to myself, quiet hours: “Rain")
    assert "11:02 | A courier in a red coat" in asked[0]["instructions"]

    async def broken(*_args, **_more):
        raise RuntimeError("no AI today")

    home.rt.story.forget()
    monkeypatch.setattr(stories, "async_generate", broken)
    plain = (await home.ask("story", words=True))["result"]
    assert not plain["worded"] and len(plain["moments"]) == 3


async def test_a_route_ends_at_the_door_that_opened_after_it(home) -> None:
    """Seen at the gate, by the shed and in the garden, and then the back door opens: that is where they went in."""
    def stops(*rows):
        return [(at(18, "14:00") + timedelta(seconds=seconds), camera) for seconds, camera in rows]

    def walked(openings, *rows):
        moment = stories.Moment(at(18, "14:00"), at(18, "14:00"), stops=stops(*rows))
        home.rt.story._route(moment, {entity: [(at(18, "14:00") + timedelta(seconds=one), at(18, "14:00") + timedelta(seconds=one + 1)) for one in seconds]
                                           for entity, seconds in openings.items()})
        return moment.walk

    yard = (0, "camera.yard")
    assert walked({}, yard, (4, "camera.yard")) == ["camera.yard"]
    assert walked({GATE: [1], BACK: [14]}, yard, (4, "camera.yard")) == ["camera.yard", GATE, BACK], "in by the gate, then the back door"
    assert walked({BACK: [-20], GATE: [2]}, yard, (4, "camera.yard")) == [BACK, "camera.yard", GATE], "out by the back door, then the gate"
    assert walked({BACK: [200, -400]}, yard, (4, "camera.yard")) == ["camera.yard"], "a door much later or earlier is something else"
    assert walked({FRONT: [6]}, yard, (4, "camera.yard")) == ["camera.yard"], "the front door doesn't open onto the back garden"
    assert walked({BACK: [30, 10]}, yard) == ["camera.yard", BACK]


async def test_a_route_ends_at_the_door_that_already_stood_open(home) -> None:
    """Seen in a real house: the back door had been open for a while, somebody came in by the gate, past the shed and through the
    garden, went in and shut it. The figure stopped in the garden."""
    home.hass.config_entries.async_update_entry(home.entry, options={**home.entry.options, "sentient_dashboard_house_plan": clean_plan({
        **PLAN, "places": {**PLAN["places"], "camera.gate": {"room": "back", "p": [.5, .95], "aim": 0, "h": 2, "wide": 70, "far": 4}}})})
    await home.hass.async_block_till_done()
    story = home.entry.runtime_data.story

    def walked(spans, *rows):
        def then(seconds):
            return None if seconds is None else at(18, "14:00") + timedelta(seconds=seconds)
        moment = stories.Moment(then(0), then(0), stops=[(then(seconds), camera) for seconds, camera in rows])
        story._route(moment, {BACK: [(then(opened), then(shut)) for opened, shut in spans]})
        return moment.walk

    gate, yard = "camera.gate", "camera.yard"
    came, went = ((0, gate), (6, yard)), ((0, yard), (6, gate))
    assert walked([(-1100, 20)], *came) == [gate, yard, BACK], "open all along, and shut behind them"
    assert walked([(None, None)], *came) == [gate, yard, BACK], "left open"
    assert walked([(1, 1000)], *came) == [gate, yard, BACK], "opened for them while they were on their way"
    assert walked([(-1100, -30)], *came) == [gate, yard], "shut again before they came"
    assert walked([(None, None)], *went) == [BACK, yard, gate], "the other way: out by the open door"
    assert walked([(-1100, -8)], *went) == [BACK, yard, gate], "shut behind them before a camera saw them"
    assert walked([(-1100, -200)], *went) == [yard, gate], "shut long before that"
    assert walked([(None, None)], *came, (40, gate)) == [gate, yard], "they turned back"
    assert walked([(None, None)], (0, yard)) == [yard], "one camera doesn't say which way they went"


async def test_a_door_left_open_is_on_the_record_of_the_day(home) -> None:
    def door(clock, state):
        home.freezer.move_to(at(18, clock))
        home.hass.states.async_set(BACK, state, home.hass.states.get(BACK).attributes)
    can = lambda entity: True  # noqa: E731
    door("13:00", "on")
    door("14:30", "off")
    door("15:00", "on")
    home.freezer.move_to(at(18, "15:30"))
    await async_wait_recording_done(home.hass)
    read = home.rt.story._openings
    assert (await read(at(18, "14:00"), at(18, "15:30"), can))[BACK] == [(None, at(18, "14:30")), (at(18, "15:00"), None)]
    assert (await read(at(18, "13:30"), at(18, "14:00"), can))[BACK] == [(None, None)]
    assert BACK not in await read(at(18, "14:40"), at(18, "14:50"), can)


async def test_the_route_reaches_the_3d_house_with_its_doors(home) -> None:
    begun = at(18, "14:00")
    for seconds, entity, state in ((2, GATE, "on"), (4, GATE, "off"), (14, BACK, "on"), (20, BACK, "off")):
        home.freezer.move_to(begun + timedelta(seconds=seconds))
        home.hass.states.async_set(entity, state, home.hass.states.get(entity).attributes)
    home.freezer.move_to(begun + timedelta(minutes=3))
    home.rt.timeline.add("noticed", "Possible route: Yard → Porch", "Detections close in time, not proof of one person", evidence="inferred",
                         stops=[{"camera": "camera.yard", "time": begun.isoformat()}, {"camera": "camera.yard", "time": (begun + timedelta(seconds=5)).isoformat()}])
    await async_wait_recording_done(home.hass)
    moments = (await home.ask("story", period="today"))["result"]["moments"]
    assert [row["walk"] for row in moments if row.get("walk")] == [["camera.yard", GATE, BACK]]
    why = (await home.ask("why", entity="camera.yard", at=begun.isoformat()))["result"]
    assert why["walk"] == ["camera.yard", GATE, BACK]


async def test_a_trip_out_isnt_a_visitor(home) -> None:
    """Somebody going out takes no place from somebody coming in: each is told."""
    begun = at(18, "14:00")
    home.freezer.move_to(begun + timedelta(hours=1))
    for minutes, more in ((0, {"outward": True}), (20, {})):
        when = begun + timedelta(minutes=minutes)
        home.rt.timeline.add("noticed", "Possible route: Yard → Porch", "Detections close in time, not proof of one person", evidence="inferred", **more,
                             stops=[{"camera": "camera.yard", "time": when.isoformat()}, {"camera": "camera.porch", "time": (when + timedelta(seconds=5)).isoformat()}])
    await async_wait_recording_done(home.hass)
    moments = (await home.ask("story", period="today"))["result"]["moments"]
    assert [(row["kind"], row["walk"]) for row in moments if row.get("walk")] == [("coming", ["camera.yard", "camera.porch"]), ("visitor", ["camera.yard", "camera.porch"])]


async def test_the_story_never_says_the_house_opened_a_door(home, monkeypatch) -> None:
    """Seen in a real house: "I spoke to the phones and opened the front door", for a door somebody had opened by hand."""
    for entity, clock in ((FRONT, "13:10"), (BACK, "13:20")):
        home.freezer.move_to(at(18, clock))
        home.hass.states.async_set(entity, "on", home.hass.states.get(entity).attributes)
    home.rt.timeline.add("said", "Someone is at the front door.", "Hall", source="announce:Doorbell", phoned="Announcement")
    home.freezer.move_to(at(18, "13:21"))
    await async_wait_recording_done(home.hass)
    asked = []

    async def answer(_hass, data, *_args, **_more):
        asked.append(data["instructions"])
        return {"data": {name: "A person stood at the door, so I spoke to the phones and opened the front door." for name in data["structure"]}}

    monkeypatch.setattr(stories, "async_generate", answer)
    told = (await home.ask("story", period="today", words=True))["result"]
    assert told["worded"] and any(row.get("opened") for row in told["moments"])
    assert not any("I spoke to the phones" in row["say"] for row in told["moments"]), "the recorded words are used instead"
    assert "| opened:" not in asked[0] and "it isn't recorded who opened it, and it wasn't you" in asked[0]
    gate = next(line for line in asked[0].splitlines() if "I kept quiet: back door had just opened" in line)
    assert "opened around then" not in gate, "said once is enough"


@pytest.mark.parametrize(("line", "claimed"), [
    ("A person loitered near the front door, so I spoke to the phones and opened the front door.", True),
    ("Someone walked onto the property, so I opened the back gate and told the phones.", True),
    ("I unlocked the door for them.", True),
    ("I told the phones while the back gate opened.", False),
    ("I told the phones that someone had opened it.", False),
    ("Somebody opened the gate, and I let everyone know.", False),
    ("The front door opened. I kept quiet.", False),
    ("I kept quiet because the back door had just opened.", False),
])
def test_which_lines_take_credit_for_a_door(line: str, claimed: bool) -> None:
    assert bool(stories._CLAIMED.search(line)) is claimed


async def test_other_periods_and_a_quiet_one(home) -> None:
    ids = [row["id"] for row in (await home.ask("story"))["result"]["periods"]]
    assert ids == ["out0", "today", "night", "yesterday"]
    assert (await home.ask("story", period="yesterday"))["result"]["moments"] == []
    outing, today = [[row["say"] for row in (await home.ask("story", period=period))["result"]["moments"]] for period in ("out0", "today")]
    assert today[:3] == outing


async def test_a_short_trip_or_a_lost_phone_is_not_an_outing(home) -> None:
    for clock, state in (("13:10", "not_home"), ("13:25", "home"), ("13:30", "unavailable"), ("14:40", "home")):
        home.freezer.move_to(at(18, clock))
        home.hass.states.async_set("person.sam", state, {"friendly_name": "Sam"})
    await async_wait_recording_done(home.hass)
    first = (await home.ask("story"))["result"]["periods"][0]
    assert first["end"] == at(18, "12:30").isoformat()


async def test_why_for_a_line_that_was_said_and_for_a_sensor(home) -> None:
    line = next(row for row in home.rt.timeline.items if row["kind"] == "said" and "front door" in row["text"])
    why = (await home.ask("why", said=line["time"]))["result"]
    assert why["event"].endswith("-abc123") and why["saw"].startswith("A courier") and "Porch person" in why["why"]
    gate = (await home.ask("why", entity=GATE, at=at(18, "11:41").isoformat()))["result"]
    assert gate["name"] == "Back gate" and gate["did"][-1]["note"].startswith("Back door had just opened")
    assert "the 'Gate' announcement" in gate["uses"]
    nothing = (await home.ask("why", entity=GATE, at=at(18, "08:00").isoformat()))["result"]
    assert "saw" not in nothing and nothing["uses"], "nothing on record then, but it says what listens to it"


async def test_guests_and_switches(home) -> None:
    async def off(**options):
        home.hass.config_entries.async_update_entry(home.entry, options={**home.entry.options, **options})
        await home.hass.async_block_till_done()

    home.rt.speech.guest_mode = True
    assert (await home.ask("story"))["error"]["code"] == "guests"
    assert (await home.ask("why", entity=GATE))["error"]["code"] == "guests"
    home.rt.speech.guest_mode = False
    await off(**{HOUSE_PARTS["story"]: False})
    assert (await home.ask("story"))["error"]["code"] == "not_enabled"
    assert (await home.ask("voice", text="Hello"))["error"]["code"] == "not_enabled"
    assert (await home.ask("why", entity=GATE))["success"]
    await off(**{HOUSE_PARTS["why"]: False})
    assert (await home.ask("why", entity=GATE))["error"]["code"] == "not_enabled"


async def test_somebody_who_may_not_see_a_camera_is_not_told_about_it(home) -> None:
    start, end = at(18, "10:00"), at(18, "12:30")
    seen = home.rt.story.moments(start, end, lambda entity: entity not in ("camera.porch", BELL, PORCH))
    assert not any("courier" in m.saw[1] for m in seen)


async def test_a_night_alert_and_its_heads_up_are_one_moment(home) -> None:
    home.freezer.move_to(at(18, "23:10"))
    home.rt.timeline.add("security", "A person was reported by the yard, with no recent indoor activity detected (23:10).", "camera security · said (nothing else)",
                         alert=True, camera="camera.yard", why="said (nothing else in the house to go on)", analysis="Somebody in a dark coat by the gate")
    home.freezer.tick(timedelta(seconds=4))
    home.rt.timeline.add("said", "Heads up: a person was reported by the yard, with no recent indoor activity detected.", "Bedroom", source="camera security", priority="urgent")
    found = [m for m in home.rt.story.moments(at(18, "23:00"), dt_util.utcnow(), lambda _entity: True)]
    assert len(found) == 1 and found[0].score == 95
    assert found[0].saw[1] == "Somebody in a dark coat by the gate." and found[0].did[0]["kind"] == "said"


async def test_a_camera_alerts_reason_is_in_plain_words(home) -> None:
    """"Why?" on a wall tablet said "said (Frigate reported person)"."""
    def why(**weighed) -> str:
        found = weigh(**{"reason": "night", "alarm_state": None, "entries_opened": [], "indoor_activity": False,
                         "everyone_away": False, "repeats": 0, "frigate_labels": [], **weighed})
        home.freezer.tick(timedelta(minutes=30))
        home.rt.timeline.add("security", "A person was reported by the yard.", "camera security", alert=True, camera="camera.yard",
                             why=f"{found['verdict']} ({found['explanation']})")
        return home.rt.story.moments(dt_util.utcnow() - timedelta(minutes=1), dt_util.utcnow(), lambda _entity: True)[-1].why

    home.freezer.move_to(at(18, "02:00"))
    assert why(frigate_labels=["person"]) == "The camera reported a person."
    assert why(frigate_labels=["person", "umbrella", "license_plate"]) == "The camera reported a license plate, a person and an umbrella."
    assert why(alarm_state="armed_away", everyone_away=True) == "The alarm is armed away. Everyone is out."
    assert why(entries_opened=[("Back door (patio)", 50)], frigate_labels=["person"]) == (
        "Probably someone from the house going out. Back door (patio) opened 1 minute before. The camera reported a person.")
    assert why() == "Nothing else in the house to go on."


async def test_an_alert_that_went_to_the_phones_doesnt_stop_the_story(home) -> None:
    """No camera and no sensor on the entry, so all it did was tell the phones: there are no spoken words to compare."""
    home.freezer.move_to(at(18, "12:40"))
    home.rt.timeline.add("critical", "Water was found under the sink.", "critical alert", phoned="Critical alert")
    home.freezer.tick(timedelta(seconds=4))
    home.rt.timeline.add("said", "Heads up: water was found under the sink.", "Kitchen", source="critical", priority="urgent")
    home.freezer.move_to(at(18, "13:00"))
    leak = [m for m in home.rt.story.moments(at(18, "12:35"), at(18, "12:50"), lambda _entity: True)]
    assert len(leak) == 1 and leak[0].score == 100, "the alert and its heads up are one moment"
    assert sorted(row["kind"] for row in leak[0].did) == ["phoned", "said"]
    told = await home.ask("story", period="today")
    assert told["success"] and any("water was found" in m["say"].casefold() for m in told["result"]["moments"])
    assert (await home.ask("why", entity=GATE))["success"]


async def test_without_a_voice_the_words_are_enough(home) -> None:
    assert (await home.ask("voice", text="Hello"))["result"] == {"url": None}

async def test_real_story_trial_measures_existing_guard_against_record(home):
    import asyncio
    import json
    from unittest.mock import AsyncMock, patch

    from tests.test_background_trial import finish

    rt = home.rt
    rt.options.update({"ai_routing_enabled": True, "ai_routing_alternative": "ai_task.local",
                       "ai_routing_alternative_cost": 0, "ai_routing_background_trial": True})
    home.hass.states.async_set("ai_task.any", "idle")
    home.hass.states.async_set("ai_task.local", "idle")
    start, release = asyncio.Event(), asyncio.Event()
    calls = []
    original = {"moment_1": "A courier left you a parcel.", "moment_2": "I kept quiet.", "moment_3": "Rain was on its way."}

    async def service(data):
        calls.append(dict(data))
        if data["entity_id"] == "ai_task.local":
            start.set()
            await release.wait()
            return {"data": {**original, "moment_2": "Somebody went out at 9:15."}}
        return {"data": original}

    with patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)):
        shown = (await home.ask("story", words=True))["result"]
        await asyncio.wait_for(start.wait(), 2)
        assert shown["moments"][1]["say"] == original["moment_2"]
        release.set()
        await finish(rt.ai)
    assert len(calls) == 2 and all("evidence_check" not in row for row in calls)
    report = rt.ai.background_trial.report()
    row = next(row for row in report["readiness"] if row["job"] == "the story of the day")
    assert row["valid"] == 1 and row["checks"] == row["primary_passed"] == 1
    assert row["candidate_passed"] == 0 and row["reason"] == "guard_failed" and not row["eligible_to_serve"]
    assert "9:15" not in json.dumps(rt.ai.background_trial.saved())
    assert not report["serving"]
