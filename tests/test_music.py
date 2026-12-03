"""Music by asking through Music Assistant: choices from their library, played in the right room."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.media_player.const import MediaPlayerEntityFeature
from homeassistant.core import Context, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.sessions import VoiceSession, current_session
from custom_components.sentient.voice_id import UNKNOWN_SPEAKER, current_speaker

OPTIONS = {"persona": "Nova", "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, monkeypatch, with_ma: bool = True, extra: dict | None = None):
    import custom_components.sentient.music as music

    monkeypatch.setattr(music, "ma_entry", lambda hass: "ma1" if with_ma else None)
    if with_ma:
        kitchen = ar.async_get(hass).async_create("Kitchen")
        er.async_get(hass).async_get_or_create("media_player", "music_assistant", "k1", suggested_object_id="kitchen_ma")
        er.async_get(hass).async_update_entity("media_player.kitchen_ma", area_id=kitchen.id)
        hass.states.async_set("media_player.kitchen_ma", "idle", {"friendly_name": "Kitchen speaker"})

        async def library(call: ServiceCall):
            if call.data["media_type"] == "playlist":
                return {"items": [{"name": "Sunday Chill", "uri": "library://playlist/1"}]}
            return {"items": [{"name": "Classic FM", "uri": "library://radio/2"}]}

        hass.services.async_register("music_assistant", "get_library", library, supports_response=SupportsResponse.ONLY)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **(extra or {})})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                assistant=None, device_id=None))


async def test_play_something_calm_in_the_kitchen(hass: HomeAssistant, monkeypatch) -> None:
    api = await _setup(hass, monkeypatch)
    played = async_mock_service(hass, "music_assistant", "play_media")
    choices = await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={"action": "choices"}))
    choices = getattr(choices, "data", choices)
    assert choices["playlists"][0]["name"] == "Sunday Chill" and choices["radios"][0]["name"] == "Classic FM"
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={
        "action": "play", "media": "library://playlist/1", "media_type": "playlist", "room": "kitchen"}))
    out = getattr(out, "data", out)
    assert out["on"] == "Kitchen speaker"
    assert played[0].data["media_id"] == "library://playlist/1" and played[0].data["entity_id"] in ("media_player.kitchen_ma", ["media_player.kitchen_ma"])


async def test_no_music_assistant_no_tool(hass: HomeAssistant, monkeypatch) -> None:
    api = await _setup(hass, monkeypatch, with_ma=False)
    assert "sentient_music" not in [t.name for t in api.tools]


async def test_room_with_several_players_picks_the_right_one(hass: HomeAssistant, monkeypatch) -> None:
    reg = er.async_get(hass)
    # The house talks through a Sonos; Music Assistant has its own player for the same device (same unique id).
    reg.async_get_or_create("media_player", "sonos", "RINCON_1", suggested_object_id="lounge_sonos")
    hass.states.async_set("media_player.lounge_sonos", "idle", {"friendly_name": "Lounge Sonos"})
    api = await _setup(hass, monkeypatch, extra={"speakers": ["media_player.lounge_sonos"]})
    areas = ar.async_get(hass)
    kitchen, lounge = areas.async_get_area_by_name("Kitchen"), areas.async_create("Lounge")
    reg.async_remove("media_player.kitchen_ma")
    # Music Assistant calls every player a speaker, so the TV box only differs by not being the house's speaker.
    for uid, obj, name, cls, state, area in (
        ("t1", "lounge_tv", "Lounge TV", "tv", "unavailable", lounge),
        ("b1", "lounge_box", "Lounge box", "speaker", "idle", lounge),
        ("RINCON_1", "lounge_ma", "Lounge", "speaker", "idle", lounge),
        ("t2", "kitchen_tv", "Kitchen TV", "tv", "idle", kitchen),
        ("s2", "kitchen_radio", "Kitchen radio", "speaker", "idle", kitchen),
        ("t3", "den_tv", "Den TV", "tv", "unavailable", areas.async_create("Den")),
    ):
        reg.async_get_or_create("media_player", "music_assistant", uid, suggested_object_id=obj)
        reg.async_update_entity(f"media_player.{obj}", area_id=area.id)
        hass.states.async_set(f"media_player.{obj}", state, {"friendly_name": name, "device_class": cls})
    played = async_mock_service(hass, "music_assistant", "play_media")

    async def play(room: str) -> str:
        out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={
            "action": "play", "media": "Metallica", "media_type": "artist", "room": room}))
        return getattr(out, "data", out)["on"]

    assert await play("lounge") == "Lounge"  # the house's own speaker, though the TV and the box come first
    assert await play("lounge box") == "Lounge box"  # still reachable by its own name
    assert await play("kitchen") == "Kitchen radio"  # no house speaker there: a speaker rather than a TV
    assert await play("den") == "Den TV"  # the only player there is still used, even off
    assert len(played) == 4


async def _alexa(hass: HomeAssistant, monkeypatch, on: bool = True, service: str | None = None):
    """No Music Assistant; two Echos through Alexa Media Player and a 'This Device' entry that can't play."""
    alexa = MockConfigEntry(domain="alexa_media", title="Alexa")
    alexa.add_to_hass(hass)
    monkeypatch.setattr(hass.config_entries, "async_loaded_entries",
                        lambda domain, _real=hass.config_entries.async_loaded_entries:
                        [alexa] if domain == "alexa_media" else _real(domain))
    reg, areas = er.async_get(hass), ar.async_get(hass)
    lounge, kitchen = areas.async_create("Living Room"), areas.async_create("Kitchen")
    for uid, oid, area, name in (("e1", "livingroom", lounge.id, "livingroom echo"), ("e2", "kitchen_echo", kitchen.id, "kitchen echo"),
                                 ("e3", "this_device_2", None, "This Device")):
        reg.async_get_or_create("media_player", "alexa_media", uid, suggested_object_id=oid)
        reg.async_update_entity(f"media_player.{oid}", area_id=area)
        hass.states.async_set(f"media_player.{oid}", "idle", {"friendly_name": name})
    extra = {"music_alexa": on, **({"music_alexa_service": service} if service else {})}
    return await _setup(hass, monkeypatch, with_ma=False, extra=extra)


