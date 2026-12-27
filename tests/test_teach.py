"""Teach it by doing: what a lesson sees, what it refuses, a name and a yes, and running what was learned."""
from unittest.mock import patch

import pytest
from homeassistant.core import Context
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient.own import own_context
from custom_components.sentient.teach import CALL_IT, FINISH, FINISH_SHORT, START, ShowMeTool
from tests.test_brain import _setup
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

HERE = ("speaker", "assist_satellite.here", None)
THERE = ("other", "assist_satellite.there", None)


@pytest.fixture(autouse=True)
def shared():
    with patch("custom_components.sentient.teach._exposed", side_effect=lambda hass, e: e != "light.secret"), \
            patch("custom_components.sentient.llm_api._exposed", side_effect=lambda hass, e: e != "light.secret"):
        yield


def put(hass, entity_id, state, context=None, **attributes):
    old = hass.states.get(entity_id)
    hass.states.async_set(entity_id, state, {**(dict(old.attributes) if old else {}), **attributes}, context=context)


class House:
    def __init__(self, hass, rt):
        self.hass, self.rt, self.teacher, self.turns = hass, rt, rt.teacher, 0
        self.calls = []

    def say(self, text, owner=HERE, **more):
        self.turns += 1
        return self.teacher.turn(text, owner, f"turn{self.turns}", **{"may": True, "busy": False, **more})

    async def do(self, *changes, context=None):
        for entity_id, state, attributes in changes:
            put(self.hass, entity_id, state, context or Context(user_id="me"), **attributes)
        await self.hass.async_block_till_done()


@pytest.fixture
async def house(hass, freezer):
    rt = (await _setup(hass)).runtime_data
    for entity_id, state, attributes in (
        ("light.lamp", "off", {"friendly_name": "Living room lamp", "supported_color_modes": ["brightness"]}),
        ("light.hall", "on", {"friendly_name": "Hallway light"}),
        ("light.secret", "off", {"friendly_name": "Secret light"}),
        ("media_player.tv", "off", {"friendly_name": "TV", "device_class": "tv", "supported_features": 128 | 256 | 2048 | 4}),
        ("lock.front", "unlocked", {"friendly_name": "Front door lock"}),
        ("binary_sensor.back", "on", {"friendly_name": "Back door", "device_class": "door"}),
        ("cover.garage", "open", {"friendly_name": "Garage", "device_class": "garage"}),
        ("climate.main", "heat", {"friendly_name": "Heating", "temperature": 18}),
        ("number.gain", "3", {"friendly_name": "Mic gain"}),
    ):
        put(hass, entity_id, state, **attributes)
    home = House(hass, rt)

    async def change(call):
        home.calls.append((call.domain, call.service, {k: v for k, v in call.data.items() if k != "entity_id"}, call.data.get("entity_id")))
        for entity_id in call.data.get("entity_id") or []:
            put(hass, entity_id, "off" if call.service == "turn_off" else "on", call.context)

    for domain, services in {"light": ("turn_on", "turn_off"), "media_player": ("turn_on", "turn_off", "select_source", "volume_set", "media_pause"),
                             "climate": ("set_temperature", "set_hvac_mode"), "number": ("set_value",)}.items():
        for service in services:
            hass.services.async_register(domain, service, change)
    await hass.async_block_till_done()
    return home


FILM = (("light.lamp", "on", {"brightness": 102}), ("media_player.tv", "on", {"source": "Home", "volume_level": 0.2}),
        ("light.hall", "off", {}), ("binary_sensor.back", "off", {}))


async def test_the_whole_lesson(hass, house):
    assert house.say("Watch this") == ('I\'m watching. Do what you\'d like me to learn, then say "that\'s it".', False)
    await house.do(*FILM)
    said, listening = house.say("That's it.")
    assert said == ("I saw the living room lamp on at 40%, the TV on and the hallway light off. I won't shut or lock the back door, but I'll "
                    "tell you if it is still open. What shall I call it?") and listening
    assert not house.rt.shortcuts.items  # nothing is kept before a name and a yes
    assert house.say("Film night") == ("Film night. Shall I save it?", True)
    assert not house.rt.shortcuts.items
    said, listening = house.say("Yes please")
    assert said.startswith("Saved.") and not listening
    item = house.rt.shortcuts.find("film night")
    assert [a["action"] for a in item.actions] == ["light.turn_on", "media_player.turn_on", "light.turn_off"]
    assert item.actions[0]["data"] == {"brightness_pct": 40} and item.remind == ["binary_sensor.back"]
    # and it runs, with the door left open mentioned
    await house.do(("light.lamp", "off", {}), ("media_player.tv", "off", {}), ("light.hall", "on", {}), ("binary_sensor.back", "on", {}))
    result = await house.rt.shortcuts.async_run("film night")
    assert "error" not in result and "Back door is still open." in result["said"]
    assert [c[:2] for c in house.calls] == [("light", "turn_on"), ("media_player", "turn_on"), ("light", "turn_off")]


