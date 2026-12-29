"""Bounded, model-independent contract for pose evidence on a single MP4 replay."""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import math
import re
import socket
from urllib.parse import urlsplit

ENABLED = "pose_replay"
ORIGIN = "pose_provider_origin"
TOKEN = "pose_provider_token"
FPS = "pose_sample_fps"
MIN_PROCESS = "pose_min_process_fps"
MAX_SKIP = "pose_max_skipped_fps"
MAX_LOAD = "pose_max_host_load"
FIELDS = (ORIGIN, TOKEN, FPS, MIN_PROCESS, MAX_SKIP, MAX_LOAD)
PROTOCOL = 1
MAX_CLIP_BYTES = 16 * 1024 * 1024
MAX_RESULT_BYTES = 2 * 1024 * 1024
MAX_AXIS = 3840
MAX_PIXELS = 3840 * 2160
MAX_SECONDS = 16
# Frigate cuts a clip at the key frame before the event, so its file can start several seconds early.
MAX_LEAD_IN = 8
MAX_MEDIA_SECONDS = MAX_SECONDS + MAX_LEAD_IN
# A longer visit is checked in parts, each a clip of its own within the limits above.
MAX_VISIT = 4 * 3600
MAX_PARTS = 6
MAX_EVENT_AGE = 72 * 3600
MAX_FPS = 10
# What sampling faster than once a second needs. A healthy 5 FPS camera often reports 4.9.
FAST_GUARD = {"min_process": 4.5, "max_skip": 0, "max_load": 55}
# A camera whose own picture stalled this often in the last hour has a poor connection, so its lost frames say nothing
# about how busy the machine is.
UNSTEADY_STALLS = 3
MAX_PEOPLE = 12
COCO_POINTS = 17
CONFIDENCE = 0.5
MIN_VISIBLE = 8
MIN_IOU = 0.25
# Asked for beside a job, so an app that is too old to know it still does the check. The answer is one small picture:
# the clearest checked frame, cropped around the people found in it.
PICTURE_HEADER = "X-Sentient-Picture"
# Beside a refusal: Frigate has to catch up or another check is running, so the same job may be sent again.
WAIT_HEADER = "X-Sentient-Wait"
PICTURE_SIZE = (480, 360)
MAX_PICTURE_BYTES = 96 * 1024

_LOCAL_NETWORKS = tuple(map(ipaddress.ip_network, (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
)))
_ID = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,159}\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_SECRET = re.compile(r"[A-Za-z0-9_-]{32,128}\Z")
_APP_NETWORK = ipaddress.ip_network("172.30.33.0/24")
_APP_ORIGIN = {
    "pose": re.compile(r"http://(?:local|[0-9a-f]{8})-sentient-pose:8765/?\Z"),
    "frigate": re.compile(r"http://(?:ccab4aaf|local)-frigate(?:-[a-z]{1,8}){0,2}:5000/?\Z"),
}


def frame_size(width, height):
    """Allow either orientation inside the original per-frame pixel budget."""
    return (type(width) is int and type(height) is int and 1 <= width <= MAX_AXIS
            and 1 <= height <= MAX_AXIS and width * height <= MAX_PIXELS)


def deadline(fps):
    """Seconds one check may take. More samples in the same clip need longer."""
    return min(180, 22 * fps)


def sample_step(fps):
    """Microseconds in one sampling slot, rounded up so whole seconds never leave a sliver of an extra slot."""
    return -(-1000000 // fps)


def sample_slots(duration, fps):
    """The sampling slots checked in a clip: all of them, or the last MAX_SECONDS when a lead-in makes it longer."""
    step = sample_step(fps)
    total = (duration + step - 1) // step
    return step, max(0, total - MAX_SECONDS * fps), total


def visit_parts(start, end):
    """The parts of a visit to check: all of it up to MAX_PARTS clips, otherwise that many spread from start to end."""
    length = end - start
    if length <= MAX_SECONDS:
        return [(start, end)]
    count = min(MAX_PARTS, math.ceil(length / MAX_SECONDS))
    step = (length - MAX_SECONDS) / (count - 1)
    return [(start + i * step, start + i * step + MAX_SECONDS) for i in range(count)]


def local_origin(value):
    """Accept an administrator-pinned LAN/loopback address, never a DNS name or a path."""
    if not isinstance(value, str) or len(value) > 100 or any(ord(c) < 33 for c in value):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or parts.path not in ("", "/")
                or any(c in value for c in "@?#%\\") or parts.port == 0):
            return None
        address = ipaddress.ip_address(parts.hostname or "")
    except ValueError:
        return None
    if not any(address in network for network in _LOCAL_NETWORKS):
        return None
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")


def valid_token(value):
    return isinstance(value, str) and bool(_SECRET.fullmatch(value))


def supervisor_origin(value, service):
    if isinstance(value, str) and _APP_ORIGIN[service].fullmatch(value):
        return value.rstrip("/")
    return None


