"""Shared fixtures."""

from pathlib import Path

import pytest


# Where a test's frozen clock starts: a Wednesday noon in the test house (US/Pacific), well away from the
# overnight reflection (04:30), the self-test and the morning jobs. Starting from the real time made a test's
# result depend on when CI ran it: on 19 Dec a run that began at 04:28:56 had the 04:30 reflection take one of
# the driveway test's scripted AI answers, and the same commit passed 24 seconds later.
FROZEN_START = "2026-12-16 20:00:00+00:00"


@pytest.fixture(scope="session", autouse=True)
def close_the_database_after_its_reads():
    """The recorder closes its database while reads may still be running in its own threads. In a house each thread has
    its own connection. Here they all share one in memory, and closing it under a read crashes Python and fails whichever
    test was ending. So wait for the threads, which have been told to stop, before it is closed."""
    from unittest.mock import patch

    from homeassistant.components.recorder import Recorder

    close = Recorder._close_connection

    def after_reads(self) -> None:
        executor = self._db_executor
        if executor is not None and executor._shutdown:
            for thread in list(executor._threads):
                thread.join(10)
        close(self)

    with patch.object(Recorder, "_close_connection", after_reads):
        yield


@pytest.fixture(autouse=True)
def internet_is_up():
    """No test may look for the real internet; the outage tests say when it's down."""
    from unittest.mock import patch

    async def connected() -> bool:
        return True

    with patch("custom_components.sentient.outage._connected", connected):
        yield


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(request):
    """Let Home Assistant load custom_components/sentient.

    The recorder has to be prepared before hass starts, so set it up first
    for tests that ask for it. A test with a frozen clock starts it at FROZEN_START, before hass starts, so
    the house's scheduled jobs fall at the same moments in every run; the test can still move it.
    """
    if "freezer" in request.fixturenames:
        request.getfixturevalue("freezer").move_to(FROZEN_START)
    if "recorder_mock" in request.fixturenames:
        request.getfixturevalue("recorder_mock")
    request.getfixturevalue("enable_custom_integrations")
    yield


@pytest.fixture(params=["doc", "rtf"])
def formatted_document(request, tmp_path):
    suffix = request.param
    path = tmp_path / f"Household.{suffix.upper()}"
    if suffix == "doc":
        # Synthetic text saved as a Word 97 document using LibreOffice.
        path.write_bytes((Path(__file__).parent / "fixtures" / "household-word97.doc").read_bytes())
    else:
        path.write_bytes(
            rb"{\rtf1\ansi\ansicpg1252\uc1 Chapter 1\par Caf\'e9 pie serves four. Use 200 g of flour. "
            rb"Cook at 180 degrees for 25 minutes.\par Chapter 2\par The replacement filter is model AP-450. "
            rb"Twist the cover anticlockwise and lift it out.\par}"
        )
    return path


@pytest.fixture
def spot_camera(hass, tmp_path):
    """A camera that returns a picture and a local media folder, so a spot can be cropped and masked.

    Without both, a check of a drawn spot now says it couldn't check instead of sending the whole frame.
    """
    import io
    from unittest.mock import patch

    from homeassistant.components.camera import Image as CameraImage
    from PIL import Image

    import random

    def picture(*_args, **_kwargs):
        # a different scene each time, so the "picture hasn't changed" shortcut never hides a look
        img = Image.new("RGB", (64, 48))
        img.putdata([tuple(random.randrange(256) for _ in range(3)) for _ in range(64 * 48)])
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        return CameraImage("image/jpeg", buf.getvalue())

    hass.config.media_dirs = {"local": str(tmp_path)}
    with patch("homeassistant.components.camera.async_get_image", side_effect=picture):
        yield tmp_path
