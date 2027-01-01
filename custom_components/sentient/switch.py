"""Switches: hush the house for a while, guest mode, the chime and disco mode."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from . import SentientConfigEntry
from .const import CONF_CHIME, DOMAIN, EVENT_MODE_CHANGED

DEFAULT_HUSH_MINUTES = 60


async def async_setup_entry(
    hass: HomeAssistant, entry: SentientConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([HushSwitch(entry), GuestSwitch(entry), ChimeSwitch(entry), PartySwitch(entry), MediaSpeakersSwitch(entry), MediaImportantOnlySwitch(entry), AwayLightsSwitch(entry), ScreenSwitch(entry), HolidaySwitch(entry)])


class _ModeSwitch(SwitchEntity, RestoreEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: SentientConfigEntry, key: str) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Sentient",
            model="Home brain", entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.bus.async_listen(EVENT_MODE_CHANGED, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()


class HushSwitch(_ModeSwitch):
    """On: the house says nothing that isn't urgent until the time runs out."""

    _attr_icon = "mdi:volume-off"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "hush")
        self._unsub_end = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state == "on" and (until := dt_util.parse_datetime(last.attributes.get("until") or "")):
            if until > dt_util.utcnow():
                hush(self.hass, self._entry, until)

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.speech.hushed()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        until = self._entry.runtime_data.speech.hush_until
        return {"until": until.isoformat() if until and self.is_on else None}

    async def async_turn_on(self, **kwargs: Any) -> None:
        hush(self.hass, self._entry, dt_util.utcnow() + timedelta(minutes=DEFAULT_HUSH_MINUTES))

    async def async_turn_off(self, **kwargs: Any) -> None:
        hush(self.hass, self._entry, None)


class GuestSwitch(_ModeSwitch):
    """On: guests are in — no remarks or routine offers, and personal memories stay private."""

    _attr_icon = "mdi:account-multiple"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "guest_mode")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state == "on":
            set_guest_mode(self.hass, self._entry, True)

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.speech.guest_mode

    async def async_turn_on(self, **kwargs: Any) -> None:
        set_guest_mode(self.hass, self._entry, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        set_guest_mode(self.hass, self._entry, False)


class ChimeSwitch(_ModeSwitch):
    """The speakers' chime before Sentient speaks (the same as the setting)."""

    _attr_icon = "mdi:bell-ring-outline"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "chime")

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.speech.chime

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, on: bool) -> None:
        entry = self._entry
        self.hass.config_entries.async_update_entry(entry, options={**entry.data, **entry.options, CONF_CHIME: on})
        entry.runtime_data.speech.options = {**entry.runtime_data.speech.options, CONF_CHIME: on}
        self.async_write_ha_state()
        self.hass.bus.async_fire(EVENT_MODE_CHANGED, {"chime": on})


class MediaSpeakersSwitch(_ModeSwitch):
    """Echos and other media players as speakers (the same as the setting)."""

    _attr_icon = "mdi:speaker-multiple"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "media_speakers")

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.speech.media_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, on: bool) -> None:
        from .const import CONF_MEDIA_SPEAKERS

        entry = self._entry
        self.hass.config_entries.async_update_entry(entry, options={**entry.data, **entry.options, CONF_MEDIA_SPEAKERS: on})
        entry.runtime_data.speech.options = {**entry.runtime_data.speech.options, CONF_MEDIA_SPEAKERS: on}
        self.async_write_ha_state()
        self.hass.bus.async_fire(EVENT_MODE_CHANGED, {"media_speakers": on})


class MediaImportantOnlySwitch(_ModeSwitch):
    """Echos only for alarms, reminders and safety alerts (the same as the setting)."""

    _attr_icon = "mdi:alarm-bell"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "media_important_only")

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.speech.media_important_only

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, on: bool) -> None:
        from .const import CONF_MEDIA_IMPORTANT_ONLY

        entry = self._entry
        self.hass.config_entries.async_update_entry(entry, options={**entry.data, **entry.options, CONF_MEDIA_IMPORTANT_ONLY: on})
        entry.runtime_data.speech.options = {**entry.runtime_data.speech.options, CONF_MEDIA_IMPORTANT_ONLY: on}
        self.async_write_ha_state()
        self.hass.bus.async_fire(EVENT_MODE_CHANGED, {"media_important_only": on})


class AwayLightsSwitch(_ModeSwitch):
    """Lights that copy last week while everyone's out (the same as the setting)."""

    _attr_icon = "mdi:home-export-outline"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "away_lights")

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.away.enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._entry.runtime_data.away.describe()

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, on: bool) -> None:
        from .const import CONF_AWAY_LIGHTS_ON

        entry = self._entry
        self.hass.config_entries.async_update_entry(entry, options={**entry.data, **entry.options, CONF_AWAY_LIGHTS_ON: on})
        entry.runtime_data.away.options = {**entry.runtime_data.away.options, CONF_AWAY_LIGHTS_ON: on}
        self.async_write_ha_state()
        self.hass.bus.async_fire(EVENT_MODE_CHANGED, {"away_lights": on})


