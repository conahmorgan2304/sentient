"""19 Dec: a frozen test clock started from the real time, so a result depended on when CI ran the test.

The same commit failed at 04:28:56 (the 04:30 overnight reflection took the driveway test's AI answer) and
passed 24 seconds later. Every frozen clock now starts at the same quiet moment.
"""

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from tests.conftest import FROZEN_START


async def test_a_frozen_clock_starts_at_the_same_moment_in_every_run(hass: HomeAssistant, freezer) -> None:
    assert dt_util.utcnow() == dt_util.parse_datetime(FROZEN_START)
    assert dt_util.now().strftime("%a %H:%M") == "Wed 12:00"  # midday in the test house, far from the night jobs
    freezer.tick(60)
    assert (dt_util.utcnow() - dt_util.parse_datetime(FROZEN_START)).total_seconds() == 60  # tests still move it
