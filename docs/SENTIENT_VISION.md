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

The recording remains the original Frigate MP4. The browser checks its SHA-256 against the provider’s copy and uses the browser’s presentation timestamps and the rendered picture area, including on portrait clips, to align the overlay. A different file, an unsupported player or an unmatched timestamp leaves pose evidence unavailable. The browser needs `requestVideoFrameCallback` and support for the recording’s codec. Home Assistant over ordinary LAN HTTP can use the overlay: Sentient loads a bundled MIT-licensed SHA-256 implementation from the same Home Assistant origin when Web Crypto is unavailable. The hash binds evidence to clip bytes. HTTPS remains the way to authenticate and protect the tablet’s connection when the network cannot be trusted. The existing iOS HLS route plays without an overlay. The worker accepts square-pixel, unrotated H.264 or HEVC MP4 with a verifiable presentation timeline, with at most 3,840 pixels on either side and 8,294,400 pixels per frame. That includes 2,304 × 2,592 portrait clips. [Bundled SHA-256 upstream](https://github.com/paulmillr/noble-hashes/tree/1.8.0)

The overlay shows confident, in-frame landmarks and the limbs joining them. Confidence is the mean provider score for the displayed poses. Coverage counts frames processed against the planned sample slots, and usable poses against person boxes from the **same sampled frames**. A pose must score at least 0.5, have at least eight visible landmarks scoring 0.5 or higher, and overlap its paired box by at least 0.25 IoU. Overlapping detections cannot share a skeleton. These are coverage figures against a detector, without ground-truth labels. Missing, unavailable, insufficient and partial evidence make no claim about whether someone was present. The provider has no identity or alerting role. It returns landmarks only; the optional body checks below read a posture from them inside Sentient. Between two samples no more than 0.4 seconds apart, the skeleton is moved from one to the other, so it doesn't flash. That needs 3 samples a second or more. If Frigate drops frames or another check is running, the overlay waits up to two and a half minutes and then carries on.

The administrator must be able to read the camera and it must still be visible, correctly mapped and outside private areas. Cameras linked to a hidden zone are excluded because a full frame may show that zone even when the reported person was elsewhere. To use one anyway, add it to **Cameras allowed despite hidden zones** in **Camera security**. The list is empty by default. The overlay then shows that camera's whole picture, and events that stayed inside a hidden zone are still left out. Guest mode prevents work and removes visible evidence. Only one request can run at a time. Completed events must be at most 72 hours old and four hours long. Frigate cuts its clip at the key frame before the event, so the file may hold up to 8 more seconds of lead-in. The worker checks a maximum of 16 MiB of video for up to 22 seconds, with at most 16 samples at the default 1 FPS. In a longer file those are the last 16 seconds, where the event is. A longer recording is cut into pieces of up to 16 seconds, back to back, each checked under the same limits. They play one after another as one clip. The first waits for its skeleton, and only the piece after the one on screen is checked ahead. A visit that Frigate split into several events plays through all of them from its **Clip** button, without repeating anything and leaving out the moments between. A piece with no recording is passed over. There is no background scan or job backlog. Evidence is held in memory for up to two minutes while the player is open. Closing it, turning the overlay off, changing settings or enabling guest mode cancels pending work and clears the overlay. The worker decodes video frames only, uses no audio track for inference, and retains no recording or landmark files.

### Automatic body checks

**Automatic body checks** is off by default. It uses the same provider as the overlay to look once at each finished Frigate person event on the cameras you choose, about half a minute after it ends. It is a trial that lasts a week and then stops by itself. It never speaks, never alerts, and changes nothing about the alerts you already get.

1. Set up and switch on **Local replay pose** first.
2. In **Settings → Camera security**, switch on **Automatic body checks** and choose **Cameras for body checks**. A camera linked to a hidden zone must also be in **Cameras allowed despite hidden zones**.
3. Open **Security**. The **Body check trial** card shows the score by day and by night and the latest checks. The latest ones show the body drawn on the clearest frame. Tap a picture to play its clip with the skeleton, and mark the check right or wrong there or on the card. The same line appears on each visit and incident.

When the week ends the checks stop and a repair appears in Home Assistant, so the trial isn't forgotten. The card then offers another week, or to stop and clear everything.

What is checked:

- Person events that ended, kept their recording, and are on Sentient's own list. Movement outside your zones, or only in a hidden zone, is left out in the same way.
- At the start, up to 60 recordings from the last three days, so the score has days and nights in it straight away.
- Visits of any length up to four hours. One longer than 16 seconds is checked in up to six parts of 16 seconds: all of it up to about a minute and a half, and spread from start to finish beyond that. This needs Pose Worker app 0.3.0. The player and the pose overlay cover the whole of a longer visit, piece by piece.

What it can say is standing, crouching or sitting, bending over, lying down, an arm raised, and moving or staying put. A posture is only given when neighbouring samples agree. It is worked out from angles between joints, so a camera looking steeply down, a person close to the lens or legs out of view often gives no posture. It can't tell climbing or trying a handle from other movement, and it doesn't know who anybody is. No clear body doesn't prove nobody was there, least of all in the dark.

Sentient keeps counts, postures and times for each event. For the latest 30 checks it also keeps one small picture, cropped around the people the check found, and the landmarks from each sample with the recording's hash. They show the skeleton at once, without asking Frigate or the pose app again. Only administrators can see them. They're stored in Home Assistant, so they are part of its backups, and older ones are removed as new checks come in. The pictures need Pose Worker app 0.4.1; with an older one the card shows Frigate's own picture, and the skeleton is still drawn on the clip. **Forget recent** removes the results for that period, guest mode pauses the checks and hides the results, and switching the setting off clears them all. One job runs at a time, and a check waits while Frigate is busy, using the same limits as the overlay.

#### Pose speed test

**Pose speed test** is on the same settings page while local pose is on. **Start test** takes the longest suitable person recording from the last few days and checks it at 1, 2, 4, 6, 8 and 10 samples a second, up to 90 seconds or so at each, so that Frigate's own figures have time to show the load. It stops at the first rate where:

- a check takes more than twice the clip's length, because checks would then pile up on a busy day,
- Frigate goes past the limits in your settings, or skips any frames at 2 a second and above, or
- the recording itself has too few frames.

It then suggests the highest rate that was fine. Nothing changes until you press **Use**. The result covers this machine at that moment, so run it when the cameras are as busy as they usually get, and again after changing the model, the cameras or the hardware. The figures are gone after a restart. Turning local pose off, or guest mode on, stops the test.

#### Connect a local provider

Choose the Supervisor app on an amd64 Home Assistant OS machine that already runs the Frigate app, or run your own local provider. Installing Sentient through HACS alone does not install the worker or any model. The provider always handles one job at a time and checks Frigate headroom independently.

##### Home Assistant OS on the same machine

These are setup steps for an approved test installation. Keep the existing Frigate detector and camera settings.

1. In **Settings → Apps → App Store → ⋮ → Repositories**, add `https://github.com/conahmorgan2304/sentient`. Find **Sentient Pose Worker** and install it. The Supervisor builds the amd64 app image on the machine and pulls its runtime dependencies during the build. The worker starts only when you choose **Start**.
2. Under **Configuration**, choose the **Pose engine**. `mediapipe` is the default and `yolo26` is described [below](#optional-yolo26-engine). Enter the internal **Frigate app hostname**, normally `ccab4aaf-frigate`, with no scheme or port. Add the approved Frigate camera names and a fresh random provider access token of at least 32 letters, digits, hyphens or underscores. Use the existing internal Frigate port 5000. Leave port 5000 unpublished to the LAN.
3. For MediaPipe, turn on **Download MediaPipe's model files**. When the app starts it fetches `efficientdet_lite0.tflite` and `pose_landmarker_lite.task`, about 10 MB, from Google's own MediaPipe download address. Google publishes both under the Apache License 2.0. Each address names one published version, and a file is kept only if its size and SHA-256 match. The app contacts the internet for nothing else. To stay offline, leave the option off and supply the files yourself. Your own copies are always used first. [Object detector](https://huggingface.co/litert-community/MediaPipe-ObjectDetector-EfficientDet-Lite0), [pose landmarker](https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Lite)

   Files you supply go in this app's public configuration folder under `addon_configs/APP_ID/`, through your existing file access. MediaPipe needs `efficientdet_lite0.tflite` and `pose_landmarker_lite.task`. YOLO26 needs `yolo26n-pose.onnx`. The files must be readable by the app, regular files without symlinks, and no larger than 64 MiB each. The folder is mounted read-only. YOLO26 is never downloaded for you.
4. Start the app. In Sentient’s **Camera security** settings set **Local provider address** to `http://APP_HOSTNAME:8765` and **Provider access token** to the same token. Use the internal worker hostname, which is the app ID with underscores replaced by hyphens. If you already have the Home Assistant CLI, `ha apps list` and `ha apps info APP_ID` show the app's details. Do not publish the worker port. Sentient resolves the hostname to a single address on the Supervisor app subnet before sending the token. The worker accepts only requests from the Core bridge address with that token and only for approved cameras.

The Supervisor app keeps protection enabled and uses neither GPU access, host networking, ingress, a Docker socket, nor Home Assistant or Supervisor API permissions. The app reads its own private options on startup, then serves as UID 10001 without effective Linux capabilities. The parent is limited to 512 MiB of virtual address space and the disposable inference child to 2 GiB. The child has a two-CPU affinity limit, lower priority and bounded CPU time. These are process limits, with no Supervisor-wide CPU reservation. The app uses the standard Supervisor IPv4 bridge. Verify the setup against your installed HAOS and browser before relying on it. [How Supervisor apps build and get their hostnames](https://contributors.home-assistant.io/apps/how-apps-work/)

When a check doesn't run, the app's **Log** tab says why in one line, such as a busy Frigate, a missing model or an unsupported recording. It never logs the camera, the event or the token.

##### Optional YOLO26 engine

The `yolo26` engine runs a YOLO26 pose model that you supply, on the CPU through ONNX Runtime (MIT). The adapter is Sentient's own MIT code. Sentient contains no Ultralytics code or weights and never downloads them. The model keeps its own licence, AGPL-3.0 or Ultralytics Enterprise, and following that licence is up to whoever supplies and uses it. [Ultralytics licensing](https://www.ultralytics.com/license)

On your own computer, outside Home Assistant, export the model with Ultralytics' tool. The [app's Documentation tab](../pose_worker/DOCS.md#make-the-yolo26-file-on-windows) has the steps for Windows. On Linux or macOS:

```sh
pip install ultralytics onnx
yolo export model=yolo26n-pose.pt format=onnx imgsz=640 nms=False
```

Copy the resulting `yolo26n-pose.onnx` to the app's configuration folder. `nms=False` matters: it selects the end-to-end output, with one finished row for each person. The engine refuses the default export and converted files with another layout or scale, because it would misread them. It checks the whole frame, then looks closer at up to four distant people. From app 0.4.0, both engines also search around the spot where Frigate tracked the person when the whole-frame look finds nobody there. Its person boxes and poses come from the same model, so its coverage figure shows how many of its own detections had a usable skeleton. It isn't comparable with MediaPipe's, whose boxes come from a separate detector.

##### Standalone Linux or your own provider

Use an unprivileged account on a trusted segment with LAN access to the existing Frigate event and stats API. Permit requests to the provider only from Home Assistant and restrict the provider’s network access to Frigate. The reference setup below uses Linux x86-64 and Python 3.13.

1. On the worker, use this checkout and create a separate environment.

   ```sh
   python3.13 -m venv .pose-venv
   .pose-venv/bin/python -m pip install 'aiohttp>=3.12,<4' 'av>=19,<20'
   ```

2. Bring your own local `module:create` adapter, or install the optional example adapter dependencies in the **worker** environment.

   ```sh
   sudo apt install libegl1 libgl1 libgles2 libglib2.0-0
   .pose-venv/bin/python -m pip install 'mediapipe>=0.10.32,<0.11' 'Pillow>=11,<13'
   export SENTIENT_PERSON_MODEL=/path/to/efficientdet_lite0.tflite
   export SENTIENT_POSE_MODEL=/path/to/pose_landmarker_lite.task
   ```

   Obtain the compatible EfficientDet-Lite0 detector and Pose Landmarker Lite model yourself from their respective official model guides. Supply local files. The example calls the public MediaPipe Tasks APIs with the CPU delegate. It independently detects people in each sampled frame, runs pose on a full image and up to four padded crops, letterboxes each to 640 pixels, and reverses that transform before returning coordinates. Its pose score is the mean of the usable landmark visibility/presence scores. Its accuracy and throughput will differ from other engines. [Object Detector models](https://developers.google.com/edge/mediapipe/solutions/vision/object_detector#models), [Pose Landmarker models](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker#models)

3. Set a random provider token and start the worker. Substitute your own private IP addresses and approved upstream Frigate camera names. Repeat `--camera` for each one you approve. Use the same token and the worker's origin under **Local provider address** and **Provider access token** in Sentient. Keep the token out of shared logs and screenshots.

   ```sh
   export SENTIENT_POSE_TOKEN="$(.pose-venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
   .pose-venv/bin/python pose_worker/provider.py \
     --frigate http://FRIGATE_PRIVATE_IP:5000 \
     --bind WORKER_PRIVATE_IP --client HOME_ASSISTANT_PRIVATE_IP --port 8765 \
     --camera FRIGATE_CAMERA_NAME --engine mediapipe_engine:create
   ```

   The Frigate URL is the worker's pinned, existing local origin and must expose the read-only requests listed below. This reference client supports a private API without a separate Frigate login. Where possible, use `--certfile` and `--keyfile` with a certificate Home Assistant trusts for the worker IP and enter the worker's HTTPS origin. Use plain HTTP only on a dedicated trusted network or loopback. The provider accepts one job, from the configured HA source IP and token, for an allowlisted camera. The process runs its adapter at lower priority with up to two CPUs and bounded memory, CPU time and wall time. Do not pass GPU devices through to the worker. A custom adapter is trusted code and should run without outbound internet access.

4. Wait for a fresh Frigate MQTT stats message, then open a retained clip. Sentient requires online, fresh telemetry for every reported camera, Frigate host CPU and all reported GPUs. The worker independently checks the fixed Frigate `/api/stats` endpoint before and during inference. Defaults are at least 4 processed FPS, at most 0.2 skipped FPS and at most 65% host CPU or GPU. Missing, stale or non-numeric telemetry blocks the job. **Samples per second** can be 1 to 10. A higher rate catches quicker movements, and each check takes longer: the limit for one clip is 22 seconds at 1 FPS 88 at 4 and 180 from 9. Choose more than 1 only on verified headroom, which the speed test measures. The guard then also requires 4.5 processed FPS, zero skips and at most 55% host load. More than 1 FPS needs Pose Worker app 0.3.0, whose log shows how long each check took. Systems that do not report GPU utilisation cannot run pose jobs with these guards. Other camera functions remain available.

#### Provider protocol and test

A standalone provider can implement the contract in [pose_protocol.py](../custom_components/sentient/pose_protocol.py). It accepts `POST /v1/pose` with the configured Bearer token and a V1 job containing a unique request ID, the exact event ID and Frigate camera, the start/end epoch times, issue time and deadline, sample rate and guard thresholds. The provider must check those limits and the current camera/host health independently. It resolves `/api/events/{event}` and `/api/events/{event}/clip.mp4` on its fixed local Frigate server, verifies their binding and hashes the MP4 bytes. It returns the original job, hash, display dimensions, duration in integer microseconds and sampled frames. Each frame has its decoded presentation timestamp in microseconds, normalized same-frame person boxes and candidate poses. Pose order is the usual 17 COCO landmarks, starting with the nose, eyes and ears, left then right, followed by shoulders, elbows, wrists, hips, knees and ankles. Points are `[x, y, score]` or `null`. A Python adapter factory returns a callable that takes an RGB array and returns `(detector_boxes, pose_candidates)` for that frame. A callable with a true `uses_near` attribute is also given a second argument when there is one: the normalised box where Frigate's saved path puts the person at that moment. It is approximate, and only says where to look. There is no URL, event-level box, audio input, persistent track, image upload or cloud fallback in the Sentient request.

The synthetic fixtures and test-only engine in `tests/fixtures/pose` use moving red rectangles, including 2,304 × 2,592 at 12 fps in H.264 and HEVC, and a clip joined from two recordings with a lead-in, as Frigate makes them. The end-to-end pytest starts a loopback Frigate substitute and a real reference provider, publishes Frigate health telemetry into Sentient, opens the exact clip through the Security websocket and checks the landmarks returned by the worker. The browser tests exercise Security’s actual controls over LAN HTTP and a secure loopback origin. They check the exact sampled frame and the image area inside a portrait player. A browser without an HEVC decoder is checked for the unavailable state. From the repository root, with the test dependencies and Playwright Chromium installed, run:

```sh
pytest -q tests/test_pose_replay.py tests/test_panel_fixture.py
node --test tests/frontend_pose_replay.test.cjs
```

Verify on your own short recordings at 1 FPS that overlays follow the paused frames and that busy or stale telemetry blocks work. Compare Frigate processing and skipped FPS before and during replay. Begin with a compatible H.264 clip and check HEVC separately if the browser supports it.

Sentient's MIT licence covers its own code. No model file is bundled or downloaded by Sentient. The model, runtime and adapter each retain their own licence obligations. Review the exact artifacts you choose before using or distributing a provider. Ultralytics offers AGPL-3.0 and Enterprise licensing for YOLO26. A process or service boundary does not by itself determine compliance. [Ultralytics licensing](https://www.ultralytics.com/license), [YOLO26 documentation](https://docs.ultralytics.com/models/yolo26)