class ScreenSwitch(_ModeSwitch):
    """The tablet screen: alerts, notices and the morning card (the same as the setting)."""

    _attr_icon = "mdi:tablet-dashboard"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "screen")

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.screen.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, on: bool) -> None:
        from .const import CONF_SCREEN

        entry = self._entry
        self.hass.config_entries.async_update_entry(entry, options={**entry.data, **entry.options, CONF_SCREEN: on})
        entry.runtime_data.screen.options = {**entry.runtime_data.screen.options, CONF_SCREEN: on}
        if not on:
            entry.runtime_data.screen.dismiss(None)
        self.async_write_ha_state()
        self.hass.bus.async_fire(EVENT_MODE_CHANGED, {"screen": on})


class PartySwitch(_ModeSwitch):
    """Light show: the chosen lights put on a show, then go back as they were."""

    _attr_icon = "mdi:party-popper"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "party_mode")

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.party.active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        party = self._entry.runtime_data.party
        return {
            "style": party.style if party.active else None,
            "until": party.until.isoformat() if party.active and party.until else None,
            "lights": list(party.lights) if party.active else [],
            "following_sound": party.listening,
            "buttons": list(party.options.get("party_show", ["disco"]) or []),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        result = await self._entry.runtime_data.party.async_party()
        if result.get("error"):
            from homeassistant.exceptions import HomeAssistantError

            raise HomeAssistantError(result["error"])

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._entry.runtime_data.party.async_end()


_HUSH_TIMERS: dict[str, Any] = {}


@callback
def hush(hass: HomeAssistant, entry, until) -> None:
    """Hush until a time (None stops it) and refresh the switch when it ends."""
    speech = entry.runtime_data.speech
    speech.hush_until = until
    if until is not None and (fb := getattr(entry.runtime_data, "feedback", None)) is not None:
        if ids := fb.hushed():
            names = [st.name if (st := hass.states.get(e)) else e for e in ids]
            entry.runtime_data.timeline.add("mode", "Noted: hushed straight after a remark", ", ".join(names))
    if (unsub := _HUSH_TIMERS.pop(entry.entry_id, None)) is not None:
        unsub()
    if until is not None:
        @callback
        def _end(_now) -> None:
            _HUSH_TIMERS.pop(entry.entry_id, None)
            hass.bus.async_fire(EVENT_MODE_CHANGED, {"hush": False})

        _HUSH_TIMERS[entry.entry_id] = async_track_point_in_utc_time(hass, _end, until)
    hass.bus.async_fire(EVENT_MODE_CHANGED, {"hush": until is not None, "until": until.isoformat() if until else None})


@callback
def set_guest_mode(hass: HomeAssistant, entry, on: bool) -> None:
    rt = entry.runtime_data
    speech = rt.speech
    if bool(speech.guest_mode) != on:
        from .voice_runs import of as voice_runs_of

        if (runs := voice_runs_of(rt)) is not None:
            runs.discard_pending()
    if on:
        if (trial := getattr(getattr(rt, "ai", None), "background_trial", None)) is not None:
            trial.review.clear_pending()
            trial.cancel()
        if (inbox := getattr(rt, "task_inbox", None)) is not None:
            inbox.cancel_pending()
        if (rules := getattr(rt, "rules", None)) is not None:
            rules.outcomes.cancel()
        if (questions := getattr(speech, "_questions", None)) is not None:
            questions.clear()
        if (asked := getattr(speech, "_asked", None)) is not None:
            asked.clear()
        if getattr(rt, "sessions", None) is not None:
            rt.sessions.stop(clear_memory=False)
        if getattr(rt, "alarm_confirmations", None) is not None:
            rt.alarm_confirmations.clear()
        if getattr(rt, "notifier", None) is not None:
            rt.notifier.invalidate_questions()
        if getattr(rt, "noticer", None) is not None:
            rt.noticer.cancel_pending()
        speech._guest_generation = getattr(speech, '_guest_generation', 0) + 1
        if (tasks := getattr(entry.runtime_data, "household_tasks", None)) is not None:
            tasks.clear()
    speech.guest_mode = on
    if on and (shows := getattr(entry.runtime_data, "show_answers", None)) is not None:
        shows.close()
    if on and (house_context := getattr(entry.runtime_data, "house_context", None)):
        house_context.clear()
    hass.bus.async_fire(EVENT_MODE_CHANGED, {"guest_mode": on})


class HolidaySwitch(_ModeSwitch):
    """Holiday mode: quiet, away lights, phones get what would have been said, heating to frost protection."""

    _attr_icon = "mdi:island"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "holiday")

    @property
    def available(self) -> bool:
        return self._entry.runtime_data.holiday.enabled

    @property
    def is_on(self) -> bool:
        return self._entry.runtime_data.holiday.active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._entry.runtime_data.holiday.describe()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._entry.runtime_data.holiday.async_begin()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._entry.runtime_data.holiday.async_end("turned off")
        self.async_write_ha_state()
