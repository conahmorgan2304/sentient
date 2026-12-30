"""People profiles: one person's memories never reach another person, a guest, Alexa or a voice nobody can place."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm

from custom_components.sentient import members as profiles, voice_id
from custom_components.sentient.backup import export_all, import_all
from custom_components.sentient.focus import current_request, via_alexa
from custom_components.sentient.llm_api import AboutMeTool, ForgetTool, RecallTool, RememberTool
from tests.test_house_scenarios import _house, _prompt
from tests.test_voice_sessions_control import request, response

VOICES = {"alex": "voice-1", "sam": "voice-2"}


def voice(name="alex", score=0.8, lead=0.3, reason="matched"):
    return SimpleNamespace(speaker_id=VOICES[name], display_name=name.title(), share_name=True, similarity=score, lead=lead,
                           reason=reason)


def unmatched(reason="below_threshold", score=0.3):
    return SimpleNamespace(speaker_id=None, display_name=None, share_name=False, similarity=score, lead=None, reason=reason)


async def _profiles(hass: HomeAssistant, **options):
    entry, sat = await _house(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.data, "voice_id": True, "speaker_memories": True,
                                                          "people_profiles": True, **options})
    await hass.async_block_till_done()
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex", "user_id": "user-alex"})
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam", "user_id": "user-sam"})
    people = entry.runtime_data.members
    alex = people.save({"name": "Alex", "person": "person.alex", "voice_id": "voice-1"})
    sam = people.save({"name": "Sam", "person": "person.sam", "voice_id": "voice-2"})
    return entry.runtime_data, sat, alex, sam


def _ctx(sat=None, user=None):
    return llm.LLMContext(platform="test", context=Context(user_id=user), language="en", assistant=None,
                          device_id=sat.id if sat else None)


async def _use(hass, tool, args, sat, *, speaker=None, said="", user=None, turn=None):
    """One tool call in a turn of its own, as the voice makes it."""
    tokens = (voice_id.current_speaker.set(speaker), current_request.set(said), profiles.CURRENT.set(turn))
    try:
        result = await tool.async_call(hass, llm.ToolInput(tool.name, tool.parameters(args)), _ctx(sat, user))
        return getattr(result, "data", result)
    finally:
        voice_id.current_speaker.reset(tokens[0])
        current_request.reset(tokens[1])
        profiles.CURRENT.reset(tokens[2])


async def _prompt_as(hass, sat, speaker, said):
    tokens = voice_id.current_speaker.set(speaker), current_request.set(said)
    try:
        return await _prompt(hass, sat.id)
    finally:
        voice_id.current_speaker.reset(tokens[0])
        current_request.reset(tokens[1])


# ----- how sure ------------------------------------------------------------------------------------------------------
async def test_how_sure_it_is_about_a_voice(hass: HomeAssistant) -> None:
    rt, _sat, alex, sam = await _profiles(hass)
    kitchen = rt.members.area_of(_sat.id)

    def level(speaker, **k):
        turn = rt.members.turn(speaker=speaker, **k)
        return turn.level, turn.member

    assert level(voice()) == ("sure", alex)
    assert level(voice(lead=None)) == ("probably", alex)  # one saved voice: nothing to be ahead of
    assert level(voice(score=0.68)) == ("probably", alex)
    assert level(voice(score=None, lead=None, reason="carried_over")) == ("probably", alex)
    assert level(SimpleNamespace(speaker_id="voice-1", display_name="Alex", share_name=True)) == ("probably", alex)  # an older add-on
    assert level(voice("sam", lead=None), area_id=kitchen) == ("sure", sam)  # Sam's phone is in the kitchen too
    assert level(voice(lead=None), area_id=kitchen) == ("probably", alex)  # ...which says nothing for Alex
    assert level(None, area_id=kitchen) == ("probably", sam)
    assert level(unmatched("insufficient_speech", None), area_id=kitchen) == ("probably", sam)
    assert level(unmatched(), area_id=kitchen, user_id="user-sam") == ("unsure", None)  # a voice that didn't match says more
    assert level(None) == ("unsure", None) and level(voice_id.UNKNOWN_SPEAKER, area_id=kitchen) == ("unsure", None)
    assert level(voice(), withheld=True) == ("unsure", None)
    assert level(replace_share(voice())) == ("unsure", None)


def replace_share(speaker):
    speaker.share_name = False
    return speaker


async def test_a_login_only_counts_as_certain_when_nobody_else_uses_it(hass: HomeAssistant) -> None:
    rt, _sat, alex, _sam = await _profiles(hass)
    assert rt.members.turn(speaker=None, user_id="user-alex").level == "probably"
    rt.members.save({"id": alex.id, "name": "Alex", "person": "person.alex", "voice_id": "voice-1", "own_login": True})
    assert rt.members.turn(speaker=None, user_id="user-alex").sure
    assert rt.members.turn(speaker=None, user_id="somebody").member is None


async def test_a_short_yes_counts_when_the_add_on_holds_the_carried_name_back(hass: HomeAssistant) -> None:
    """Voice Recognition 0.5.1 doesn't share the name of a voice it carried over to a "yes"."""
    rt, _sat, alex, _sam = await _profiles(hass)
    people, weak = rt.members, voice(score=0.68)

    def carried(*who):
        return replace_share(voice(*who, score=None, lead=None, reason="carried_over"))

    def ask():
        people.ask(people.turn(speaker=weak, where="kitchen", text="what do you know about me"))

    assert people.turn(speaker=carried(), where="kitchen", text="yes").member is None  # nobody was asked
    ask()
    assert people.turn(speaker=carried("sam"), where="kitchen", text="yes").member is None
    ask()
    yes = people.turn(speaker=carried(), where="kitchen", text="Yes")
    assert yes.sure and yes.resumed and yes.member is alex
    assert people.turn(speaker=weak, where="kitchen", text="and what else?").sure


