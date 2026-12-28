# Sentient Vision: one camera brain

Sentient can keep one short written summary of what each chosen camera saw. It uses one of two sources:

- **Frigate's own review summaries.** Frigate 0.17 and later can write a summary of each review item with its GenAI feature. Sentient makes no AI call of its own for these.
- **Sentient's own look.** The AI Task you chose watches the finished clip once.

The summaries go on the timeline, the Sentient page and the camera evidence the voice answers from. They are never spoken. Since 1.64.0 they are also on a **Camera summaries** sensor, for dashboards and automations.

## Turning it on

1. In Frigate, switch on GenAI review summaries for the cameras you want described. Do this per camera, under `review` → `genai`. Alerts only is the cheapest choice.
2. In Sentient, go to **Settings → Cameras → Watch event clips**:
   - switch **Watch event clips** on
   - choose the cameras
   - set **Who writes the summary** to **Frigate**

Frigate makes one AI call per review item it summarises. Sentient then reads Frigate's result over MQTT and makes no AI call of its own.

## The Camera summaries sensor

The sensor's state is the newest summary, up to 255 characters. It is unavailable while **Watch event clips** is off.

| Attribute | What it holds |
|---|---|
| `latest` | One entry per camera: the newest summary from the last 24 hours. |
| `recent` | The last ten summaries from any camera, newest first. |

Each entry has these fields:

- `time` and `local`
- `camera`
- `summary`
- `kind`, which is one of `delivery`, `visitor`, `household`, `passer-by`, `animal`, `vehicle`, `suspicious` or `nothing`
- `worth`
- `threat`, Frigate's own 0–2 level, when Frigate wrote the summary
- `thumbnail`, Frigate's event thumbnail path, when there is one

Some things are kept off the sensor on purpose:

- **Who it probably was.** A dashboard can be seen by anyone in the house, guests included, so the sensor never shows it.
- **Everything, in guest mode.** The sensor shows nothing while guest mode is on.
- **Forgotten summaries.** Forgetting recent activity removes them from the sensor straight away.

### A dashboard card

Replace `sensor.nova_camera_summaries` with your own entity ID.

```yaml
type: markdown
title: Cameras
content: >-
  {% set s = 'sensor.nova_camera_summaries' %}
  {% for cam, item in (state_attr(s, 'latest') or {}).items() %}
  **{{ cam | replace('_', ' ') | title }}** · {{ item.local }}{{ ' ⚠' if item.threat and item.threat >= 1 }}
  {{ item.summary }}
  {% else %}
  Nothing seen in the last day.
  {% endfor %}
```

### A daily digest automation

This reads the summaries instead of a helper that an outside camera-AI automation used to fill.

```yaml
alias: Daily camera digest
triggers:
  - trigger: time
    at: "21:00:00"
actions:
  - action: notify.notify
    data:
      title: Today on the cameras
      message: >-
        {% set items = state_attr('sensor.nova_camera_summaries', 'recent') or [] %}
        {% for i in items %}{{ i.local }} {{ i.camera | replace('_', ' ') }}: {{ i.summary }}
        {% else %}Nothing worth noting.{% endfor %}
```

## Moving off a separate camera-AI automation

If another automation already describes camera events with its own AI calls, it costs a second AI run for the same event and keeps a second record. LLM Vision automations are a common example. To move over:

1. Switch on Frigate summaries and Sentient's clip watching as described above.
2. Point any dashboard cards and digests that read that automation's helpers at the Camera summaries sensor.
3. Turn the old automation off, and keep it for a week in case you want it back.
4. Compare the AI calls per week in **Brain & system → What leaves the house** before and after.

## The front door

