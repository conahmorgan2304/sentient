"""Music by asking — through Music Assistant, or through the Echos (Alexa Media Player).

"Play something calm in the kitchen": with Music Assistant, the voice gets the household's own playlists and
radio stations (favourites first) with sentient_music, picks the one that fits, and Sentient plays it on the
Music Assistant player in that room. With "Music through Alexa" on (it wins over Music Assistant), the Echo in that room is
asked to play it from the chosen service (Spotify, Amazon Music…) — by name, as if someone had asked the Echo,
since Alexa can't list a library. No AI call either way beyond the voice's own. The same rules as speaking apply: in quiet hours it plays at the night
volume, a room in its own quiet time is only used if the person asking is in it, and Sentient's
announcements turn the music down while they speak.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from math import isfinite
from time import monotonic
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components.media_player.const import MediaPlayerEntityFeature
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, llm
from homeassistant.util import dt as dt_util

from .const import CONF_MUSIC, CONF_MUSIC_TRANSFER, CONF_SPEAKERS, DOMAIN
from .presence import area_of

DOMAIN_MA = "music_assistant"
DOMAIN_ALEXA = "alexa_media"
CONF_MUSIC_ALEXA = "music_alexa"  # off: the Echos are never asked to play music
CONF_MUSIC_SERVICE = "music_alexa_service"
SERVICES = ("SPOTIFY", "AMAZON_MUSIC", "APPLE_MUSIC", "DEEZER", "TUNEIN", "IHEARTRADIO")
DEFAULT_SERVICE = "SPOTIFY"
CACHE = timedelta(hours=1)
KINDS = ("playlist", "radio")
ACTIVE_STATES = ("playing", "paused", "buffering")
IDLE_STATES = ("idle", "off", "on", "standby")
REPORT_GRACE = 10  # seconds to let the provider's updates catch up after a request
PLAY_CONFIRM_SECONDS = 8  # how long a play request waits for the player to report it started
# These releases capture the live queue position before stopping the source and forming the sync group.
GROUP_TRANSFER_VERSIONS = {"2.10.14", "2.10.15"}
SEEKABLE_TRACK_PROVIDERS = {"filesystem_local", "spotify", "ytmusic"}


def ma_entry(hass: HomeAssistant) -> str | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN_MA)
    return entries[0].entry_id if entries else None


def _platform_players(hass: HomeAssistant, platform: str) -> list[str]:
    reg = er.async_get(hass)
    return [e.entity_id for e in reg.entities.values() if e.platform == platform and e.domain == "media_player"
            and not e.disabled_by]


def players(hass: HomeAssistant) -> list[str]:
    return _platform_players(hass, DOMAIN_MA)


def alexa_players(hass: HomeAssistant) -> list[str]:
    """The Echos and speaker groups (Alexa Media Player) — a group like 'Upstairs' can be asked for by name —
    but not the 'This Device' entry for a phone or computer's Alexa app."""
    return [p for p in _platform_players(hass, DOMAIN_ALEXA) if "this_device" not in p]


def backend(hass: HomeAssistant, options: dict[str, Any]) -> str | None:
    """'alexa' (the Echos) when "Music through Alexa" is switched on, else 'ma' (Music Assistant), else None.

    Switching it on is the choice: Music Assistant being installed as well (for radio, say) mustn't quietly take
    over, since without Spotify Premium it can't play Spotify at all and the Echos can."""
    if options.get(CONF_MUSIC_ALEXA) and hass.config_entries.async_loaded_entries(DOMAIN_ALEXA) and alexa_players(hass):
        return "alexa"
    if ma_entry(hass) is not None:
        return "ma"
    return None


def ask_alexa_for(media: str, media_type: str | None) -> str:
    """What the Echo is asked to find: 'playlist Chill Vibes', 'songs by Coldplay', or what they said."""
    media = " ".join(str(media).split())
    if media_type == "playlist" and "playlist" not in media.lower():
        return f"playlist {media}"
    if media_type == "artist" and not media.lower().startswith(("songs by", "music by")):
        return f"songs by {media}"
    if media_type == "album" and "album" not in media.lower():
        return f"the album {media}"
    return media


