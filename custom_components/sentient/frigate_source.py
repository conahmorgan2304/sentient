"""Resolve one exact Frigate source without falling back to a different server."""
from hashlib import sha256

from homeassistant.helpers import entity_registry


def camera_source(hass, camera):
    entity_id = f"camera.{camera.removeprefix('camera.')}"
    entries = hass.config_entries.async_entries("frigate")
    registered = entity_registry.async_get(hass).async_get(entity_id)
    if registered and registered.platform == "frigate":
        config = next((entry for entry in entries if entry.entry_id == registered.config_entry_id), None)
        prefix = f"{registered.config_entry_id}:camera:"
        if not config or not registered.unique_id.startswith(prefix):
            return None
        name = registered.unique_id.removeprefix(prefix)
    elif len(entries) == 1:
        config, name = entries[0], camera.removeprefix("camera.")
    else:
        return None
    url = config.data.get("url")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")) or not name:
        return None
    return config.entry_id, url.rstrip("/"), name


def origin(source):
    """Persist a fingerprint rather than private server URLs in event evidence."""
    return sha256(repr(source).encode()).hexdigest() if source else None


def topic_entry(hass, topic, suffix):
    """Only a unique configured Frigate MQTT prefix identifies its source."""
    entries = hass.config_entries.async_entries("frigate")
    if len(entries) == 1:
        return entries[0]
    matches = []
    for entry in entries:
        prefix = next((settings.get("topic_prefix") or settings.get("mqtt_topic_prefix")
                       for settings in (entry.options, entry.data)
                       if settings.get("topic_prefix") or settings.get("mqtt_topic_prefix")), "frigate")
        if topic == f"{str(prefix).strip('/')}/{suffix}":
            matches.append(entry)
    return matches[0] if len(matches) == 1 else None


def local_camera(hass, entry, name):
    if entry:
        mapped = entity_registry.async_get(hass).async_get_entity_id("camera", "frigate", f"{entry.entry_id}:camera:{name}")
        if mapped:
            return mapped.removeprefix("camera.")
    return name
