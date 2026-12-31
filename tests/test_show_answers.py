"""What's being said, on the nearest screen: asked through Assist, against the recorded test house (household_day.py)."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, floor_registry as fr, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import show_answers as sa
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.switch import set_guest_mode
from tests.household_day import WINDOW, at, live_through
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

LIVE = dict(instant_answers=True, unified_evidence=True, room_heating_history=True, history_from_speakers=True,
            camera_for_visitors="camera.door")
AI = "The model was asked."
DOOR, GATE = "camera.front_door", "camera.gate"


class Page:
    """An open page's side of the websocket."""

    def __init__(self, hass, user, *, names=(), ids=(), wall=True, visible=True):
        self.sent, self.user, self.subscriptions = [], user, {}
        sa.connect(hass, self, {"id": 1, "names": list(names), "ids": list(ids), "wall": wall, "visible": visible})
        self.screen = hass.data[sa.SCREENS][-1]

    def send_message(self, message):
        self.sent.append(message["event"])

    @property
    def shows(self):
        return [m["show"] for m in self.sent if "show" in m]


@pytest.fixture
def rooms(hass, registered_speaker):  # noqa: F811
    """The speaker's in the study, downstairs, with a tablet in the hallway; another tablet is upstairs."""
    device, satellite, study = registered_speaker
    floors, areas, devices = fr.async_get(hass), ar.async_get(hass), dr.async_get(hass)
    down, up = floors.async_create("Downstairs"), floors.async_create("Upstairs")
    areas.async_update(study, floor_id=down.floor_id)
    hall, landing = areas.async_create("Hallway", floor_id=down.floor_id), areas.async_create("Landing", floor_id=up.floor_id)
    kiosk = MockConfigEntry(domain="esphome", title="Tablets")
    kiosk.add_to_hass(hass)
    made = {}
    for name, area in (("hallway", hall), ("upstairs", landing)):
        tablet = devices.async_get_or_create(config_entry_id=kiosk.entry_id, connections={("mac", f"00:00:00:00:00:{len(made):02}")}, name=name)
        devices.async_update_device(tablet.id, area_id=area.id)
        made[name] = tablet.id
    return SimpleNamespace(speaker=dict(context=Context(), device=device, satellite=satellite), device=device, satellite=satellite,
                           study=study, hall=hall.id, landing=landing.id, tablets=made)


@pytest.fixture
async def house(recorder_mock, hass, assist, rooms, freezer):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE)
    await live_through(hass, freezer)
    frigate = MockConfigEntry(domain="frigate", data={"url": "http://original.invalid"})
    frigate.add_to_hass(hass)
    for camera, name in ((DOOR, "Front door camera"), (GATE, "Gate")):
        slug = camera.removeprefix("camera.")
        registered = er.async_get(hass).async_get_or_create("camera", "frigate", f"{frigate.entry_id}:camera:{slug}",
                                                          config_entry=frigate, suggested_object_id=slug)
        assert registered.entity_id == camera
        hass.states.async_set(camera, "idle", {"friendly_name": name})
        async_expose_entity(hass, "conversation", camera, True)
    rt.options.update(door_camera=DOOR, clip_cameras=[DOOR, GATE])
    rt.visitors.log.clear()

    def visit(day, clock, words, event=None, camera="front_door", kind="visitor", **more):
        when = at(day, clock).isoformat()
        if camera == "front_door":
            rt.visitors.log.appendleft({"name": None, "time": when, "kind": kind, "description": words, "parcel_left": False, **more})
        if event:
            rt.clipwatch.items.insert(0, {"time": (at(day, clock) + timedelta(seconds=20)).isoformat(), "camera": camera, "summary": f"{words}.",
                                          "kind": kind, "worth": True, "event": event, "event_bound": True})

    async def ask(text, **where):
        said, listening, _ = await turn(text, AI, AI, AI, **(where or rooms.speaker))
        await hass.async_block_till_done(wait_background_tasks=True)
        return said, "ai" if provider.await_count else "local"

    return SimpleNamespace(rt=rt, visit=visit, ask=ask, shows=rt.show_answers, rooms=rooms, frigate=frigate)