async def test_spotify_through_the_living_room_echo(hass: HomeAssistant, monkeypatch) -> None:
    """Tested live 13 Nov: play_media with type SPOTIFY on the living room Echo played it."""
    api = await _alexa(hass, monkeypatch)
    played = async_mock_service(hass, "media_player", "play_media")
    choices = await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={"action": "choices"}))
    choices = getattr(choices, "data", choices)
    assert choices["service"] == "Spotify" and "This Device" not in choices["players"]
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={
        "action": "play", "media": "Chill Vibes", "media_type": "playlist", "room": "living room"}))
    out = getattr(out, "data", out)
    assert out["on"] == "livingroom echo"
    assert played[-1].data == {"entity_id": "media_player.livingroom", "media_content_type": "SPOTIFY",
                               "media_content_id": "playlist Chill Vibes"}


async def test_the_chosen_service_and_stopping_pauses_the_echo(hass: HomeAssistant, monkeypatch) -> None:
    api = await _alexa(hass, monkeypatch, service="AMAZON_MUSIC")
    played = async_mock_service(hass, "media_player", "play_media")
    paused = async_mock_service(hass, "media_player", "media_pause")
    await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={
        "action": "play", "media": "Coldplay", "media_type": "artist", "room": "kitchen"}))
    assert played[-1].data["media_content_type"] == "AMAZON_MUSIC"
    assert played[-1].data["media_content_id"] == "songs by Coldplay"
    await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={"action": "stop", "room": "kitchen"}))
    assert paused[-1].data["entity_id"] == "media_player.kitchen_echo"


