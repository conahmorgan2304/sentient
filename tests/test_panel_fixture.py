"""Record what the real integration tells the sidebar page, for the page checks (tests/panel_pages.test.cjs).

Every read-only command the panel sends is answered by a real Sentient set up in a test Home Assistant, twice:
once with the defaults and once with every on/off setting switched on, so the most cards and Settings sections
are drawn. The answers, the entity states and the Sentient entity registry go to build/panel/<name>.json; the
page checks then open every tab and Settings page against them in a browser.

A command that errors fails here, before the browser is involved.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.kinds import KINDS

OUT = Path(__file__).parents[1] / "build" / "panel"

# what the panel asks for, with the arguments it sends (from sentient-panel.js)
READS: list[dict[str, Any]] = [
    {"type": "sentient/settings", "language": "en"},
    {"type": "sentient/layout"},
    {"type": "sentient/timeline", "hours": 1, "limit": 30},
    {"type": "sentient/timeline", "hours": 72, "limit": 1000},
    {"type": "sentient/wizard", "language": "en"},
    {"type": "sentient/whats_new"},
    {"type": "sentient/weekly"},
    {"type": "sentient/mind/details"},
    {"type": "sentient/security/body_checks/pictures", "event_ids": ["visit-0"]},
    {"type": "sentient/security/route_review", "action": "scan"},
    {"type": "sentient/voice_id/details"},
    {"type": "sentient/voice_check"},
    {"type": "sentient/usage"},
    {"type": "sentient/today"},
    {"type": "sentient/suggestions"},
    {"type": "sentient/spots"},
    {"type": "sentient/shortcuts"},
    {"type": "sentient/teach"},
    {"type": "sentient/security/frigate_health"},
    {"type": "sentient/privacy"},
    {"type": "sentient/mutes"},
    {"type": "sentient/motion_lights"},
    {"type": "sentient/memories"},
    {"type": "sentient/people"},
    {"type": "sentient/insights"},
    {"type": "sentient/inner"},
    {"type": "sentient/heating"},
    {"type": "sentient/tasks/inbox", "operation": "list"},
    {"type": "sentient/glance"},
    {"type": "sentient/games"},
    {"type": "sentient/energy"},
    {"type": "sentient/meters"},
    {"type": "sentient/house_model"},
    {"type": "sentient/doctor"},
    {"type": "sentient/doctor/speakers"},
    {"type": "sentient/digest", "hours": 24},
    {"type": "sentient/day"},
    {"type": "sentient/clips"},
    {"type": "sentient/cameras"},
    {"type": "sentient/brain"},
    {"type": "sentient/pose_speed"},
    {"type": "sentient/writeups"},
    {"type": "sentient/backups"},
    {"type": "sentient/settings/history"},
    *({"type": "sentient/items", "kind": kind} for kind in KINDS),
]


def _house(hass: HomeAssistant) -> dict[str, Any]:
    """A small made-up house: a kitchen and a lounge with a speaker, a light, motion, a window and heating."""
    areas = ar.async_get(hass)
    kitchen, lounge = areas.async_create("Kitchen"), areas.async_create("Lounge")
    reg = er.async_get(hass)
    for domain, uid, obj, area, state, attrs in (
        ("assist_satellite", "k_sat", "kitchen", kitchen, "idle", {"friendly_name": "Kitchen speaker", "supported_features": 3}),
        ("light", "l_light", "lounge", lounge, "on", {"friendly_name": "Lounge light", "brightness": 200}),
        ("binary_sensor", "l_motion", "lounge_motion", lounge, "off", {"friendly_name": "Lounge motion", "device_class": "motion"}),
        ("binary_sensor", "k_window", "kitchen_window", kitchen, "on", {"friendly_name": "Kitchen window", "device_class": "window"}),
        ("climate", "heat", "heating", lounge, "heat", {"friendly_name": "Heating", "current_temperature": 19.5, "temperature": 20,
                                                         "hvac_modes": ["off", "heat"]}),
        ("sensor", "k_temp", "kitchen_temperature", kitchen, "21.2", {"friendly_name": "Kitchen temperature",
                                                                       "device_class": "temperature", "unit_of_measurement": "°C"}),
    ):
        reg.async_get_or_create(domain, "test", uid, suggested_object_id=obj)
        reg.async_update_entity(f"{domain}.{obj}", area_id=area.id)
        hass.states.async_set(f"{domain}.{obj}", state, attrs)
    return {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
            "heating_entities": ["climate.heating"]}


def _body_picture() -> dict[str, Any]:
    """A drawn figure and where its joints are, as a check keeps them."""
    from base64 import b64encode
    from io import BytesIO

    from PIL import Image, ImageDraw

    joints = [(240, 60), (246, 54), (234, 54), (254, 58), (226, 58), (270, 105), (210, 105), (290, 160), (190, 160), (296, 210),
              (180, 205), (260, 210), (220, 210), (266, 270), (206, 268), (272, 335), (190, 330)]
    image = Image.new("RGB", (480, 360), (58, 70, 80))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 300, 480, 360), fill=(72, 78, 74))
    for a, b, width in ((5, 7, 18), (7, 9, 14), (6, 8, 18), (8, 10, 14), (11, 13, 26), (13, 15, 20), (12, 14, 26), (14, 16, 20)):
        draw.line((joints[a], joints[b]), fill=(120, 100, 88), width=width)
    draw.polygon((joints[5], joints[6], joints[12], joints[11]), fill=(150, 116, 82))
    draw.ellipse((216, 32, 264, 88), fill=(196, 164, 140))
    out = BytesIO()
    image.save(out, "JPEG", quality=70)
    return {"jpeg": b64encode(out.getvalue()).decode(), "part": 0, "poses": [[[round(x / 480, 3), round(y / 360, 3)] for x, y in joints]]}


async def _record(hass: HomeAssistant, ws, name: str) -> None:
    answers: list[dict[str, Any]] = []
    for i, msg in enumerate(READS, 100):
        await ws.send_json({"id": i, **msg})
        reply = await ws.receive_json()
        if reply["success"]:
            answers.append({"request": msg, "result": reply["result"]})
            continue
        # a handled refusal (the AI isn't there in a test, a feature is off) is something the page must cope with;
        # an unhandled exception in the command is a bug
        assert reply["error"]["code"] != "unknown_error", (msg, reply["error"])
        answers.append({"request": msg, "error": reply["error"]})
    reg = er.async_get(hass)
    entities = {e.entity_id: {"entity_id": e.entity_id, "platform": e.platform, "translation_key": e.translation_key}
                for e in reg.entities.values()}
    states = {s.entity_id: {"entity_id": s.entity_id, "state": s.state, "attributes": dict(s.attributes),
                            "last_changed": s.last_changed.isoformat(), "last_updated": s.last_updated.isoformat()}
              for s in hass.states.async_all()}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps({"answers": answers, "entities": entities, "states": states},
                                                 default=str), encoding="utf-8")


async def test_record_what_the_page_is_told(hass: HomeAssistant, hass_ws_client, tmp_path, monkeypatch) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=_house(hass))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    rt.memory.add("The bins go out on Thursday", "routine")
    rt.timeline.add("said", "The kitchen window is still open.", "Kitchen", source="left_open")
    rt.timeline.add("noticed", "Lounge light changed from off to on", "noticed, decided it wasn't worth saying")
    # a test house has no Energy dashboard, so the energy card would never be drawn: give it one to draw
    from custom_components.sentient import energy

    real_report = energy.async_report

    async def report_with_a_house(hass):
        out = await real_report(hass)
        out.update({
            "enabled": True,
            "devices": [{"name": "Dishwasher", "kwh": 1.2, "usual": 0.9, "unusual": True}],
            "house": {"name": "Grid import", "kwh": 24.0, "usual": 20.0, "unusual": True},
            "total_kwh": 24.0, "usual_kwh": 20.0, "total_scope": "grid_import", "device_total_kwh": 1.2,
            "unusual": [{"name": "Dishwasher", "kwh": 1.2, "usual": 0.9, "unusual": True}],
        })
        return out

    monkeypatch.setattr(energy, "async_report", report_with_a_house)
    ws = await hass_ws_client(hass)
    await _record(hass, ws, "defaults")

    # every on/off setting on, so every optional card and Settings section is drawn
    await ws.send_json({"id": 500, "type": "sentient/settings", "language": "en"})
    reply = await ws.receive_json()
    assert reply["success"], reply
    settings = reply["result"]
    for n, group in enumerate(settings["groups"], 501):
        flags = {f["name"]: True for f in group["schema"] if "boolean" in (f.get("selector") or {})}
        if not flags:
            continue
        await ws.send_json({"id": n, "type": "sentient/settings/save", "group": group["id"], "data": flags})
        assert (await ws.receive_json())["success"], group["id"]
        await hass.async_block_till_done()
    ws = await hass_ws_client(hass)  # the entry reloaded; a fresh connection sees the new runtime
    from custom_components.sentient.conversation_quality import MIN_TURNS, of

    quality = of(entry.runtime_data)  # some measured turns, so those Mind rows are drawn too
    quality.record(text="when do the bins go out?", reply="The bins go out on Thursday.", carried=False,
                   asked_back=False, error=False, ms=900, memories=["The bins go out on Thursday"])
    quality.record(text="what about the recycling?", reply="Which bin?", carried=True, asked_back=True, error=False)
    quality.record(text="turn on the", reply="Sorry, I didn't catch that.", carried=False, asked_back=False,
                   error=False, misheard=True)
    for _ in range(MIN_TURNS):
        quality.record(text="When do we put the bins out?", reply="Thursday evening.", carried=False,
                       asked_back=False, error=False, prompt_chars=4000, prompt_same_chars=3500)
    rt = entry.runtime_data
    # speaker runs (1.75): answered ones, a slow one and one that heard nothing, over two days for the chart
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    base = dt_util.utcnow()
    for n, (back, outcome, wait) in enumerate(((timedelta(days=1), "answered", 1600), (timedelta(minutes=40), "answered", 1300),
                                               (timedelta(minutes=30), "answered", 2100), (timedelta(minutes=20), "answered", 4800),
                                               (timedelta(minutes=10), "no_words", None))):
        row = {"id": f"run-{n}", "time": (base - back).isoformat(), "satellite": "assist_satellite.kitchen",
               "outcome": outcome, "error": None, "words": 4 if wait else 0, "listened_ms": 3000}
        if wait:
            row.update(heard_ms=300, think_ms=wait - 500, voice_ms=200, wait_ms=wait, local=n == 1, continued=False)
        rt.voice_runs.runs.append(row)
    rt.announcements.items.upsert({"name": "Kitchen window", "entity": "binary_sensor.kitchen_window",
                                   "through_quiet": False, "room_exclusions_enabled": True,
                                   "room_exclusions": [ar.async_get(hass).async_get_area_by_name("Kitchen").id]})
    item = rt.incidents.add("camera.gate", "Person reported at Gate", "detection")
    if item is not None:
        rt.incidents.review(item["id"], "visitor")
    # camera visits on the Security page: one to review, one reviewed, and a zone suggested for hiding
    from homeassistant.util import dt as dt_util

    finished = dt_util.utcnow().isoformat()
    from custom_components.sentient.rule_outcomes import target_of

    evidence_rule = rt.rules.items.upsert({
        "name": "Kitchen window light", "when_entity": "binary_sensor.kitchen_window",
        "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.lounge"}}],
    })
    rt.rules.items.upsert({
        "name": "Evening switch check", "when_entity": "binary_sensor.kitchen_window",
        "actions": [{"action": "switch.turn_off", "target": {"entity_id": "switch.kitchen"}}],
    })
    rt.timeline.add_rule_outcome({"time": finished, "rule": evidence_rule["id"],
                                  "revision": target_of(evidence_rule).revision,
                                  "opportunity": True, "outcome": "other_actor"})
    rt.selftest.options = {**rt.selftest.options, "self_test": "nightly"}
    rt.selftest.last = {
        "time": finished,
        "results": [{"key": "alarm", "kind": "everyday", "question": "Is the alarm on?", "answer": "No.",
                     "expected": "disarmed", "right": True, "outcome": "correct"},
                    {"key": "camera", "kind": "camera", "question": "Was anyone seen?", "answer": "No.",
                     "expected": "no one", "right": False, "outcome": "failed_evidence_retrieval"},
                    {"key": "camera unverified", "kind": "camera", "question": "Was anyone recorded on the porch?",
                     "answer": "No.", "expected": "no one", "right": False, "outcome": "unverified_evidence"}],
        "history": [{"time": finished, "right": 1, "total": 3, "unverified": 1, "failed": 1}],
    }
    rt.reliability.asked("fixture-turn", "Did anyone visit?")
    rt.reliability.answered("fixture-turn", "They did.")
    rt.writeups.items = [{
        "id": "fixture", "made": finished, "version": "1.0", "kind": "claimed_done", "again": None, "sure": "low", "caution": None,
        "title": "Said it was done, but nothing was done: \"Mark that off\"", "cause": "The list tool wasn't counted.",
        "where": "reliability.py", "fix": "DONE = {\"sentient_lists\"}", "test": "Tick something off by voice.",
        "turns": [{"time": finished, "asked": "Mark that off", "said": "Done.", "tools": ["sentient_lists"], "detail": "nothing succeeded"}]}]

    # two people with something of theirs, one memory still to place, and a week of voice scores
    alex = rt.members.save({"name": "Alex", "style": "short answers"})
    rt.members.save({"name": "Robin", "kind": "child"})
    rt.memory.add("Alex likes tea", "preference", person=alex.id, owner="alex", level="everyday")
    rt.memory.add("Alex is learning the piano", person=alex.id, owner="alex")
    rt.memory.add("Alex's notebook is under the stairs", person=alex.id, owner="alex", level="private")
    rt.memory.add("Alex's car is the blue one")
    rt.memory.add("Has the spare key", owner="pat")
    rt.tastes.choices["light.lounge"] = [{"t": dt_util.utcnow().timestamp(), "v": 40, "who": "alex", "right": None}] * 3
    for level, score in (("sure", 0.81), ("probably", 0.68), ("unsure", None)):
        rt.members.scores.append({"t": dt_util.utcnow().timestamp(), "level": level, "score": score, "reason": "matched" if score else None})
    events = rt.security_events
    events.cameras = lambda: {"gate"}
    now = dt_util.utcnow().timestamp()
    for n, (zone, label) in enumerate((("path", "person"), ("path", "person"), ("path", "person"), ("drive", "cat"))):
        events.ingest({"id": f"visit-{n}", "camera": "gate", "label": label, "start_time": now - 4000 + n * 900,
                       "end_time": now - 3990 + n * 900, "entered_zones": [zone], "has_snapshot": True, "has_clip": True})
    for n in range(3):
        events.feedback(f"visit-{n}", "false_positive")
    checks = rt.body_checks
    checks.trial = {"started": now - 8 * 86400, "finished": now, "earlier": True}
    found = {"fps": 1, "sampled": 10, "found": 8, "detected": 8, "people": 1, "doing": {"standing": 3, "low": 4, "arm_raised": 2}, "movement": "moving"}
    nothing = {"fps": 1, "sampled": 7, "found": 0, "detected": 0, "people": 0, "doing": {}, "movement": None}
    for n, (seen, checked) in enumerate(((found, 1), (nothing, 1), (nothing, 0))):
        checks.results[f"visit-{n}"] = {"id": f"visit-{n}", "camera": "gate", "start": now - 4000 + n * 900, "at": now, "dark": bool(n),
                                        "parts": 1, "checked": checked, **seen, **({"review": "right"} if n == 1 else {})}
    checks.results["visit-0"]["picture"] = _body_picture()
    checks.pictures = lambda ids: {i: checks.results[i]["picture"] for i in ids}  # its camera isn't a Frigate one here
    speed = rt.pose_speed
    speed.rows = [{"fps": 1, "frames": 16, "seconds": 7.5, "why": None, "process": 4.9, "load": 24.0},
                  {"fps": 2, "frames": 32, "seconds": 12.1, "why": None, "process": 4.9, "load": 31.0},
                  {"fps": 4, "frames": 64, "seconds": 34.2, "why": "slow", "process": 4.8, "load": 38.0}]
    speed.ended, speed.at = "slow", now
    from homeassistant.helpers.entity_component import DATA_INSTANCES

    for entity in hass.data[DATA_INSTANCES]["sensor"].entities:  # the Mind sensor shows them now, not in a minute
        if entity.platform.platform_name == DOMAIN:
            entity.async_write_ha_state()
    await hass.async_block_till_done()
    await _record(hass, ws, "all_on")
    assert (OUT / "defaults.json").exists() and (OUT / "all_on.json").exists()
