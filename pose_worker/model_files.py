"""Download MediaPipe's two model files from Google when the administrator turns it on.

Both are published by Google under the Apache License 2.0. Each address names one published version, and a file is kept
only when its size and SHA-256 match. YOLO26 isn't here: its licence differs, so you supply that file yourself.
"""
from __future__ import annotations

import hashlib
import os
from urllib.request import Request, urlopen

_HOME = "https://storage.googleapis.com/mediapipe-models/"
SOURCES = {
    "efficientdet_lite0.tflite": (
        _HOME + "object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite", 4602795,
        "0720bf247bd76e6594ea28fa9c6f7c5242be774818997dbbeffc4da460c723bb"),
    "pose_landmarker_lite.task": (
        _HOME + "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task", 5777746,
        "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"),
}


def fetch(name, directory):
    """Save one listed file, or raise OSError or ValueError and leave nothing behind."""
    address, size, digest = SOURCES[name]
    request = Request(address, headers={"User-Agent": "sentient-pose-worker"})
    with urlopen(request, timeout=20) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("The download left HTTPS")
        body = response.read(size + 1)
    if len(body) != size or hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("The downloaded file isn't the expected one")
    partial = directory / f"{name}.partial"
    try:
        partial.write_bytes(body)
        os.replace(partial, directory / name)
    finally:
        partial.unlink(missing_ok=True)