async def test_a_yes_settles_it_here_and_for_a_while(hass: HomeAssistant, freezer) -> None:
    rt, _sat, alex, _sam = await _profiles(hass)
    people, weak = rt.members, voice(score=0.68)

    def turn(speaker, text, where="kitchen"):
        return people.turn(speaker=speaker, where=where, text=text)

    assert people.ask(turn(weak, "what do you know about me")) == "Is that you, Alex?"
    yes = turn(voice(score=None, lead=None, reason="carried_over"), "Yes, it is.")
    assert yes.sure and yes.resumed
    after = turn(weak, "and what else?")
    assert after.sure and not after.resumed
    assert not turn(weak, "hello", where="lounge").sure  # only on the speaker it was said to
    assert not turn(voice("sam", score=0.68), "hello").sure and turn(unmatched(), "hello").member is None
    freezer.tick(301)
    assert turn(weak, "hello").level == "probably"
    # a voice that didn't match can't say yes for them, nor can somebody else
    people.ask(turn(weak, "x"))
    assert not turn(unmatched(score=0.6), "yes").sure
    people.ask(turn(weak, "x"))
    assert not turn(voice("sam", score=0.68), "yes").sure
    people.ask(turn(weak, "x"))
    assert turn(weak, "no, it's Sam").member is None and turn(weak, "hello").member is None
    freezer.tick(301)
    people.ask(turn(weak, "x"))
    freezer.tick(121)
    assert not turn(weak, "yes").sure  # too late to be the answer
    people.ask(turn(weak, "x"))
    assert people.turn(speaker=weak, where="kitchen", text="Oui", language="fr").resumed