def _own_speakers(hass: HomeAssistant) -> tuple[set[str], set[str]]:
    """Unique ids and names of the speakers Sentient is set to talk through."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    options = getattr(entries[0].runtime_data, "options", None) if entries else None
    reg, ids, names = er.async_get(hass), set(), set()
    for speaker in (options or {}).get(CONF_SPEAKERS) or []:
        if (entry := reg.async_get(speaker)) and entry.unique_id:
            ids.add(entry.unique_id)
        if st := hass.states.get(speaker):
            names.add(st.name.lower())
    return ids, names


def _best(hass: HomeAssistant, candidates: list[str]) -> str | None:
    """Of several players: one that's on, then the house's own speaker, then a speaker rather than a TV."""
    ids, names = _own_speakers(hass)
    reg = er.async_get(hass)

    def rank(player: str) -> tuple[bool, bool, bool]:
        st = hass.states.get(player)
        entry = reg.async_get(player)
        own = (entry is not None and entry.unique_id in ids) or (st is not None and st.name.lower() in names)
        return (st is None or st.state in ("unavailable", "unknown"), not own,
                st is None or st.attributes.get("device_class") != "speaker")

    return min(candidates, key=rank, default=None)


def player_in(hass: HomeAssistant, room: str | None = None, area_id: str | None = None,
              pool: list[str] | None = None) -> str | None:
    """The music player in that room (by name or area), else None; pool defaults to Music Assistant's."""
    areas = ar.async_get(hass)
    pool = players(hass) if pool is None else pool
    if room and area_id is None:
        low = room.strip().lower().removeprefix("the ")
        area_id = next((a.id for a in areas.async_list_areas() if a.name.lower() == low or low in a.name.lower()), None)
        if area_id is None:  # maybe they named the player itself
            return _best(hass, [p for p in pool if (st := hass.states.get(p)) and low in st.name.lower()])
    if area_id is None:
        return None
    return _best(hass, [p for p in pool if area_of(hass, p) == area_id])


def _player_names(hass: HomeAssistant, entry: er.RegistryEntry) -> set[str]:
    state = hass.states.get(entry.entity_id)
    return {value.casefold().removeprefix("the ") for value in (
        entry.entity_id, entry.name, *entry.aliases, state.name if state else None,
    ) if isinstance(value, str)}


def _named_player(hass: HomeAssistant, name: str, pool: list[str]) -> str | None:
    """Match one exact player or area for a handoff, where picking the best guess can stop music."""
    name = name.strip().casefold().removeprefix("the ")
    if not name or name.startswith("media_player."):
        return name if name in pool else None
    areas = {area.id for area in ar.async_get(hass).async_list_areas() if area.name.casefold() == name}
    reg = er.async_get(hass)
    matches = []
    for player in pool:
        entry = reg.async_get(player)
        if area_of(hass, player) in areas or name in _player_names(hass, entry):
            matches.append(player)
    return matches[0] if len(matches) == 1 else None


def _music_client(hass: HomeAssistant, entry_id: str | None) -> Any:
    """Use the MA integration's connected client cache. Never start a separate client."""
    entry = next((entry for entry in hass.config_entries.async_loaded_entries(DOMAIN_MA)
                  if entry.entry_id == entry_id), None)
    client = getattr(getattr(entry, "runtime_data", None), "mass", None)
    return client if client and getattr(getattr(client, "connection", None), "connected", False) else None


def _standalone(state: State, player: Any) -> bool:
    return (state.attributes.get("mass_player_type") == "player"
            and not state.attributes.get("group_members")
            and not getattr(player, "private", False)
            and all(not getattr(player, attr, None) for attr in ("active_group", "synced_to", "group_members")))


def _joined(source: State | None, player: Any, target_entity: str, target_id: str) -> bool:
    return (source is not None and source.state == "playing"
            and player is not None and not player.synced_to and not player.active_group
            and source.attributes.get("active_queue") == player.active_source == player.player_id
            and (target_entity in (source.attributes.get("group_members") or ())
                 or target_id in player.group_members))