When the door camera is one of the clip-watch cameras and Frigate writes its summaries (and Frigate's messages reach Home Assistant over MQTT), someone walking up to the front door without ringing doesn't get a second AI look from Sentient. The visit is logged, and announced if visitor announcements are on, straight away and plainly. When Frigate's summary of the same moment arrives, the visit takes its description: a delivery, a parcel (which starts the usual parcel check) or a possible threat. A ring that comes first still gets Sentient's own quick look, so a caller can be described at once.

### Existing local Frigate state classifiers

Enable **Local visual states** in Settings → Safety & security and add entries to **Visual state sources**. Each entry names a Home Assistant sensor exported by Frigate, the corresponding exposed camera and a supported state type. Sentient reads those state reports without fetching a picture. Frigate publishes the state when it changes, so the age reflects when Home Assistant received a report and does not prove that a newer inference took place. [Frigate state classification](https://docs.frigate.video/configuration/custom_classification/state_classification/)

Example source:

```yaml
sensor: sensor.bin_classifier
camera: camera.drive
kind: bins
spot: Bin pad
max_age_seconds: 900
day_threshold: 0.75
night_threshold: 0.85
```

Choose `bins` for `out` or `in`, `gate` or `enclosure` for `open` or `closed`, and `object` for `present` or `absent`. The optional `spot` identifies an existing Sentient crop on that camera. The page shows the household's crop mapping as reference metadata. Sentient cannot verify Frigate's actual classifier input from this mapping. A known score below the relevant threshold or an old or missing observation is shown as unknown. If the Frigate entity publishes only a label, the page shows that the confidence is unreported.

The Security view lets administrators review a displayed observation once, using a supported state. It keeps matching and corrected counts separately for day, night and unknown light conditions. A review does not change the sensor, Frigate model, thresholds, crops or devices. Reviews are tied to the exact sensor, Frigate camera, crop and settings. A changed mapping or threshold cannot inherit another mapping's reviews.

### Search retained visual evidence

Enable **Search retained visual evidence** and **Keep camera event evidence** in Settings. On an authorised administrator's tablet or browser, open Security and choose a camera, object class and recent window. Select a Frigate zone to narrow the search to an existing scene. The zone must belong to that camera and be visible in current Privacy settings. Hidden-zone and event checks treat upper- and lower-case names alike. Search uses the existing Frigate installation's local description search when available. The page shows when that search is unavailable and can still query Frigate's existing detector records or show matching records Sentient already retained. It displays exact event references and timestamps. Playback through Home Assistant's existing Frigate path is offered only when a single Frigate server is configured. The metadata does not establish what was visible in the frame or that a missing object was absent. [Frigate event search](https://docs.frigate.video/integrations/api/events-search-events-search-get/)

A clip requires confirmation on that page. Before opening the existing Frigate playback URL, Sentient verifies the precise event ID, camera, timestamp, object class and retained clip status. When supported, it also checks that the Review item lists that event. Browser playback status changes when the player reports it has started. Searches and confirmation do not fetch new images, create camera streams, or keep a copy of the event or recording. [Frigate Review from event](https://docs.frigate.video/integrations/api/get-review-from-event-review-event-event-id-get/)

### Local pose overlay for retained recordings

**Local replay pose** is off by default. It works on short, completed Frigate person events selected by an administrator. Open **Settings → Camera security** and enable **Keep camera event evidence**, **Search retained visual evidence**, **Show Frigate pipeline health** and **Local replay pose**. Choose an existing configured camera that is exposed in Home Assistant. In **Security → Search retained visual evidence**, select **Person**, search, confirm **Play clip** and tick **Show pose overlay**. **Next pose frame** pauses the existing player at the next checked frame with landmarks. During playback the skeleton appears only when that exact sampled frame is presented. A higher sample rate does not turn this into a live overlay.

The recording remains the original Frigate MP4. The browser checks its SHA-256 against the provider's copy and uses the browser's presentation timestamps and display dimensions to align the overlay. A different file, an unsupported player or an unmatched timestamp leaves the clip available without landmarks. This requires a secure browser context (for example, local Home Assistant over HTTPS or a local test at `localhost`), support for `requestVideoFrameCallback` and an MP4 the device can decode. The existing iOS HLS route plays normally without a pose overlay. The reference provider accepts square-pixel, unrotated H.264 or HEVC MP4 with a verifiable presentation timeline. Some cameras and browsers cannot use their MP4 together.

The overlay shows confident, in-frame landmarks and the limbs joining them. Confidence is the mean provider score for the displayed poses. Coverage counts frames processed against the planned sample slots, and usable poses against person boxes from the **same sampled frames**. A pose must score at least 0.5, have at least eight visible landmarks scoring 0.5 or higher, and overlap its paired box by at least 0.25 IoU. Overlapping detections cannot share a skeleton. These are coverage figures against a detector, without ground-truth labels. Missing, unavailable, insufficient and partial evidence make no claim about whether someone was present. The provider has no identity, activity or alerting role.

The administrator must be able to read the camera and it must still be visible, correctly mapped and outside private areas. Cameras with a hidden zone are excluded altogether because a full frame may show that zone even when the reported person was elsewhere. Guest mode prevents work and removes visible evidence. Only one request can run at a time. Completed events must be at most 72 hours old and 16 seconds long. The worker checks a maximum of 16 MiB of video for up to 22 seconds, with at most 16 samples at the default 1 FPS. There is no background scan or job backlog. Evidence is held in memory for up to two minutes while the player is open. Closing it, turning the overlay off, changing settings or enabling guest mode cancels pending work and clears the overlay. The worker decodes video frames only, uses no audio track for inference, and retains no recording or landmark files.

#### Connect a local provider

Sentient does not install a model or a worker inside Home Assistant OS. The reference provider runs on a separate Linux machine or a separately managed Linux runtime with LAN access to an existing Frigate event and stats API. Use a dedicated, unprivileged account on a trusted segment. Permit ingress only from Home Assistant and permit access only to the existing private Frigate origin. No Frigate detector or camera changes are required. This example uses Linux x86-64 and Python 3.13. There is no Supervisor add-on in this release.

1. On the worker, use this checkout and create a separate environment.

   ```sh
   python3.13 -m venv .pose-venv
   .pose-venv/bin/python -m pip install 'aiohttp>=3.12,<4' 'av>=19,<20'
   ```

2. Bring your own local `module:create` adapter, or install the optional example adapter dependencies in the **worker** environment.

   ```sh
   .pose-venv/bin/python -m pip install 'mediapipe>=0.10.32,<0.11' 'Pillow>=11,<13'
   export SENTIENT_PERSON_MODEL=/path/to/efficientdet_lite0.tflite
   export SENTIENT_POSE_MODEL=/path/to/pose_landmarker_lite.task
   ```

   Obtain the compatible EfficientDet-Lite0 detector and Pose Landmarker Lite model yourself from their respective official model guides. Supply local files. The example calls the public MediaPipe Tasks APIs with the CPU delegate. It independently detects people in each sampled frame, runs pose on a full image and up to four padded crops, letterboxes each to 640 pixels, and reverses that transform before returning coordinates. Its pose score is the mean of the usable landmark visibility/presence scores. Its accuracy and throughput will differ from other engines. [Object Detector models](https://developers.google.com/edge/mediapipe/solutions/vision/object_detector#models), [Pose Landmarker models](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker#models)

3. Set a random provider token and start the worker. Substitute your own private IP addresses and approved upstream Frigate camera names. Repeat `--camera` for each one you approve. Use the same token and the worker's origin under **Local provider address** and **Provider access token** in Sentient. Keep the token out of shared logs and screenshots.

   ```sh
   export SENTIENT_POSE_TOKEN="$(.pose-venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
   .pose-venv/bin/python scripts/pose/provider.py \
     --frigate http://FRIGATE_PRIVATE_IP:5000 \
     --bind WORKER_PRIVATE_IP --client HOME_ASSISTANT_PRIVATE_IP --port 8765 \
     --camera FRIGATE_CAMERA_NAME --engine mediapipe_engine:create
   ```

   The Frigate URL is the worker's pinned, existing local origin and must expose the read-only requests listed below. This reference client supports a private API without a separate Frigate login. Where possible, use `--certfile` and `--keyfile` with a certificate Home Assistant trusts for the worker IP and enter the worker's HTTPS origin. Use plain HTTP only on a dedicated trusted network or loopback. The provider accepts one job, from the configured HA source IP and token, for an allowlisted camera. The process runs its adapter at lower priority with up to two CPUs and bounded memory, CPU time and wall time. Do not pass GPU devices through to the worker. A custom adapter is trusted code and should run without outbound internet access.

4. Wait for a fresh Frigate MQTT stats message, then open a retained clip. Sentient requires online, fresh telemetry for every reported camera, Frigate host CPU and all reported GPUs. The worker independently checks the fixed Frigate `/api/stats` endpoint before and during inference. Defaults are at least 4 processed FPS, at most 0.2 skipped FPS and at most 65% host CPU or GPU. Missing, stale or non-numeric telemetry blocks the job. Choose 2 FPS only on verified headroom. At 2 FPS the guard also requires 5 processed FPS, zero skips and at most 55% host load. Systems that do not report GPU utilisation cannot run pose jobs with these guards. Other camera functions remain available.

#### Provider protocol and test

A standalone provider can implement the contract in [pose_protocol.py](../custom_components/sentient/pose_protocol.py). It accepts `POST /v1/pose` with the configured Bearer token and a V1 job containing a unique request ID, the exact event ID and Frigate camera, the start/end epoch times, issue time and deadline, sample rate and guard thresholds. The provider must check those limits and the current camera/host health independently. It resolves `/api/events/{event}` and `/api/events/{event}/clip.mp4` on its fixed local Frigate server, verifies their binding and hashes the MP4 bytes. It returns the original job, hash, display dimensions, duration in integer microseconds and sampled frames. Each frame has its decoded presentation timestamp in microseconds, normalized same-frame person boxes and candidate poses. Pose order is the usual 17 COCO landmarks, starting with the nose, eyes and ears, left then right, followed by shoulders, elbows, wrists, hips, knees and ankles. Points are `[x, y, score]` or `null`. A Python adapter factory returns a callable that takes an RGB array and returns `(detector_boxes, pose_candidates)` for that frame. There is no URL, event-level box, audio input, persistent track, image upload or cloud fallback in the Sentient request.

A synthetic test clip and a test-only engine are in `tests/fixtures/pose`. The clip contains moving red rectangles, without household footage. The end-to-end pytest starts a loopback Frigate substitute and a real reference provider, publishes Frigate health telemetry into Sentient, opens the exact clip through the Security websocket and checks the landmarks returned by the worker. The browser test exercises Security's actual controls and seeks the same MP4. From the repository root, with the test dependencies and Playwright Chromium installed, run:

```sh
pytest -q tests/test_pose_replay.py tests/test_panel_fixture.py
node --test tests/frontend_pose_replay.test.cjs
```

Verify on your own short recordings at 1 FPS that overlays follow the paused frames and that busy or stale telemetry blocks work. Compare Frigate processing and skipped FPS before and during replay. Begin with a compatible H.264 clip and check HEVC separately if the browser supports it.

Sentient's MIT licence covers its own code. No model file is bundled or downloaded by Sentient. The model, runtime and adapter each retain their own licence obligations. Review the exact artifacts you choose before using or distributing a provider. Ultralytics offers AGPL-3.0 and Enterprise licensing for YOLO26. A process or service boundary does not by itself determine compliance. [Ultralytics licensing](https://www.ultralytics.com/license), [YOLO26 documentation](https://docs.ultralytics.com/models/yolo26)