# ----- whose it is ---------------------------------------------------------------------------------------------------
async def test_what_somebody_says_about_themselves_is_saved_as_theirs(hass: HomeAssistant) -> None:
    rt, sat, alex, _sam = await _profiles(hass)
    out = await _use(hass, RememberTool(), {"text": "Alex likes tea", "category": "preference"}, sat, speaker=voice(),
                     said="remember that I like tea")
    kept = rt.memory.get(out["id"])
    assert (kept.person, kept.owner, kept.level, kept.text) == (alex.id, "alex", "everyday", "Alex likes tea")
    out = await _use(hass, RememberTool(), {"text": "Alex has a job interview at Acme"}, sat, speaker=voice(), said="remember my interview")
    assert rt.memory.get(out["id"]).level == "personal"
    # a household fact stays the household's, whoever says it
    out = await _use(hass, RememberTool(), {"text": "The bins go out on Tuesdays"}, sat, speaker=voice(), said="remember the bins go out on Tuesdays")
    assert rt.memory.get(out["id"]).person is None


async def test_nothing_personal_is_saved_until_it_is_certain(hass: HomeAssistant) -> None:
    rt, sat, _alex, _sam = await _profiles(hass)
    before = len(rt.memory.all_items)
    args = {"text": "Alex likes tea"}
    out = await _use(hass, RememberTool(), args, sat, speaker=voice(score=0.68), said="remember that I like tea")
    assert out["ask_first"] == "Is that you, Alex?" and "saved" not in out
    out = await _use(hass, RememberTool(), args, sat, speaker=unmatched(), said="remember that I like tea")
    assert out["done"] is False and "ask_first" not in out
    rt.speech.guest_mode = True
    out = await _use(hass, RememberTool(), {"text": "The bins go out on Tuesdays"}, sat, speaker=voice(), said="remember the bins go out on Tuesdays")
    assert out["done"] is False and len(rt.memory.all_items) == before


async def _with_secrets(hass):
    rt, sat, alex, sam = await _profiles(hass)
    add = rt.memory.add
    add("Alex is secretly building a tree house for Sam", "person", person=alex.id, owner="alex")
    add("Sam's dentist appointment is about the crown", "person", person=sam.id, owner="sam")
    add("The tree house ladder goes in the garage")
    pinned = add("Alex is nervous about flying", "person", person=alex.id, owner="alex")
    rt.memory.pin(pinned.id)
    add("Alex keeps a notebook under the stairs", "note", person=alex.id, owner="alex", level="private")
    return rt, sat, alex, sam


NOT_ALEX = {
    "another person": dict(speaker=voice("sam")), "a voice that didn't match": dict(speaker=unmatched()),
    "nobody recognised": {}, "typed by somebody else": dict(user="user-sam"),
}


@pytest.mark.parametrize("who", NOT_ALEX)
async def test_nobody_else_is_given_or_can_find_somebodys_memories(hass: HomeAssistant, who) -> None:
    rt, sat, _alex, _sam = await _with_secrets(hass)
    how = NOT_ALEX[who]
    asked = "tell me about the tree house, flying and the notebook"
    out = str(await _use(hass, RecallTool(), {"query": "tree house", "also": ["flying", "notebook", "alex"]}, sat, said=asked, **how))
    out += str(await _use(hass, AboutMeTool(), {}, sat, said="what do you know about me", **how))
    out += await _prompt_as(hass, sat, how.get("speaker"), asked)
    for secret in ("secretly building", "nervous", "notebook under"):
        assert secret not in out
    assert "ladder" in out  # the household's own is still found


async def test_alexa_and_guests_get_the_households_only(hass: HomeAssistant) -> None:
    rt, sat, alex, _sam = await _with_secrets(hass)
    rt.members.save({"id": alex.id, "name": "Alex", "person": "person.alex", "voice_id": "voice-1", "own_login": True})
    query = {"query": "tree house flying"}
    token = via_alexa.set(True)  # Alexa speaks with the login its skill is linked to: never that person
    try:
        out = str(await _use(hass, RecallTool(), query, sat, user="user-alex", said="tree house"))
    finally:
        via_alexa.reset(token)
    assert "ladder" in out and "secretly" not in out and "nervous" not in out
    rt.speech.guest_mode = True
    out = str(await _use(hass, RecallTool(), query, sat, speaker=voice(), said="tree house"))
    out += str(await _use(hass, AboutMeTool(), {}, sat, speaker=voice(), said="what do you know about me"))
    assert "secretly" not in out and "nervous" not in out


