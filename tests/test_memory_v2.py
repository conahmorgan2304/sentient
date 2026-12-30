"""Memory 2.0: dated things expire, newer replaces older, links to the house, synonyms."""

from datetime import date

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar

from custom_components.sentient.memory import MemoryStore, expiry_for

MON = date(2026, 11, 16)  # a Monday


def test_expiry_from_the_words():
    assert expiry_for("The boiler engineer is coming on Thursday", MON) == "2026-11-20"
    assert expiry_for("Parcel arriving tomorrow", MON) == "2026-11-18"
    assert expiry_for("Bins are going out tonight", MON) == "2026-11-17"
    assert expiry_for("Dentist on 3rd December", MON) == "2026-12-04"
    assert expiry_for("Next Monday the window cleaner comes", MON) == "2026-11-24"
    assert expiry_for("The bins go out every Thursday", MON) is None  # a habit
    assert expiry_for("Football on Thursdays", MON) is None
    assert expiry_for("The rabbits live by the shed", MON) is None


async def test_expired_memories_go_unless_pinned(hass: HomeAssistant):
    store = MemoryStore(hass, "t")
    await store.async_load()
    a = store.add("The boiler engineer is coming on Thursday")
    b = store.add("The plumber is coming tomorrow")
    store.pin(b.id)
    keep = store.add("The rabbits live by the shed")
    a.expires = b.expires = "2026-11-01"
    assert not store.live(a, date(2026, 11, 2))
    gone = store.prune_expired(date(2026, 11, 2))
    assert gone == [a] and {m.id for m in store.items} == {b.id, keep.id}
    assert store.changed[-1]["kind"] == "expired"


async def test_newer_replaces_older_only_when_just_the_value_changed(hass: HomeAssistant):
    store = MemoryStore(hass, "t")
    await store.async_load()
    store.add("The heating is comfortable at 20 degrees")
    store.add("The heating is comfortable at 21 degrees")
    store.add("The living room cooler is in use")
    store.add("The living room cooler is not in use")
    store.add("The bins go out on Thursday")
    store.add("The recycling goes out on Thursday")  # different thing: both kept
    texts = [m.text for m in store.items]
    assert texts == ["The heating is comfortable at 21 degrees", "The living room cooler is not in use",
                     "The bins go out on Thursday", "The recycling goes out on Thursday"]
    assert [c["kind"] for c in store.changed] == ["replaced", "replaced"]


async def test_links_and_synonyms_help_recall(hass: HomeAssistant):
    area = ar.async_get(hass).async_create("Living Room")
    hass.states.async_set("light.landing_light", "off", {"friendly_name": "Landing light"})
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    store = MemoryStore(hass, "t")
    await store.async_load()
    m = store.add("Alex likes the landing light dim at night")
    assert set(m.links) == {"light.landing_light", "person.alex"}
    lamp = store.add("The lamp in the living room goes on at sunset")
    assert f"area:{area.id}" in lamp.links
    store.add("The rabbits live by the shed")
    assert store.search("living room light", count_hits=False)[0].id == lamp.id  # synonym: light ~ lamp
    assert store.for_prompt("what does Alex like?", 2)[0].id == m.id



async def test_check_up_finds_conflicts_and_duplicates_and_resolves_them(hass: HomeAssistant):
    store = MemoryStore(hass, "t")
    await store.async_load()
    a = store.add("When asked to turn up the heater, turn it on first", "preference")
    store.pin(a.id)
    b = store.add("When asked to turn up the heater, don't turn it on first", "preference")  # pinned a survives
    c = store.add("By the kitchen speaker I mean the kitchen echo", "preference")
    d = store.add("By the kitchen speaker I mean the kitchen echo", "correction")
    store.add("The rabbits live by the shed")
    pairs = store.review()
    kinds = {(p["kind"], frozenset((p["newer"]["id"], p["older"]["id"]))) for p in pairs}
    assert ("conflict", frozenset((a.id, b.id))) in kinds and ("duplicate", frozenset((c.id, d.id))) in kinds
    dup = next(p for p in pairs if p["kind"] == "duplicate")
    assert store.resolve(dup["pair"], c.id) and store.get(d.id) is None
    con = next(p for p in pairs if p["kind"] == "conflict")
    assert store.resolve(con["pair"], None)  # both fine: not asked again
    assert store.review() == []