async def resolve_supervisor_app(origin, service):
    """Pin one Supervisor bridge address before sending a request or credentials."""
    if not supervisor_origin(origin, service):
        raise ValueError("Expected a Supervisor app origin")
    parts = urlsplit(origin)
    async with asyncio.timeout(2):
        answers = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port, family=socket.AF_INET, type=socket.SOCK_STREAM,
        )
    addresses = {ipaddress.IPv4Address(answer[4][0]) for answer in answers}
    if len(addresses) != 1 or not addresses.issubset(_APP_NETWORK):
        raise ValueError("Supervisor app address is unavailable")
    return f"http://{addresses.pop()}:{parts.port}"


def number(value, low, high):
    if type(value) in (int, float) and low <= value <= high:
        return value
    raise ValueError("Invalid pose number")


def id_value(value):
    if isinstance(value, str) and _ID.fullmatch(value) and ".." not in value:
        return value
    raise ValueError("Invalid pose reference")


def _rate(value, ceiling=100, percent=False):
    # Frigate reports host CPU as text and GPU utilisation with a percent suffix.
    if isinstance(value, str) and len(value) <= 12:
        value = float(value.removesuffix("%") if percent else value)
    return number(value, 0, ceiling)


def _unsteady(row):
    """Whether Frigate says this camera's own connection keeps stalling. Older Frigate versions don't say."""
    stalls = row.get("stalls_last_hour")
    return type(stalls) is int and stalls >= UNSTEADY_STALLS


def healthy(stats, now, guard, camera, *, max_age):
    """Fail closed on incomplete, old, unbound or overloaded Frigate telemetry.

    Lost frames count on every camera with a steady connection. One that keeps stalling is left out, because it loses
    frames on an idle machine too, but only while a steady camera is there to show whether the machine keeps up. The
    processor and graphics limits always apply.
    """
    try:
        age = now - number(stats["service"]["last_updated"], 1, now)
        cameras = stats["cameras"]
        if not isinstance(cameras, dict) or camera not in cameras or len(cameras) > 128 or age > max_age:
            return False
        behind = {name: _rate(row["process_fps"], 1000) < guard["min_process"]
                  or _rate(row["skipped_fps"], 1000) > guard["max_skip"] for name, row in cameras.items()}
        steady = [name for name, row in cameras.items() if not _unsteady(row)]
        if any(behind[name] for name in steady or cameras):
            return False
        gpu = stats["gpu_usages"]
        return bool(isinstance(gpu, dict) and 0 < len(gpu) <= 16
                    and _rate(stats["cpu_usages"]["frigate.full_system"]["cpu"]) <= guard["max_load"]
                    and all(_rate(row["gpu"], percent=True) <= guard["max_load"] for row in gpu.values()))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def checked_job(job, now):
    if not isinstance(job, dict) or set(job) - {"window"} != {
        "protocol", "id", "event", "camera", "start", "end", "issued", "deadline", "fps", "guard",
    } or type(job["protocol"]) is not int or job["protocol"] != PROTOCOL:
        raise ValueError("Invalid pose job")
    for key in ("id", "event", "camera"):
        id_value(job[key])
    number(job["start"], now - MAX_EVENT_AGE, now)
    if "window" in job:  # one part of a visit that is longer than a single check
        number(job["end"], job["start"] + 0.05, min(job["start"] + MAX_VISIT, now))
        first, last = _array(job["window"], 2)
        number(last, number(first, job["start"], job["end"]) + 0.05, min(first + MAX_SECONDS + 0.01, job["end"] + 0.01))
    else:
        number(job["end"], job["start"] + 0.05, min(job["start"] + MAX_SECONDS, now))
    number(job["issued"], now - 5, now + 3)
    if type(job["fps"]) is not int or not 1 <= job["fps"] <= MAX_FPS:
        raise ValueError("Invalid sample rate")
    number(job["deadline"], now + 0.001, job["issued"] + deadline(job["fps"]))
    guard = job["guard"]
    if not isinstance(guard, dict) or set(guard) != {"min_process", "max_skip", "max_load"}:
        raise ValueError("Invalid resource guard")
    number(guard["min_process"], 4, 30)
    number(guard["max_skip"], 0, 0.2)
    number(guard["max_load"], 20, 80)
    if job["fps"] > 1 and (guard["min_process"] < FAST_GUARD["min_process"] or guard["max_skip"] > FAST_GUARD["max_skip"]
                           or guard["max_load"] > FAST_GUARD["max_load"]):
        raise ValueError("Insufficient guard for this sample rate")
    return job


def _array(value, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid pose array")
    return value


def _box(raw):
    left, top, right, bottom = (number(v, 0, 1) for v in _array(raw, 4))
    if left >= right or top >= bottom:
        raise ValueError("Empty pose box")
    return left, top, right, bottom


def _point(raw):
    if raw is None:
        return None
    x, y, score = (number(v, 0, 1) for v in _array(raw, 3))
    return (x, y, score) if score >= CONFIDENCE else None


def _iou(a, b):
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return overlap / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - overlap)


