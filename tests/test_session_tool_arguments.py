"""10 Dec 12:36: "Set it to 21" called sentient_session with a null missing_detail. The call failed ("expected str at
'missing_detail'"), the heating wasn't set and the voice asked "Shall I set the heating to 21 degrees?" instead."""
from custom_components.sentient.voice_api import SessionTool


def test_the_session_tool_takes_what_a_model_sends_for_a_note_rather_than_failing() -> None:
    schema = SessionTool.parameters
    # the call that failed live: nothing is missing, said as null
    assert schema({"active": False, "missing_detail": None})["missing_detail"] == ""
    assert schema({"goal": None, "topic": None, "question": None}) == {"goal": "", "topic": "", "question": ""}
    # other near-misses
    assert schema({"missing_detail": ["the room", "the time"]})["missing_detail"] == "the room, the time"
    assert schema({"goal": 21})["goal"] == "21"
    # ordinary text is untouched, and an absent field stays absent
    assert schema({"goal": "set the heating to 21"}) == {"goal": "set the heating to 21"}
    assert schema({"active": True}) == {"active": True}