async def test_music_through_alexa_is_off_until_switched_on(hass: HomeAssistant, monkeypatch) -> None:
    api = await _alexa(hass, monkeypatch, on=False)
    assert "sentient_music" not in [t.name for t in api.tools]


def test_what_the_echo_is_asked_for() -> None:
    from custom_components.sentient.music import ask_alexa_for

    assert ask_alexa_for("relaxing acoustic", None) == "relaxing acoustic"
    assert ask_alexa_for("my Discover Weekly playlist", "playlist") == "my Discover Weekly playlist"
    assert ask_alexa_for("Abbey Road", "album") == "the album Abbey Road"


async def test_music_through_alexa_wins_over_music_assistant(hass: HomeAssistant, monkeypatch) -> None:
    """Live 13 Nov: no Spotify Premium, so Music Assistant can't play Spotify; with Music through Alexa on, the
    Echos are used even with Music Assistant installed."""
    import custom_components.sentient.music as music

    api = await _alexa(hass, monkeypatch)
    monkeypatch.setattr(music, "ma_entry", lambda hass: "ma1")
    played = async_mock_service(hass, "media_player", "play_media")
    await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={
        "action": "play", "media": "relaxing acoustic", "room": "living room"}))
    assert played[-1].data["media_content_type"] == "SPOTIFY"


SOURCE = "media_player.lounge_ma"
DESTINATION = "media_player.studio_ma"
MA = "music_assistant"


@pytest.fixture
async def transfer_house(hass, monkeypatch):
    """Real Sentient API and HA registries, with an in-memory MA client and synthetic players."""
    assert await async_setup_component(hass, "homeassistant", {})
    ma = MockConfigEntry(domain=MA)
    ma.add_to_hass(hass)
    client = SimpleNamespace(connection=SimpleNamespace(connected=True), players={}, player_queues={})
    ma.runtime_data = SimpleNamespace(mass=client)
    loaded = {MA: [ma]}
    real_loaded_entries = hass.config_entries.async_loaded_entries
    monkeypatch.setattr(hass.config_entries, "async_loaded_entries",
                        lambda domain: loaded.get(domain) or real_loaded_entries(domain))
    registry, areas = er.async_get(hass), ar.async_get(hass)

    def player(entity, name, area, state, queue=None):
        player_id = entity.removeprefix("media_player.")
        registry.async_get_or_create("media_player", MA, player_id, config_entry=ma,
                                     suggested_object_id=player_id)
        registry.async_update_entity(entity, area_id=area.id)
        async_expose_entity(hass, "conversation", entity, True)
        hass.states.async_set(entity, state, {
            "friendly_name": name, "mass_player_type": "player", "active_queue": queue,
            "supported_features": int(MediaPlayerEntityFeature.GROUPING | MediaPlayerEntityFeature.VOLUME_SET),
        })
        client.players[player_id] = SimpleNamespace(
            player_id=player_id, active_source=queue, provider="synthetic_provider", powered=True,
            available=True, playback_state=state, active_group=None, synced_to=None, group_members=[],
            can_group_with={"studio_ma"} if entity == SOURCE else set(),
            output_protocols=[SimpleNamespace(is_native=True, available=True, output_protocol_id="native")],
            active_output_protocol="native" if queue else None,
        )
        client.player_queues[player_id] = SimpleNamespace(
            state=state, current_item=SimpleNamespace(queue_item_id="current-track") if queue else None,
        )

    lounge, studio = areas.async_create("Lounge"), areas.async_create("Studio")
    player(SOURCE, "Lounge speaker", lounge, "playing", "lounge_ma")
    player(DESTINATION, "Studio speaker", studio, "idle")
    sentient = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                               data={**OPTIONS, "music_transfer": True})
    sentient.add_to_hass(hass)
    assert await hass.config_entries.async_setup(sentient.entry_id)
    await hass.async_block_till_done()
    return SimpleNamespace(
        rt=sentient.runtime_data, client=client, player=player, lounge=lounge, studio=studio, loaded=loaded,
        transfer=async_mock_service(hass, MA, "transfer_queue"),
        join=async_mock_service(hass, "media_player", "join"),
        volume=async_mock_service(hass, "media_player", "volume_set"),
        stop=async_mock_service(hass, "media_player", "media_stop"),
        play=async_mock_service(hass, MA, "play_media"),
    )


