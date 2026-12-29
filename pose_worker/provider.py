#!/usr/bin/env python3
"""Standalone LAN pose provider. Run on Linux, outside Home Assistant Core."""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import importlib
import ipaddress
import io
import json
import os
import resource
import signal
import ssl
import sys
import time

if __package__:
    from . import pose_protocol as protocol
else:
    import pose_protocol as protocol

INFERENCE_MEMORY = 2 * 1024**3
# What the inference process tells the app log when it stops, without any detail of the recording.
UNSUPPORTED_CLIP, ENGINE_FAILED = 3, 4
CHILD_REASONS = {UNSUPPORTED_CLIP: "The recording's format or timing isn't supported",
                 ENGINE_FAILED: "The pose engine could not load its model or check a frame"}


SIGHTINGS = 60
NEAR_SECONDS = 2


class Busy(ValueError):
    """Nothing is wrong with the recording. The same check can work in a moment."""


class EngineError(Exception):
    """The adapter or its model failed, as opposed to the recording."""


def tracked(event):
    """Where Frigate followed the person, from the event it already returned: one box size and a timed path.

    Only a hint for where to look. Anything odd in it means no hint, never a failed check.
    """
    try:
        data = event["data"]
        _x, _y, width, height = (protocol.number(v, 0, 1) for v in data["box"])
        path = [[float(protocol.number(at, 1, 1e11)), float(protocol.number(x, 0, 1)), float(protocol.number(y, 0, 1))]
                for (x, y), at in data["path_data"]]
    except (KeyError, TypeError, ValueError):
        return None
    if not path or width <= 0 or height <= 0:
        return None
    path.sort()
    if len(path) > SIGHTINGS:
        path = [path[round(i * (len(path) - 1) / (SIGHTINGS - 1))] for i in range(SIGHTINGS)]
    return {"size": [width, height], "path": path}


def near(track, at):
    """The box Frigate would have drawn at one moment. Its path marks the middle of the feet."""
    if not track:
        return None
    path = track["path"]
    if at < path[0][0] - NEAR_SECONDS:
        return None  # the clip starts before the person came into view
    before = [point for point in path if point[0] <= at] or path[:1]
    after = [point for point in path if point[0] > at] or path[-1:]
    (t0, x0, y0), (t1, x1, y1) = before[-1], after[0]
    share = min(max((at - t0) / (t1 - t0), 0), 1) if t1 > t0 else 0
    x, y = x0 + (x1 - x0) * share, y0 + (y1 - y0) * share
    width, height = track["size"]
    box = max(x - width / 2, 0), max(y - height, 0), min(x + width / 2, 1), y
    return box if box[2] > box[0] and box[3] > box[1] else None


def picture(rgb, poses, pts):
    """One checked frame as a small JPEG, cropped around the people found in it."""
    from PIL import Image

    height, width = rgb.shape[:2]
    points = [p for pose in poses for p in pose["points"] if p]
    xs, ys = [p[0] * width for p in points], [p[1] * height for p in points]
    margin = 0.25 * max(max(xs) - min(xs), max(ys) - min(ys))
    wide, tall = protocol.PICTURE_SIZE
    w = min(max(max(xs) - min(xs) + 2 * margin, (max(ys) - min(ys) + 2 * margin) * wide / tall, wide / 2), width)
    h = min(max(w * tall / wide, max(ys) - min(ys) + 2 * margin), height)
    left = round(min(max((min(xs) + max(xs) - w) / 2, 0), width - w))
    top = round(min(max((min(ys) + max(ys) - h) / 2, 0), height - h))
    right, bottom = min(left + round(w), width), min(top + round(h), height)
    image = Image.fromarray(rgb[top:bottom, left:right])
    image.thumbnail(protocol.PICTURE_SIZE)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=72)
    if buffer.tell() > protocol.MAX_PICTURE_BYTES:
        return None
    return {"pts_us": pts, "box": [left / width, top / height, right / width, bottom / height],
            "jpeg": base64.b64encode(buffer.getvalue()).decode()}


