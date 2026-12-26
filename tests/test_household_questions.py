"""The scored question test: everyday questions with known answers, asked through Assist on a speaker and signed in.

Three outcomes count: answered right without the AI, passed on to the AI, or answered wrongly (a refusal is wrong too,
because the AI is never given the chance). Run with -s to see the table.
"""
import pytest
from homeassistant.core import Context

from tests.household_day import FOLLOW_UPS, KNOWN, PASS_ON, REWORDED, live_through, right
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

AI = "The model was asked."
LIVE = dict(instant_answers=True, unified_evidence=True, room_heating_history=True, history_from_speakers=True)
EVIDENCE = dict(native_household_questions=True, evidence_investigation=True)


async def ask(turn, provider, text, where, cid=None):
    said, listening, cid = await turn(text, AI, AI, AI, cid=cid, **where)
    return said, "ai" if provider.await_count else "local", listening, cid


def score(said, how, patterns):
    return "passed on" if how == "ai" else "right" if right(said, patterns) else "wrong"


@pytest.fixture(params=["speaker", "signed_in"])
def where(request, registered_speaker, hass_admin_user):  # noqa: F811
    device, satellite, _ = registered_speaker
    return (dict(context=Context(), device=device, satellite=satellite) if request.param == "speaker"
            else dict(context=Context(user_id=hass_admin_user.id)))


@pytest.mark.parametrize("evidence", [False, True], ids=["as_live", "evidence_on"])
async def test_known_answers(recorder_mock, hass, assist, where, freezer, evidence):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE, **(EVIDENCE if evidence else {}))
    await live_through(hass, freezer)
    table = {}
    for question, patterns in KNOWN.items():
        said, how, _, _ = await ask(turn, provider, question, where)
        table[question] = (score(said, how, patterns), said)
    for question in PASS_ON:
        said, how, _, _ = await ask(turn, provider, question, where)
        table[question] = ("right" if how == "ai" else "wrong", said)
    print()
    for question, (outcome, said) in table.items():
        print(f"{outcome:9} {question:62} {said if outcome != 'passed on' else ''}")
    totals = {k: sum(table[q][0] == k for q in KNOWN) for k in ("right", "passed on", "wrong")}
    print("KNOWN", totals, "PASS ON", sum(table[q][0] == "right" for q in PASS_ON), "of", len(PASS_ON))
    assert not [q for q, (outcome, _) in table.items() if outcome == "wrong"]
    assert totals["right"] >= 40


async def test_the_same_questions_put_differently(recorder_mock, hass, assist, where, freezer):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE)
    await live_through(hass, freezer)
    for question, patterns in REWORDED.items():
        said, how, _, _ = await ask(turn, provider, question, where)
        assert how == "local" and right(said, patterns), (question, said)


async def test_follow_ups(recorder_mock, hass, assist, where, freezer):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE)
    await live_through(hass, freezer)
    good, bad = 0, []
    for first, second, patterns in FOLLOW_UPS:
        _, _, listening, cid = await ask(turn, provider, first, where)
        assert not listening
        said, how, _, _ = await ask(turn, provider, second, where, cid)
        outcome = score(said, how, patterns)
        good += outcome == "right"
        if outcome != "right":
            bad.append((outcome, first, second, said))
    print("\nFOLLOW-UPS", good, "of", len(FOLLOW_UPS), *bad, sep="\n")
    assert not [b for b in bad if b[0] == "wrong"]
    assert good >= 18


async def test_evidence_settings_answer_an_allowed_speaker(recorder_mock, hass, assist, registered_speaker, freezer):  # noqa: F811
    """With the evidence settings on, a speaker the household allows was told it was private."""
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE, **EVIDENCE, household_facts=False)
    await live_through(hass, freezer)
    device, satellite, _ = registered_speaker
    where = dict(context=Context(), device=device, satellite=satellite)
    said, how, _, _ = await ask(turn, provider, "How many times did the back door open today?", where)
    assert how == "local" and "3 openings" in said
    rt.options["history_from_speakers"] = False
    said, how, _, _ = await ask(turn, provider, "How many times did the back door open today?", where)
    assert how == "local" and "private" in said