async def _music_api(hass, *, user_id=None, device_id=None):
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(
        platform="test", context=Context(user_id=user_id), language="en", assistant=None, device_id=device_id,
    ))


async def _transfer(api, action="move", **args):
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_music", tool_args={"action": action, **args}))
    return getattr(out, "data", out)


def _set_state(hass, entity, state=None, **attrs):
    existing = hass.states.get(entity)
    hass.states.async_set(entity, state or existing.state, {**existing.attributes, **attrs})


@pytest.mark.parametrize("paused", [False, True])
async def test_native_transfer_and_queue_confirmation(hass, transfer_house, hass_admin_user, paused):
    house = transfer_house
    api = await _music_api(hass, user_id=hass_admin_user.id)
    if paused:
        _set_state(hass, SOURCE, "paused")
        house.client.player_queues["lounge_ma"].state = "paused"
    calls = []

    async def move(call):
        calls.append(call)
        original = house.client.player_queues["lounge_ma"]
        house.client.player_queues["studio_ma"].current_item = original.current_item
        original.current_item = None
        _set_state(hass, SOURCE, "idle", active_queue=None)
        if call.data["auto_play"]:
            _set_state(hass, DESTINATION, "playing", active_queue="studio_ma")

    hass.services.async_register(MA, "transfer_queue", move)
    # A paused queue can be named explicitly. Playing playback can be inferred when it is unique.
    out = await _transfer(api, room="Studio", **({"source": "Lounge speaker"} if paused else {}))
    assert out["status"] == "verified"
    assert out["to"] == "Studio speaker"
    assert len(calls) == 1
    assert calls[0].data == {"entity_id": DESTINATION, "source_player": SOURCE, "auto_play": not paused}
    assert calls[0].context.user_id == hass_admin_user.id
    assert hass.states.get(DESTINATION).state == ("idle" if paused else "playing")
    assert not house.join and not house.play and not house.stop


async def test_transfer_accepted_with_unconfirmed_state_only_dispatches_once(hass, transfer_house):
    house = transfer_house
    api = await _music_api(hass)
    first, second = await asyncio.gather(
        _transfer(api, room=DESTINATION), _transfer(api, room="Studio", source=SOURCE),
    )
    assert first["status"] == second["status"] == "attempted"
    assert "unconfirmed" in first["note"] and "Waiting" in second["note"]
    assert len(house.transfer) == 1 and not house.play and not house.stop


async def test_source_must_be_named_when_playback_is_ambiguous(hass, transfer_house):
    house = transfer_house
    den = ar.async_get(hass).async_create("Den")
    house.player("media_player.den_ma", "Den speaker", den, "paused", "den_ma")
    api = await _music_api(hass)
    assert "Name the source" in (await _transfer(api, room="Studio"))["error"]
    assert "Name the source" in (await _transfer(api, room="Studio", source="Somewhere"))["error"]
    out = await _transfer(api, room="Studio", source="Lounge")
    assert out["status"] == "attempted" and house.transfer[0].data["source_player"] == SOURCE