async def test_only_what_a_person_did(hass, house):
    house.say("watch me")
    await house.do(("light.lamp", "on", {"brightness": 255}))  # a person
    await house.do(("light.hall", "off", {}), context=own_context(hass, "auto-off"))  # Sentient itself
    automation = Context()
    hass.bus.async_fire("automation_triggered", {"name": "x", "entity_id": "automation.x"}, context=automation)
    await house.do(("climate.main", "heat", {"temperature": 21}), context=automation)
    await house.do(("number.gain", "5", {}), context=Context())  # a number that moved by itself
    assert [s["entity"] for s in house.teacher.finish()["steps"]] == ["light.lamp"]


async def test_a_wall_switch_and_a_slow_device_count(hass, house, freezer):
    house.say("watch this")
    await house.do(("light.lamp", "on", {}), context=Context())  # the switch on the wall
    await hass.services.async_call("number", "set_value", {"entity_id": ["number.gain"], "value": 5}, context=Context(user_id="me"))
    freezer.tick(5)
    await house.do(("number.gain", "7", {}), context=Context())  # reported later, under its own context
    # an automation asked for this one, and the device reports it later in the same way
    automation = Context()
    hass.bus.async_fire("automation_triggered", {"name": "x", "entity_id": "automation.x"}, context=automation)
    await hass.services.async_call("light", "turn_off", {"entity_id": []}, context=automation)
    house.teacher._asked["light.hall"] = (dt_util.utcnow().timestamp(), None)
    await house.do(("light.hall", "off", {}), context=Context())
    assert [(s["entity"], s["said"]) for s in house.teacher.finish()["steps"]] == [("light.lamp", "on"), ("number.gain", "set to 7")]


async def test_how_it_ends_up_is_what_counts(hass, house):
    house.say("watch this")
    await house.do(("light.lamp", "on", {"brightness": 255}), ("light.lamp", "on", {"brightness": 51}), ("light.hall", "off", {}), ("light.hall", "on", {}))
    await house.do(("climate.main", "heat", {"temperature": 20.5}))
    assert [(s["name"], s["said"]) for s in house.teacher.finish()["steps"]] == [("Living room lamp", "on at 20%"), ("Heating", "at 20.5 degrees")]


async def test_what_is_never_part_of_one(hass, house):
    house.rt.options["never_entities"] = ["light.hall"]
    house.say("watch this")
    await house.do(("light.lamp", "on", {}), ("light.hall", "off", {}), ("light.secret", "on", {}), ("lock.front", "locked", {}), ("cover.garage", "closed", {}))
    draft = house.teacher.finish()
    assert [s["entity"] for s in draft["steps"]] == ["light.lamp"]
    assert {i["name"]: i["why"] for i in draft["left_out"]} == {"Hallway light": "it's on the never-touch list", "Secret light": "it isn't shared with the voice"}
    assert [r["entity"] for r in draft["remind"]] == ["lock.front", "cover.garage"]
    assert not any("lock." in str(s) or "cover." in str(s) for s in draft["steps"])


async def test_unlocking_is_refused_out_loud(hass, house):
    put(hass, "lock.front", "locked")
    house.say("watch this")
    await house.do(("lock.front", "unlocked", {}))
    said, listening = house.say("that's it")
    assert "locks, alarms" in said and "still watching" in said and not listening
    assert house.teacher.lesson.stage == "watching" and not house.rt.shortcuts.items


async def test_a_group_and_its_members_are_one_step(hass, house):
    hass.states.async_set("light.all", "off", {"friendly_name": "All lamps", "entity_id": ["light.lamp", "light.secret"]})
    house.say("watch this")
    await house.do(("light.lamp", "on", {}), ("light.all", "on", {}))
    assert [s["entity"] for s in house.teacher.finish()["steps"]] == ["light.lamp"]
    house.teacher.start()
    house.rt.options["never_entities"] = ["light.secret"]
    await house.do(("light.all", "off", {}))
    assert house.teacher.finish()["left_out"][0]["why"] == "it's on the never-touch list"