# --- reading the question ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,ask", [
    ("Who came to the door today?", sa.Ask("visits", "today", "door")),
    ("who's been to the front door yesterday", sa.Ask("visits", "yesterday", "front door")),
    ("Show me who came today", sa.Ask("visits", "today")),
    ("Can you show me yesterday's visitors on the hallway tablet?", sa.Ask("visits", "yesterday")),
    ("who was at the gate last night", sa.Ask("visits", "last night", "gate")),
    ("Who was at the door?", sa.Ask("visits", "today", "door", last=True)),
    ("who rang the doorbell today", sa.Ask("visits", "today")),
    ("What happened at the gate last night?", sa.Ask("happened", "last night", "gate")),
    ("Why was it cold last night?", sa.Ask("why", "last night", None, "cold")),
    ("why was it so cold in the bedroom last night", sa.Ask("why", "last night", "bedroom", "cold")),
    ("Why did the bedroom get so cold last night?", sa.Ask("why", "last night", "bedroom", "cold")),
    ("why was the kitchen too hot yesterday", sa.Ask("why", "yesterday", "kitchen", "warm")),
    ("Show me the temperature in the bedroom last night", sa.Ask("temps", "last night", "bedroom")),
    ("show me the bedroom temperatures today", sa.Ask("temps", "today", "bedroom")),
])
def test_what_is_asked(text, ask):
    assert sa.requested(*sa.without_show(text)) == ask


@pytest.mark.parametrize("text", [
    "Show me the front door", "show me how to do it", "Who was that?", "who came first in the race", "Why was he cold last night?",
    "why is it cold", "What happened yesterday?", "what's the temperature in the bedroom today", "who called me an idiot yesterday",
    "let me show you", "why was it cold last night and who came to the door", "any visitors today", "who was in the kitchen",
])
def test_what_is_left_to_the_usual_answers(text):
    found = sa.requested(*sa.without_show(text))
    assert found is None or found.kind == "visits" and found.place == "kitchen"  # that one needs a camera called Kitchen


# --- visits ------------------------------------------------------------------------------------------------------------

async def test_visits_are_told_in_the_order_they_are_shown(hass, house, hass_admin_user):
    house.visit(17, "10:00", "A neighbour returned a ladder", "old")
    house.visit(18, "09:12", "A driver in a yellow vest left a parcel", "one", parcel_left=True)
    house.visit(18, "11:40", "Two children rang the bell", "two")
    house.visit(18, "12:00", "someone from the house", household=True)
    page = Page(hass, hass_admin_user, names=["Hallway"])
    said, how = await house.ask("Who came to the door today?")
    assert how == "local"
    assert said == "Two visits today. At 09:12, a driver in a yellow vest left a parcel. At 11:40, two children rang the bell."
    show, = page.shows
    assert show["title"] == "At the door, today" and show["satellite"] == house.rooms.satellite
    assert [(s["event"], s["camera"]) for s in show["steps"]] == [("one", DOOR), ("two", DOOR)]
    assert " ".join(s["text"] for s in show["steps"]) == said


async def test_only_the_last_few_of_many_are_told(hass, house, hass_admin_user):
    for i in range(7):
        house.visit(18, f"{10 + i}:00", f"A caller, number {i}", f"e{i}")
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("Who came to the door today?")
    assert said.startswith("Seven visits today. Here are the last five. At 12:00,")
    assert [s["event"] for s in page.shows[0]["steps"]] == ["e2", "e3", "e4", "e5", "e6"]
    said, _ = await house.ask("Who was at the door?")
    assert said == "At 16:00, a caller, number 6."


async def test_another_camera(hass, house, hass_admin_user):
    house.visit(17, "21:15", "Two people stood by the gate", "g1", camera="gate")
    house.visit(17, "22:15", "A fox walked past", "g2", camera="gate", kind="animal")
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("Who was at the gate last night?")
    assert said == "One visit last night. At 21:15, two people stood by the gate."
    said, _ = await house.ask("What happened at the gate last night?")
    assert said == "Two things last night. At 21:15, two people stood by the gate. At 22:15, a fox walked past."
    assert [len(s["steps"]) for s in page.shows] == [1, 2]


def sightings(house, monkeypatch, *rows, source="Frigate event history", camera="gate"):
    """Frigate's own record of people on a camera nothing writes notes about."""
    asked = []
    found = [{"id": f"{event}-first", "ids": [f"{event}-first", event], "start": at(day, clock).timestamp(), "snapshot_event_id": event,
              "analysis": None, "feedback": None, **more} for day, clock, event, more in reversed(rows)]

    async def activity(name, since, label, *, before=None):
        asked.append((name, label))
        return ([v for v in found if since <= v["start"] < before], source) if found else (None, None)

    events = house.rt.security_events
    monkeypatch.setattr(events, "async_activity", activity)
    monkeypatch.setattr(type(events), "tracking", property(lambda self: True))
    monkeypatch.setattr(events, "cameras", lambda: {camera})
    return asked