@pytest.mark.parametrize(("case", "error"), [
    ("same", "different destination"),
    ("missing", "exact destination"),
    ("ambiguous", "exact destination"),
    ("busy", "busy"),
    ("unavailable", "unavailable"),
    ("external_input", "active Music Assistant queue"),
    ("group", "individual speakers"),
    ("hidden_membership", "individual speakers"),
    ("other_server", "same Music Assistant server"),
    ("unsupported_service", "required Music Assistant action"),
])
async def test_transfer_rejects_unsafe_players(hass, transfer_house, case, error):
    house = transfer_house
    room = "Studio"
    if case == "same":
        room = "Lounge"
    elif case == "missing":
        room = "Stud"
    elif case == "ambiguous":
        house.player("media_player.second_studio", "Second speaker", house.studio, "idle")
    elif case == "busy":
        _set_state(hass, DESTINATION, "paused")
    elif case == "unavailable":
        _set_state(hass, DESTINATION, "unavailable")
    elif case == "external_input":
        _set_state(hass, SOURCE, active_queue=None)
    elif case == "group":
        _set_state(hass, SOURCE, mass_player_type="group")
    elif case == "hidden_membership":
        house.client.players["studio_ma"].active_group = "other_group"
    elif case == "other_server":
        other_ma = MockConfigEntry(domain=MA)
        other_ma.add_to_hass(hass)
        er.async_get(hass).async_update_entity(DESTINATION, config_entry_id=other_ma.entry_id)
    elif case == "unsupported_service":
        hass.services.async_remove(MA, "transfer_queue")
    assert error in (await _transfer(await _music_api(hass), room=room, source=SOURCE))["error"]
    assert not house.transfer and not house.play and not house.volume and not house.stop


@pytest.mark.parametrize("case", ["guest", "unknown_voice", "private_room", "quiet_room", "hidden_source",
                                  "never_touch", "read_only", "other_session", "off", "hush_no_volume"])
async def test_transfer_obeys_voice_and_house_safety(hass, transfer_house, hass_read_only_user, case):
    house = transfer_house
    context, speaker = None, None
    api = await _music_api(hass)
    if case == "guest":
        house.rt.speech.guest_mode = True
    elif case == "unknown_voice":
        house.rt.options["voice_id_unknown"] = True
        speaker = current_speaker.set(UNKNOWN_SPEAKER)
    elif case == "private_room":
        house.rt.profiles.items.enabled = lambda: [{"areas": [house.lounge.id], "private": True}]
    elif case == "quiet_room":
        house.rt.profiles.quiet = lambda entity: entity == DESTINATION
    elif case == "hidden_source":
        async_expose_entity(hass, "conversation", SOURCE, False)
    elif case == "never_touch":
        house.rt.options["never_entities"] = [DESTINATION]
    elif case == "read_only":
        api = await _music_api(hass, user_id=hass_read_only_user.id)
    elif case == "other_session":
        context = current_session.set(VoiceSession("other", ("another_device", None, None), None, running=True))
    elif case == "off":
        house.rt.options["music_transfer"] = False  # stale API instance cannot bypass the switch
    elif case == "hush_no_volume":
        house.rt.speech.hush_until = dt_util.utcnow() + timedelta(minutes=5)
    try:
        assert "error" in await _transfer(api, room="Studio")
    finally:
        if context is not None:
            current_session.reset(context)
        if speaker is not None:
            current_speaker.reset(speaker)
    assert not house.transfer and not house.join and not house.play and not house.volume and not house.stop


@pytest.mark.parametrize("action", ["move", "join"])
async def test_night_volume_requested_before_moving_or_joining(hass, transfer_house, action):
    house = transfer_house
    house.rt.speech.quiet_hours_now = lambda: True
    house.rt.options["night_volume"] = 15
    received = []

    async def playback(call):
        assert len(house.volume) == 1
        received.append(call)

    hass.services.async_register(*((MA, "transfer_queue") if action == "move" else ("media_player", "join")), playback)
    assert (await _transfer(await _music_api(hass), action, room="Studio"))["status"] == "attempted"
    assert len(received) == 1
    assert house.volume[0].data == {"entity_id": DESTINATION, "volume_level": 0.15}
    assert not house.play and not house.stop


