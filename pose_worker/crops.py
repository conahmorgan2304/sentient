"""Letterboxed crops shared by the example engines, and the way back to frame coordinates."""
from __future__ import annotations

SIDE = 640
MAX_CROPS = 4
MAX_DETECTIONS = 12
SEARCH_SIDE = 448  # the smallest search area: enlarging less than this mostly enlarges a night picture's grain


def window(box, width, height):
    """A padded square around one person, clipped to the frame."""
    left, top, right, bottom = box
    side = max(256, round(2 * max(right - left, bottom - top)))
    x = (left + right - side) // 2
    y = (top + bottom - side) // 2
    return max(x, 0), max(y, 0), min(x + side, width), min(y + side, height)


def search_area(near, width, height):
    """A wide square, in pixels, around where Frigate tracked somebody. Wide because that place is approximate."""
    left, top, right, bottom = near[0] * width, near[1] * height, near[2] * width, near[3] * height
    half = max(SEARCH_SIDE, 3 * max(right - left, bottom - top)) / 2
    x, y = (left + right) / 2, (top + bottom) / 2
    return (max(round(x - half), 0), max(round(y - half), 0),
            min(round(x + half), width), min(round(y + half), height))


def overlap(a, b):
    """How much of the smaller box lies in the other, from 0 to 1."""
    shared = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((box[2] - box[0]) * (box[3] - box[1]) for box in (a, b))
    return shared / smaller if smaller > 0 else 0


def missed(near, boxes):
    """Whether the whole-frame look found nobody where Frigate did."""
    return near is not None and not any(overlap(near, box) >= 0.5 for box in boxes)


def add_new(boxes, found):
    """Add people the closer look found, without counting anybody twice."""
    for box in found:
        if len(boxes) < MAX_DETECTIONS and not any(overlap(box, other) >= 0.5 for other in boxes):
            boxes.append(box)


def resize(rgb, width, height):
    import numpy as np
    from PIL import Image

    return np.asarray(Image.fromarray(rgb).resize((width, height), Image.Resampling.BILINEAR))


def letterbox(rgb, crop):
    """The crop on a SIDE square, and a function from square pixels to frame pixels.

    The function returns None for a point in the padding, or its nearest point in the crop when asked to clamp.
    """
    import numpy as np

    left, top, right, bottom = crop
    w, h = right - left, bottom - top
    scale = SIDE / max(w, h)
    scaled_w, scaled_h = max(1, round(w * scale)), max(1, round(h * scale))
    pad_x, pad_y = (SIDE - scaled_w) // 2, (SIDE - scaled_h) // 2
    padded = np.full((SIDE, SIDE, 3), 114, dtype=np.uint8)
    padded[pad_y:pad_y + scaled_h, pad_x:pad_x + scaled_w] = resize(rgb[top:bottom, left:right], scaled_w, scaled_h)

    def back(x, y, clamp=False):
        x, y = (x - pad_x) * w / scaled_w, (y - pad_y) * h / scaled_h
        if clamp:
            return left + min(max(x, 0), w), top + min(max(y, 0), h)
        return (left + x, top + y) if 0 <= x < w and 0 <= y < h else None

    return padded, back
