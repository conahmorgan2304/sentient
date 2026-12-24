"""Private case review uses existing reliability and the real Mind API."""
from copy import deepcopy
from functools import partial
from unittest.mock import AsyncMock, patch

from custom_components.sentient.reliability import classify
from custom_components.sentient.voice_regression import replay
from tests.test_reliability import _setup


def test_frozen_replay_compares_actual_checker_results():
    old = replay("claimed_done", classify)
    new = replay("claimed_done", partial(classify, reviewed_checks=True))
    assert old == {"total": 4, "passed": 2, "missed": 1, "false_flags": 1}
    assert new == {"total": 4, "passed": 4, "missed": 0, "false_flags": 0}
    for kind in ("tool_failed", "no_evidence", "offered_impossible"):
        assert replay(kind, classify) == replay(kind, partial(classify, reviewed_checks=True))
        assert replay(kind, classify)["false_flags"] == 0


async def test_voice_log_to_mind_review_saves_only_finite_case_metadata(hass, hass_ws_client):
    entry = await _setup(hass, voice_case_replay=True)
    rt = entry.runtime_data
    ws = await hass_ws_client(hass)
    private = "Private example password"
    rt.conversations.attach("replay-case", None)
    for role, text in (("user", "Can you say something?"), ("assistant", f"Done. {private}.")):
        rt.conversations._chat("replay-case", "content_added", {"content": {"role": role, "content": text}})
    assert rt.reliability.replay_summary() == [{"kind": "claimed_done", "review": None, "before": None, "after": None}]
    await ws.send_json({"id": 1, "type": "sentient/mind/details"})
    res = await ws.receive_json()
    assert res["success"] and res["result"]["voice_replay"][0]["kind"] == "claimed_done"
    await ws.send_json({"id": 2, "type": "sentient/reliability/review", "case": "claimed_done", "verdict": "confirmed"})
    res = await ws.receive_json()
    assert res["success"]
    assert res["result"][0]["after"]["passed"] > res["result"][0]["before"]["passed"]
    saved = deepcopy(rt.reliability._saved()["voice_replay"])
    assert private not in str(saved)
    rt.reliability.voice_replay.restore(saved)
    assert rt.reliability.replay_summary()[0]["review"] == "confirmed"
    with patch.object(rt.selftest, "async_again", AsyncMock()) as repeat:
        assert await rt.writeups.async_look() is None
        repeat.assert_not_awaited()
    rt.speech.guest_mode = True
    await ws.send_json({"id": 3, "type": "sentient/reliability/review", "case": "claimed_done", "verdict": "false_alarm"})
    assert not (await ws.receive_json())["success"]
    rt.reliability.update_options({**rt.options, "voice_case_replay": False})
    assert rt.reliability.replay_summary() is None
    assert "voice_replay" not in rt.reliability._saved()
