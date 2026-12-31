"""Scoped read-only status: real Assist pipeline, registry scopes, no provider or service call."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry

from custom_components.sentient import household_facts as facts
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401


def device(hass, area, eid, value, name, cls=None, *, expose=True, platform="test", device_id=None, **attrs):
    domain, object_id = eid.split(".")
    registry = entity_registry.async_get(hass)
    entry = registry.async_get_or_create(domain, platform, eid, suggested_object_id=object_id,
                                         original_device_class=cls, device_id=device_id)
    registry.async_update_entity(entry.entity_id, area_id=area.id if area else None)
    async_expose_entity(hass, "conversation", entry.entity_id, expose)
    if value is not None:
        hass.states.async_set(entry.entity_id, value, {"friendly_name": name, "device_class": cls, **attrs})
    return entry.entity_id


@pytest.fixture
async def home(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, instant_answers=True, history_from_speakers=True)
    floors, areas = floor_registry.async_get(hass), area_registry.async_get(hass)
    down = floors.async_create("Ground floor", level=0, aliases={"Lower floor"})
    up = floors.async_create("First floor", level=1, aliases={"Bedrooms"})
    kitchen = areas.async_create("Kitchen", floor_id=down.floor_id, aliases={"Cookroom"})
    lounge = areas.async_create("Living room", floor_id=down.floor_id)
    bed = areas.async_create("Bedroom", floor_id=up.floor_id)
    landing = areas.async_create("Landing", floor_id=up.floor_id)
    garden = areas.async_create("Garden", floor_id=down.floor_id)
    rt.options["outdoor_areas"] = [garden.id]
    device(hass, kitchen, "light.kitchen_main", "on", "Kitchen ceiling")
    device(hass, kitchen, "light.kitchen_task", "off", "Kitchen task")
    device(hass, lounge, "light.lounge_main", "on", "Lounge lamp")
    device(hass, bed, "light.bed_main", "on", "Bed light")
    device(hass, landing, "light.landing_main", "off", "Landing light")
    device(hass, garden, "light.outdoor", "on", "Garden light")
    device(hass, garden, "binary_sensor.outdoor", "on", "Garden window", "window")
    device(hass, kitchen, "binary_sensor.kitchen_window", "on", "Kitchen window", "window")
    device(hass, lounge, "binary_sensor.lounge_window", "off", "Lounge window", "window")
    device(hass, bed, "binary_sensor.bed_window", "off", "Bedroom window", "window")
    device(hass, landing, "binary_sensor.landing_window", "off", "Landing window", "window")
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, down=down, up=up,
                           kitchen=kitchen, lounge=lounge, bed=bed, landing=landing,
                           context=Context(user_id=hass_admin_user.id))


@pytest.mark.parametrize(("text", "mode", "scope"), [
    ("Are any lights on upstairs?", "any", "upstairs"),
    ("Which windows are open downstairs?", "which", "downstairs"),
    ("How many lights are on in the kitchen?", "many", "kitchen"),
    ("Are all windows shut upstairs?", "all", "upstairs"),
    ("Are all lights off on the first floor right now?", "all", "first floor"),
    ("Which doors are closed in the kitchen at the moment?", "which", "kitchen"),
    ("How many lights are on right now in the kitchen?", "many", "kitchen"),
])
def test_exact_scope_grammar(text, mode, scope):
    q = facts.requested(text)
    assert q and q.kind == "list" and q.other == mode and q.scope == scope and q.current
    assert facts.follow_up("and yesterday?", q) is None
    assert facts.follow_up("How many times did it open today?", q) is None
    earlier = facts.requested("How many times did the back door open today?")
    assert facts.follow_up("And " + text, earlier) is None


@pytest.mark.parametrize("text", [
    "Don't tell me which windows are open downstairs",
    "Are any lights not on upstairs?",
    "Which windows are open downstairs and shut them?",
    "How many lights are on in the kitchen then turn them off?",
    "How many lights are on in the kitchen turn them off?",
    "Are all windows shut upstairs or downstairs?",
    "Are all lights on upstairs tomorrow?",
    "How many lights were on in the kitchen yesterday?",
    "Turn off all windows downstairs",
    "Are all lights open downstairs?",
    "Which rooms are warmest upstairs?",
])
def test_scope_grammar_does_not_capture_other_requests(text):
    assert facts.requested(text) is None


async def ask(h, text, **kwargs):
    said, _, _ = await h.turn(text, context=kwargs.pop("context", h.context), **kwargs)
    h.provider.assert_not_awaited()
    assert not h.actions
    return said


async def test_real_assist_uses_only_explicit_room_and_floor(hass, home, registered_speaker):
    h = home
    calls = []
    stop = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    assert await ask(h, "Are any lights on upstairs?") == "Yes. One light upstairs reports on: Bed light."
    assert await ask(h, "Which windows are open downstairs?") == "One window downstairs reports open: Kitchen window."
    assert await ask(h, "How many lights are on in the kitchen?") == "One light in the Kitchen reports on."
    assert await ask(h, "Are all windows shut upstairs?") == "Yes. Both registered windows upstairs report closed."
    assert await ask(h, "Are all lights off on the first floor?") == "No. One light on the First floor reports on: Bed light."
    assert await ask(h, "How many lights are off in the Cookroom?") == "One light in the Kitchen reports off."
    assert await ask(h, "Which windows are closed on the Bedrooms?") == (
        "Two windows on the First floor report closed: Bedroom window and Landing window.")
    assert await ask(h, "How many lights are on on the Lower floor?") == "Two lights on the Ground floor report on."
    device_id, satellite, _ = registered_speaker
    assert await ask(h, "Are any lights on upstairs?", context=Context(), device=device_id, satellite=satellite) == (
        "Yes. One light upstairs reports on: Bed light.")
    assert not calls
    stop()


async def test_all_closed_is_never_claimed_with_unknown_reading_but_quiet_online_contact_is_current(hass, home, freezer):
    h = home
    for state, extra in (("unknown", {}), ("unavailable", {}), ("off", {"restored": True}),
                         ("off", {"assumed_state": True}), ("off", {"device_class": "lock"})):
        attrs = {"friendly_name": "Bedroom window", "device_class": "window", **extra}
        hass.states.async_set("binary_sensor.bed_window", state, attrs)
        answer = await ask(h, "Are all windows shut upstairs?")
        assert not answer.startswith("Yes") and "can't verify all" in answer
        assert "Bedroom window" not in answer
    hass.states.async_set("binary_sensor.bed_window", "off", {"friendly_name": "Bedroom window", "device_class": "window"})
    freezer.tick(timedelta(minutes=31))
    # An event-driven quiet bedroom contact doesn't need a needless refresh.
    hass.states.async_set("binary_sensor.landing_window", "off", {"friendly_name": "Landing window", "device_class": "window"})
    answer = await ask(h, "Are all windows shut upstairs?")
    assert answer == "Yes. Both registered windows upstairs report closed."
    hass.states.async_set("binary_sensor.bed_window", "off", {"friendly_name": "Bedroom window", "device_class": "window"})
    assert await ask(h, "Are all windows shut upstairs?") == "Yes. Both registered windows upstairs report closed."


async def test_hidden_unexposed_missing_and_private_are_never_disclosed(hass, home):
    h = home
    reg = entity_registry.async_get(hass)
    hidden = device(hass, h.bed, "binary_sensor.hidden_window", "on", "Hidden secret window", "window")
    reg.async_update_entity(hidden, hidden_by=entity_registry.RegistryEntryHider.USER)
    device(hass, h.bed, "binary_sensor.unexposed_window", "on", "Unexposed window", "window", expose=False)
    device(hass, h.bed, "binary_sensor.missing_window", None, "Missing window", "window")
    answer = await ask(h, "Are all windows shut upstairs?")
    assert not answer.startswith("Yes") and "can't verify all" in answer
    for label in ("Hidden secret", "Unexposed", "Missing"):
        assert label not in answer
    answer = await ask(h, "Which windows are open upstairs?")
    assert answer.startswith("None of the windows I can verify") and "can't verify all" in answer
    h.rt.profiles.for_area = lambda area: {"private": True} if area == h.bed.id else None
    # A public-origin current contact query may read the exposed devices'
    # own state in a private room, but still not hidden/unshared/missing contacts.
    answer = await ask(h, "Which windows are open in the bedroom?")
    assert answer.startswith("None of the windows I can verify") and "can't verify all" in answer
    answer = await ask(h, "Are all windows shut upstairs?")
    assert not answer.startswith("Yes") and "can't verify all" in answer
    assert all(label not in answer for label in ("Hidden secret", "Unexposed", "Missing"))
    # A light's on/off state in a private room is current state too, as a window's is.
    assert await ask(h, "Which lights are on in the bedroom?") == "One light in the Bedroom reports on: Bed light."


async def test_scoped_state_respects_actual_entity_read_permission(hass, home):
    from homeassistant.auth.permissions.const import POLICY_READ

    h = home
    user = await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != "binary_sensor.bed_window" if policy == POLICY_READ else True):
        answer = await ask(h, "Are all windows shut upstairs?")
    assert not answer.startswith("Yes") and "can't verify all" in answer and "Bedroom window" not in answer


async def test_scope_collisions_never_broaden_to_any_other_device(hass, home):
    h = home
    floors, areas = floor_registry.async_get(hass), area_registry.async_get(hass)
    expected = "I can't identify that room or floor unambiguously. Please name one room or floor explicitly."
    assert await ask(h, "How many lights are on in the garage?") == expected
    floors.async_create("Kitchen", level=3)
    assert await ask(h, "How many lights are on in the kitchen?") == expected
    areas.async_create("Another cook room", aliases={"Cookroom"})
    assert await ask(h, "How many lights are on in the Cookroom?") == expected
    floors.async_create("Duplicate level", level=1)
    assert await ask(h, "Are any lights on upstairs?") == expected


async def test_group_wrappers_and_unrelated_domains_are_not_counted(hass, home):
    h = home
    device(hass, h.kitchen, "light.kitchen_group", "on", "Kitchen group", platform="group")
    device(hass, h.kitchen, "light.kitchen_wrapper", "on", "Another group", entity_id=["light.kitchen_main"])
    device(hass, h.kitchen, "binary_sensor.motion", "on", "Motion", "motion")
    device(hass, h.kitchen, "binary_sensor.bolt", "on", "Bolt", "lock")
    assert await ask(h, "How many lights are on in kitchen?") == "One light in the Kitchen reports on."
    assert await ask(h, "Which windows are open in kitchen?") == "One window in the Kitchen reports open: Kitchen window."


async def test_floor_coverage_includes_real_device_area_and_never_assumes_missing_floor_level(hass, home):
    h = home
    reg, devices = entity_registry.async_get(hass), device_registry.async_get(hass)
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    config = MockConfigEntry(domain="test")
    config.add_to_hass(hass)
    physical = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("test", "actual light")})
    devices.async_update_device(physical.id, area_id=h.kitchen.id)
    device(hass, None, "light.device_area_only", "on", "Another light", device_id=physical.id)
    assert await ask(h, "How many lights are on in kitchen?") == "Two lights in the Kitchen report on."
    devices.async_update_device(physical.id, area_id=h.bed.id)
    reg.async_update_entity("light.device_area_only", area_id=h.kitchen.id)
    h.rt.profiles.for_area = lambda area: {"private": True} if area == h.bed.id else None
    assert await ask(h, "How many lights are on in kitchen?") == "Two lights in the Kitchen report on."
    floor_registry.async_get(hass).async_create("Unlevelled")
    assert (await ask(h, "Are any lights on upstairs?")).startswith("I can't identify that room or floor")


async def test_empty_scope_and_unapproved_speaker_are_handled_locally(hass, home, registered_speaker):
    h = home
    area_registry.async_get(hass).async_create("Empty room")
    assert await ask(h, "How many lights are on in the Empty room?") == "I don't have usable light readings in the Empty room right now."
    h.rt.options["history_from_speakers"] = False
    device_id, satellite, _ = registered_speaker
    assert await ask(h, "Which windows are open downstairs?", context=Context(), device=device_id, satellite=satellite) == (
        "Please sign in to Home Assistant to check those device readings.")



async def test_positional_floor_scope_includes_all_known_above_ground_levels(hass, home):
    h = home
    floors, areas = floor_registry.async_get(hass), area_registry.async_get(hass)
    top = floors.async_create("Second floor", level=2)
    basement = floors.async_create("Basement", level=-1)
    attic = areas.async_create("Attic room", floor_id=top.floor_id)
    storage = areas.async_create("Cellar storage", floor_id=basement.floor_id)
    device(hass, attic, "light.attic_main", "on", "Attic light")
    device(hass, storage, "light.cellar_main", "on", "Cellar light")
    assert await ask(h, "Which lights are on upstairs?") == "Two lights upstairs report on: Attic light and Bed light."
    assert await ask(h, "How many lights are on downstairs?") == "Two lights downstairs report on."


async def test_partial_positive_result_is_a_lower_bound_not_exact_count(hass, home):
    h = home
    hass.states.async_set("binary_sensor.bed_window", "on", {"friendly_name": "Bedroom window", "device_class": "window"})
    device(hass, h.landing, "binary_sensor.unknown_window", "unavailable", "Unavailable window", "window")
    answer = await ask(h, "How many windows are open upstairs?")
    assert answer == "At least one window upstairs reports open. I can't verify all devices in that scope."
    answer = await ask(h, "Are all windows shut upstairs?")
    assert answer.startswith("No. One window upstairs reports open: Bedroom window.") and "can't verify all" in answer


@pytest.mark.parametrize("asked", [
    "And yesterday?", "And turn them off?", "And the other one?",
    "And upstairs or downstairs?", "And which windows are closed upstairs?",
    "How many times did it open today?",
])
def test_scope_followup_does_not_repurpose_other_requests(asked):
    prior = facts.requested("Which windows are open downstairs?")
    assert facts.follow_up(asked, prior) is None


async def test_scoped_local_followup_rechecks_new_floor_or_room(hass, home):
    reply, _, cid = await home.turn("Which windows are open downstairs?", context=home.context)
    assert "Kitchen window" in reply
    reply, _, cid = await home.turn("And upstairs?", context=home.context, cid=cid)
    assert reply == "None of the windows I can verify upstairs report open."
    home.provider.assert_not_awaited()
    hass.states.async_set("binary_sensor.bed_window", "on",
                          {"friendly_name": "Bedroom window", "device_class": "window"})
    reply, _, cid = await home.turn("And in the bedroom?", context=home.context, cid=cid)
    assert reply == "One window in the Bedroom reports open: Bedroom window."
    home.provider.assert_not_awaited()
    assert not home.actions


async def test_named_positional_floor_beats_unrelated_unlevelled_floor(hass, home):
    floors, areas = floor_registry.async_get(hass), area_registry.async_get(hass)
    # A real installation has these exact spellings and an unlevelled garden.
    down = floors.async_create("Down stairs", level=0)
    up = floors.async_create("Up stairs", level=1)
    garden = floors.async_create("Garden floor")
    kitchen = areas.async_create("New kitchen", floor_id=down.floor_id)
    bed = areas.async_create("New bedroom", floor_id=up.floor_id)
    outdoor = areas.async_create("Outdoor patio", floor_id=garden.floor_id)
    device(hass, kitchen, "binary_sensor.new_kitchen_window", "on", "New kitchen window", "opening")
    device(hass, bed, "binary_sensor.new_bed_window", "off", "New bedroom window", "opening")
    device(hass, outdoor, "binary_sensor.patio_window", "on", "Patio window", "opening")
    assert await ask(home, "Which windows are open downstairs?") == (
        "One window downstairs reports open: New kitchen window.")
    assert await ask(home, "Are all windows shut upstairs?") == "Yes. The registered window upstairs reports closed."
    areas.async_create("Other floor label", aliases={"Downstairs"})
    assert (await ask(home, "Which windows are open downstairs?")).startswith("I can't identify")


async def test_generic_opening_is_not_automatically_a_door_or_window(hass, home):
    h = home
    device(hass, h.kitchen, "binary_sensor.dining_window", "on", "Dining window sensor", "opening")
    device(hass, h.kitchen, "binary_sensor.kitchen_door", "off", "Kitchen door contact", "opening")
    device(hass, h.kitchen, "binary_sensor.garage_contact", "off", "Garage opening", "opening")
    ambiguous = device(hass, h.kitchen, "binary_sensor.ambiguous_window", "on", "Door contact", "opening")
    hidden = device(hass, h.kitchen, "binary_sensor.secret_window", "on", "Secret window", "opening")
    entity_registry.async_get(hass).async_update_entity(hidden, hidden_by=entity_registry.RegistryEntryHider.USER)
    reply = await ask(h, "Which windows are open in kitchen?")
    assert reply == ("At least two windows in the Kitchen report open: Dining window and Kitchen window."
                     " I can't verify all devices in that scope.")
    reply = await ask(h, "Are all doors shut in kitchen?")
    assert not reply.startswith("Yes") and "can't verify all" in reply
    assert "Door contact" not in reply and "Secret window" not in reply
    # A registry-vs-runtime conflicting class cannot become evidence either.
    hass.states.async_set(ambiguous, "on", {"friendly_name": "Other window", "device_class": "door"})
    reply = await ask(h, "Which doors are open in kitchen?")
    assert reply.startswith("None of the doors I can verify") and "can't verify all" in reply


async def test_known_open_quiet_private_target_contact_reported_first_through_assist(hass, home, freezer, registered_speaker):
    h = home
    # Reproduce the review using a registered, exposed and read-authorised
    # event-driven opening contact in a room configured for private memory.
    device(hass, h.bed, "binary_sensor.boys_room_window", "on", "Boys room window", "opening")
    h.rt.profiles.for_area = lambda area: {"private": True} if area == h.bed.id else None
    freezer.tick(timedelta(hours=4))
    assert await ask(h, "Are all windows shut upstairs?") == (
        "No. One window upstairs reports open: Boys room window.")
    assert await ask(h, "Is the boys room window open?") == "Yes, the Boys room window is open."
    assert await ask(h, "Which windows are open in the bedroom?") == (
        "One window in the Bedroom reports open: Boys room window.")
    device(hass, h.landing, "binary_sensor.missing_window", None, "Unverified window", "window")
    assert await ask(h, "Are all windows shut upstairs?") == (
        "No. One window upstairs reports open: Boys room window. I can't verify all devices in that scope.")
    device_id, satellite, _ = registered_speaker
    assert await ask(h, "Are all windows shut upstairs?", context=Context(), device=device_id, satellite=satellite) == (
        "No. One window upstairs reports open: Boys room window. I can't verify all devices in that scope.")
    assert await ask(h, "Is the boys room window open?", context=Context(), device=device_id, satellite=satellite) == (
        "Yes, the Boys room window is open.")
    # Unavailable is not a quiet contact. Do not retain or reconstruct open.
    hass.states.async_set("binary_sensor.boys_room_window", "unavailable",
                          {"friendly_name": "Boys room window", "device_class": "opening"})
    reply = await ask(h, "Are all windows shut upstairs?")
    assert not reply.startswith("Yes") and "can't verify all" in reply and "Boys room window" not in reply
    assert await ask(h, "Is the boys room window open?") == "I can't verify that opening or lock state."


async def test_private_target_contact_permission_and_origin_restrictions(hass, home, registered_speaker):
    from homeassistant.auth.permissions.const import POLICY_READ

    h = home
    sensor = device(hass, h.bed, "binary_sensor.private_window", "on", "Private window", "window")
    h.rt.profiles.for_area = lambda area: {"private": True} if area == h.bed.id else None
    user = await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != sensor if policy == POLICY_READ else True):
        result = await ask(h, "Are all windows shut upstairs?")
        assert not result.startswith("Yes") and "can't verify all" in result and "Private window" not in result
        assert await ask(h, "Is the private window open?") == "I can't verify that opening or lock state."
    async_expose_entity(hass, "conversation", sensor, False)
    result = await ask(h, "Are all windows shut upstairs?")
    assert not result.startswith("Yes") and "Private window" not in result
    assert await ask(h, "Is the private window open?") == "I can't verify that opening or lock state."
    async_expose_entity(hass, "conversation", sensor, True)
    h.rt.speech.guest_mode = True
    # No household lists in guest mode; named private room contact also withheld.
    assert await ask(h, "Are all windows shut upstairs?") == "I can't share those device readings here."
    assert await ask(h, "Is the private window open?") == "I can't verify that opening or lock state."
    h.rt.speech.guest_mode = False
    device_id, satellite, _ = registered_speaker
    h.rt.options["history_from_speakers"] = False
    assert await ask(h, "Is the private window open?", context=Context(), device=device_id, satellite=satellite) == (
        "I can't verify that opening or lock state.")
    h.rt.options["history_from_speakers"] = True
    h.rt.profiles.for_speaker = lambda _sat: {"private": True}
    assert await ask(h, "Are all windows shut upstairs?", context=Context(), device=device_id, satellite=satellite) == (
        "I can't share those device readings here.")
    assert await ask(h, "Is the private window open?", context=Context(), device=device_id, satellite=satellite) == (
        "I can't verify that opening or lock state.")


async def test_unshared_lights_are_out_of_scope_not_unknown(hass, home, freezer):
    h = home
    # Neither a non-exposed speaker ring nor a missing tablet backlight is
    # part of the set of lights shared with Assist.
    device(hass, h.kitchen, "light.speaker_ring", "on", "Speaker ring", expose=False)
    device(hass, h.lounge, "light.tablet_screen", None, "Tablet screen", expose=False)
    freezer.tick(timedelta(hours=2))
    assert await ask(h, "Which lights are on downstairs?") == (
        "Two lights downstairs report on: Kitchen ceiling and Lounge lamp.")
    assert await ask(h, "How many lights are on downstairs?") == "Two lights downstairs report on."
    hass.states.async_set("light.kitchen_task", "on", {"friendly_name": "Kitchen task", "device_class": None})
    assert await ask(h, "Are all lights on downstairs?") == "Yes. All three shared lights downstairs report on."
    # A genuinely shared but unavailable light is still incomplete evidence.
    async_expose_entity(hass, "conversation", "light.tablet_screen", True)
    reply = await ask(h, "Which lights are on downstairs?")
    assert reply.startswith("At least three lights") and "can't verify all" in reply and "Tablet screen" not in reply


def converted_light(hass, area, eid, value, name, source):
    """The actual HA Switch as X registry linkage (not a guessed name)."""
    entity = device(hass, area, eid, value, name, platform="switch_as_x")
    entity_registry.async_get(hass).async_update_entity_options(
        entity, "switch_as_x", {"entity_id": source, "invert": False})
    return entity


@pytest.fixture
async def converted_home(hass, home):
    h = home
    reg = entity_registry.async_get(hass)
    reg.async_remove("light.lounge_main")
    hass.states.async_remove("light.lounge_main")
    raw = device(hass, h.lounge, "switch.lounge_relay", "on", "Lounge relay", expose=False)
    reg.async_update_entity(raw, hidden_by=entity_registry.RegistryEntryHider.INTEGRATION)
    converted = converted_light(hass, h.lounge, "light.converted_lounge", "on", "Converted lounge lamp", raw)
    device(hass, h.kitchen, "light.tablet_screen", "on", "Tablet screen", expose=False)
    return h, raw, converted


async def test_switch_as_light_in_real_assist_floor_scope_and_named_query(hass, converted_home):
    h, raw, converted = converted_home
    from homeassistant.auth.permissions.const import POLICY_READ

    # The wrapper is independently shared. Its intentionally hidden source
    # is not itself voice-shared or read as another device.
    user = await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != raw if policy == POLICY_READ else True):
        assert await ask(h, "Which lights are on downstairs?") == (
            "Two lights downstairs report on: Converted lounge lamp and Kitchen ceiling.")
        assert await ask(h, "How many lights are on downstairs?") == "Two lights downstairs report on."
        assert await ask(h, "Is the converted lounge lamp on?") == "Yes, the Converted lounge lamp is on."
    # The exposed wrapper must itself be readable.
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != converted if policy == POLICY_READ else True):
        assert await ask(h, "Which lights are on downstairs?") == (
            "At least one light downstairs reports on: Kitchen ceiling. I can't verify all devices in that scope.")


async def test_switch_as_light_duplicate_aliases_count_once_even_with_uuid(hass, converted_home):
    h, raw, converted = converted_home
    reg = entity_registry.async_get(hass)
    alias = converted_light(hass, h.lounge, "light.other_lounge_alias", "on", "Other lounge alias", reg.async_get(raw).id)
    assert await ask(h, "Which lights are on downstairs?") == (
        "Two lights downstairs report on: Converted lounge lamp and Kitchen ceiling.")
    hass.states.async_set(alias, "off", {"friendly_name": "Other lounge alias"})
    assert await ask(h, "Which lights are on downstairs?") == (
        "At least one light downstairs reports on: Kitchen ceiling. I can't verify all devices in that scope.")
    hass.states.async_set(alias, "unavailable", {"friendly_name": "Other lounge alias"})
    reply = await ask(h, "Which lights are on downstairs?")
    assert reply.startswith("At least two lights") and "can't verify all" in reply and "Other lounge alias" not in reply


@pytest.mark.parametrize("problem", ["missing", "unavailable", "hidden", "bad_link", "group"])
async def test_switch_as_light_unverified_conversions_do_not_claim_exact_count(hass, converted_home, problem):
    h, raw, converted = converted_home
    reg = entity_registry.async_get(hass)
    if problem == "missing":
        hass.states.async_remove(converted)
    elif problem == "unavailable":
        hass.states.async_set(converted, "unavailable", {"friendly_name": "Converted lounge lamp"})
    elif problem == "hidden":
        reg.async_update_entity(converted, hidden_by=entity_registry.RegistryEntryHider.USER)
    elif problem == "bad_link":
        reg.async_update_entity_options(converted, "switch_as_x", {"entity_id": "switch.missing"})
    elif problem == "group":
        source = device(hass, h.lounge, "switch.group", "on", "Switch group", platform="group")
        reg.async_update_entity_options(converted, "switch_as_x", {"entity_id": source})
    assert await ask(h, "Which lights are on downstairs?") == (
        "At least one light downstairs reports on: Kitchen ceiling. I can't verify all devices in that scope.")


async def test_lights_in_a_private_room_are_never_left_out_of_all_off(hass, home, registered_speaker):
    """The live fault: a child's light was on and "are the lights off upstairs?" never counted it."""
    h = home
    h.rt.profiles.for_area = lambda area: {"private": True} if area == h.bed.id else None
    assert await ask(h, "Are all the lights off upstairs?") == (
        "No. One light upstairs reports on: Bed light.")
    assert await ask(h, "Are any lights on upstairs?") == "Yes. One light upstairs reports on: Bed light."
    device_id, satellite, _ = registered_speaker
    assert await ask(h, "Which lights are on upstairs?", context=Context(), device=device_id,
                     satellite=satellite) == "One light upstairs reports on: Bed light."
    h.rt.speech.guest_mode = True
    assert await ask(h, "Which lights are on upstairs?") == "I can't share those device readings here."


async def test_switch_as_light_from_a_private_room_counts(hass, converted_home):
    h, raw, converted = converted_home
    entity_registry.async_get(hass).async_update_entity(raw, area_id=h.bed.id)
    h.rt.profiles.for_area = lambda area: {"private": True} if area == h.bed.id else None
    assert await ask(h, "How many lights are on downstairs?") == "Two lights downstairs report on."


async def test_repeat_current_scoped_windows_rechecks_without_provider(hass, home):
    _, _, cid = await home.turn("Which windows are open downstairs?", context=home.context)
    hass.states.async_set("binary_sensor.kitchen_window", "off",
                          {"friendly_name": "Kitchen window", "device_class": "window"})
    said, _, cid = await home.turn("And now?", "The model was asked.", context=home.context, cid=cid)
    assert said == "None of the windows I can verify downstairs report open."
    home.provider.assert_not_awaited()
    hass.states.async_set("binary_sensor.kitchen_window", "unavailable",
                          {"friendly_name": "Kitchen window", "device_class": "window"})
    said, _, _ = await home.turn("What about now?", "The model was asked.", context=home.context, cid=cid)
    assert "can't verify all" in said and "Kitchen window" not in said
    home.provider.assert_not_awaited()
    assert not home.actions
