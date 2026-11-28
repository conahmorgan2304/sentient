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