def _single_native_output(player: Any) -> bool:
    """MA may restart a stream when grouping selects a different output protocol."""
    outputs = getattr(player, "output_protocols", ())
    return (len(outputs) == 1 and outputs[0].is_native and outputs[0].available
            and getattr(player, "active_output_protocol", None) in (None, outputs[0].output_protocol_id))


def _current_item(queue: Any) -> str | None:
    return getattr(getattr(queue, "current_item", None), "queue_item_id", None)


def _group_source_position(queue: Any) -> int:
    """Use the same live or parked clock that MA uses to transfer a seekable track."""
    item = queue.current_item
    # StreamDetails does not send allow_seek/can_seek over the wire. Check the loaded
    # provider and every mapped alternative against the providers with known track seeking.
    mappings = getattr(getattr(item, "media_item", None), "provider_mappings", ())
    stream_provider = getattr(getattr(item, "streamdetails", None), "provider", None)
    if (getattr(item, "media_type", None) != "track" or not getattr(item, "available", False)
            or not stream_provider or not any(mapping.provider_instance == stream_provider for mapping in mappings)
            or any(mapping.provider_domain not in SEEKABLE_TRACK_PROVIDERS for mapping in mappings)):
        raise ValueError("Music Assistant does not report a supported seekable track for this group handoff")
    position = queue.corrected_elapsed_time if queue.state == "playing" else queue.resume_pos or queue.elapsed_time
    if (queue.ended or queue.current_index is None or not 0 <= queue.current_index < queue.items
            or not item.duration or not isinstance(position, (int, float)) or not isfinite(position)
            or not 0 <= position < item.duration):
        raise ValueError("Music Assistant does not report a current track position for this group handoff")
    return int(position)


def _group_transfer_verified(hass: HomeAssistant, mass: Any, target_id: str, target: State,
                             members: dict[str, State], position: int, active: bool, elapsed: float) -> bool:
    """Require the group's live membership and queue, or proof of a quiet parked queue."""
    group = mass.players.get(target_id)
    queue = mass.player_queues.get(target_id)
    if (not group or not group.available or not queue or set(group.static_group_members) != members.keys()
            or set(group.group_members) != members.keys()):
        return False
    if active:
        return (target.state == "playing" and target.attributes.get("active_queue") == target_id
                and group.playback_state == queue.state == "playing" and group.active_source == target_id
                and position <= queue.elapsed_time <= position + elapsed + 1
                and all((player := mass.players.get(member_id)) is not None and player.available
                        and player.active_group == player.active_source == target_id
                        and player.playback_state == "playing" for member_id in members))
    return (target.state in IDLE_STATES and group.playback_state == queue.state == "idle"
            and queue.resume_pos == queue.elapsed_time == position
            and all((state := hass.states.get(member.entity_id)) is not None and state.state in IDLE_STATES
                    and (player := mass.players.get(member_id)) is not None and player.available
                    and player.playback_state == "idle"
                    and _standalone(state, player) for member_id, member in members.items()))