async def test_their_own_come_back_when_they_ask_and_only_then(hass: HomeAssistant) -> None:
    rt, sat, _alex, _sam = await _with_secrets(hass)
    asked = await _prompt_as(hass, sat, voice(), "how is the tree house coming along?")
    assert "secretly building a tree house" in asked and "nervous" not in asked  # pinned, but not what was asked about
    assert "This is Alex" in asked and "Sam's dentist" not in asked
    assert "nervous" in await _prompt_as(hass, sat, voice(), "I'm flying tomorrow, any tips?")
    likely = await _prompt_as(hass, sat, voice(score=0.68), "how is the tree house coming along?")
    assert "probably Alex" in likely and "secretly" not in likely
    out = await _use(hass, RecallTool(), {"query": "tree house"}, sat, speaker=voice(score=0.68), said="what about the tree house")
    assert out["ask_first"] == "Is that you, Alex?" and "secretly" not in str(out)


async def test_private_notes_are_never_spoken_or_given_to_an_ai_even_with_profiles_off(hass: HomeAssistant) -> None:
    rt, sat, _alex, _sam = await _with_secrets(hass)
    out = await _use(hass, AboutMeTool(), {}, sat, speaker=voice(), said="what do you know about me")
    assert "nervous" in str(out) and "notebook" not in str(out) and "1 private" in out["private_notes"]
    out = str(await _use(hass, RecallTool(), {"query": "notebook stairs"}, sat, speaker=voice(), said="where is my notebook"))
    assert "notebook" not in out

    def everywhere():
        return " ".join([*(m.text for m in rt.memory.items), *(m.text for m in rt.memory.untagged()), *(m.text for m in rt.memory.household()),
                         *(m.text for m in rt.memory.search("notebook stairs")), *(m.text for m in rt.memory.matching("notebook stairs")),
                         *(m.text for m in rt.memory.for_prompt("notebook stairs", 50, strict=True)), str(rt.memory.review()),
                         str(export_all(hass, hass.config_entries.async_entries("sentient")[0]))])

    assert "notebook" not in everywhere()
    entry = hass.config_entries.async_entries("sentient")[0]
    hass.config_entries.async_update_entry(entry, options={**entry.options, "people_profiles": False})
    await hass.async_block_till_done()
    assert "notebook" not in everywhere() and "notebook" not in await _prompt_as(hass, sat, voice(), "where is my notebook under the stairs?")


async def test_switching_it_off_goes_back_to_how_it_was_and_keeps_everything(hass: HomeAssistant) -> None:
    rt, sat, _alex, _sam = await _with_secrets(hass)
    entry, count = hass.config_entries.async_entries("sentient")[0], len(rt.memory.all_items)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "people_profiles": False})
    await hass.async_block_till_done()
    assert profiles.active(hass) is None and len(rt.memory.all_items) == count and len(rt.members.people) == 2
    with patch.object(voice_id, "installed", return_value=True):
        texts = [m.text for m in voice_id.speaker_scope(hass, rt.options, rt.memory.items, voice())]
    assert "Alex is secretly building a tree house for Sam" in texts and "Sam's dentist appointment is about the crown" not in texts


async def test_what_is_for_everybody_leaves_out_what_is_somebodys(hass: HomeAssistant) -> None:
    rt, _sat, _alex, _sam = await _with_secrets(hass)
    rt.memory.add("Sam: allergic to cats")  # worded as Sam's before profiles
    rt.memory.add("Pat: allergic to nuts", owner="pat")  # somebody without a profile
    texts = " ".join(m.text for m in rt.memory.household())
    assert texts == "The tree house ladder goes in the garage"
    sensor = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("memories"))
    await hass.async_block_till_done()
    assert "secretly" not in str(sensor.attributes) and "crown" not in str(hass.states.get(sensor.entity_id).attributes)
    # the overnight look back asks aloud about old facts: never one person's
    asked = []
    rt.curiosity.wonder = lambda q, **_k: asked.append(q) or True
    for m in rt.memory.all_items:
        m.created, m.used, m.pinned, m.source = "2020-01-01T00:00:00+00:00", None, False, "voice"
    rt.reflection._check_an_old_fact(rt)
    assert asked and "ladder" in asked[0]


