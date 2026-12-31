"""Old self-test questions are cleared from history so they stop counting as people asking."""
from custom_components.sentient.conversations import drop_selftest_bursts


def _ep(start, text):
    return {"id": text[:4] + start[-6:], "start": start, "turns": [{"who": "them", "text": text}, {"who": "me", "text": "ok"}]}


def test_burst_of_selftest_questions_is_removed_but_real_ones_stay():
    burst = [_ep(f"2026-11-09T03:25:0{i}+00:00", q) for i, q in enumerate(
        ["Is the alarm on?", "What time is it?", "Is anything open?", "What reminders have I got?"])]
    real = [_ep("2026-11-09T08:00:00+00:00", "Is the alarm on?"), _ep("2026-11-08T08:00:00+00:00", "Play some jazz")]
    kept = drop_selftest_bursts(burst + real)
    assert kept == real


def test_two_lookalike_questions_are_kept():
    eps = [_ep("2026-11-09T08:00:00+00:00", "Is the alarm on?"), _ep("2026-11-09T08:00:30+00:00", "Is anything open?")]
    assert drop_selftest_bursts(eps) == eps


def test_current_reading_self_test_does_not_credit_wrong_or_ambiguous_values():
    from custom_components.sentient.selftest import numeric_reading

    assert numeric_reading("It's twenty degrees.", 20, 0.5) is True
    assert numeric_reading("It's currently sixteen degrees; the target is twenty.", 20, 0.5) is None
    assert numeric_reading("It's sixteen degrees.", 20, 0.5) is False
    assert numeric_reading("20°F", 20, 0.5) is False
    assert numeric_reading("68°F", 68, 0.5, "°F") is True
    assert numeric_reading("68°C", 68, 0.5, "°F") is False
    assert numeric_reading("20 kWh.", 20, 0.1, "kWh") is True
    assert numeric_reading("20 Wh.", 20, 0.1, "kWh") is False
    assert numeric_reading("Twenty watt hours.", 20, 0.1, "kWh") is False
    assert numeric_reading("Twenty kilowatt-hours.", 20, 0.1, "kWh") is True
    assert numeric_reading("20 kWh and 25 kWh.", 20, 0.1, "kWh") is None