async def test_transfer_checks_destination_again_after_setting_volume(hass, transfer_house):
    house = transfer_house
    house.rt.speech.quiet_hours_now = lambda: True
    house.rt.options["night_volume"] = 15

    async def volume(call):
        _set_state(hass, DESTINATION, "playing")

    hass.services.async_register("media_player", "volume_set", volume)
    assert "busy" in (await _transfer(await _music_api(hass), room="Studio"))["error"]
    assert not house.transfer and not house.stop and not house.play


@pytest.mark.parametrize("action", ["move", "join"])
async def test_native_service_failure_does_not_stop_restart_or_retry(hass, transfer_house, action):
    house = transfer_house
    domain, service = (MA, "transfer_queue") if action == "move" else ("media_player", "join")
    failed = async_mock_service(hass, domain, service, raise_exception=HomeAssistantError("receiver failed"))
    api = await _music_api(hass)
    assert "could not be confirmed" in (await _transfer(api, action, room="Studio"))["error"]
    assert (await _transfer(api, action, room="Studio"))["status"] == "attempted"
    assert len(failed) == 1 and not house.play and not house.stop
    assert hass.states.get(SOURCE).state == "playing"


async def test_rejects_alexa_even_with_music_assistant_available(hass, transfer_house):
    house = transfer_house
    api = await _music_api(hass)
    alexa = MockConfigEntry(domain="alexa_media")
    alexa.add_to_hass(hass)
    house.loaded["alexa_media"] = [alexa]
    er.async_get(hass).async_get_or_create("media_player", "alexa_media", "echo", config_entry=alexa)
    house.rt.options["music_alexa"] = True
    assert "selected music backend" in (await _transfer(api, room="Studio"))["error"]
    assert "wrong arguments" in (await _transfer(await _music_api(hass), room="Studio"))["error"]
    assert not house.transfer and not house.join and not house.play and not house.stop


@pytest.mark.parametrize("which", ["flag", "pair", "paused", "alternate_output", "missing_output", "off"])
async def test_join_requires_a_playing_queue_and_reported_pair_compatibility(hass, transfer_house, which):
    house = transfer_house
    if which == "flag":
        _set_state(hass, SOURCE, supported_features=0)
    elif which == "pair":
        house.client.players["lounge_ma"].can_group_with = set()
    elif which == "paused":
        _set_state(hass, SOURCE, "paused")
        house.client.player_queues["lounge_ma"].state = "paused"
    elif which == "alternate_output":
        house.client.players["studio_ma"].output_protocols.append(SimpleNamespace(is_native=False))
    elif which == "missing_output":
        del house.client.players["lounge_ma"].output_protocols
    else:
        _set_state(hass, DESTINATION, "off")
    assert "error" in await _transfer(await _music_api(hass), "join", room="Studio")
    assert not house.join and not house.transfer and not house.play and not house.stop


@pytest.mark.parametrize("report", ["home_assistant", "music_assistant"])
async def test_join_uses_the_current_queue_leader_and_reports_membership(hass, transfer_house, report):
    house = transfer_house
    calls = []

    async def join(call):
        calls.append(call)
        if report == "home_assistant":
            _set_state(hass, SOURCE, group_members=[SOURCE, DESTINATION])
        else:
            house.client.players["lounge_ma"].group_members = ["lounge_ma", "studio_ma"]

    hass.services.async_register("media_player", "join", join)
    api = await _music_api(hass)
    out = await _transfer(api, "join", room="Studio", source="Lounge")
    assert out["status"] == "verified" and "reports the destination" in out["note"]
    assert calls[0].data == {"entity_id": SOURCE, "group_members": [DESTINATION]}
    assert "already in" in (await _transfer(api, "join", room="Studio", source="Lounge"))["error"]
    assert len(calls) == 1
    assert not house.transfer and not house.stop and not house.play
    assert hass.states.get(SOURCE).state == "playing"
    assert house.client.player_queues["lounge_ma"].current_item.queue_item_id == "current-track"