def decode(clip, job, make_engine, track=None, wants_picture=False):
    import av

    with av.open(io.BytesIO(clip), format="mp4", options={"protocol_whitelist": "file,pipe"}) as media:
        if len(media.streams.video) != 1:
            raise ValueError("Expected one MP4 video stream")
        stream = media.streams.video[0]
        context = stream.codec_context
        width, height = context.width, context.height
        duration = media.duration
        if (context.name not in ("h264", "hevc") or media.start_time is None or not 0 <= media.start_time <= 250000
                or stream.start_time is None or (stream.sample_aspect_ratio or 1) != 1  # 0 is undeclared: many cameras
                or not protocol.frame_size(width, height)
                or not duration or duration > protocol.MAX_MEDIA_SECONDS * 1000000
                or not stream.average_rate or stream.average_rate > 60 or stream.metadata.get("rotate")):
            raise ValueError("Unsupported replay timing or dimensions")
        context.thread_count = 2
        # Limit allocations even if a later packet changes the coded size. FFmpeg
        # counts aligned decoder surfaces, so allow padding above the visible limit.
        context.options = {**context.options, "max_pixels": str(protocol.MAX_PIXELS + protocol.MAX_AXIS * 256)}
        step, first, _total = protocol.sample_slots(duration, job["fps"])
        previous, slot_done = -1, first - 1
        frames = []
        best, shown = (0, 0), None
        try:
            engine = make_engine()  # Only constructed for an admitted, decodable replay.
        except Exception as err:
            raise EngineError from err
        # A clip ends with its event, or its part of one. Its start is less certain: Frigate cuts at a key frame.
        begins = (job["window"][1] if job.get("window") else job["end"]) - duration / 1000000
        if not getattr(engine, "uses_near", False):
            track = None  # an adapter that only takes a picture
        # Demux/decode the video stream only. An adapter never receives audio or a URL.
        for index, frame in enumerate(media.decode(stream)):
            if (index >= protocol.MAX_MEDIA_SECONDS * 60 + 5 or frame.pts is None
                    or frame.width != width or frame.height != height or frame.rotation):
                raise ValueError("Unexpected video frame")
            pts = round(frame.pts * frame.time_base * 1000000)
            if (index == 0 and (frame.pts != stream.start_time or not 0 <= pts <= 250000)) or pts <= previous:
                raise ValueError("Unverified presentation timeline")
            previous = pts
            if pts >= duration:
                # Fragmented MP4 can advertise a slightly shorter duration
                # than its final reordered presentation timestamps.
                if pts - duration > 250000:
                    raise ValueError("Video extends beyond the bounded media timeline")
                continue
            slot, offset = divmod(pts, step)
            if slot <= slot_done or offset > 250000:
                continue
            rgb = frame.to_ndarray(format="rgb24")
            try:
                spot = near(track, begins + pts / 1000000)
                detections, candidates = engine(rgb, spot) if spot else engine(rgb)
            except Exception as err:
                raise EngineError from err
            # Check the adapter output before retaining it in the working process.
            poses, _boxes = protocol.match_frame(detections, candidates)
            if wants_picture and (rank := protocol.clearest(poses)) > best:
                best, shown = rank, (rgb, poses, pts)
            frames.append({"pts_us": pts, "detections": detections, "candidates": candidates})
            slot_done = slot
        if previous < 0:
            raise ValueError("No decoded video frames")
        result = {"job": job, "sha256": hashlib.sha256(clip).hexdigest(),
                  "width": width, "height": height, "duration_us": duration, "frames": frames}
        try:
            still = picture(*shown) if shown else None
        except (ImportError, ValueError, OSError):
            still = None  # the check itself is what matters
        return {**result, "picture": still} if still else result