async def test_a_camera_without_written_notes_shows_what_frigate_kept(hass, house, hass_admin_user, monkeypatch):
    asked = sightings(house, monkeypatch, (17, "21:15", "g1", {}), (17, "22:40", "g2", {}),
                      (17, "22:50", "cat", {"feedback": {"value": "cat"}}), (17, "23:30", "g3", {}))
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, how = await house.ask("Who was at the gate last night?")
    assert how == "local"
    assert said == "The camera saw a person three times last night. At 21:15. At 22:40. At 23:30."
    show, = page.shows
    assert show["title"] == "Gate, last night"
    assert [(s["event"], s["camera"]) for s in show["steps"]] == [("g1", GATE), ("g2", GATE), ("g3", GATE)]
    assert asked == [(GATE, "person")]
    said, _ = await house.ask("What happened at the gate last night?")
    assert said.startswith("The camera saw a person three times last night.") and len(page.shows) == 2


async def test_many_sightings_are_not_counted_past_what_was_read(hass, house, hass_admin_user, monkeypatch):
    sightings(house, monkeypatch, *((18, f"{10 + i // 6}:{i % 6}5", f"g{i}", {}) for i in range(20)))
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("Who was at the gate today?")
    assert said.startswith("The camera saw a person at least 20 times today. Here are the last five. At ")
    assert [s["event"] for s in page.shows[0]["steps"]] == [f"g{i}" for i in range(15, 20)]


async def test_sightings_keep_to_the_cameras_and_notes_they_may_use(hass, house, hass_admin_user, monkeypatch):
    asked = sightings(house, monkeypatch, (17, "21:15", "g1", {}))
    page = Page(hass, hass_admin_user, names=["hallway"])
    house.rt.security_events.options = {**house.rt.security_events.options, "ignore_cameras": [GATE]}
    await house.ask("Who was at the gate last night?")
    assert not page.shows and not asked  # a camera left out in Settings
    house.rt.security_events.options = {**house.rt.security_events.options, "ignore_cameras": []}
    monkeypatch.setattr(type(house.rt.security_events), "tracking", property(lambda self: False))
    await house.ask("Who was at the gate last night?")
    assert not page.shows and not asked  # camera events switched off
    monkeypatch.setattr(type(house.rt.security_events), "tracking", property(lambda self: True))
    house.visit(17, "21:16", "Two people stood by the gate", "note", camera="gate")
    said, _ = await house.ask("Who was at the gate last night?")
    assert said == "One visit last night. At 21:16, two people stood by the gate." and not asked  # written notes say more


async def test_without_a_clip_or_a_screen_the_usual_answer_stands(hass, house, hass_admin_user):
    house.visit(18, "09:12", "A driver left a parcel")
    before, how = await house.ask("Who came to the door today?")
    page = Page(hass, hass_admin_user, names=["hallway"])
    assert (await house.ask("Who came to the door today?"))[0] == before and not page.shows  # nothing to see
    house.visit(18, "11:40", "Two children rang the bell", "two")
    assert "Two visits" in (await house.ask("Who came to the door today?"))[0]
    house.shows.configure({**house.rt.options, "show_answers": False})
    assert page.sent[-1] == {"close": True}
    count = len(page.sent)
    assert "Two visits" not in (await house.ask("Who came to the door today?"))[0] and len(page.sent) == count


async def test_a_camera_the_voice_or_the_screen_may_not_see(hass, house, hass_admin_user, hass_read_only_user):
    house.visit(18, "09:12", "A driver left a parcel", "one")
    hass_read_only_user.mock_policy({"entities": {"entity_ids": {"light.kitchen_light": True}}})
    page = Page(hass, hass_read_only_user, names=["hallway"])
    await house.ask("Who came to the door today?")
    assert not page.shows
    page = Page(hass, hass_admin_user, names=["hallway"])
    async_expose_entity(hass, "conversation", DOOR, False)
    await house.ask("Who came to the door today?")
    assert not page.shows


async def test_the_last_person_at_a_camera_without_notes(hass, house, hass_admin_user, monkeypatch):
    sightings(house, monkeypatch, (18, "09:15", "g1", {}), (18, "10:40", "g2", {"analysis": "A driver carrying a box."}))
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("Who was at the gate?")
    assert said == "The last person the camera saw was at 10:40, a driver carrying a box."
    assert [s["event"] for s in page.shows[0]["steps"]] == ["g2"]


