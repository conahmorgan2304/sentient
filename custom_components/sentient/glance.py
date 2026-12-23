"""Rooms at a glance (glance.py): what each area of the house looks like right now.

Built on demand from Home Assistant's areas — temperature and humidity, lights on, doors and windows
open, when someone last moved there and what's playing. Nothing is stored and no AI is used.
"""

from __future__ import annotations

from datetime import datetime
from statistics import mean
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, floor_registry as fr
from homeassistant.util import dt as dt_util

OPENINGS = ("door", "window", "opening", "garage_door")
PRESENCE = ("motion", "occupancy", "presence")
DEAD = ("unavailable", "unknown")
# integrations whose "lights" are a tablet's screen, not a lamp someone left on
SCREEN_PLATFORMS = ("browser_mod", "fully_kiosk")
# a light on a device that also speaks, plays or films is its screen or LED ring
GADGET_DOMAINS = ("assist_satellite", "media_player", "camera")
# a temperature named like this is the device's own chip or board, or inside an appliance, not the room
CHIP_WORDS = ("cpu", "processor", "chip", "soc", "board", "core", "internal", "esp", "wifi", "system", "device",
              # 3D printers and their spool holders (#197: a Bambu AMS chamber temperature showed as the room's)
              "chamber", "nozzle", "hotend", "extruder", "heatbed", "printer", "spool", "filament", "ams",
              # appliances and probes
              "fridge", "freezer", "oven", "probe", "meat", "water", "tank", "boiler", "flow", "battery", "motor",
              "inverter", "cylinder", "pool", "aquarium", "sauna")


def _num(st: State) -> float | None:
    try:
        return float(st.state)
    except (TypeError, ValueError):
        return None


def _chip(st: State) -> bool:
    words = f"{st.entity_id} {st.name}".lower().replace(".", " ").replace("_", " ").split()
    return any(w in CHIP_WORDS for w in words)