def child(engine_spec):
    """The disposable inference process receives only bounded bytes and one job."""
    os.nice(10)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (INFERENCE_MEMORY, INFERENCE_MEMORY))
    # Restrict the actual CPU affinity, including native library threads.
    cpus = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, cpus[:2])
    module, factory = engine_spec.split(":", 1)
    job = json.loads(sys.stdin.buffer.readline(2048))
    track = json.loads(sys.stdin.buffer.readline(16384))
    wants_picture = json.loads(sys.stdin.buffer.readline(16)) is True
    cpu = 2 * protocol.deadline(job["fps"])  # processor time on both cores
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    clip = sys.stdin.buffer.read(protocol.MAX_CLIP_BYTES + 1)
    if not 0 < len(clip) <= protocol.MAX_CLIP_BYTES:
        raise ValueError("Invalid source size")
    try:
        output = decode(clip, job, lambda: getattr(importlib.import_module(module), factory)(), track, wants_picture)
        protocol.checked_result(output, job)
    except EngineError:
        sys.exit(ENGINE_FAILED)
    except (ValueError, OSError):
        sys.exit(UNSUPPORTED_CLIP)
    response = json.dumps(output, allow_nan=False, separators=(",", ":")).encode()
    if len(response) <= protocol.MAX_RESULT_BYTES:
        sys.stdout.buffer.write(response)


async def bounded(response, limit):
    if response.status != 200 or (response.content_length or 0) > limit:
        raise ValueError("Source is unavailable")
    buffer = bytearray()
    async for chunk in response.content.iter_chunked(16384):
        buffer.extend(chunk)
        if len(buffer) > limit:
            raise ValueError("Source is too large")
    return bytes(buffer)


def _event_matches(raw, job):
    return (isinstance(raw, dict) and raw.get("camera") == job["camera"] and raw.get("id") == job["event"]
            and raw.get("start_time") == job["start"] and raw.get("end_time") == job["end"]
            and raw.get("has_clip") is True and raw.get("label") == "person" and raw.get("false_positive") is not True)


def app(frigate, token, engine, *, client=None, cameras=None, models_ready=None):
    from aiohttp import ClientError, ClientSession, ClientTimeout, web
    from secrets import compare_digest

    working = False

    async def pose(request):
        nonlocal working
        auth = request.headers.get("Authorization", "")
        if (client is not None and request.remote != client) or not compare_digest(auth.encode(), ("Bearer " + token).encode()):
            raise web.HTTPUnauthorized()
        if working:
            raise web.HTTPServiceUnavailable(headers={protocol.WAIT_HEADER: "1"})
        working = True
        try:
            async with asyncio.timeout(3):
                if request.content_type != "application/json" or request.headers.get("Content-Encoding", "identity") != "identity":
                    raise ValueError("Expected uncompressed JSON")
                job = protocol.checked_job(await request.json(), time.time())
            if cameras is not None and job["camera"] not in cameras:
                raise web.HTTPForbidden()
            if models_ready is not None and not models_ready():
                raise ValueError("The model files are missing or unreadable")
            async with asyncio.timeout(job["deadline"] - time.time()):
                origin = (await protocol.resolve_supervisor_app(frigate, "frigate")
                          if protocol.supervisor_origin(frigate, "frigate") else frigate)
                async with ClientSession(timeout=ClientTimeout(total=5), trust_env=False, auto_decompress=False) as session:
                    return await run_job(session, origin, job, request.headers.get(protocol.PICTURE_HEADER) == "1")
        except (TimeoutError, ValueError, OSError, ClientError) as err:
            # Our own fixed wording, or only the type: other messages can quote an address or an event.
            print(f"Pose check stopped: {err if type(err) in (ValueError, Busy) else type(err).__name__}", flush=True)
            raise web.HTTPServiceUnavailable(headers={protocol.WAIT_HEADER: "1"} if type(err) is Busy else None) from None
        finally:
            working = False

    async def run_job(session, origin, job, wants_picture):
        async def get(path, limit):
            async with session.get(origin + path, allow_redirects=False) as response:
                return await bounded(response, limit)

        async def headroom():
            stats = json.loads(await get("/api/stats", 524288))
            return protocol.healthy(stats, time.time(), job["guard"], job["camera"], max_age=35)

        if not await headroom():
            raise Busy("Frigate is busy or its stats are out of date")
        resource_path = "/api/events/" + job["event"]
        event = json.loads(await get(resource_path, 262144))
        if not _event_matches(event, job):
            raise ValueError("Event binding failed")
        clip_path = resource_path + "/clip.mp4"
        if window := job.get("window"):
            clip_path = f"/api/{job['camera']}/start/{window[0]}/end/{window[1]}/clip.mp4"
        clip = await get(clip_path, protocol.MAX_CLIP_BYTES)
        if not await headroom():
            raise Busy("Frigate is busy or its stats are out of date")
        begun = time.monotonic()
        result = await infer(clip, job, engine, headroom, tracked(event), wants_picture)
        frames = len(json.loads(result).get("frames", ()))
        print(f"Checked {frames} frames at {job['fps']} a second in {time.monotonic() - begun:.1f} s", flush=True)
        if not _event_matches(json.loads(await get(resource_path, 262144)), job):
            raise ValueError("Event changed")
        return web.Response(body=result, content_type="application/json")

    app = web.Application(client_max_size=2048, handler_args={"auto_decompress": False})
    app.router.add_post("/v1/pose", pose)
    return app