async def test_a_tv(hass, house):
    house.say("watch this")
    await house.do(("media_player.tv", "on", {"source": "Home", "volume_level": 0.2}), ("media_player.tv", "on", {"source": "HDMI 2"}), ("media_player.tv", "on", {"volume_level": 0.35}))
    step, = house.teacher.finish()["steps"]
    assert [a["action"].split(".")[1] for a in step["actions"]] == ["turn_on", "select_source"] and step["said"] == "on, showing HDMI 2"
    house.teacher.start()
    await house.do(("media_player.tv", "on", {"volume_level": 0.1}))
    assert house.teacher.finish()["steps"][0]["said"] == "at volume 10%"
    house.teacher.start()
    await house.do(("media_player.tv", "playing", {}))
    assert "same thing playing" in house.teacher.finish()["left_out"][0]["why"]


async def test_leaving_something_out_and_changing_the_name(hass, house):
    house.say("watch this and call it movie time")
    await house.do(*FILM)
    assert house.say("that's it")[0].endswith("Movie time. Shall I save it?")
    assert house.say("leave out the hallway light") == ("I've left out the hallway light. Shall I save Movie time?", True)
    assert "not sure which" in house.say("leave out the fridge")[0]
    assert house.say("no, call it film night") == ("Film night. Shall I save it?", True)
    house.say("yes")
    assert [a["action"] for a in house.rt.shortcuts.find("film night").actions] == ["light.turn_on", "media_player.turn_on"]


async def test_a_yes_only_answers_its_own_question(hass, house, freezer):
    house.say("watch this")
    await house.do(*FILM)
    assert house.say("that's it", THERE)[1]  # finished in another room: the naming carries on there
    assert house.say("film night", HERE) is None
    house.say("film night", THERE)
    assert house.say("yes", HERE) is None
    assert house.say("what time is it?", THERE) is None  # they've moved on
    assert house.say("yes", THERE) is None and not house.rt.shortcuts.items
    house.say("call it film night", THERE)
    freezer.tick(120)
    assert house.say("yes", THERE) is None and not house.rt.shortcuts.items
    house.say("call it film night", THERE)
    assert house.say("yes", THERE)[0].startswith("Saved")


async def test_other_talk_goes_on_as_usual(hass, house):
    assert house.say("that's it") is None and house.say("done") is None and house.say("call it film night") is None
    house.say("watch this")
    for text in ("turn the lamp on", "what's the time?", "yes", "film night", "never mind"):
        assert house.say(text) is None, text
    assert house.say("done", busy=True) is None
    assert house.teacher.lesson.stage == "watching"
    await house.do(*FILM)
    house.say("done")
    assert house.say("turn the lamp off") is None
    assert house.say("no") is None


async def test_a_name_already_taken(hass, house):
    house.rt.shortcuts.upsert({"name": "Goodnight", "aliases": "bed time", "actions": []})
    house.say("watch this")
    await house.do(*FILM)
    house.say("that's it")
    assert "already a routine called Goodnight" in house.say("bed time")[0]
    assert house.teacher.save()["error"]
    house.say("film night")
    house.say("yes")
    first = house.rt.shortcuts.find("film night").id
    house.say("watch this")
    await house.do(("light.lamp", "off", {}))
    house.say("that's it")
    assert "Shall I replace it?" in house.say("film night")[0]
    house.say("yes")
    again = house.rt.shortcuts.find("film night")
    assert again.id == first and [a["action"] for a in again.actions] == ["light.turn_off"] and again.remind == []


async def test_no_means_nothing_is_kept(hass, house):
    house.say("watch this")
    await house.do(*FILM)
    house.say("that's it")
    assert house.say("never mind") == ("Okay, I haven't saved it.", False)
    assert house.teacher.lesson is None and not house.rt.shortcuts.items and not house.teacher._unsubs


async def test_it_stops_by_itself_and_forgets(hass, house, freezer):
    house.say("watch this")
    await house.do(*FILM)
    with patch.object(house.rt.speech, "async_say") as spoken:
        freezer.tick(601)
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()
    assert "stopped watching" in spoken.await_args.args[0]
    await house.do(("climate.main", "off", {}))  # after the watching: not part of it
    assert len(house.teacher.shown()["steps"]) == 3
    assert house.say("what did you see?")[0].endswith("What shall I call it?")
    freezer.tick(1801)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert house.teacher.lesson is None


async def test_guests_and_the_switch(hass, house):
    house.say("watch this")
    house.rt.speech.guest_mode = True
    await house.do(*FILM)
    assert house.teacher.lesson is None
    house.rt.speech.guest_mode = False
    house.teacher.start()
    house.teacher.options = {**house.rt.options, "teach_by_showing": False}
    house.teacher.configure()
    assert house.teacher.lesson is None and not house.teacher.enabled


