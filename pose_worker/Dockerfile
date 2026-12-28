FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/sentient-pose
COPY requirements.txt ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends libegl1 libgl1 libgles2 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir -r requirements.txt
# Fail the build, not the first replay, if an engine's native libraries can't load.
RUN python -c "import av, ctypes, mediapipe, onnxruntime, pathlib; ctypes.CDLL(str(pathlib.Path(mediapipe.__file__).parent / 'tasks/c/libmediapipe.so'))"
COPY supervisor_app.py model_files.py provider.py pose_protocol.py crops.py mediapipe_engine.py yolo26_engine.py ./
CMD ["python", "supervisor_app.py"]