# ----- forgetting -----------------------------------------------------------------------------------------------------
async def test_only_the_owner_can_have_theirs_forgotten_by_voice(hass: HomeAssistant) -> None:
    rt, sat, _alex, _sam = await _with_secrets(hass)
    what = {"what": "Alex is secretly building a tree house for Sam"}
    count = len(rt.memory.all_items)
    for speaker in (voice("sam"), unmatched(), None):
        out = await _use(hass, ForgetTool(), what, sat, speaker=speaker, said="forget that")
        assert "secretly" not in str(out) and len(rt.memory.all_items) == count
    out = await _use(hass, ForgetTool(), what, sat, speaker=voice(score=0.68), said="forget that")
    assert out["ask_first"] == "Is that you, Alex?" and len(rt.memory.all_items) == count
    out = await _use(hass, ForgetTool(), what, sat, speaker=voice(), said="forget that")
    assert "secretly" in out["forgotten"] and len(rt.memory.all_items) == count - 1
    # nor by knowing the id
    dentist = next(m for m in rt.memory.all_items if "crown" in m.text)
    await _use(hass, ForgetTool(), {"what": dentist.id}, sat, speaker=voice(), said="forget that")
    assert rt.memory.get(dentist.id) is dentist


# ----- names, children, deleting -----------------------------------------------------------------------------------------
async def test_renaming_a_person_or_their_voice_keeps_what_is_theirs(hass: HomeAssistant) -> None:
    rt, sat, alex, _sam = await _profiles(hass)
    tea = rt.memory.add("Likes tea", owner="alex", person=alex.id)
    rt.tastes.choices = {"light.kitchen_light": [{"t": 9e9, "v": 40, "who": "alex", "right": None}]}
    renamed = voice()
    renamed.display_name = "Lex"
    rt.members.voice_renamed(renamed)
    assert (tea.person, tea.owner) == (alex.id, "lex") and rt.tastes.choices["light.kitchen_light"][0]["who"] == "lex"
    rt.members.save({"id": alex.id, "name": "Alexander", "person": "person.alex", "voice_id": "voice-1"})
    assert rt.members.may_have(tea, rt.members.turn(speaker=voice()))
    assert rt.members.listing(None, True)[0]["memories"][0]["text"] == "Likes tea"


async def test_a_new_profile_takes_what_was_already_saved_under_the_name(hass: HomeAssistant) -> None:
    rt, _sat, _alex, _sam = await _profiles(hass)
    old = [rt.memory.add("Pat: likes jazz"), rt.memory.add("Gets the early train", owner="pat")]
    maybe = rt.memory.add("Pat's car is the blue one")
    pat = rt.members.save({"name": "Pat"})
    assert all(m.person == pat.id for m in old) and maybe.person is None
    assert [(m["id"], m["suggest"]) for m in rt.members.to_confirm()] == [(maybe.id, pat.id)]
    rt.memory.assign(maybe.id, None, None)  # the household's after all: not asked again
    assert rt.members.to_confirm() == [] and rt.members.owner_of(maybe) is None