class Music:
    def __init__(self, hass: HomeAssistant, rt: Any) -> None:
        self.hass = hass
        self.rt = rt
        self._cache: tuple[Any, dict[str, list[dict[str, str]]]] | None = None
        self._transfer_lock = asyncio.Lock()
        self._awaiting_report: dict[str, float] = {}

    def _pool(self) -> list[str]:
        return alexa_players(self.hass) if backend(self.hass, self.rt.options) == "alexa" else players(self.hass)

    def player(self, room: str | None, device_id: str | None) -> str | None:
        """The player for that room, or the room the person asking is in."""
        if room:
            return player_in(self.hass, room, pool=self._pool())
        if device_id:
            from homeassistant.helpers import device_registry as dr

            device = dr.async_get(self.hass).async_get(device_id)
            if device is not None and device.area_id:
                return player_in(self.hass, area_id=device.area_id, pool=self._pool())
        return None

    async def async_stop(self, room: str | None, device_id: str | None) -> dict[str, Any]:
        player = self.player(room, device_id)
        if player is None:
            return {"error": "Which room?"}
        # an Echo pauses (Alexa has no stop that leaves it ready to resume); Music Assistant stops
        state = self.hass.states.get(player)
        if state is not None and state.state not in ACTIVE_STATES:
            return {"nothing_playing": state.name, "say": "Nothing was playing there, so there was nothing to stop."}
        service = "media_pause" if backend(self.hass, self.rt.options) == "alexa" else "media_stop"
        await self.hass.services.async_call("media_player", service, {"entity_id": player}, blocking=True)
        return {"stopped": player}

    def _transfer_access(self, llm_context: llm.LLMContext) -> str | None:
        from . import outside
        from .sessions import current_session
        from .voice_id import private_history

        if not self.rt.options.get(CONF_MUSIC, True) or not self.rt.options.get(CONF_MUSIC_TRANSFER):
            return "Moving or sharing music is switched off in Settings"
        if backend(self.hass, self.rt.options) != "ma":
            return "Moving or sharing music requires Music Assistant as the selected music backend"
        if private_history(self.rt, llm_context.device_id):
            return "Moving or sharing household playback is unavailable in this voice context"
        if (session := current_session.get()) is not None and (
            session.closed or session.forgotten or session.pending or session.clarification
            or not session.running or (session.owner[0], session.owner[2])
            != (llm_context.device_id, getattr(llm_context.context, "user_id", None))
        ):
            return "This conversation cannot move or share music"
        if outside.blocked(self.hass):
            return outside.REFUSED
        return None

    def _transfer_allowed(self, entity: er.RegistryEntry, user: Any, here: str | None) -> bool:
        from .llm_api import _exposed
        from .never import never_list

        profiles = self.rt.profiles
        room = area_of(self.hass, entity.entity_id)
        profile = profiles.for_area(room) if profiles is not None else None
        if (profile or {}).get("private") and room != here:
            return False
        reg = er.async_get(self.hass)
        for blocked in never_list(self.hass):
            if blocked in (entity.entity_id, entity.unique_id):
                return False
            if (other := reg.async_get(blocked)) is not None and (
                (entity.device_id and entity.device_id == other.device_id)
                or (other.domain == "media_player" and entity.unique_id == other.unique_id)
            ):
                return False
        return (
            _exposed(self.hass, entity.entity_id)
            and (user is None or (user.is_active and all(
                user.permissions.check_entity(entity.entity_id, policy) for policy in (POLICY_READ, POLICY_CONTROL)
            )))
        )

    def _group_handoff(self, mass: Any, origin: er.RegistryEntry, destination: er.RegistryEntry,
                       group_state: State, group: Any, name: str, user: Any, here: str | None,
                       playing: bool) -> dict[str, State]:
        """Resolve the fixed group and authorise every speaker before asking MA to form it."""
        hass = self.hass
        if name.strip().casefold().removeprefix("the ") not in _player_names(hass, destination):
            raise ValueError("Name the Music Assistant sync group exactly")
        if (getattr(getattr(mass, "server_info", None), "server_version", None) not in GROUP_TRANSFER_VERSIONS
                or group_state.attributes.get("mass_player_type") != "group" or group.type != "group"
                or group.player_id != destination.unique_id or group.provider != "sync_group"
                or group.private or group.power_control != "none"
                or "play_media" not in group.supported_features or "set_members" in group.supported_features):
            raise ValueError("This player is not a supported fixed Music Assistant sync group")
        member_ids = set(getattr(group, "static_group_members", ()))
        if len(member_ids) < 2 or group.player_id in member_ids or set(group.group_members) != member_ids:
            raise ValueError("Music Assistant does not report the fixed group's full membership")
        if origin.unique_id not in member_ids:
            raise ValueError("The source speaker must be a configured member of the named sync group")
        target_queue = mass.player_queues.get(destination.unique_id)
        if (group.active_group or group.synced_to or group.active_source not in (None, destination.unique_id)
                or group.playback_state != "idle"
                or not target_queue or not target_queue.available or target_queue.queue_id != destination.unique_id
                or target_queue.state != "idle" or target_queue.items or target_queue.current_item):
            raise ValueError("The destination group is busy or already has a queue")

        registry = er.async_get(hass)
        members = {}
        devices = {destination.device_id} if destination.device_id else set()
        source_player = mass.players.get(origin.unique_id)
        if not _single_native_output(source_player):
            raise ValueError("The group needs compatible individual speakers on the same native output")
        quiet = playing and self.rt.speech.quiet_now()
        night = self.rt.speech.volume_now() if quiet else None
        if quiet and night is None:
            raise ValueError("The house is quiet and no quiet volume is configured")
        for member_id in sorted(member_ids):
            entity_id = registry.async_get_entity_id("media_player", DOMAIN_MA, member_id)
            entry = registry.async_get(entity_id) if entity_id else None
            state = hass.states.get(entity_id) if entity_id else None
            member = mass.players.get(member_id)
            if (not entry or entry.disabled_by or entry.config_entry_id != destination.config_entry_id
                    or not state or not member or member.player_id != member_id or not member.available
                    or (entry.device_id and entry.device_id in devices)):
                raise ValueError("A member of this sync group could not be identified on the same Music Assistant server")
            if not self._transfer_allowed(entry, user, here):
                raise ValueError("A speaker in this sync group is restricted or is not exposed to Assist")
            if (not _standalone(state, member) or member.type != "player" or member.powered is not True
                    or not _single_native_output(member) or "set_members" not in member.supported_features
                    or member.provider != source_player.provider
                    or member.output_protocols[0].protocol_domain != source_player.output_protocols[0].protocol_domain
                    or not (member_ids - {member_id}) <= set(member.can_group_with)):
                raise ValueError("The group needs compatible individual speakers on the same native output")
            if member_id != origin.unique_id and (
                state.state not in IDLE_STATES or member.playback_state != "idle"
                or member.active_source not in (None, member_id)
                or getattr(mass.player_queues.get(member_id), "state", None) != "idle"
            ):
                raise ValueError("A speaker in the destination group is busy")
            if night is not None:
                ha_level = state.attributes.get("volume_level")
                ma_level = member.volume_level
                if (member.volume_control != "native" or not isinstance(ha_level, (float, int))
                        or not isinstance(ma_level, int) or not (0 <= ha_level <= night and 0 <= ma_level / 100 <= night)):
                    raise ValueError("Every speaker in the group must already be at or below the quiet volume")
            if entry.device_id:
                devices.add(entry.device_id)
            members[member_id] = state
        if set(group_state.attributes.get("group_members") or ()) != {state.entity_id for state in members.values()}:
            raise ValueError("Home Assistant does not report the fixed group's full membership")

        profiles = self.rt.profiles
        if profiles is not None and any(profiles.quiet(state.entity_id) and area_of(hass, state.entity_id) != here
                                       for state in (group_state, *members.values())):
            raise ValueError("A room in the destination group is in its quiet time")
        return members

    async def async_transfer(self, action: str, room: str | None, source: str | None,
                             llm_context: llm.LLMContext) -> dict[str, Any]:
        """Transfer the source queue or join an idle compatible speaker to its playback."""
        async with self._transfer_lock:
            return await self._async_transfer(action, room, source, llm_context)

    async def _async_transfer(self, action: str, room: str | None, source: str | None,
                              llm_context: llm.LLMContext) -> dict[str, Any]:
        hass = self.hass
        if error := self._transfer_access(llm_context):
            return {"error": error}
        context = llm_context.context
        user_id = getattr(context, "user_id", None)
        user = await hass.auth.async_get_user(user_id) if user_id else None
        if user_id and user is None:
            return {"error": "The Home Assistant user is not authorised"}
        if error := self._transfer_access(llm_context):
            return {"error": error}
        joining = action == "join"
        pool = players(hass)
        target_entity = _named_player(hass, room, pool) if room else None
        if target_entity is None:
            return {"error": "Name one exact destination speaker or sync group, or a room with one Music Assistant player"}
        if source is not None:
            source_entity = _named_player(hass, source, pool)
        else:
            active = [entity for entity in pool if (state := hass.states.get(entity)) and state.state in ACTIVE_STATES]
            source_entity = active[0] if len(active) == 1 else None
        if source_entity is None:
            return {"error": "Name the source speaker for the current Music Assistant queue"}
        if source_entity == target_entity:
            return {"error": "Choose a different destination speaker"}

        registry = er.async_get(hass)
        origin, destination = registry.async_get(source_entity), registry.async_get(target_entity)
        if origin.device_id and origin.device_id == destination.device_id:
            return {"error": "Choose a different destination speaker"}
        device = dr.async_get(hass).async_get(llm_context.device_id) if llm_context.device_id else None
        here = device.area_id if device else None
        if not all(self._transfer_allowed(entity, user, here) for entity in (origin, destination)):
            return {"error": "One of those speakers is restricted or is not exposed to Assist"}

        if origin.config_entry_id != destination.config_entry_id:
            return {"error": "Choose speakers on the same Music Assistant server"}
        mass = _music_client(hass, origin.config_entry_id)
        if mass is None:
            return {"error": "Music Assistant player and queue reports are unavailable"}
        source_id, target_id = origin.unique_id, destination.unique_id

        def preflight() -> tuple[State, State, str, dict[str, State], int | None]:
            if error := self._transfer_access(llm_context):
                raise ValueError(error)
            if not all(self._transfer_allowed(entity, user, here) for entity in (origin, destination)):
                raise ValueError("One of those speakers is restricted or is not exposed to Assist")
            if _music_client(hass, origin.config_entry_id) is not mass:
                raise ValueError("Music Assistant player and queue reports are unavailable")
            src, dst = hass.states.get(source_entity), hass.states.get(target_entity)
            src_player, dst_player = mass.players.get(source_id), mass.players.get(target_id)
            src_queue = mass.player_queues.get(source_id)
            item_id = _current_item(src_queue)
            if (src is None or src.state not in ("playing", "paused") or (joining and src.state != "playing")
                    or src.attributes.get("active_queue") != source_id or not item_id
                    or src.state != src_queue.state or not (src_player and src_player.available)
                    or src_player.active_source != source_id):
                raise ValueError("The source does not report its own active Music Assistant queue")
            if dst is None or not (dst_player and dst_player.available) or dst.state in ("unknown", "unavailable"):
                raise ValueError("The destination speaker is unavailable")
            group_destination = (dst.attributes.get("mass_player_type") == "group"
                                 or getattr(dst_player, "type", None) == "group")
            if joining and not group_destination and _joined(src, src_player, target_entity, target_id):
                raise ValueError("The destination speaker is already in that playback group")
            if dst.state not in IDLE_STATES or dst_player.playback_state in ACTIVE_STATES:
                raise ValueError("The destination speaker is busy")
            if group_destination:
                if (not _standalone(src, src_player) or src_player.playback_state != src.state
                        or not src_queue.available or src_queue.queue_id != source_id):
                    raise ValueError("Choose an individual source speaker with its own queue for this sync group")
                members = self._group_handoff(mass, origin, destination, dst, dst_player, room or "", user, here,
                                              src.state == "playing")
                return src, dst, item_id, members, _group_source_position(src_queue)
            if not (_standalone(src, src_player) and _standalone(dst, dst_player)):
                raise ValueError("Choose two individual speakers that are not already grouped")
            if joining and (
                not src.attributes.get("supported_features", 0) & MediaPlayerEntityFeature.GROUPING
                or target_id not in (getattr(src_player, "can_group_with", None) or ())
                or src_player.provider != dst_player.provider
                or not (_single_native_output(src_player) and _single_native_output(dst_player))
                or dst.state == "off" or dst_player.powered is False
            ):
                raise ValueError("Music Assistant does not report that these speakers can join on the current output")
            profiles = self.rt.profiles
            if profiles is not None and profiles.quiet(target_entity) and area_of(hass, target_entity) != here:
                raise ValueError("The destination room is in its quiet time")
            return src, dst, item_id, {}, None

        try:
            src, dst, item_id, members, position = preflight()
            join_speaker = joining and not members
            domain, service = ("media_player", "join") if join_speaker else (DOMAIN_MA, "transfer_queue")
            if not hass.services.has_service(domain, service):
                return {"error": "This Home Assistant setup does not have the required Music Assistant action"}
            affected = {source_entity, target_entity, *(state.entity_id for state in members.values())}
            now = monotonic()
            self._awaiting_report = {entity: until for entity, until in self._awaiting_report.items() if until > now}
            if self._awaiting_report.keys() & affected:
                return {"status": "attempted", "note": "Waiting for a recent Music Assistant request to be reported"}
            if not members and src.state == "playing" and self.rt.speech.quiet_now():
                quiet_volume = self.rt.speech.volume_now()
                if quiet_volume is None:
                    return {"error": "The house is quiet and no quiet volume is configured"}
                if not dst.attributes.get("supported_features", 0) & MediaPlayerEntityFeature.VOLUME_SET:
                    return {"error": "The destination cannot be set to the quiet volume"}
                await hass.services.async_call("media_player", "volume_set",
                                               {"entity_id": target_entity, "volume_level": quiet_volume},
                                               blocking=True, context=context)
                src_after, _, item_after, members_after, _ = preflight()
                if src_after.state != src.state or item_after != item_id or members_after:
                    return {"error": "Playback changed while setting the quiet volume. Ask again about the current music"}
        except ValueError as err:
            return {"error": str(err)}
        except (HomeAssistantError, TimeoutError):
            return {"error": "Home Assistant could not set the quiet volume"}

        data = {"group_members": [target_entity]} if join_speaker else {
            "source_player": source_entity, "auto_play": src.state == "playing",
        }
        try:
            await hass.services.async_call(domain, service, data, blocking=True, context=context,
                                           target={"entity_id": source_entity if join_speaker else target_entity})
        except (HomeAssistantError, TimeoutError):
            return {"error": "Music Assistant reported an error. The playback change could not be confirmed"}
        finally:
            self._awaiting_report.update(dict.fromkeys(affected, monotonic() + REPORT_GRACE))

        target_state = hass.states.get(target_entity)
        if join_speaker:
            verified = _joined(hass.states.get(source_entity), mass.players.get(source_id), target_entity, target_id)
        elif position is not None:
            source_queue = mass.player_queues.get(source_id)
            verified = (target_state is not None and source_queue is not None and not source_queue.items
                        and _current_item(source_queue) is None
                        and _current_item(mass.player_queues.get(target_id)) == item_id
                        and _group_transfer_verified(hass, mass, target_id, target_state, members, position,
                                                     src.state == "playing", monotonic() - now))
        else:
            verified = (_current_item(mass.player_queues.get(target_id)) == item_id
                        and _current_item(mass.player_queues.get(source_id)) is None
                        and target_state is not None and (
                            target_state.state in (*IDLE_STATES, "paused") if src.state == "paused"
                            else target_state.state == "playing" and target_state.attributes.get("active_queue") == target_id
                        ))
        if verified:
            for entity_id in affected:
                self._awaiting_report.pop(entity_id)
            result = {"status": "verified", "from": src.name, "to": dst.name}
            if join_speaker:
                return {**result, "note": "The source speaker reports the destination in its playback group"}
            if src.state == "paused":
                return {**result, "note": "The queue moved without starting playback"}
            if members:
                return {**result, "note": "Music Assistant reports the transferred queue playing at its current position on the sync group"}
            return {**result, "note": "The destination reports playing the transferred queue"}
        return {"status": "attempted", "note": "Home Assistant accepted the request. The playback change is unconfirmed"}

    async def async_choices(self) -> dict[str, Any]:
        if backend(self.hass, self.rt.options) == "alexa":
            service = str(self.rt.options.get(CONF_MUSIC_SERVICE) or DEFAULT_SERVICE).replace("_", " ").title()
            return {"service": service, "players": [st.name for p in alexa_players(self.hass) if (st := self.hass.states.get(p))],
                    "note": f"Through the Echos, {service} plays whatever is asked for by name — a playlist, an artist, "
                            "a song or a mood ('relaxing acoustic'). Alexa can't list the library, so use their words."}
        entry = ma_entry(self.hass)
        if entry is None:
            return {"error": "Music Assistant isn't set up"}
        now = dt_util.utcnow()
        if self._cache and now - self._cache[0] < CACHE:
            return self._cache[1]
        out: dict[str, Any] = {}
        for kind in KINDS:
            seen: dict[str, dict[str, str]] = {}
            for favourite in (True, False):
                try:
                    resp = await self.hass.services.async_call(
                        DOMAIN_MA, "get_library",
                        {"config_entry_id": entry, "media_type": kind, "favorite": favourite, "limit": 40},
                        blocking=True, return_response=True,
                    )
                except Exception:  # noqa: BLE001 - one kind failing still leaves the other
                    continue
                for item in (resp or {}).get("items", []):
                    if item.get("uri") and item.get("name") and item["uri"] not in seen:
                        seen[item["uri"]] = {"name": item["name"], "uri": item["uri"], **({"favourite": "yes"} if favourite else {})}
            out[kind + "s"] = list(seen.values())[:40]
        out["players"] = [st.name for p in players(self.hass) if (st := self.hass.states.get(p))]
        self._cache = (now, out)
        return out

    async def async_play(self, media: str, media_type: str | None, room: str | None, device_id: str | None,
                         radio_mode: bool = False) -> dict[str, Any]:
        speech = self.rt.speech
        here = None
        if device_id:
            from homeassistant.helpers import device_registry as dr

            device = dr.async_get(self.hass).async_get(device_id)
            here = device.area_id if device else None
        how = backend(self.hass, self.rt.options)
        pool = alexa_players(self.hass) if how == "alexa" else players(self.hass)
        player = player_in(self.hass, room, pool=pool) if room else player_in(self.hass, area_id=here, pool=pool)
        if player is None:
            names = [st.name for p in pool if (st := self.hass.states.get(p))]
            return {"error": "No Echo in that room" if how == "alexa" else "No Music Assistant player in that room",
                    "players": names}
        profiles = getattr(self.rt, "profiles", None)
        if profiles is not None and profiles.quiet(player) and area_of(self.hass, player) != here:
            return {"error": "That room is in its quiet time — only play there if the person asking is in it"}
        if speech.quiet_now() and (night := speech.volume_now()) is not None:
            await self.hass.services.async_call("media_player", "volume_set",
                                                {"entity_id": player, "volume_level": night}, blocking=True)
        if how == "alexa":
            service = str(self.rt.options.get(CONF_MUSIC_SERVICE) or DEFAULT_SERVICE)
            await self.hass.services.async_call("media_player", "play_media", {
                "entity_id": player, "media_content_type": service if service in SERVICES else DEFAULT_SERVICE,
                "media_content_id": ask_alexa_for(media, media_type)}, blocking=True)
        else:
            data: dict[str, Any] = {"media_id": media}
            if media_type:
                data["media_type"] = media_type
            if radio_mode:
                data["radio_mode"] = True
            await self.hass.services.async_call(DOMAIN_MA, "play_media", data, target={"entity_id": player}, blocking=True)
        started = await self._started(player)
        st = self.hass.states.get(player)
        quiet = {"quiet": "played at the night volume (quiet hours)"} if speech.quiet_now() else {}
        if not started:
            return {"status": "attempted", "asked_for": media, "on": st.name if st else player, **quiet,
                    "say": "The player hasn't started playing it. Say you've asked it to play but it hasn't "
                           "started yet; never say it's playing."}
        return {"status": "verified", "playing": media, "on": st.name if st else player, **quiet}

    async def _started(self, player: str) -> bool:
        """Wait briefly for the player to report playing: a request accepted isn't music heard."""
        deadline = monotonic() + PLAY_CONFIRM_SECONDS
        while True:
            state = self.hass.states.get(player)
            if state is not None and state.state in ("playing", "buffering"):
                return True
            if monotonic() >= deadline:
                return False
            await asyncio.sleep(0.25 if PLAY_CONFIRM_SECONDS >= 1 else 0.01)
