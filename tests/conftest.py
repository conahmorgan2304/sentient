"""Shared fixtures."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(request):
    """Let Home Assistant load custom_components/sentient.

    The recorder has to be prepared before hass starts, so set it up first
    for tests that ask for it.
    """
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