async def test_a_childs_profile_learns_nothing_by_itself(hass: HomeAssistant) -> None:
    rt, sat, alex, _sam = await _profiles(hass)
    child = rt.members.save({"name": "Robin", "kind": "child", "voice_id": "voice-9", "face": "Robin"})
    assert child.voice_id is None and child.face is None  # never told apart by voice or face
    fact = {"text": "Robin loves dinosaurs", "category": "preference"}
    out = await _use(hass, RememberTool(), fact, sat, speaker=unmatched(), said="remember that Robin loves dinosaurs")
    assert out["done"] is False
    out = await _use(hass, RememberTool(), fact, sat, speaker=voice(), said="remember that Robin loves dinosaurs")
    kept = rt.memory.get(out["id"])
    assert kept.person == child.id and rt.members.may_have(kept, rt.members.turn(speaker=voice("sam", score=0.68)))
    assert not rt.members.may_have(kept, rt.members.turn(speaker=unmatched()))


async def test_deleting_somebody_leaves_nothing_of_theirs(hass: HomeAssistant, hass_ws_client, hass_storage) -> None:
    rt, _sat, alex, _sam = await _with_secrets(hass)
    rt.tastes.choices = {"light.kitchen_light": [{"t": 9e9, "v": 40, "who": "alex", "right": None}, {"t": 9e9, "v": 90, "who": "sam", "right": None}]}
    calls = []
    hass.services.async_register("sentient_voice_recognition", "delete_speaker", lambda call: calls.append(call.data))
    rt.members.save({"id": alex.id, "name": "Alex", "person": "person.alex", "voice_id": "voice-1", "face": "Alex"})
    rt.faces.async_known, rt.faces.async_delete_person = AsyncMock(return_value=[]), AsyncMock(return_value=False)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "sentient/people/delete", "person_id": alex.id, "voice": True, "photos": True})
    out = (await ws.receive_json())["result"]
    assert calls == [{"speaker_id": "voice-1"}] and out["failed"] == ["photos"]  # Frigate couldn't: said, not passed over
    assert [p["name"] for p in out["people"]] == ["Sam"] and out["gone"]["memories"] == 3
    assert "Alex" not in str([m.text for m in rt.memory.all_items if m.person == alex.id])
    assert {c["who"] for c in rt.tastes.choices["light.kitchen_light"]} == {"sam"}
    stored = str({k: v for k, v in hass_storage.items() if "memory" in k or "people" in k or "tastes" in k})
    assert "nervous" not in stored and "notebook" not in stored and alex.id not in stored


# ----- the page ------------------------------------------------------------------------------------------------------
async def _ask(ws, **msg):
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def test_an_administrator_adds_and_corrects_people(hass: HomeAssistant, hass_ws_client) -> None:
    rt, _sat, alex, sam = await _with_secrets(hass)
    rt.faces.async_known = AsyncMock(return_value=[])
    ws = await hass_ws_client(hass)
    out = await _ask(ws, type="sentient/people/save", person={"name": "Pat"})
    assert out["error"]["code"] == "consent_required" and len(rt.members.people) == 2
    out = (await _ask(ws, type="sentient/people/save", person={"name": "Pat"}, agreed=True))["result"]
    assert rt.members.people[out["saved"]].name == "Pat"
    # somebody else's private note: that there is one, never what it says, and only its owner can change it
    notebook = next(m for m in rt.memory.all_items if "notebook" in m.text)
    page = (await _ask(ws, type="sentient/people"))["result"]
    assert "notebook" not in str(page) and next(p for p in page["people"] if p["id"] == alex.id)["hidden"] == 1
    assert "nervous" in str(page)
    assert "error" in await _ask(ws, type="sentient/people/memory", memory_id=notebook.id, action="edit", text="x")
    flying = next(m for m in rt.memory.all_items if "flying" in m.text)
    assert "error" in await _ask(ws, type="sentient/people/memory", memory_id=flying.id, action="level", level="private")
    await _ask(ws, type="sentient/people/memory", memory_id=flying.id, action="level", level="everyday")
    assert flying.level == "everyday"
    await _ask(ws, type="sentient/people/memory", memory_id=flying.id, action="move", to=sam.id)
    assert rt.members.owner_of(flying) == sam.id
    await _ask(ws, type="sentient/people/memory", memory_id=flying.id, action="move", to=None)
    assert rt.members.owner_of(flying) is None and flying in rt.memory.household()
    assert (await _ask(ws, type="sentient/people/memory", memory_id=notebook.id, action="delete"))["success"]
    assert rt.memory.get(notebook.id) is None