async def test_a_saved_one_is_checked_again_before_it_runs(hass, house):
    house.say("watch this")
    await house.do(*FILM)
    house.say("that's it"), house.say("film night"), house.say("yes")
    house.rt.options["ask_first_by_label"] = True
    with patch("custom_components.sentient.ask_label.labelled", return_value={"media_player.tv"}):
        result = await house.rt.shortcuts.async_run("film night")
    assert "ask first" in result["error"] and not house.calls


async def test_the_page(hass, house, hass_ws_client):
    client = await hass_ws_client(hass)

    async def ask(**msg):
        await client.send_json_auto_id({"type": "sentient/teach", **msg})
        return await client.receive_json()

    assert (await ask())["result"]["stage"] is None
    assert (await ask(action="start"))["result"]["stage"] == "watching"
    await house.do(*FILM)
    assert [s["name"] for s in (await ask())["result"]["steps"]] == ["Living room lamp", "TV", "Hallway light"]
    assert (await ask(action="finish"))["result"]["stage"] == "naming"
    assert len((await ask(action="leave_out", entity="light.hall"))["result"]["steps"]) == 2
    assert not (await ask(action="save", name=""))["success"]
    saved = (await ask(action="save", name="film night"))["result"]
    assert saved["stage"] is None and saved["items"][0]["name"] == "Film night" and saved["items"][0]["taught"]
    # edited by hand, it's an ordinary routine again
    item = {**saved["items"][0], "actions": saved["items"][0]["actions"][:1]}
    await client.send_json_auto_id({"type": "sentient/shortcuts/save", "item": item})
    assert (await client.receive_json())["result"]["items"][0]["taught"] is None


async def test_the_tool_for_other_languages(hass, house):
    from custom_components.sentient.focus import current_request

    async def use(turn, said, **args):
        token = current_request.set(said)
        try:
            return await ShowMeTool().async_call(hass, llm.ToolInput("sentient_show_me", args),
                                                 llm.LLMContext("test", Context(id=turn), "de", "conversation", None))
        finally:
            current_request.reset(token)

    assert (await use("1", "Schau mir zu", action="start"))["watching"]
    await house.do(*FILM)
    assert len((await use("2", "Fertig", action="finish"))["read_back"]) == 3
    assert (await use("3", "Filmabend", action="name", name="Filmabend"))["name"] == "Filmabend"
    assert "error" in await use("3", "Ja", action="save")  # the same turn
    assert "error" in await use("4", "Vielleicht", action="save")
    assert (await use("5", "Ja", action="save"))["saved"] == "Filmabend"


@pytest.mark.parametrize("text,pattern", [
    ("Watch this", START), ("Sentient, watch what I do", START), ("okay watch me do this", START), ("Let me show you a routine", START),
    ("I'll show you how to do it", START), ("learn this routine", START), ("watch this and learn", START), ("Watch this, it's called film night", START),
    ("stop watching", FINISH), ("I've finished showing you", FINISH), ("what did you see?", FINISH),
    ("that's it", FINISH_SHORT), ("okay, done", FINISH_SHORT), ("I'm done", FINISH_SHORT), ("that's everything", FINISH_SHORT),
    ("call it film night", CALL_IT), ("let's call it film night please", CALL_IT), ("save it as film night", CALL_IT),
])
def test_ways_of_saying_it(text, pattern):
    assert pattern.match(text)


@pytest.mark.parametrize("text", ["watch the front door", "watch this space for news", "let me show you something", "watch the washing machine and tell me",
                                  "learn that I like tea", "watch me on the camera"])
def test_ways_of_saying_something_else(text):
    assert not START.match(text)


async def test_through_assist_on_a_speaker(hass, assist, registered_speaker):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    device, satellite, _ = registered_speaker
    where = dict(context=Context(), device=device, satellite=satellite)

    async def ask(text, cid=None):
        said, listening, cid = await turn(text, "The model was asked.", cid=cid, **{**where, "context": Context()})
        assert not provider.await_count, text
        return said, listening, cid

    assert "I'm watching" in (await ask("Watch this"))[0]
    put(hass, "light.desk_lamp", "on", Context(), brightness=128)
    await hass.async_block_till_done()
    said, listening, cid = await ask("That's it")
    assert "desk lamp on at 50%" in said.lower() and listening
    said, listening, cid = await ask("Cosy", cid)
    assert said == "Cosy. Shall I save it?" and listening
    said, listening, _ = await ask("Yes", cid)
    assert said.startswith("Saved") and not listening and rt.shortcuts.find("cosy").taught


async def test_a_signed_in_user_who_is_not_an_administrator(hass, assist, hass_read_only_user):  # noqa: F811
    turn, _, _, _, _, rt = assist
    said, _, _ = await turn("Watch this", "The model was asked.", context=Context(user_id=hass_read_only_user.id))
    assert "administrators" in said and rt.teacher.lesson is None
