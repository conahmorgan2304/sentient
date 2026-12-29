"""What a checked clip's body landmarks show: standing, crouching or sitting, bending over, lying down, moving.

Plain geometry on the COCO landmarks a pose check returns. No picture, no model and no identity. One sample can be
wrong, so a posture is only reported once neighbouring samples agree, and anything that doesn't fit is "unclear".
"""
from __future__ import annotations

import math

from .pose_protocol import sample_step

POSTURES = ("standing", "low", "bent", "lying")
STANDING_LEG = 1.25  # torso lengths from hip to ankle, at least, when somebody is upright
MOVED = 0.5  # of a torso length each second, across the picture or towards the camera


def _middle(*points):
    seen = [p for p in points if p]
    return (sum(p[0] for p in seen) / len(seen), sum(p[1] for p in seen) / len(seen)) if seen else None


def _joints(points, width, height):
    """Shoulders, hips, knees and ankles in pixels, so a wide or tall picture doesn't skew the angles."""
    scaled = [(p[0] * width, p[1] * height) if p else None for p in points]
    return [_middle(scaled[i], scaled[i + 1]) for i in (5, 11, 13, 15)], scaled


def posture(points, width, height):
    """One of POSTURES for one person in one sample, or None when the landmarks don't settle it."""
    (shoulder, hip, knee, ankle), _ = _joints(points, width, height)
    if not shoulder or not hip or not (knee or ankle):
        return None
    dx, dy = hip[0] - shoulder[0], hip[1] - shoulder[1]
    torso = math.hypot(dx, dy)
    if torso < 1:
        return None
    lean = math.degrees(math.atan2(abs(dx), dy))
    thigh = (knee[1] - hip[1]) / torso if knee else None
    leg = (ankle[1] - hip[1]) / torso if ankle else None
    if lean > 55:
        lowest = max(value for value in (thigh, leg) if value is not None)
        if lowest < 0.35:
            return "lying"
        return "bent" if leg is not None and leg > 1.0 else None
    if lean < 45 and thigh is not None and thigh < 0.45 and (leg is None or leg < 1.3):
        # Close to the camera the legs run off the bottom of the picture and the knees are guessed beside the hips,
        # so with no feet in sight and no room for a standing leg, somebody upright looks the same as somebody low.
        if leg is None and height - hip[1] < STANDING_LEG * torso:
            return None
        return "low"
    if lean < 30 and ((leg is not None and leg > STANDING_LEG) or (leg is None and thigh > 0.7)):
        return "standing"
    return None


def arm_raised(points, width, height):
    """A wrist clearly above its own shoulder."""
    (shoulder, hip, _knee, _ankle), scaled = _joints(points, width, height)
    if not shoulder or not hip:
        return False
    torso = math.dist(shoulder, hip)
    return any(scaled[w] and scaled[s] and scaled[s][1] - scaled[w][1] > torso * 0.25 for w, s in ((9, 5), (10, 6)))


def _moved(before, after, seconds, width, height):
    """Whether the only person in two neighbouring samples moved, or None when that can't be told."""
    (s1, h1, *_), _ = _joints(before, width, height)
    (s2, h2, *_), _ = _joints(after, width, height)
    if not (s1 and h1 and s2 and h2):
        return None
    one, two = math.dist(s1, h1), math.dist(s2, h2)
    if min(one, two) < 1:
        return None
    return math.dist(h1, h2) / max(one, two) / seconds > MOVED or abs(math.log(two / one)) / seconds > 0.25


def _longest(flags, forgive):
    """The most samples that agree in one stretch, stepping over up to `forgive` misses in a row."""
    best = run = missed = 0
    for flag in flags:
        missed = 0 if flag else missed + 1
        run = run + 1 if flag else 0 if missed > forgive else run
        best = max(best, run)
    return best


def summarise(results, fps):
    """The checked windows of one event as counts and words. Landmarks are read here and not kept."""
    step = sample_step(fps)
    sampled = found = detected = people = moving = still = 0
    agree = max(2, round(fps * 0.75))  # in a row before a posture is reported: three quarters of a second when sampling fast
    forgive = 0 if fps < 3 else max(1, fps // 4)  # a lost sample or two in a close series don't end a posture
    seen = {name: 0 for name in (*POSTURES, "arm_raised")}
    for result in results:
        width, height = result["width"], result["height"]
        sampled += result["coverage"]["sampled"]
        detected += result["coverage"]["detected"]
        frames = {frame["pts_us"] // step: frame for frame in result["frames"]}
        found += len(frames)
        slots = range(min(frames, default=0), max(frames, default=-1) + 1)
        poses = [[p["points"] for p in frames[slot]["poses"]] if slot in frames else [] for slot in slots]
        people = max([people, *map(len, poses)])
        for name in POSTURES:
            seen[name] = max(seen[name], _longest((any(posture(p, width, height) == name for p in row) for row in poses), forgive))
        seen["arm_raised"] = max(seen["arm_raised"], _longest((any(arm_raised(p, width, height) for p in row) for row in poses), forgive))
        # a second apart at any rate, or the landmarks' own jitter between close samples looks like walking
        for before, after in zip(poses, poses[fps:]):
            if len(before) == len(after) == 1 and (moved := _moved(before[0], after[0], 1, width, height)) is not None:
                moving, still = moving + moved, still + (not moved)
    doing = {name: round(count / fps) or 1 for name, count in seen.items() if count >= agree}
    movement = None if moving + still < 2 else "moving" if moving > still else "still"
    return {"sampled": sampled, "found": found, "detected": detected, "people": people, "doing": doing, "movement": movement}