async def test_everybody_else_sees_only_their_own(hass: HomeAssistant, hass_ws_client, hass_read_only_user, hass_read_only_access_token) -> None:
    rt, _sat, alex, _sam = await _with_secrets(hass)
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex", "user_id": hass_read_only_user.id})
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    page = await _ask(ws, type="sentient/people")
    if not page["success"]:  # the page itself may be for administrators only (Settings)
        entry = hass.config_entries.async_entries("sentient")[0]
        hass.config_entries.async_update_entry(entry, options={**entry.options, "panel_everyone": True})
        await hass.async_block_till_done()
        page = await _ask(ws, type="sentient/people")
    page = page["result"]
    assert [p["name"] for p in page["people"]] == ["Alex"] and "crown" not in str(page) and "to_confirm" not in page
    assert "notebook" in str(page)  # their own private note, on their own login
    crown = next(m for m in rt.memory.all_items if "crown" in m.text)
    assert "error" in await _ask(ws, type="sentient/people/memory", memory_id=crown.id, action="delete")
    for refused in ({"type": "sentient/people/save", "person": {"name": "Pat"}, "agreed": True},
                    {"type": "sentient/people/delete", "person_id": alex.id}):
        assert not (await _ask(ws, **refused))["success"]
    flying = next(m for m in rt.memory.all_items if "flying" in m.text)
    assert (await _ask(ws, type="sentient/people/memory", memory_id=flying.id, action="level", level="private"))["success"]
    assert flying.level == "private"


async def test_switched_off_the_page_is_empty_and_refuses(hass: HomeAssistant, hass_ws_client) -> None:
    _rt, _sat, alex, _sam = await _profiles(hass, people_profiles=True)
    entry = hass.config_entries.async_entries("sentient")[0]
    hass.config_entries.async_update_entry(entry, options={**entry.options, "people_profiles": False})
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    assert (await _ask(ws, type="sentient/people"))["result"] == {"on": False, "admin": True, "people": []}
    assert (await _ask(ws, type="sentient/people/delete", person_id=alex.id))["error"]["code"] == "disabled"


async def test_a_backup_keeps_who_owns_what_and_leaves_private_notes_out(hass: HomeAssistant) -> None:
    rt, _sat, alex, sam = await _with_secrets(hass)
    entry = hass.config_entries.async_entries("sentient")[0]
    saved = export_all(hass, entry)
    assert "notebook" not in str(saved) and {p["name"] for p in saved["people"]} == {"Alex", "Sam"}
    for member in (alex, sam):
        rt.members.remove(member.id)
    rt.memory.drop([m.id for m in rt.memory.all_items])
    import_all(hass, entry, saved)
    flying = next(m for m in rt.memory.all_items if "flying" in m.text)
    assert (flying.person, flying.level) == (alex.id, "personal") and alex.id in rt.members.people


async def test_a_face_photo_goes_to_the_ai_only_when_that_person_agreed(hass: HomeAssistant) -> None:
    rt, _sat, alex, _sam = await _profiles(hass)
    rt.members.save({"id": alex.id, "name": "Alex", "person": "person.alex", "voice_id": "voice-1", "face": "Alex"})
    assert not rt.members.may_send_face("Alex")
    rt.members.save({"id": alex.id, "name": "Alex", "person": "person.alex", "voice_id": "voice-1", "face": "Alex", "face_photos": True})
    assert rt.members.may_send_face("alex")
    rt.members.save({"name": "Robin", "kind": "child", "face": "Robin", "face_photos": True})
    assert not rt.members.may_send_face("Robin")