@pytest.mark.parametrize("asked,plain", [
    ("Show me how cold the bedroom got last night", "how cold did the bedroom get last night"),
    ("can you show me how warm the kitchen was yesterday?", "how warm did the kitchen get yesterday"),
])
def test_show_me_how_cold_it_got(asked, plain):
    from custom_components.sentient.household_facts import requested
    assert sa.without_show(asked) == (plain, True)
    assert requested(plain) is not None


# --- why it was cold ----------------------------------------------------------------------------------------------------

async def cold_night(hass, freezer, *, window=True):
    """The bedroom's window is opened at 22:55 on the second night, and shut at 05:30."""
    registry = er.async_get(hass)
    entry = registry.async_get_or_create("binary_sensor", "test", "bed_window", suggested_object_id="bedroom_window", original_name="Bedroom window")
    registry.async_update_entity(entry.entity_id, area_id=ar.async_get(hass).async_get_area_by_name("Bedroom").id)
    async_expose_entity(hass, "conversation", entry.entity_id, True)
    from tests.household_day import BED_TEMP, HEATING, put

    def contact(state):
        hass.states.async_set(entry.entity_id, state, {"friendly_name": "Bedroom window", "device_class": "window"})

    for day, clock, what in ((18, "17:55", lambda: contact("off")), (18, "20:06", lambda: put(hass, HEATING, "idle")),
                             (18, "22:55", lambda: contact("on" if window else "off")), (19, "01:00", lambda: put(hass, BED_TEMP, 17)),
                             (19, "04:00", lambda: put(hass, BED_TEMP, 15.2)), (19, "05:30", lambda: contact("off")),
                             (19, "06:30", lambda: put(hass, BED_TEMP, 16))):
        freezer.move_to(at(day, clock))
        what()
    freezer.move_to(at(19, "08:00"))
    await async_wait_recording_done(hass)


async def test_why_it_was_cold_with_the_window_marked(hass, house, freezer, hass_admin_user):
    await cold_night(hass, freezer)
    page = Page(hass, hass_admin_user, names=["hallway"])
    for question in ("Why was it cold last night?", "Why was the bedroom so cold last night?"):
        said, how = await house.ask(question)
        assert how == "local"
        assert said == ("The bedroom fell from 19.5°C at 20:00 to 15.2°C by 04:00. The bedroom window was open from 22:55 to 05:30, "
                        "which is the likeliest reason. The heating was on for 6 minutes of that time.")
    show = page.shows[-1]
    assert show["title"] == "Bedroom, last night"
    assert show["steps"][0]["mark"]["v"] == 15.2 and [s.get("lane") for s in show["steps"]] == [None, 0, 1]
    assert [(lane["name"], lane["kind"], len(lane["spans"])) for lane in show["chart"]["lanes"]] == [("Bedroom window", "open", 1), ("Heating", "heat", 1)]
    points = show["chart"]["lines"][0]["points"]
    assert min(p[1] for p in points) == 15.2 and points == sorted(points)


async def test_no_reason_is_made_up(hass, house, freezer, hass_admin_user):
    await cold_night(hass, freezer, window=False)
    Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("Why was the bedroom cold last night?")
    assert "likeliest" not in said and said.endswith("I can't see a reason in the records: nothing I can read in there was open.")
    said, _ = await house.ask("Why was the living room cold last night?")
    assert "hardly changed" in said and "likeliest" not in said and "reason" not in said


async def test_the_temperature_itself(hass, house, hass_admin_user):
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, how = await house.ask("Show me the temperature in the bedroom last night")
    assert (said, how) == ("The bedroom was between 15.5°C and 19°C last night. It was lowest at 03:00.", "local")
    assert page.shows[0]["chart"]["lines"][0]["name"] == "Bedroom"


# --- beside the other answers -----------------------------------------------------------------------------------------------

async def test_a_chart_beside_an_answer_from_the_records(hass, house, hass_admin_user):
    alone, _ = await house.ask("How long was the heating on yesterday?")
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("How long was the heating on yesterday?")
    assert said == alone  # the words don't change
    show, = page.shows
    assert show["title"] == "Heating, yesterday" and show["steps"] == [{"text": said, "lane": 0}]
    assert len(show["chart"]["lanes"][0]["spans"]) == 2
    await house.ask("Was the heating on longer today than yesterday?")
    lanes = page.shows[-1]["chart"]["lanes"]
    assert [(lane["name"], len(lane["spans"])) for lane in lanes] == [("Today", 2), ("Yesterday", 2)]
    await house.ask("How cold did the bedroom get last night?")
    assert page.shows[-1]["steps"][0]["mark"]["v"] == 15.5
    await house.ask("What was the temperature in the bedroom at midnight?")
    assert page.shows[-1]["steps"][0]["mark"]["v"] == 17
    await house.ask("How long has the kitchen window been open?")
    assert page.shows[-1]["title"] == "Kitchen Window" and len(page.shows) == 5


