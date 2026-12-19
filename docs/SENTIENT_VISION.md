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