async def test_repeated_dated_memory_gets_a_fresh_expiry(hass, freezer):
    store = MemoryStore(hass, "dated")
    freezer.move_to("2026-11-09T12:00:00Z")
    old = store.add("Parcel arriving tomorrow")
    freezer.move_to("2026-11-12T12:00:00Z")
    new = store.add("Parcel arriving tomorrow")
    assert new.id != old.id and new.expires == "2026-11-14"
    assert store.search("parcel", count_hits=False) == [new]


async def test_pinning_writes_the_day_in(hass: HomeAssistant, hass_storage):
    """16 Nov: "Conah set up a new voice ID integration today", pinned on 10 Nov, still said "today" six days on."""
    from custom_components.sentient.memory import dated_text

    store = MemoryStore(hass, "t")
    await store.async_load()
    m = store.add("Someone set up voice recognition today so their voice can be recognised")
    m.expires = "2026-11-11"  # about 10 November
    store.pin(m.id)
    assert m.text == "Someone set up voice recognition on 10 November 2026 so their voice can be recognised"
    habit = store.add("The rabbits live by the shed")
    store.pin(habit.id)
    assert habit.text == "The rabbits live by the shed"  # not about a day: unchanged
    unpinned = store.add("The parcel is coming this afternoon")
    assert "this afternoon" in unpinned.text  # it'll expire, so it can keep its own words
    assert dated_text("Bins went out tonight", "2026-11-17") == "Bins went out on 16 November 2026"
    # already pinned before this change: put right when loaded
    hass_storage["sentient.t2.memory"] = {"version": 1, "key": "sentient.t2.memory", "data": {"items": [
        {"text": "The new speaker was set up today", "category": "fact", "id": "a1", "created": "2026-11-10T10:00:00+00:00",
         "pinned": True, "expires": "2026-11-11"}]}}
    old = MemoryStore(hass, "t2")
    await old.async_load()
    assert old.items[0].text == "The new speaker was set up on 10 November 2026"


async def test_check_up_catches_two_rules_that_pull_opposite_ways_in_different_words(hass: HomeAssistant):
    """30 Nov: two pinned rules about the living room heater contradicted each other and the check-up said all was well."""
    store = MemoryStore(hass, "t")
    await store.async_load()
    a = store.add("When turning the heating up, do not turn the living room heater on", "preference")
    b = store.add("When asked to turn up the living room heater, only turn it on first if it isn't already switched on", "preference")
    store.pin(a.id)
    store.pin(b.id)
    store.add("The cats are not allowed in the shed", "fact")
    store.add("The rabbits live by the shed", "fact")
    store.add("When asked to turn up the bedroom lamp, dim it first", "preference")  # about something else
    pairs = store.review()
    assert [(p["kind"], frozenset((p["newer"]["id"], p["older"]["id"]))) for p in pairs] == [("conflict", frozenset((a.id, b.id)))]


async def test_an_overnight_guess_fades_unless_a_person_confirms_it(hass: HomeAssistant, freezer):
    """30 Nov: guesses like "potential trip to Vegas" were fed into every prompt for ever."""
    freezer.move_to("2026-11-30T12:00:00Z")
    store = MemoryStore(hass, "guess")
    await store.async_load()
    guess = store.add("Potential trip to Vegas next year", "fact", source="reflection")
    told = store.add("The rabbits live by the shed", "fact", source="settings")
    assert guess.expires == "2027-01-29" and told.expires is None
    # worked out again later while still true: it lasts another stretch
    freezer.move_to("2026-12-20T12:00:00Z")
    assert store.add("Potential trip to Vegas next year", "fact", source="reflection").expires == "2027-02-18"
    # a person pins or corrects it: it is theirs now
    pinned = store.add("Does not eat mayonnaise", "preference", source="reflection")
    store.pin(pinned.id)
    fixed = store.add("Likes the lamp low", "preference", source="reflection")
    store.update(fixed.id, "Likes the lamp turned down low")
    assert store.live(pinned, date(2028, 1, 1)) and fixed.expires is None
    # and it goes when its time has passed
    assert [m.text for m in store.prune_expired(date(2027, 3, 1))] == ["Potential trip to Vegas next year"]