async def test_a_single_time_or_number_is_only_shown_when_asked_for(hass, house, hass_admin_user):
    page = Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("How many times did the back door open today?")
    assert not page.shows
    assert (await house.ask("Show me how many times the back door opened today"))[1] == "ai"  # not a question it knows
    shown, how = await house.ask("Show me how often the back door was opened today")
    assert how == "ai" or shown == said
    await house.ask("Show me how long the back door was open today")
    shown, _ = await house.ask("Show me when did the back door last open today")
    assert "16:40" in shown and page.shows


async def test_beside_what_the_ai_looked_up(hass, house, hass_admin_user):
    from custom_components.sentient.llm_api import HistoryTool, VisitorsTool

    house.visit(18, "09:12", "A driver left a parcel", "one")
    page = Page(hass, hass_admin_user, names=["hallway"])
    context = llm.LLMContext("test", Context(), "en", "conversation", house.rooms.device)
    if house.rt.brain is not None:
        await HistoryTool().async_call(hass, llm.ToolInput("sentient_history", {"what": "Heating", "period": "yesterday", "summary": "totals"}), context)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert page.shows.pop()["wait"] == sa.WAIT_AI
        assert page.sent.pop()["show"]["title"] == "Heating, yesterday"
    found = await VisitorsTool().async_call(hass, llm.ToolInput("sentient_visitors", {}), context)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert found["logged_today"] == 1 and page.shows[-1]["steps"][0]["event"] == "one"
    house.shows.beside_lookup("clip", {"camera": DOOR}, {"what_happened": "A driver left a parcel.", "event_id": "one"}, context)
    house.shows.beside_lookup("clip", {"camera": DOOR}, {"error": "no clip"}, context)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [s["title"] for s in page.shows] == ["At the door, today", "Front door camera"]


# --- which screen ------------------------------------------------------------------------------------------------------

async def test_the_nearest_screen(hass, house, rooms, hass_admin_user, freezer):
    origin = sa.Origin(Context(), rooms.device, rooms.satellite)
    pick = lambda **more: house.shows.screen(replace(origin, **more) if more else origin)  # noqa: E731
    assert pick() is None
    upstairs = Page(hass, hass_admin_user, ids=["00:00:00:00:00:01"], names=["Some tablet"])
    assert pick() is None  # on another floor, nobody would see it
    hall = Page(hass, hass_admin_user, names=["Hallway"])
    assert pick() is hall.screen
    by_room = Page(hass, hass_admin_user, names=["Study tablet"])  # not a device here, but named after its room
    assert pick() is by_room.screen
    sa.seen(hass, by_room, True, True)
    assert pick() is hall.screen  # somebody's using that one
    assert pick(asked=True) is by_room.screen
    dr.async_get(hass).async_update_device(rooms.device, name_by_user="Speaking tablet")
    spoken_to = Page(hass, hass_admin_user, names=["Speaking Tablet"])
    sa.seen(hass, spoken_to, True, True)
    assert pick() is spoken_to.screen  # they're using it to ask
    for page in (hall, by_room, spoken_to, upstairs):
        page.subscriptions[1]()
    assert not hass.data[sa.SCREENS]


async def test_the_only_screen_when_the_house_has_no_floors(hass, house, rooms, hass_admin_user):
    for area in (rooms.study, rooms.hall):
        ar.async_get(hass).async_update(area, floor_id=None)
    page = Page(hass, hass_admin_user, names=["hallway"])
    assert house.shows.screen(sa.Origin(Context(), rooms.device, rooms.satellite)) is page.screen
    Page(hass, hass_admin_user, names=["upstairs"])
    assert house.shows.screen(sa.Origin(Context(), rooms.device, rooms.satellite)) is None


