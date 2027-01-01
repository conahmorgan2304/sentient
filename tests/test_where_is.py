""""Where is the vacuum?" asked through Assist: the room, said without the AI, and the house on the nearest screen goes there."""
import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar, entity_registry as er

from custom_components.sentient import where_is
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.switch import set_guest_mode
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401
from tests.test_show_answers import AI, LIVE, Page, rooms  # noqa: F401


@pytest.fixture
async def house(hass, assist, rooms):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE)
    entities = er.async_get(hass)

    def thing(domain, slug, name, area, state="docked", expose=True):
        made = entities.async_get_or_create(domain, "test", slug, suggested_object_id=slug)
        if area:
            entities.async_update_entity(made.entity_id, area_id=area)
        hass.states.async_set(made.entity_id, state, {"friendly_name": name})
        async_expose_entity(hass, "conversation", made.entity_id, expose)
        return made.entity_id

    async def ask(text):
        said, _, _ = await turn(text, AI, AI, AI, **rooms.speaker)
        await hass.async_block_till_done(wait_background_tasks=True)
        return said, "ai" if provider.await_count else "local"

    return rt, thing, ask, rooms


def finds(page):
    return [m["find"] for m in page.sent if "find" in m]


@pytest.mark.parametrize("text,wanted", [
    ("Where is the vacuum?", "vacuum"), ("where's my robot vacuum", "robot vacuum"), ("Where are the fairy lights?", "fairy lights"),
    ("where the vacuum is", "vacuum"), ("where is it", None), ("why was it cold", None), ("where did I leave my keys", None),
])
def test_what_is_asked(text, wanted):
    assert where_is.requested(text) == wanted


async def test_the_room_is_said_and_the_screen_goes_there(hass, house, hass_admin_user):
    rt, thing, ask, rooms = house
    vacuum = thing("vacuum", "robbie", "Robbie", rooms.hall)
    page = Page(hass, hass_admin_user, names=["hallway"])
    assert await ask("Where is the vacuum?") == ("Robbie is in the Hallway. It's docked.", "local")
    assert finds(page) == [{"entity": vacuum, "room": "Hallway"}]
    said, _ = await ask("Show me where Robbie is")
    assert said.startswith("Robbie is in the Hallway.") and len(finds(page)) == 2


async def test_the_saved_layout_wins_over_the_area(hass, house, hass_admin_user):
    rt, thing, ask, rooms = house
    lamp = thing("light", "reading_lamp", "Reading lamp", rooms.hall, state="on")
    rt.options["sentient_dashboard_house_plan"] = {"rooms": [{"id": "lounge", "name": "Lounge"}, {"id": "nook", "name": "Nook", "of": "lounge"}],
                                          "places": {lamp: {"room": "nook", "p": [.5, .5]}}}
    assert await ask("where is the reading lamp") == ("Reading lamp is in the Lounge.", "local")


async def test_what_it_leaves_to_the_ai(hass, house):
    rt, thing, ask, rooms = house
    thing("switch", "a", "Heater", rooms.hall)
    thing("switch", "b", "Heater", rooms.landing)  # two of them: which one is for the AI to ask
    thing("vacuum", "hidden", "Secret sweeper", rooms.hall, expose=False)
    thing("light", "nowhere", "Loose lamp", None)
    for text in ("where is the heater", "where is the secret sweeper", "where is the loose lamp", "where is Dana"):
        assert (await ask(text))[1] == "ai", text


async def test_switched_off_and_guests(hass, house):
    rt, thing, ask, rooms = house
    thing("vacuum", "robbie", "Robbie", rooms.hall)
    rt.options["where_is"] = False
    assert (await ask("where is the vacuum"))[1] == "ai"
    rt.options["where_is"] = True
    entry, = hass.config_entries.async_loaded_entries(DOMAIN)
    set_guest_mode(hass, entry, True)
    assert (await ask("where is the vacuum"))[1] == "ai"