def _same_pose(a, b):
    if _iou(a["box"], b["box"]) < 0.5:
        return False
    pairs = [(p, q) for p, q in zip(a["points"], b["points"], strict=True) if p and q]
    if len(pairs) < MIN_VISIBLE:
        return False
    box = a["box"]
    scale = math.hypot(box[2] - box[0], box[3] - box[1])
    return sum(math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in pairs) / len(pairs) <= scale * 0.1


def match_frame(detections, candidates):
    """Deduplicate crop/full-frame variants and find a one-to-one maximum matching."""
    boxes = [_box(box) for box in _array(detections, MAX_PEOPLE)]
    accepted = []
    for candidate in _array(candidates, MAX_PEOPLE * 2):
        if not isinstance(candidate, dict) or set(candidate) != {"box", "score", "points"}:
            raise ValueError("Invalid pose candidate")
        box = _box(candidate["box"])
        score = number(candidate["score"], 0, 1)
        points = [_point(point) for point in _array(candidate["points"], COCO_POINTS)]
        if len(points) != COCO_POINTS:
            raise ValueError("Expected 17 landmarks")
        if score >= CONFIDENCE and sum(point is not None for point in points) >= MIN_VISIBLE:
            accepted.append({"box": box, "score": score, "points": points})
    unique = []
    for pose in sorted(accepted, key=lambda pose: (-pose["score"], -sum(p is not None for p in pose["points"]))):
        if not any(_same_pose(pose, other) for other in unique):
            unique.append(pose)
    edges = [sorted(((_iou(box, pose["box"]), i) for i, pose in enumerate(unique)), reverse=True) for box in boxes]
    owners = {}

    def assign(detector, visited):
        for iou, pose in edges[detector]:
            if iou < MIN_IOU:
                break
            if pose in visited:
                continue
            visited.add(pose)
            if pose not in owners or assign(owners[pose], visited):
                owners[pose] = detector
                return True
        return False

    for i in range(len(boxes)):
        assign(i, set())
    return [{"score": unique[i]["score"], "points": unique[i]["points"]} for i in owners], len(boxes)


def clearest(poses):
    """How well one frame shows somebody: the most landmarks in view on one person, then the tallest."""
    return max(((sum(p is not None for p in pose["points"]), _height(pose["points"])) for pose in poses), default=(0, 0))


def _height(points):
    ys = [p[1] for p in points if p]
    return max(ys) - min(ys) if ys else 0


def _picture(raw, frames):
    if not isinstance(raw, dict) or set(raw) != {"pts_us", "box", "jpeg"}:
        raise ValueError("Invalid pose picture")
    if type(raw["pts_us"]) is not int or not any(frame["pts_us"] == raw["pts_us"] for frame in frames):
        raise ValueError("The picture isn't a checked frame")
    jpeg = raw["jpeg"]
    if not isinstance(jpeg, str) or len(jpeg) > MAX_PICTURE_BYTES * 4 // 3 + 4:
        raise ValueError("Invalid pose picture")
    data = base64.b64decode(jpeg, validate=True)
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        raise ValueError("Invalid pose picture")
    return {"pts_us": raw["pts_us"], "box": list(_box(raw["box"])), "jpeg": jpeg}


def checked_result(raw, job):
    """Keep anonymous landmarks and aggregate coverage. Discard all input boxes."""
    if not isinstance(raw, dict) or set(raw) - {"picture"} != {"job", "sha256", "width", "height", "duration_us", "frames"}:
        raise ValueError("Invalid pose result")
    if raw["job"] != job or not isinstance(raw["sha256"], str) or not _HEX.fullmatch(raw["sha256"]):
        raise ValueError("Pose result has a different source")
    width, height, duration = (raw[key] for key in ("width", "height", "duration_us"))
    if not frame_size(width, height) or type(duration) is not int:
        raise ValueError("Invalid media dimensions or duration")
    number(duration, 50000, MAX_MEDIA_SECONDS * 1000000)
    step, first, total = sample_slots(duration, job["fps"])
    expected = total - first
    frames = []
    detected = matched = 0
    previous_slot = first - 1
    samples = _array(raw["frames"], expected)
    for frame in samples:
        if not isinstance(frame, dict) or set(frame) != {"pts_us", "detections", "candidates"}:
            raise ValueError("Invalid pose frame")
        pts = frame["pts_us"]
        if type(pts) is not int:
            raise ValueError("Expected an integer presentation timestamp")
        number(pts, 0, duration - 1)
        slot, offset = divmod(pts, step)
        if slot <= previous_slot or offset > min(250000, step - 1):
            raise ValueError("Duplicate or off-grid pose sample")
        previous_slot = slot
        poses, count = match_frame(frame["detections"], frame["candidates"])
        detected += count
        matched += len(poses)
        if poses:
            frames.append({"pts_us": pts, "poses": poses})
    status = "insufficient" if not matched else "ready" if len(samples) == expected and matched == detected else "partial"
    result = {"status": status, "sha256": raw["sha256"], "width": width, "height": height, "duration_us": duration,
              "coverage": {"sampled": len(samples), "expected": expected, "matched": matched, "detected": detected},
              "frames": frames}
    if "picture" in raw:
        result["picture"] = _picture(raw["picture"], frames)
    return result