async def test_guesses_saved_before_expiry_existed_get_one_when_loaded(hass: HomeAssistant, freezer):
    freezer.move_to("2026-11-30T12:00:00Z")
    store = MemoryStore(hass, "old")
    await store.async_load()
    old = store.add("Probably going to Tenerife", "fact", source="reflection")
    old.expires = None
    old.created = "2026-09-01T10:00:00+00:00"
    store._items = [old]
    store.apply_guess_expiry()
    assert old.expires == "2026-10-31"


def test_personal_duplicates_and_replacements_keep_each_owner(hass):
    store = MemoryStore(hass, "owners")
    first = store.add("The heating is comfortable at 20 degrees", owner="alex")
    other = store.add("The heating is comfortable at 20 degrees", owner="sam")
    change = store.add("The heating is comfortable at 21 degrees", owner="Sam")
    assert first.id != other.id
    assert store.merge_duplicates() == []
    assert store.review() == []
    assert {m.id for m in store.items} == {first.id, change.id}


async def test_check_up_catches_a_set_time_against_no_schedule_and_a_reworded_fact(hass: HomeAssistant):
    """9 Dec (live): "The living room heater has no fixed schedule" sat beside "…is meant to come on by itself at
    ten o'clock at night" and "…turns it off at seven o'clock", and two wordings of the same car, yet the check-up
    was empty and the voice asked about the heater again."""
    store = MemoryStore(hass, "t")
    await store.async_load()
    none = store.add("The living room heater has no fixed schedule. It only comes on when someone turns it on.", "correction")
    ten = store.add("The living room heater is meant to come on by itself at ten o'clock at night.", "fact")
    seven = store.add("Whether the living room heater goes off at seven depends on how warm the living room is.", "fact")
    car = store.add("Kayleigh's car is a black Ford Kuga SUV that parks on the drive.", "fact")
    again = store.add("Kayleigh drives a black Ford Kuga SUV, usually parked on the drive.", "fact")
    # about other things, or about the same thing without a time: left alone
    store.add("The kettle is switched on by hand when someone makes a drink, not by itself.", "correction")
    store.add("The bedroom lamp goes on at seven o'clock.", "fact")
    store.add("The living room heater is in the corner by the window.", "fact")
    store.add("Never claim Kayleigh's car is on the drive without checking the camera first.", "correction")
    found = {(p["kind"], frozenset((p["newer"]["id"], p["older"]["id"]))) for p in store.review()}
    assert found == {
        ("conflict", frozenset((none.id, ten.id))),
        ("conflict", frozenset((none.id, seven.id))),
        ("duplicate", frozenset((car.id, again.id))),
    }


async def test_check_up_live_14_dec_heater_pairs(hass: HomeAssistant):
    """14 Dec (live): the check-up flagged a one-off "switched on by hand yesterday" against "no fixed schedule" and
    missed Conah's own "comes on by itself at ten" against it, because that one was his and the other the house's."""
    store = MemoryStore(hass, "t")
    await store.async_load()
    none = store.add("The living room heater has no fixed schedule. It only comes on when someone turns it on.", "correction")
    store.add("Someone manually switched on the living room heater at quarter past four yesterday morning.", "fact")
    ten = store.add("The living room heater is meant to come on by itself at ten o'clock at night.", "fact", owner="conah")
    store.add("The living room heater comes on at ten o'clock at night.", "fact", owner="kayleigh")
    found = {(p["kind"], frozenset((p["newer"]["id"], p["older"]["id"]))) for p in store.review()}
    assert ("conflict", frozenset((none.id, ten.id))) in found
    assert len([f for f in found if none.id in f[1]]) == 2  # Conah's and Kayleigh's, not the one-off


