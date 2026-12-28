"""Serve the CPU worker on the Supervisor bridge without Supervisor API access."""
from __future__ import annotations

import json
import os
from pathlib import Path
import resource
import stat

if __package__:
    from . import pose_protocol as protocol, provider
else:
    import pose_protocol as protocol
    import provider

CORE_BRIDGE = "172.30.32.1"  # Supervisor's Docker bridge gateway from host-networked Core.
PORT = 8765
RUNTIME_UID = 10001
SERVER_MEMORY = 512 * 1024**2
MAX_MODEL_BYTES = 64 * 1024**2
ENGINES = {
    "mediapipe": ("mediapipe_engine:create", {
        "SENTIENT_PERSON_MODEL": "efficientdet_lite0.tflite",
        "SENTIENT_POSE_MODEL": "pose_landmarker_lite.task",
    }),
    "yolo26": ("yolo26_engine:create", {"SENTIENT_YOLO26_MODEL": "yolo26n-pose.onnx"}),
}


def settings(values):
    if not isinstance(values, dict) or not isinstance(host := values.get("frigate_host"), str):
        raise ValueError("Set the Frigate app hostname")
    origin = protocol.supervisor_origin(f"http://{host}:5000", "frigate")
    token = values.get("token")
    cameras = values.get("cameras")
    if not origin or not protocol.valid_token(token) or not isinstance(cameras, list) or not 1 <= len(cameras) <= 32:
        raise ValueError("Set the Frigate app hostname, a private token and at least one approved camera")
    engine = values.get("engine", "mediapipe")
    if engine not in ENGINES:
        raise ValueError("Choose a pose engine")
    return origin, token, frozenset(protocol.id_value(camera) for camera in cameras), engine


def models_ready(paths):
    for path in paths:
        try:
            entry = path.lstat()
        except OSError:
            return False
        if not stat.S_ISREG(entry.st_mode) or not 0 < entry.st_size <= MAX_MODEL_BYTES or not os.access(path, os.R_OK):
            return False
    return True


def create(values, directory):
    origin, token, cameras, engine = settings(values)
    factory, files = ENGINES[engine]
    for key, name in files.items():
        os.environ[key] = str(directory / name)
    model_paths = tuple(directory / name for name in files.values())
    return provider.app(origin, token, factory, client=CORE_BRIDGE, cameras=cameras,
                        models_ready=lambda: models_ready(model_paths))


def main():
    from aiohttp import web

    # Supervisor's private options can be root-owned. Read them before dropping
    # privileges, and never put the token on the command line or in child environments.
    try:
        with Path("/data/options.json").open("rb") as options:
            raw = options.read(16 * 1024 + 1)
        if len(raw) > 16 * 1024:
            raise ValueError("Oversized app options")
        values = json.loads(raw)
        engine = settings(values)[-1]
    except (OSError, ValueError) as err:
        raise SystemExit(f"Configure Sentient Pose Worker before starting it: "
                         f"{err if type(err) is ValueError else 'its options could not be read'}.") from None
    for key in ("SUPERVISOR_TOKEN", "HASSIO_TOKEN"):
        os.environ.pop(key, None)
    os.environ["MPLCONFIGDIR"] = "/tmp/sentient-pose-matplotlib"
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (SERVER_MEMORY, provider.INFERENCE_MEMORY))
    resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
    if os.getuid() == 0:
        os.setgroups([])
        os.setgid(RUNTIME_UID)
        os.setuid(RUNTIME_UID)
    directory = Path("/models")
    files = ENGINES[engine][1].values()
    if models_ready(directory / name for name in files):
        print(f"Sentient Pose Worker is listening on the Supervisor network with the {engine} engine.", flush=True)
    else:
        print(f"Sentient Pose Worker is waiting for {' and '.join(files)} in its configuration folder.", flush=True)
    web.run_app(create(values, directory), host="0.0.0.0", port=PORT, print=None,
                access_log=None, handler_cancellation=True, shutdown_timeout=2)


if __name__ == "__main__":
    main()
