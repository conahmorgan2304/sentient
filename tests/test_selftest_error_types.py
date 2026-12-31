"""A failed lookup keeps the kind of exception Home Assistant reported, and nothing else."""
from custom_components.sentient.selftest import tool_error_types


def _row(name, error):
    return {"tool_name": name, "tool_result": {"error": error}}


def test_the_exception_name_is_kept_for_a_failed_tool() -> None:
    rows = [_row("assist__GetLiveContext", "HomeAssistantError")]

    assert tool_error_types(rows, {"GetLiveContext": "tool_failed"}) == {"GetLiveContext": "HomeAssistantError"}


def test_free_text_is_never_kept() -> None:
    rows = [_row("GetLiveContext", "Error: no entity light.childs_room"), _row("other", "Kitchen")]

    assert tool_error_types(rows, {"GetLiveContext": "tool_failed", "other": "tool_failed"}) == {}


def test_a_tool_that_did_not_end_in_error_is_left_out() -> None:
    assert tool_error_types([_row("GetLiveContext", "MatchFailedError")], {}) == {}