async def test_human_confirmation_never_inherits_a_guesses_expiry(hass, freezer):
    """A fact someone confirms must not vanish because it started as an overnight guess."""
    freezer.move_to("2026-11-30T12:00:00Z")
    store = MemoryStore(hass, "confirmed-guess")
    guess = store.add("The garden gate is blue", source="reflection")
    assert guess.expires == "2027-01-29"
    freezer.move_to("2026-12-20T12:00:00Z")
    confirmed = store.add("The garden gate is blue", source="conversation", origin="explicit")
    assert confirmed.id == guess.id
    assert confirmed.basis == "said" and confirmed.expires is None
    freezer.move_to("2027-03-01T12:00:00Z")
    assert confirmed in store.matching("What colour is the garden gate?")
    assert store.prune_expired() == []


async def test_reflection_repeat_does_not_extend_an_explicit_expiry(hass, freezer):
    """A dated event or temporary situation cannot become a sixty-day fact."""
    freezer.move_to("2026-11-30T12:00:00Z")
    store = MemoryStore(hass, "dated-guess")
    store.time_aware = True
    dated = store.add("The boiler engineer is coming on Thursday", source="reflection")
    temporary = store.add("The garden shed is out of bounds for two weeks", source="reflection")
    assert dated.expires == "2026-12-04" and temporary.expires == "2026-12-15"
    freezer.move_to("2026-12-02T12:00:00Z")
    assert store.add(dated.text, source="reflection").expires == "2026-12-04"
    assert store.add(temporary.text, source="reflection").expires == "2026-12-15"
    confirmed = store.add(dated.text, source="settings")
    assert confirmed.id == dated.id and confirmed.expires == "2026-12-04"
    freezer.move_to("2026-12-16T12:00:00Z")
    assert {m.id for m in store.prune_expired()} == {dated.id, temporary.id}


async def test_nightly_duplicate_cleanup_never_drops_a_different_owner_or_place(hass):
    """High word overlap is not proof of identical meaning; changing one name or room can matter."""
    store = MemoryStore(hass, "ambiguous-facts")
    first = store.add("The blue hatchback usually parked on the drive belongs to Alex", source="service")
    second = store.add("The blue hatchback usually parked on the drive belongs to Sam", source="conversation")
    hall = store.add("The spare rechargeable emergency torch is always kept in the hallway cupboard", source="service")
    shed = store.add("The spare rechargeable emergency torch is always kept in the garden cupboard", source="conversation")
    assert store.merge_duplicates() == []
    assert {m.id for m in store.items} == {first.id, second.id, hall.id, shed.id}
    # These are candidates for human review, not enough evidence to discard either.
    pairs = {frozenset((row["newer"]["id"], row["older"]["id"])) for row in store.review()}
    assert frozenset((first.id, second.id)) in pairs
    assert frozenset((hall.id, shed.id)) in pairs


async def test_nightly_duplicate_cleanup_preserves_corrections_and_privacy_levels(hass):
    store = MemoryStore(hass, "scope-duplicates")
    fact = store.add("Do not guess the gate latch state", "fact", source="service")
    correction = store.add(fact.text, "correction", source="conversation")
    private_scope = store.add("Alex likes Earl Grey tea", "fact", source="service", person="alex", level="personal")
    everyday_scope = store.add(private_scope.text, "preference", source="conversation",
                               person="alex", level="everyday")
    assert store.merge_duplicates() == []
    assert {m.id for m in store.items} == {fact.id, correction.id, private_scope.id, everyday_scope.id}


async def test_nightly_duplicate_cleanup_leaves_conflicting_values_for_review(hass):
    store = MemoryStore(hass, "conflicting-values")
    permission = store.add("The old porch light is allowed to turn on automatically")
    store.pin(permission.id)
    prohibition = store.add("The old porch light is not allowed to turn on automatically")
    old_temp = store.add("The hallway radiator is comfortable at 20 degrees")
    store.pin(old_temp.id)
    new_temp = store.add("The hallway radiator is comfortable at 21 degrees")
    assert store.merge_duplicates() == []
    assert {m.id for m in store.items} == {permission.id, prohibition.id, old_temp.id, new_temp.id}
    pairs = {frozenset((row["newer"]["id"], row["older"]["id"])): row["kind"] for row in store.review()}
    assert pairs[frozenset((permission.id, prohibition.id))] == "conflict"
    assert pairs[frozenset((old_temp.id, new_temp.id))] == "conflict"