async def test_private_rooms_and_guests(hass, house, rooms, hass_admin_user):
    house.visit(18, "09:12", "A driver left a parcel", "one")
    page = Page(hass, hass_admin_user, names=["hallway"])
    origin = sa.Origin(Context(), rooms.device, rooms.satellite)
    profiles = house.rt.profiles
    private = {rooms.hall}
    keep = profiles.for_area
    profiles.for_area = lambda area: {"private": True} if area in private else keep(area)
    assert house.shows.screen(origin) is None  # a tablet in someone's private room isn't for the rest of the house
    private.clear()
    assert house.shows.screen(origin) is page.screen
    entry, = hass.config_entries.async_loaded_entries(DOMAIN)
    set_guest_mode(hass, entry, True)
    assert page.sent[-1] == {"close": True} and house.shows.screen(origin) is None


async def test_a_door_alert_takes_the_screen_back(hass, house, rooms, hass_admin_user, monkeypatch):
    page = Page(hass, hass_admin_user, names=["hallway"])
    origin = sa.Origin(Context(), rooms.device, rooms.satellite)
    await hass.services.async_call(DOMAIN, "reserve_tablet_camera", {"tablets": ["esphome.ks_hallway_notification"], "seconds": 40},
                                   blocking=True, context=Context(user_id=hass_admin_user.id))
    assert page.sent == [{"close": True}] and house.shows.screen(origin) is None
    clock = sa.monotonic()
    monkeypatch.setattr(sa, "monotonic", lambda: clock + 41)
    assert house.shows.screen(origin) is page.screen


async def test_a_phone_only_when_its_own_user_asks_to_be_shown(hass, house, hass_admin_user, hass_read_only_user):
    phone = Page(hass, hass_admin_user, wall=False)
    typed = dict(context=Context(user_id=hass_admin_user.id))
    await house.ask("How long was the heating on yesterday?", **typed)
    assert not phone.shows
    other = Page(hass, hass_read_only_user, wall=False)
    said, how = await house.ask("Show me the temperature in the bedroom last night", **typed)
    assert how == "local" and len(phone.shows) == 1 and not other.shows and "satellite" not in phone.shows[0]
    phone.screen.visible = False
    await house.ask("Show me the temperature in the bedroom last night", **typed)
    assert len(phone.shows) == 1


async def test_a_page_says_where_it_is(hass, house, hass_ws_client, hass_read_only_access_token):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "sentient/show/subscribe", "names": ["Hallway"], "ids": [], "wall": True, "visible": True})
    assert (await client.receive_json())["success"]
    screen, = hass.data[sa.SCREENS]
    await client.send_json_auto_id({"type": "sentient/show/seen", "visible": False, "touch": True})
    assert (await client.receive_json())["success"] and screen.used and not screen.visible
    house.shows.close()
    assert (await client.receive_json())["event"] == {"close": True}
    assert house.shows.diagnostics() == {"enabled": True, "shown": 0, "wall_screens": 1, "placed": 1}
    await client.close()
    await hass.async_block_till_done()
    assert not hass.data[sa.SCREENS]


def test_a_long_line_keeps_its_shape():
    start = dt_util.utcnow()
    points = [(start + timedelta(minutes=i), 20 + (i % 7) / 10 - (5 if i == 777 else 0)) for i in range(3000)]
    kept = sa._thin(points)
    assert len(kept) <= sa.MOST_POINTS + 2 and min(p[1] for p in kept) == 15 and kept == sorted(kept)


def test_unavailable_history_does_not_draw_a_false_open_span():
    from custom_components.sentient import household_facts as facts

    start = at(18, "08:00")
    end = start + timedelta(hours=8)
    rows = [SimpleNamespace(last_updated=start + timedelta(hours=h), state=value, attributes={})
            for h, value in ((0, "on"), (1, "unavailable"), (7, "off"))]
    result = facts.fold("binary_sensor", rows, start, end)
    rec = facts.Record("binary_sensor.window", "Window", start, end, now_on=False, since=None, **result)
    assert rec.seconds == 3600 and rec.partial
    assert not sa._complete(rec)
    assert sa.spans(rec) == []


@pytest.mark.parametrize("chosen", [False, True])
async def test_heating_controlled_from_another_room_is_told_but_only_blamed_when_it_heats_the_house(
        hass, house, freezer, hass_admin_user, monkeypatch, chosen):
    await cold_night(hass, freezer, window=False)
    from tests.household_day import HEATING
    living = ar.async_get(hass).async_get_area_by_name("Living room").id
    actual_area = sa.area_of
    monkeypatch.setattr(sa, "area_of", lambda hass, entity: living if entity == HEATING else actual_area(hass, entity))
    monkeypatch.setattr(sa, "_overlap", lambda *a: 0)  # not on at all while the room cooled
    if chosen:
        house.rt.options["heating_entities"] = [HEATING]
    Page(hass, hass_admin_user, names=["hallway"])
    said, _ = await house.ask("Why was the bedroom cold last night?")
    assert "eating was off while that happened" in said
    assert ("likeliest reason" in said) is chosen