def rooms(hass: HomeAssistant, likely: str | None = None, restless: set[str] | None = None,
          outdoor: set[str] | None = None, ended: dict[str, datetime] | None = None) -> list[dict[str, Any]]:
    """One record per area that has anything worth showing. Areas in `outdoor` are marked, not dropped.
    `ended`: when each sensor's movement really ended; without it, its last change, which a restart moves."""
    outdoor = outdoor or set()
    areas, devices, ents, floors = ar.async_get(hass), dr.async_get(hass), er.async_get(hass), fr.async_get(hass)
    restless = restless or set()
    gadgets = {e.device_id for e in ents.entities.values() if e.device_id and e.domain in GADGET_DOMAINS}
    by_area: dict[str, list[State]] = {}
    on_gadget: set[str] = set()
    for entry in ents.entities.values():
        if entry.disabled_by or entry.hidden_by or entry.entity_category is not None:
            continue
        if entry.domain == "light" and (entry.platform in SCREEN_PLATFORMS or entry.device_id in gadgets):
            continue
        area_id = entry.area_id or (dev.area_id if entry.device_id and (dev := devices.async_get(entry.device_id)) else None)
        if not area_id or (st := hass.states.get(entry.entity_id)) is None:
            continue
        by_area.setdefault(area_id, []).append(st)
        if entry.device_id in gadgets:
            on_gadget.add(entry.entity_id)

    now = dt_util.utcnow()
    floor_order = {f.floor_id: (f.level if f.level is not None else 0) for f in floors.async_list_floors()}
    out = []
    for area in areas.async_list_areas():
        states = by_area.get(area.id) or []
        temp_from: list[str] = []
        temps, hums, lights_on, lights, opened, playing, heating = [], [], [], 0, [], [], None
        moving, last_move = False, None
        for st in states:
            domain, dc = st.domain, st.attributes.get("device_class")
            if st.state in DEAD:
                continue
            if domain == "sensor" and dc == "temperature" and (v := _num(st)) is not None:
                # a speaker's, camera's or tablet's own temperature, or one named after its chip, is not the room's
                if st.entity_id not in on_gadget and not _chip(st):
                    temps.append(v)
                    temp_from.append(st.name)
            elif domain == "sensor" and dc == "humidity" and (v := _num(st)) is not None and v > 0:  # 0% is a missing reading
                hums.append(v)
            elif domain == "light":
                lights += 1
                if st.state == "on":
                    lights_on.append(st.name)
            elif domain == "binary_sensor" and dc in OPENINGS and st.state == "on":
                opened.append(st.name)
            elif domain == "binary_sensor" and dc in PRESENCE and st.entity_id not in restless:
                if st.state == "on":
                    moving = True
                elif (end := st.last_changed if ended is None else ended.get(st.entity_id)) and (last_move is None or end > last_move):
                    last_move = end
            elif domain == "media_player" and st.state == "playing":
                title = st.attributes.get("media_title")
                playing.append(f"{title} ({st.name})" if title else st.name)
            elif domain == "climate":
                if (v := st.attributes.get("current_temperature")) is not None and not temps:
                    try:
                        temps.append(float(v))
                        temp_from.append(st.name)
                    except (TypeError, ValueError):
                        pass
                if st.attributes.get("hvac_action") == "heating":
                    heating = st.name
        # the sensors chosen in the area's own Home Assistant settings always win
        temp_set = False
        if (chosen := getattr(area, "temperature_entity_id", None)) and (st := hass.states.get(chosen)) is not None:
            temp_set = True
            v = _num(st) if st.state not in DEAD else None
            temps, temp_from = ([v], [st.name]) if v is not None else ([], [])
        if (chosen := getattr(area, "humidity_entity_id", None)) and (st := hass.states.get(chosen)) is not None:
            v = _num(st) if st.state not in DEAD else None
            hums = [v] if v is not None and v > 0 else []
        if not (temps or hums or lights or opened or moving or last_move or playing):
            continue
        out.append({
            "area_id": area.id,
            "name": area.name,
            "icon": area.icon,
            "floor": area.floor_id,
            "level": floor_order.get(area.floor_id, 0) if area.floor_id else None,
            "temp": round(mean(temps), 1) if temps else None,
            "temp_from": temp_from if temps else [],
            "temp_set": temp_set,
            "humidity": round(mean(hums)) if hums else None,
            "lights": lights,
            "lights_on": lights_on,
            "open": opened,
            "moving": moving,
            "moved_mins": None if moving or last_move is None else int((now - last_move).total_seconds() // 60),
            "playing": playing,
            "heating": heating,
            "outdoor": area.id in outdoor,
            "likely": bool(likely) and likely.lower() in (area.name.lower(), area.id.lower()),
        })
    # ground floor first, then up; within a floor the order the areas are in; rooms with no floor last
    out.sort(key=lambda r: (r["level"] is None, r["level"] or 0))
    return out


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The overview's AROUND THE HOUSE card in a few numbers. Outdoor areas are kept out of warmest and coolest."""
    temps = [(r["temp"], r["name"]) for r in rows if r["temp"] is not None and not r.get("outdoor")]
    return {
        "lights_on": [{"room": r["name"], "area_id": r["area_id"], "count": len(r["lights_on"])} for r in rows if r["lights_on"]],
        "open": [{"room": r["name"], "what": o} for r in rows for o in r["open"]],
        "moving": [r["name"] for r in rows if r["moving"]],
        "playing": [p for r in rows for p in r["playing"]],
        "warmest": {"room": max(temps)[1], "temp": max(temps)[0]} if len(temps) > 1 else None,
        "coolest": {"room": min(temps)[1], "temp": min(temps)[0]} if len(temps) > 1 else None,
        "outside": [{"room": r["name"], "temp": r["temp"]} for r in rows if r.get("outdoor") and r["temp"] is not None],
    }


def knows(rt: Any) -> list[dict[str, Any]]:
    """What it has learned about the house so far, in plain sentences — only what is already known."""
    out: list[dict[str, Any]] = []

    def add(icon: str, text: str, why: str = "", warn: bool = False) -> None:
        out.append({"icon": icon, "text": text, "why": why, "warn": warn})

    if (sleep := getattr(rt, "sleep", None)) is not None and sleep.enabled:
        usual = sleep.usual()
        if usual.get("bedtime") or usual.get("up"):
            bedtime, up = usual.get("bedtime"), usual.get("up")
            if bedtime:
                text = f"The house usually goes to bed around {bedtime}" + (f" and is up around {up}" if up else "")
            else:
                text = f"The house is usually up around {up}"
            add("mdi:sleep", text + ".", "from the last three weeks of nights")
        else:
            add("mdi:sleep", "Still learning when the house goes to bed and gets up.", "it needs three nights it can tell apart")
        restless_by_day = sleep.never_rests()
        for r in restless_by_day:
            add("mdi:motion-sensor-off", f"I'm setting aside the {r['name']} at night: it's on {round(r['on_share'] * 100)}% of the time.",
                "a sensor that never rests can't say whether anyone's up — it may be too sensitive or pointing at something that moves", True)
        day = {r["entity_id"] for r in restless_by_day}
        for r in sleep.restless_at_night():
            if r["entity_id"] not in day:
                add("mdi:motion-sensor-off", f"I'm setting aside the {r['name']} at night: at night it's on {round(r['on_share'] * 100)}% of the time.",
                    "fine by day but never resting at night (a pet asleep in its view, or a heater): it's set aside only while its room is dark and quiet; with a light on or something playing there, it still counts", True)
    heating = getattr(rt, "heating", None)
    for line in (heating.describe() if heating is not None else []):
        add("mdi:radiator", line, "learned from the heating's history each night")
    if (inner := getattr(rt, "inner", None)) is not None:
        p = (inner.summary() or {}).get("prediction") or {}
        if p.get("tried"):
            add("mdi:crystal-ball", f"I guess which room someone heads to next — right {round((p.get('rate') or 0) * 100)}% of the time ({p.get('right')} of {p.get('tried')}).",
                "used once it's reliably right" if not p.get("trusted") else "reliable enough to use")
    if (learner := getattr(rt, "learner", None)) is not None:
        rs = list(learner.all())
        if rs:
            on = sum(1 for r in rs if r.adopted)
            add("mdi:repeat", f"{len(rs)} routine{'s' if len(rs) != 1 else ''} spotted, {on} the house does by itself.", "checked each night against the last few weeks")
        else:
            add("mdi:repeat", "No routines spotted yet.", "it needs the same thing at about the same time on most days")
    if (memory := getattr(rt, "memory", None)) is not None:
        cats: dict[str, int] = {}
        for m in memory.items:
            cats[m.category] = cats.get(m.category, 0) + 1
        if cats:
            names = {"fact": "facts", "preference": "preferences", "person": "about people", "routine": "routines", "note": "notes", "correction": "corrections"}
            add("mdi:brain", f"{sum(cats.values())} memories · " + " · ".join(f"{n} {names.get(c, c)}" for c, n in sorted(cats.items(), key=lambda x: -x[1])),
                "corrections are how it's been told to do things differently")
    for a in (rt.appliances.listing() if getattr(rt, "appliances", None) is not None else []):
        if a.get("usual_minutes"):
            add("mdi:washing-machine", f"The {a['name']} usually takes about {a['usual_minutes']} minutes.", f"from {a['runs_seen']} runs")
        elif a.get("runs_seen"):
            add("mdi:washing-machine", f"Learning how long the {a['name']} takes ({a['runs_seen']} run{'s' if a['runs_seen'] != 1 else ''} so far).", "it needs a few runs")
    return out


# what each timeline kind counts as on the overview's day chart
# (held back isn't said: live 17 Nov, one held rain warning made "63 said" by noon when 13 had been)
DAY_GROUPS = {"light": "movement", "mode": "movement", "said": "spoke", "visitor": "outside",
              "security": "outside", "voice": "you", "learned": "you"}


def day(items: list[dict[str, Any]], now: Any) -> dict[str, Any]:
    """Today, hour by hour, from the timeline: movement, what it said, what happened outside, what you asked."""
    local_now = dt_util.as_local(now)
    midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    hours = [{"movement": 0, "spoke": 0, "outside": 0, "you": 0} for _ in range(24)]
    totals = {"movement": 0, "spoke": 0, "outside": 0, "you": 0}
    first_move = None
    for it in items:
        group = DAY_GROUPS.get(it.get("kind"))
        if it.get("kind") == "noticed" and "route" in str(it.get("text", "")).lower():
            group = "outside"
        if group is None or (t := dt_util.parse_datetime(str(it.get("time") or ""))) is None:
            continue
        lt = dt_util.as_local(t)
        if lt < midnight or lt > local_now:
            continue
        hours[lt.hour][group] += 1
        totals[group] += 1
        if group == "movement" and lt.hour >= 5 and (first_move is None or lt < first_move):
            first_move = lt
    busiest = max(range(local_now.hour + 1), key=lambda h: sum(hours[h].values())) if any(sum(h.values()) for h in hours) else None
    return {"hours": hours, "now": local_now.hour + local_now.minute / 60, "totals": totals,
            "busiest": f"{busiest:02d}:00" if busiest is not None else None,
            "first_move": first_move.strftime("%H:%M") if first_move else None}
