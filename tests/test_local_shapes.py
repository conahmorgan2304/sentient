"""Small-model shapes may reduce formatting errors, never loosen source guards."""
from datetime import UTC, datetime

from custom_components.sentient.background_trial import valid_output
from custom_components.sentient.local_shapes import tags_shape
from custom_components.sentient.memory import Memory
from custom_components.sentient.notice import Change, local_completion_shape, notice_evidence_check
from custom_components.sentient.upkeep import tag_evidence_check, tidy_local_shape, tidy_review_evidence_check


def test_tag_fields_cannot_lose_or_invent_source_ids():
    texts = {"abcdef": "The kettle is beside the toaster", "abcdef1": "Mugs are on the shelf"}
    shape = tags_shape(texts)
    good = {"m_abcdef": "brew", "m_abcdef1": "cups"}
    assert valid_output(shape.structure, good)
    assert tag_evidence_check(texts)(shape.decode(good))
    for invalid in ({"m_abcdef": "brew"}, {**good, "other": "red"}, {**good, "m_abcdef": "brew\nabcdef1: invented"}):
        assert shape.decode(invalid) is None
    # Schema alone is not semantics: source words and invalid phrases still fail.
    assert shape.decode({**good, "m_abcdef1": "on"}) is None
    free = tags_shape({"abcdef": "The saxophone has a black case"})
    assert free.decode({"m_abcdef": "wind"}) == {"tags": "abcdef: wind"}
    assert tags_shape({str(i): "sample" for i in range(9)}) is None


def test_review_candidate_can_only_select_locally_corroborated_pairs():
    a = Memory("Bins go out on Friday", id="000001")
    b = Memory("Bins go out on Thursday", id="000002")
    c = Memory("The keyboard is broken", id="000003")
    private = Memory("Bins go out on Thursday", id="000004", level="private")
    items = [a, b, c, private]
    shape = tidy_local_shape(items)
    assert list(shape.structure) == ["review_1"]
    check = tidy_review_evidence_check(items)
    good = shape.decode({"review_1": True})
    assert good == {"remove": "", "merge": "000001,000002 => review"}
    assert check(good) is True
    assert shape.decode({"review_1": False}) == {"remove": "", "merge": ""}
    assert check(shape.decode({"review_1": False})) is None  # safe but missing a known possible review is not proof
    assert not check({"remove": b.id, "merge": ""})
    assert not check({"remove": "", "merge": "000001,000003 => review"})
    assert not check({"remove": "", "merge": "000002,000004 => review"})
    assert shape.decode({"review_1": "true"}) is None
    assert shape.decode({"review_1": True, "review_2": True}) is None
    # Evidence is frozen before subsequent edits.
    a.text = "The kitchen is blue"
    assert check(good)


def test_completion_choice_cannot_select_start_or_invent_speech():
    now = datetime.now(UTC)
    start = Change("sensor.iron", "Iron Status", "Kitchen", "standby", "heating", "", now)
    done = Change("sensor.bread", "Bread maker", "Kitchen", "running", "done", "", now)
    topics = {"first": [start], "second": [done]}
    shape = local_completion_shape([start, done], topics, "No recent remarks.", "en")
    assert shape.structure["choice"]["selector"]["select"]["options"] == ["quiet", "second"]
    good = shape.decode({"choice": "second"})
    assert good == {"speak": True, "message": "The bread maker has finished.", "question": False, "topic_id": "second"}
    check = notice_evidence_check([start, done], topics, ["Kitchen"], language="en")
    assert check(good) and check(shape.decode({"choice": "quiet"}))
    for invalid in ({"choice": "first"}, {"choice": "all"}, {"choice": "second", "message": "I started the iron"}):
        assert shape.decode(invalid) is None
    assert local_completion_shape([start], None, "", "en") is None
    assert local_completion_shape([start, done], topics, "", "fr") is None
    assert local_completion_shape([done, Change("binary_sensor.door", "Door", "Kitchen", "off", "on", "", now)], None, "", "en") is None


def test_contact_choice_only_compares_a_literal_current_reference():
    from custom_components.sentient.notice import local_contact_shape, notice_task
    now = datetime.now(UTC)
    door = Change("binary_sensor.door", "Back door", "Kitchen", "off", "on", "", now, contact=True)
    shape = local_contact_shape([door], "No recent remarks.", "en", {"speak": True, "message": "The back door's open."})
    assert len(shape.instructions) < len(notice_task([door], None, "No recent remarks.", "", "en")["instructions"])
    assert shape.structure["choice"]["selector"]["select"]["options"] == ["quiet", "report"]
    assert shape.decode({"choice": "report"}) == {"speak": True, "message": "Back door is open.", "question": False}
    assert shape.decode({"choice": "quiet"}) == {"speak": False, "message": "", "question": False}
    assert shape.decode({"choice": "closed"}) is None
    assert shape.decode({"choice": "report", "message": "I opened the door"}) is None
    assert local_contact_shape([door], "", "en", {"speak": False}) is not None
    assert local_contact_shape([door], "", "en", {"speak": True, "message": "The back door is closed."}) is None
    assert local_contact_shape([door], "", "en", {"speak": True, "message": "The back door is open. Shall I close it?", "question": True}) is None
    assert local_contact_shape([door], "", "en", {"speak": False, "message": "It's open"}) is None
    assert local_contact_shape([door], "", "fr", {"speak": False}) is None