async def test_forget_closes_a_previous_answer_on_the_tablet(hass, house, hass_ws_client):
    """A real privacy command must dismiss an already-delivered Sentient show."""
    house.visit(18, "09:12", "A driver left a parcel", "one")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "sentient/show/subscribe", "names": ["Hallway"],
                                   "ids": [], "wall": True, "visible": True})
    assert (await client.receive_json())["success"]
    said, route = await house.ask("Who came to the door today?")
    assert route == "local" and "parcel" in said
    delivered = (await client.receive_json())["event"]
    assert delivered["show"]["steps"][0]["event"] == "one"
    await client.send_json_auto_id({"type": "sentient/privacy/forget", "hours": 48})
    dismissed = await client.receive_json()
    assert dismissed.get("event") == {"close": True}
    result = await client.receive_json()
    assert result["success"] and not result["result"]["forgot"].get("database_error")
    assert not house.rt.visitors.log and not house.rt.clipwatch.items
    await client.close()


async def test_forget_closes_each_screen_and_discards_a_pending_answer(hass, house, rooms, hass_admin_user):
    import asyncio
    from custom_components.sentient.privacy import async_forget_recent
    from unittest.mock import patch

    first = Page(hass, hass_admin_user, names=["hallway"])
    other = Page(hass, hass_admin_user, names=["upstairs"])
    origin = sa.Origin(Context(), rooms.device, rooms.satellite)
    began, ready = asyncio.Event(), asyncio.Event()
    stale = sa.Show("Previous visit", [{"event": "old", "text": "Forgotten information"}], {DOOR})

    async def pending(*_):
        began.set()
        await ready.wait()
        return stale

    with patch.object(house.shows, "_visits", side_effect=pending):
        request = asyncio.create_task(house.shows.async_answer(sa.Ask("visits", "today", "door"), origin))
        await began.wait()
        gone = await async_forget_recent(house.rt)
        assert not gone.get("database_error")
        assert first.sent == other.sent == [{"close": True}]
        ready.set()
        assert await request is None
    assert not first.shows and not other.shows
    # Fresh explicit answers can still be shown; forgetting is not a display disable.
    assert house.shows.send(sa.Show("A new reading", [{"text": "New information"}], {DOOR}), origin)
    assert first.shows[0]["title"] == "A new reading" and not other.shows


@pytest.mark.parametrize("source_change", ["none", "url", "unknown", "second_server"])
@pytest.mark.parametrize("record_kind", ["clipwatch", "retained_event"])
async def test_tablet_visit_does_not_play_record_from_another_frigate_source(
        hass, house, hass_admin_user, source_change, record_kind):
    from unittest.mock import AsyncMock, patch
    from custom_components.sentient.frigate_source import camera_source, origin

    config = house.frigate
    binding = camera_source(hass, DOOR)
    assert binding is not None
    house.visit(18, "09:12", "A driver left a parcel", "same-id" if record_kind == "clipwatch" else None)
    if record_kind == "clipwatch":
        house.rt.clipwatch.items[0]["origin"] = origin(binding)
    else:
        events = house.rt.security_events
        events.options["security_event_evidence"] = True
        when = at(18, "09:12").timestamp()
        events.ingest({"id": "same-id", "camera": "front_door", "label": "person",
                       "start_time": when, "end_time": when + 5, "has_clip": True}, config)
        assert events.items["same-id"]["origin"] == origin(binding)

    if source_change == "url":
        hass.config_entries.async_update_entry(config, data={"url": "http://replacement.invalid"})
    elif source_change == "unknown":
        hass.config_entries.async_update_entry(config, data={})
    elif source_change == "second_server":
        MockConfigEntry(domain="frigate", data={"url": "http://other.invalid"}).add_to_hass(hass)
    page = Page(hass, hass_admin_user, names=["hallway"])
    # This test is about retained evidence. Never fetch another recording.
    with patch.object(house.rt.security_events, "async_activity", AsyncMock(return_value=(None, None))):
        await house.ask("Who came to the door today?")
    assert bool(page.shows) is (source_change == "none")
    if page.shows:
        assert page.shows[0]["steps"][0]["event"] == "same-id"
    assert house.rt.visitors.log  # old textual records are not deleted


