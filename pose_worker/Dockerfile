FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/sentient-pose
COPY requirements.txt ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir -r requirements.txt
COPY supervisor_app.py provider.py pose_protocol.py mediapipe_engine.py ./
CMD ["python", "supervisor_app.py"]