async def infer(clip, job, engine, headroom, track=None, wants_picture=False):
    variables = {**os.environ, "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2", "MKL_NUM_THREADS": "2",
                 "CUDA_VISIBLE_DEVICES": "", "HIP_VISIBLE_DEVICES": ""}
    # The engine never inherits the HTTP authorisation secret.
    variables.pop("SENTIENT_POSE_TOKEN", None)
    process = await asyncio.create_subprocess_exec(
        sys.executable, __file__, "--child", engine, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=variables, start_new_session=True,
    )

    async def exchange():
        process.stdin.write(json.dumps(job).encode() + b"\n" + json.dumps(track).encode() + b"\n"
                            + json.dumps(wants_picture).encode() + b"\n")
        process.stdin.write(clip)
        await process.stdin.drain()
        process.stdin.close()
        result = bytearray()
        while chunk := await process.stdout.read(16384):
            result.extend(chunk)
            if len(result) > protocol.MAX_RESULT_BYTES:
                raise ValueError("Provider exceeded result limit")
        if (code := await process.wait()) != 0 or not result:
            raise ValueError(CHILD_REASONS.get(code, "The inference process stopped early"))
        return bytes(result)

    task = asyncio.create_task(exchange())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=1)
            if not await headroom():
                raise Busy("Frigate became busy, or its stats went out of date")
        return task.result()
    finally:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await process.stdout.read()
        await process.wait()


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        child(sys.argv[2])
        return
    from aiohttp import web

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frigate", required=True, help="Fixed private Frigate HTTP(S) origin")
    parser.add_argument("--engine", required=True, help="Trusted local Python module:factory")
    parser.add_argument("--bind", default="127.0.0.1", help="Local IP address on which to listen")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--client", required=True, type=ipaddress.ip_address, help="Home Assistant's source IP address")
    parser.add_argument("--camera", action="append", required=True, help="Allowed upstream Frigate camera name (repeatable)")
    parser.add_argument("--certfile", help="TLS certificate chain for this private IP")
    parser.add_argument("--keyfile", help="TLS private key")
    args = parser.parse_args()
    origin = protocol.local_origin(args.frigate)
    token = os.environ.get("SENTIENT_POSE_TOKEN")
    if not origin or not protocol.valid_token(token) or not protocol.local_origin(f"http://{args.bind}"):
        parser.error("Set a fixed private Frigate origin, a private bind address and SENTIENT_POSE_TOKEN")
    try:
        cameras = frozenset(protocol.id_value(camera) for camera in args.camera)
    except ValueError as err:
        parser.error(str(err))
    tls = None
    if args.certfile or args.keyfile:
        if not (args.certfile and args.keyfile):
            parser.error("Specify both --certfile and --keyfile")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(args.certfile, args.keyfile)
    web.run_app(app(origin, token, args.engine, client=str(args.client), cameras=cameras),
                host=args.bind, port=args.port, print=None, ssl_context=tls,
                access_log=None, handler_cancellation=True)


if __name__ == "__main__":
    main()