async def test_legacy_tablet_clip_does_not_override_known_conflicting_source(hass, house, hass_admin_user):
    from custom_components.sentient.frigate_source import origin

    house.visit(18, "09:12", "A driver left a parcel", "same-id")
    legacy = house.rt.clipwatch.items[0]
    assert "origin" not in legacy
    assert house.shows.visits(DOOR, at(18, "08:00"), at(18, "13:00"))[0]["event"] == "same-id"
    house.rt.clipwatch.items.append({**legacy, "origin": origin((house.frigate.entry_id, "http://old.invalid", "front_door"))})
    assert house.shows.visits(DOOR, at(18, "08:00"), at(18, "13:00"))[0]["event"] is None
    assert "origin" not in legacy  # no retroactive attempt to assign a source


@pytest.mark.parametrize("change", [False, True])
async def test_tablet_sighting_does_not_rebind_after_history_lookup(hass, house, hass_admin_user, monkeypatch, change):
    from unittest.mock import AsyncMock

    sightings(house, monkeypatch, (17, "21:15", "g1", {}))
    original = house.rt.security_events.async_activity

    async def read(*args, **kwargs):
        found = await original(*args, **kwargs)
        if change:
            hass.config_entries.async_update_entry(house.frigate, data={"url": "http://replacement.invalid"})
        return found

    reader = AsyncMock(side_effect=read)
    monkeypatch.setattr(house.rt.security_events, "async_activity", reader)
    page = Page(hass, hass_admin_user, names=["hallway"])
    await house.ask("Who was at the gate last night?")
    assert bool(page.shows) is not change
    reader.assert_awaited()


@pytest.mark.parametrize("change", [False, True])
async def test_deferred_cached_lookup_only_plays_current_recorded_source(hass, house, rooms, change):
    from custom_components.sentient.frigate_source import origin

    binding = house.shows._proxy_source(DOOR)
    house.visit(18, "09:12", "A driver left a parcel", "same-id")
    house.rt.clipwatch.items[0]["origin"] = origin(binding)
    found = {"already_watched": [{"event_id": "same-id", "what": "A driver left a parcel."}]}
    if change:
        hass.config_entries.async_update_entry(house.frigate, data={"url": "http://replacement.invalid"})
    requested = sa.Origin(Context(), rooms.device, rooms.satellite)
    result = await house.shows._clips(DOOR, found, requested, binding)
    assert bool(result) is not change
    if change:
        # A new deferred call cannot reuse an earlier cached result merely
        # because its own request began after the server was replaced.
        current = house.shows._proxy_source(DOOR)
        assert await house.shows._clips(DOOR, found, requested, current) is None
        # The replacement source could legitimately reuse the identifier,
        # but a previously returned summary belongs to its original record.
        house.rt.clipwatch.items[0].update(origin=origin(current), summary="A different visit.")
        assert await house.shows._clips(DOOR, found, requested, current) is None
    else:
        assert result.steps[0]["event"] == "same-id"


@pytest.mark.parametrize("setting", [15, 20])
async def test_a_thermostat_that_never_says_it_is_firing_is_told_by_what_it_was_set_to(
        hass, house, freezer, hass_admin_user, setting):
    """The live fault: a thermostat with no heating action left the heating out of "why was it cold?" altogether."""
    from tests.household_day import BED_TEMP, HEATING, put

    def thermostat(target):
        hass.states.async_set(HEATING, "heat_cool", {"friendly_name": "Heating", "temperature": target, "current_temperature": 16})

    for day, clock, what in ((18, "19:58", lambda: thermostat(setting)), (19, "01:00", lambda: put(hass, BED_TEMP, 17)),
                             (19, "04:00", lambda: put(hass, BED_TEMP, 15.2)), (19, "04:30", lambda: thermostat(setting + 3)),
                             (19, "06:30", lambda: put(hass, BED_TEMP, 16))):
        freezer.move_to(at(day, clock))
        what()
    freezer.move_to(at(19, "08:00"))
    await async_wait_recording_done(hass)
    house.rt.options["heating_entities"] = [HEATING]
    Page(hass, hass_admin_user, names=["hallway"])
    said, how = await house.ask("Why was it cold in the bedroom last night?")
    assert how == "local"
    if setting == 15:
        assert "The heating was set to 15°C while that happened, which is the likeliest reason. It went up to 18°C at 04:30." in said
        assert "can't see a reason" not in said
    else:
        assert "The heating was set to 20°C while that happened. It went up to 23°C at 04:30." in said
        assert "likeliest" not in said and "can't see a reason" in said