# ----- a whole conversation -----------------------------------------------------------------------------------------------
async def test_is_that_you_then_yes_through_the_voice_agent(hass: HomeAssistant) -> None:
    """The question, the yes, what's read out, and that somebody else can't carry the conversation on."""
    from custom_components.sentient.conversation import BackedUpAgent

    rt, sat, alex, _sam = await _with_secrets(hass)
    entry = hass.config_entries.async_entries("sentient")[0]
    hass.config_entries.async_update_entry(entry, options={**entry.options, "voice_agent": "conversation.primary"})
    await hass.async_block_till_done()
    rt = entry.runtime_data
    agent = BackedUpAgent(entry)
    agent.hass, agent.entity_id = hass, "conversation.sentient"
    agent.async_write_ha_state = lambda: None  # not added to an entity platform here
    seen = []

    async def model(_agent_id, user_input):
        """Looks up what's asked about, as the AI would, and says what the tool gave it."""
        tool = AboutMeTool()
        out = await tool.async_call(hass, llm.ToolInput(tool.name, {}), _ctx(sat))
        out = getattr(out, "data", out)
        turn = profiles.CURRENT.get()
        seen.append((user_input.conversation_id, turn.level, turn.member and turn.member.name, out))
        return replace(response(out.get("ask_first") or out.get("say") or "; ".join(out["saved"]), listen="ask_first" in out),
                       conversation_id=user_input.conversation_id or "new")

    def ask(text):
        return replace(request(text, cid="kitchen-1", device=sat.id), satellite_id="assist_satellite.kitchen")

    heard = [voice(score=0.68), voice(score=None, lead=None, reason="carried_over"), voice("sam")]
    with patch("custom_components.sentient.voice_id.lookup", side_effect=lambda *_a, **_k: heard.pop(0)), \
            patch.object(agent, "_converse", AsyncMock(side_effect=model)):
        first = await agent.async_process(ask("What do you know about me?"))
        assert first.response.speech["plain"]["speech"] == "Is that you, Alex?" and first.continue_conversation
        said = await agent.async_process(ask("Yes"))
        assert "nervous" in said.response.speech["plain"]["speech"]
        await agent.async_process(ask("And what else?"))
    assert [s[1:3] for s in seen] == [("probably", "Alex"), ("sure", "Alex"), ("sure", "Sam")]
    assert "nervous" in str(seen[1][3]) and "notebook" not in str(seen[1][3])
    assert "nervous" not in str(seen[2][3]) and seen[2][0] != seen[1][0]  # Sam starts afresh, not in Alex's conversation
    kept = str(rt.timeline.items if hasattr(rt.timeline, "items") else "") + str(rt.sessions.describe())
    assert "nervous" not in kept
    assert profiles.CURRENT.get() is None and profiles.PERSONAL_TURN.get() is None
    assert [r["level"] for r in rt.members.scores] == ["probably", "sure", "sure"]


async def test_being_recognised_allows_nothing_outside_memories(hass: HomeAssistant) -> None:
    """Only memory, preference and People code may read how sure it is: never locks, the alarm or a confirmation."""
    from pathlib import Path
    import re

    allowed = {"members", "memory", "llm_api", "voice_id", "conversation", "conversations", "tastes", "websocket", "clipwatch",
               "faces", "backup", "privacy", "__init__", "reflection", "config_flow"}
    folder = Path(profiles.__file__).parent
    users = {p.stem for p in folder.glob("*.py") if re.search(r"(?:from \.members|from \. import members|\.members\b)", p.read_text(encoding="utf-8"))}
    assert users <= allowed, users - allowed


async def test_recall_awaiting_identity_confirmation_credits_no_candidates(hass: HomeAssistant):
    rt, sat, _alex, _sam = await _with_secrets(hass)
    shared = next(m for m in rt.memory.items if m.text.startswith("The tree house ladder"))
    result = await _use(hass, RecallTool(), {"query": "tree house", "also": ["ladder"]},
                        sat, speaker=voice(score=0.68), said="what about the tree house")
    assert result["ask_first"] == "Is that you, Alex?" and "ladder" not in str(result)
    assert shared.hits == 0 and shared.used is None
