# Setting up Sentient

Sentient works out of the box with just speakers and a conversation agent. Everything below is
optional and adds a feature; skip what you don't need.

## 1. The basics

1. Install from *Settings → Marketplace* (HACS before Home Assistant 2026.11 — see the README).
2. *Settings → Devices & services → Add integration → Sentient.* Give it a name — that's the
   persona every voice uses and the name on the sidebar page. That's all the first step asks.
   Then open the sidebar page: the set-up wizard fills in speakers, rooms, quiet hours, the AI and
   cameras from your house. **Use everything suggested** does every step in one tap; check any step
   afterwards.
3. In each voice assistant: *Settings → Voice assistants →* the assistant → *Control Home
   Assistant* → tick **Sentient** as well as **Assist**. That's what gives it the shared memory,
   house rules and tools.
4. Write your **house rules** (Settings tab → Voice): plain sentences every voice must follow, such
   as "Never say the house is empty".

Everything else lives on Sentient's own **Settings** tab on its sidebar page, grouped into menus.

## 2. An AI Task entity (camera and background jobs)

Doorbell visitors, camera watches and checks, the drive, the daily digest, briefings in words and
the overnight reflection use Home Assistant's **AI Task** — add one from your AI integration
(Google Gemini, OpenAI, Ollama…) and pick it under *Cameras & video → Doorbell & AI looks*. The
*daily AI limit* there caps background looks; things people ask for always go through.

**Backup AI (optional).** You can also pick a second AI Task, a local Ollama model for example, as the *Backup AI*. It
answers a background job whenever the usual one fails. While the usual one is down, the backup goes first, and the
usual one is tried again every five minutes. With a local backup, the briefing and camera summaries keep working when
the internet or a cloud provider is down. Pictures and clips need an Ollama model that can see images, such as a
vision model.

## 3. Rooms

Sentient speaks where people are, so it needs to know which room things are in:

- Put each speaker and each motion or presence sensor in an **area**.
- Hallways and landings can be marked *pass-through* (Voice & sound → Quiet & rooms) so someone
  walking past doesn't pull the message there.
- Speakers you only want used when nobody's in any other room go in *backup speakers*.

## 4. Dashboard cards

Both cards load with the integration — no resources to add.

```yaml
type: custom:sentient-hub-card
height: 688                     # optional: a fixed height; the feed fills what's left
feed_rows: 6
talk_script: script.tap_to_talk # optional: what the big button runs (default: Assist, listening)
nodes:                          # optional: speakers to show (default: every Assist satellite)
  - assist_satellite.kitchen
  - assist_satellite.living_room
system:                         # optional: vitals bars
  cpu: sensor.system_monitor_processor_use
  memory: sensor.system_monitor_memory_usage
  disk: sensor.system_monitor_disk_usage
```

```yaml
type: custom:sentient-shows-card   # light-show buttons; hides itself when none are chosen
```

### Sentient Dashboard

Switch on **Enable Sentient Dashboard** in Sentient's sidebar under Settings → System → This page. A separate entry called **Sentient Dashboard** opens at `/sentient-dashboard`; you can use that URL in a wall-tablet app. Switching it off removes the entry. Your existing dashboards and the standard Sentient screen card stay available.

The dashboard uses the cameras, speakers, security sensors, heating and weather chosen in Sentient settings. Home Assistant's entity and area registries supply lights, room temperatures and kitchen devices when available. Pick **Alarm panel for the dashboard** if you have several alarm panels. Opening a device's details uses Home Assistant's own controls and permissions. A household with missing devices can still use the rest of the dashboard.

The dashboard opens to Core. The orb sits in the middle with tiles around it; the side panels show what needs attention, who is around, the weather, energy and system vitals, the next bin collections and recent activity. Music playing anywhere in the house takes over the stream panel with the track, a progress bar and previous, play/pause, next and volume buttons. The top bar switches between Core, Climate, Weather, Mind and Cameras, and a strip of live chips (alarm, doors, inside temperature, weather) jumps straight to the page or drawer behind each one. **Climate** has a temperature dial with set-point and mode buttons, the rooms and the thermostats. **Weather** shows a sky scene, the next 24 hours, a 7-day outlook, sunrise and sunset, collections and Sentient's own forecast notes; the rain radar is a windy.com map that only loads after you tap **Show rain radar**, so nothing leaves your house until you ask. **Mind** shows Sentient's self-check, reasoning quality, earned autonomy, what it learned overnight and what it is curious about. **Cameras** lists people, incidents and visits. The dashboard counts and lists every camera you have chosen; how many of them show a live picture at the same time is set by **Live pictures on the dashboard** (four by default), because each live picture costs bandwidth. The centre orb and the push-to-talk button run **What tapping the orb or Talk runs** (Settings → System → This page) if you choose a script, button, automation or scene there, such as the one that wakes your own satellite; otherwise they open Home Assistant Assist. The dashboard makes no AI calls of its own.

The **Lights** and **Devices** drawers group entities by Home Assistant area. An administrator edits the groups from Settings → System → This page → **Dashboard layout**: **Edit light groups** and **Edit device groups** add headings, move groups and choose which entities appear, and every screen shows the same layout.

Switching on a displayed light or device sends a short orange pulse. Active contacts, alarms, person detections, heating or cooling, kitchen heating and Assist voice stages keep their own pulses going while their sensor state stays active. Several events can fire together, with separate strands in the orb.

The tiles around the orb are yours to arrange. An administrator can press **Edit tiles** under Settings → System → This page → **Dashboard layout** to rename a tile, change its icon, move it up or down, hide it, or add a **room tile** (it follows a Home Assistant area by name, so rooms you add later appear without any setup) or a **device tile** (a list you choose). The Kitchen tile can follow a differently named room, so a house with no area called Kitchen can point it at the Cucina or the Galley. Up to nine tiles fit around the orb. **Use the default tiles** puts the original eight back. To set the tiles from YAML instead, give the card a `tiles:` list (a built-in tile is just its name, such as `security`, or an entry with an `id`, `title` and `icon`; your own tiles add `type: area` with `area:`, or `type: entities` with `entities:`); a YAML list takes priority and hides the editor button.

**House view** (Settings → System → This page, off by default) adds a **House** button to the dashboard: a 3D model of your home, lit by its real lights, with temperatures, open doors and windows, cameras, what Sentient remembers about each room, and the last day to look back through. The house stays in one piece until you tap it. **Dashboard** goes back, and each screen remembers which of the two it last showed; adding `#house` to the dashboard's address opens a screen on the house. The first layout is made from your Home Assistant floors and areas. Administrators can draw their own with **Edit house layout** in Settings, next to the other dashboard layouts. Rooms are furnished to suit what they are; under **Furniture** you can drag, turn, resize, add or remove every piece, and **Things** puts lights and plugs where they really are, in any room on the same floor. Gardens, at the back or the front, are drawn at their real length. They show while the house is shut; once it is open, tap a garden's name to see it on its own. Tap a garden in the editor to draw it: drag its corners, pull a small dot between two corners to add another, and put a corner in line with its neighbours to take it away. **Height of the ground** is measured from the floor of the house. **Add a part, higher or lower** makes a patio, a lower lawn or a raised bed inside it, and **Add steps** puts steps where two heights meet. **Outside of the house**, under **Rooms** with nothing tapped, sets the walls, the roof and the doors of the shut house. Two flights of stairs side by side, going opposite ways, are drawn as one staircase with a half landing; tap a flight to say whether it goes up to the landing or from it. Under **Doors and windows**, each one is a door, a window or a gate, and can go in a wall, a garden's fence or a shed (a window only in a wall). A door or window left on **Find it by itself** uses the contact sensor of its own room, a door only when the names match; pick the sensor when a room has several, or **None** to leave it without. Under **Things**, **Choose what the house shows** has a tick for every light, device and camera: untick one and it is taken out of the 3D house, its lists and its counts, and tapping its room no longer switches it. It keeps its place for when you tick it again, and nothing changes in Home Assistant or on the dashboard. Turning House view off hides it and keeps the layout. A light belongs to the room its Home Assistant area is in. If it lights more than one, tap it under **Things** and tick each room; a light in no room is put in from the same page.

**Live figures outside** (Settings, with the other House view switches, on when the House view is) shows a figure where a Frigate camera sees somebody's feet. Each camera has to be on the layout, under **Things** in **Edit house layout**. If one camera puts two lenses in a single picture, choose how they are arranged there and set each lens's direction. To get the figure in the right place, open the layout on your phone, tap the camera, choose **Line it up by standing outside**, stand on a few spots it can see and tap each one on the plan. Four or more spots, well apart, work best. Movement only in zones you've hidden isn't shown, and neither is anybody while Guest mode is on. Switching it off removes the figures at once; nothing was stored, and the camera angles you set stay in the layout.

**Cameras in the House view** (on by default, only matters with House view on): under **Things** in the layout editor, tap a camera to put it on the house, drag it to where it is fixed, and drag the dot at the end of its view to turn it. Height, how far and how wide it sees can be typed. The camera then shows on the house, and a garden with one has a camera beside its name; tap a camera for its live picture. **Watch** adds the ground each one covers; walls block the view unless the camera is higher than they are. The view is a drawing made from what you enter, not something measured from the picture. Cameras you haven't put in place aren't shown. Turning this off hides them from the house and keeps their places.

Five more parts of the House view have a switch of their own beside it. All are on by default and only matter with House view on:

- **Furniture that works**: a TV, washing machine, cooker, radiator, bed, desk or pond shows when its device is on, and a tap switches it where Home Assistant can. Sentient looks for the device by its name and its room. Under **Furniture** (a pond is under **Things**), **Works with** picks another one, or **None**. A cooker is never turned on this way, only off. Many TVs can't be turned on over the network: give those something under **Turn it on with**, such as a plug, a script or a scene. Off: it's only furniture, and your choices are kept.
- **Replay door and gate visits**: **Watch** → **Replay a visit** lists the last day's visits, and plays one back step by step from Home Assistant's history. It needs contact sensors on outside doors or gates; cameras join in when they have a sensor for people. Off: visits aren't looked up.
- **Camera pictures on the ground**: each camera's latest picture lies over the ground it covers, in **Watch** and in an open garden. It's renewed every 10 seconds while it's on screen, every 3 in an open room. To line it up, tap the camera under **Things** in the layout editor: its picture lies on the plan while you change which way it looks, its height, its width and **How far down it looks**. It's a flat picture, so anything standing up looks stretched. Off: no pictures are fetched for it.
- **Power and cost by room**: **Power** makes each room glow by what its power sensors read, with the cost an hour at the energy price in Sentient's settings. Only what has a sensor is counted, and each device once. Untick a reading under **Things** → **Choose what the house shows** if it counts something twice. Off: Power is hidden and nothing is read.
- **Sunlight through the windows**: first set **The front of the house faces** under **Rooms**. The sun's place comes from the time and Home Assistant's home location, and the weather dims it. It's a drawing: trees, neighbours, curtains and closed blinds aren't known. Off: nothing is worked out, and the direction is kept.

Fourteen more, also on by default, each stop their own work when switched off:

- **Leaving and bedtime check**: **More** → **Leaving** or **Bedtime** lists windows, doors, lights, appliances and music that are still open or on. Bedtime leaves bedrooms alone, apart from doors to the outside. In the layout editor, open a device under **Things** and tick **Fine to leave on when everybody goes out** to leave it out. Off: the two lists go, and your ticks are kept.
- **Trouble spots**: low batteries, devices that don't answer, sensors that haven't changed for days, and maintenance that is due. Off: nothing is looked up.
- **Sentient points things out**: the house turns to the room or device being spoken about, and to a door, gate or doorbell when somebody is there. It only turns when nobody is using it. Off: it stays where you left it.
- **Real weather**: from the weather entity in Sentient's settings. Also warns of rain at an open window, and of heat getting out of a room that is being heated. Off: always a clear day.
- **Seasonal touches**: Christmas, Halloween, blossom, fireflies, autumn leaves and fireworks, by the date and which half of the world the house is in.
- **Music on the house**: moving music needs two speakers that can hand it over, such as two from Music Assistant. Off: speakers are only furniture.
- **Moods and lamp colours**: moods, a room's scenes, and the card that opens when a lamp is held.
- **Close-ups and saved views**: double-tap to step inside. Saved views belong to each Home Assistant user. Off: they are hidden and kept.
- **Idle mode**: the slow turn when nobody has touched it for a while.
- **Pinned notes**: kept among Sentient's memories, so the voice knows them. Never shown to guests. Off: hidden and kept.
- **Safety view**: opens the house at a smoke, gas, carbon monoxide or water sensor that goes off, with the nearest way out by the doors drawn on the plan. It is a drawing, not a safety device: keep real alarms.
- **Try a routine first**: draws what Sentient's routines, Home Assistant's own scenes and scripts would change. If some steps can't be drawn, such as a delay or a message, it says so.
- **Talk to a room**: types a message for a speaker in the room to say. Not while guests are here.
- **Guest view**: while Guest mode is on, only lamps and heating, or whatever you tick with **Guests can use it while Guest mode is on**, can be used.

**Custom roofs (advanced layout data):** a saved layout may contain a `roofs` list of up to 24 rectangular parts. Each has a unique `id`, `kind` (`gable` or `flat`), floor index `f`, and outline `r` as [x0, z0, x1, z1] in metres. Optional `eave` is height above its floor; a gable also accepts `rise` and `ridge` (`x` or `z`). Layouts without roofs keep the standard roof. Edit house layout preserves the custom roof data but does not yet expose roof controls. Solar panels on custom roofs are not currently drawn; keep a copy of the layout before reverting to an older version.

**Floor and walls**, in the layout editor under **Rooms**, gives a room a pattern, a colour or a photo. A photo is uploaded to Home Assistant's own image store and stays there until you delete it.

For a wall display that should open straight onto the dashboard, use a kiosk app such as Kiosk Satellite, or the kiosk-mode add-on from HACS, on the display device. Sentient does not serve a separate page outside Home Assistant, because that page would need its own sign-in.

On a screen that is taller than it is wide (a tablet or fridge screen stood upright, or a phone held upright) the dashboard switches to an upright layout by itself: the orb and its tiles on top, the six panels in two columns underneath and the controls along the bottom. Turn the screen and it switches back. There is nothing to set.

## Temperatures in Fahrenheit

Sentient follows the unit Home Assistant is set to, so a Fahrenheit house needs nothing. To choose
differently, open *Settings → Animals → Temperature unit* and pick Follow Home Assistant, Celsius or
Fahrenheit. It decides the unit of the limits you type (the animals' too cold and too hot limits, the
night and comfort temperatures, holiday frost protection) and of what is said about the animals.
They are kept in Celsius underneath, so changing the unit never changes what was saved: 3°C shows as
37.4°F. Thermostats and sensors are always read and set in Home Assistant's unit, so a Fahrenheit
thermostat is sent Fahrenheit and the heating schedule accepts 41–82°F.

## 5. Camera spots

On the sidebar page, *Settings → Cameras & video → Spots*: pick a camera and either let the AI
find a named spot ("the rabbit pen") or draw it yourself. Watches, looks and checks that mention
a spot only send that part of the picture — sharper answers for less.

You can also just ask, by voice or in the page's Ask box: *"Is there a car on the driveway?"* For voice, the
spot's camera must be exposed to Assist (*Home Assistant → Settings → Voice assistants → Expose*), and the
assistant must be Sentient's own agent or one with **Sentient** ticked under *Control Home Assistant*.

**The drive:** draw a spot called **drive** on the camera that sees it. Sentient then takes one
look when the camera's motion or car sensors settle down. If the camera's own sensors are too
busy (trees, the road), choose the sensors yourself under *Cameras & video → The drive* — a
Frigate zone's car or occupancy sensor is ideal.

### Tidy checks (optional)

Switch on **Tidy checks** under *Settings → Cameras*. Then, on the Security tab, open *Camera set-up → Tidy checks* and add one per room or area you want watched:

- **Camera**, and optionally a **spot** of its picture (a camera spot's name, e.g. *the play area* or *drive*) so only that part is looked at.
- **What counts as mess here** (optional): e.g. *toys and shoes on the floor*. Left empty, it looks for things left out of place: toys, clothes, dishes, rubbish and clutter.
- **When to look:** when the room's motion sensors stop seeing movement for a while, at set times (e.g. `17:30, 19:00`), or both. You can also ask the voice *"is the house tidy?"* or *"check if the living room is tidy"*, which looks at every tidy check (or the one named) there and then.
- **Say it out loud** on chosen speakers (or where people are), and **remind every** so many minutes while it's still messy, at most three times. Once it's tidy again it says thank you.

Each look is one AI call with the camera picture, counted against the daily AI limit and the camera budget. A picture that hasn't changed since the last look reuses that answer. Nothing runs in guest mode or outside the times you set, and switching the option off stops all of it.

## 6. Room loudness (ESPHome)

A voice speaker's microphone can tell Sentient how loud its room is. That lets light shows follow
the music and lets Sentient speak up over a TV. Add this to an ESPHome voice speaker that already
has a `microphone:` (it reports only while the switch is on, so it doesn't flood the database):

```yaml
sensor:
  - platform: sound_level
    microphone: mic               # your microphone's id
    passive: true                 # share the mic with the wake word; measures while it listens
    measurement_duration: 200ms
    peak:
      name: Room loudness
      filters:
        - lambda: |-
            if (!id(report_loudness).state) return {};
            return x;
        - delta: 1.5

switch:
  - platform: template
    id: report_loudness
    name: Report room loudness
    icon: mdi:waveform
    optimistic: true
    restore_mode: ALWAYS_OFF
    entity_category: config
```

Sentient finds the sensor and switch on the same device as the speaker by themselves. For light
shows, pick the sensor under *Home & routines → Light shows*.

## 7. The mind

On by default, all under *Brain & system → Mind*:

- **Remember conversations** — a short record of what was asked and said on every speaker, kept
  two weeks.
- **Check back on things** — follow-ups voices set, and watches that run out closed off out loud.
- **Curiosity** — at most one question a day, answers saved as memories.
- **Overnight reflection** — one scheduled attempt each local day (time is a setting); after a
  restart or temporary contention, an explicitly enabled reflection may start up to 30 minutes
  late, only within the configured quiet hours and on the same day. A saved day marker prevents
  duplicate scheduled calls after a failure or restart; an interrupted attempt is not retried.
  New memories, morning
  thoughts and a question.

## 8. Phones

*Voice & sound → Phone notifications*: pick notify entities (e.g. the Home Assistant app) and
what goes to them. To have the house's questions asked on Telegram instead, see
[Telegram](TELEGRAM.md#questions-on-telegram).

## Troubleshooting

- **A card doesn't appear after an update:** the browser is holding the old version — refresh
  the page (on a wall tablet, reload the app or clear its cache). From 1.98.0 an open page reloads itself once
  Sentient has been updated and nobody has touched it for two minutes, unless *Refresh open pages after an update*
  is switched off under *Settings → This page*.
- **Nothing is said:** check the *Last spoken* sensor's log — every message held back says why
  (quiet hours, hush, duplicate, busy…), and so does the Timeline tab.
- **Diagnostics:** *Settings → Devices & services → Sentient → ⋮ → Download diagnostics.*

## Conversation sessions and guarded control

See [the voice-control setup guide](VOICE_CONTROL.md) for the optional conversation mode, enforced confirmation, undo, evidence and security incidents. Use only **Sentient guarded** on the dedicated AI agent and route its pipeline through **<persona> with backup** for enforced checks.


### Give a live camera view priority over screenshot pop-ups

Under **Sentient → Settings → Tablet screen**, enable **Camera pop-ups on tablets** and set
**Snapshot pop-up duration** (5–120 seconds, default 15). This only changes how long Sentient
snapshot cards stay visible, not how long a live camera view stays open.

When an automation opens a live camera view on Kiosk Satellite, call this action immediately before navigation.
List only the tablets receiving that view and use the same hold duration as the live view. These are the
ESPHome **notification** action names for the displays, not the dashboard selector entity IDs.

```yaml
- action: sentient.reserve_tablet_camera
  data:
    tablets:
      - esphome.hall_tablet_notification
    seconds: 30
```

New Sentient screenshot cards are skipped on those tablets until the hold expires; other tablets and future
alerts are unaffected. Where Kiosk Satellite returns a card ID, Sentient dismisses only its own still-active camera
cards, never all notifications. Older Kiosk Satellite versions without card IDs can still keep out new overlaps.
This does not open a live view, verify playback or change camera recordings.

The same action also covers a restart in the middle of an alert. Home Assistant ends every waiting script when it stops,
so the script that would have put the tablets back never does. Sentient notes the page the alert opens, and after the
restart sends a tablet that is still on it to its **Default dashboard** (a Kiosk Satellite setting). A tablet on another
page or in Hold mode is left alone. Open the alert page within ten seconds of the action, or Sentient takes it for a page
somebody chose. The control is **Clear a stuck alert screen after a restart** (on by default) in the same Settings group;
switching it off deletes the notes.


## Low thinking for compatible local background AI

In **Settings → Doorbell & AI looks → AI looks**, turn on cheaper text-task routing
and select a dedicated local AI Task as the alternative. To request low thinking,
select that same task under **Local AI Task for low thinking** and enter the
model's documented prompt control under **Low-thinking prompt control**.
Both fields are optional; clear either one to turn it off.

For Granite 4.2, enable thinking in the Ollama AI Task in Home Assistant and
enter the following control exactly, including the braces:

```text
{reasoning effort: low}
```

For Qwen, Gemma or another model, consult that particular model's documentation.
Use its own control only if it supports an in-prompt low-thinking mode. A model
that only supports on/off or a native API reasoning-level parameter must use its
provider's settings; Home Assistant's AI Task interface cannot set an arbitrary
native reasoning level. Sentient never guesses the control from a model name.

Calibrate both providers again after selecting a new model or changing the
control. Normal routing keeps the primary and backup providers, voice requests,
structured outputs and images unchanged. The explicit background options below
can use the same documented local control. It is never included in a retry to
the usual provider.

## Learn-only background AI trial

Once the alternative is configured, **Learn-only background AI trial** in the
same AI looks settings lets it compare selected structured background jobs and
short plain-text briefings and written daily digests. A briefing in one language stays a plain-text job;
its candidate is checked for format only, not factual accuracy.
Choose a genuinely local AI Task with a zero estimated price before enabling
it. Sentient keeps the ordinary answer, and never applies, speaks or stores the
candidate's suggestions. The alternative receives the same bounded job inputs
on this explicit opt-in; no extra calls to the primary provider are made.

There is only one trial at a time, with no fixed daily limit unless you set one.
Background jobs may run until complete; a ten-minute no-result watchdog prevents
an unresponsive service occupying the slot indefinitely. AI Task does not expose
inference progress. A new voice turn or loss of camera headroom interrupts the
request rather than waiting for it. Cancellation may not stop the provider's
inference immediately, so a recovery pause precedes the next local job. Sentient
checks existing telemetry without network polling. Longer instructions which may
not fit a small local model's context are skipped rather than truncated.

**Check counts** shows valid formats, explicit decision agreements and latency
for each attempted job. A matching format or decision is not proof of prose
accuracy. The trial itself remains learn-only; it does not promote the
alternative to serving these jobs. Turning the trial off clears its aggregate
statistics.

### Check each background job's evidence

The existing **Check counts** button also shows every eligible job family,
including jobs with no real comparison yet. It keeps format results, explicit
decision agreements, independent local guards and administrator reviews separate.
A story's two answers now pass through the same existing check against each
recorded moment (length, unsupported claimed actions and figures absent from the
record). A fault write-up's two answers go through the existing strict local
draft check (the exact source file shown and syntactically valid Python).
A weekly memory tidy's proposals are checked against the input snapshot for
strict known IDs, a bounded number of removals, no overlapping operations or
pinned changes, and an identical retained memory with the same metadata for
each proposed removal. A rewritten sentence is not independently proven by
this check; a failed guard means the proposal is unverified, not necessarily
wrong, and an empty proposal may be safe but not useful. The comparison
does not modify memory. Nightly related-word tagging also compares the exact
frozen input IDs and up to eight distinct single words per memory (an explicit
empty row is valid). The check cannot prove that words are useful synonyms;
only the ordinary provider can apply tags, and only to a memory whose source
has not changed. A written daily digest compares the same retained event input
and checks for figures absent from the log and unsupported first-person door
action claims. A source change cancels the stale comparison. This limited check
does not prove the summary is factually correct. These
checks do not ask either model again and never change the served answer. Check
results are retained only as bounded, anonymous pass/fail metadata for the
current 14-day comparison window and provider/reasoning profile. Changing the model behind the same Home Assistant entity may not
change its profile; turn the trial off and back on after such a change to
start the comparison evidence afresh. A single-language briefing is compared as bounded free text,
and a split spoken/written-language briefing uses its existing structured format.
A repeated written digest can reuse its existing Timeline result for up to a
minute, only for the same requester, unchanged source records/period, settings,
language, privacy context and selected AI provider. The result must still be
retained. The receipt is volatile and holds only fingerprints, not another
copy of the digest. Reuse spends neither another logical AI job nor a service
attempt and does not create a duplicate Timeline entry. An unknown provider,
retry or backup result is not reused as the ordinary provider's result.

The readiness view explains missing comparisons, failed formats or guards,
disagreement, missing independent checks and missing consistent reviews. Twenty
real comparisons and five accepted reviews are useful minimum evidence for
further assessment, **not** a promotion threshold. Even an accepted review or
matching decision cannot establish that prose is factually correct. No job is
automatically promoted. Existing opt-in local fault drafts remain a separate
route that accepts only bounded suggestions, never automatic fixes. Existing
validated text/phrase routing continues unchanged.

### Count real replacements

The existing Mind AI meter now distinguishes completed alternate responses that
replaced a dispatch to the configured usual AI from extra learn-only trial
dispatches. It also reports the subset for which the administrator estimated a
positive price for the usual AI and zero for the alternative. A successful text
response counts at the service boundary, a prepared speech pack only after its
existing verification, and a local fault draft only once saved. Cache hits,
explicit alternative-only requests, failed alternate results and retries do
not count as replacements. An explicitly chosen stronger provider has no
comparable primary estimate and does not count as a replaced usual request.
These are request counts, not actual bills, token savings, independently proven
answer accuracy or proof of locality.

The AI meter retains anonymous daily counts for seven days. Forgetting recent
AI privacy records clears these counters; they do not contain prompts, user
names, provider IDs or guest identities. Background trials still cannot run in
Guest mode. When Frigate is installed, eligible automatic alternative text jobs
and prepared speech packs also check the existing camera telemetry before
starting; unknown or insufficient headroom leaves them on the usual path, with
no extra network polling. This is a preflight check, not an assurance about
subsequent concurrent work elsewhere.

### Review one real comparison

With the learn-only trial enabled, open AI looks and use **Review next comparison**.
Confirm that the prompt and both answers can contain private household information.
No additional AI request is made: Sentient waits for the next eligible comparison
that it would already have run. Use **Check** to see its original evidence and
both answers, then accept the candidate draft, reject it, or mark it unsure.
A malformed or oversized candidate is still counted in the normal trial and is
not offered for review. The review can be dismissed without a judgement.

Only the administrator who requested the review can see the pair. Its contents
are held in memory only, never saved, and expire after an hour. Guest mode,
privacy clearing and settings changes discard the pending review. Only bounded
aggregate verdicts by job family and the selected provider/control profile are
kept for up to 14 days; switching the trial off clears them. A review is a human
judgement, not a proven accuracy score or permission to use the alternative.
The production answer remains unchanged, including after an accepted review.

### Local-first fault drafts

Enable **Draft fault reports with local AI** in the same AI looks settings
only after confirming that the selected zero-estimate alternative really runs
locally: a price estimate alone cannot prove where data is processed. This is a
separate, off-by-default option from the learn-only trial. It uses the existing
background thinker and **Write up what it can't fix** option. The read-only
reliability case-replay mode takes precedence and does not call either AI.

When a recurring fault needs a write-up, Sentient can ask this alternative to
prepare a draft rather than asking the usual AI. Only generic Sentient code and
redacted fault counts/outcomes are passed; no household transcripts, scripts or
tool arguments. It checks the answer's structure, the exact filename it was
shown and whether the proposed Python parses. A valid suggestion is still a
**Local AI draft**, with low confidence, on the administrator's Mind page. It
never executes the proposed change or establishes that the repair will work.

The local draft shares the single automatic alternative slot and ten-minute
no-result watchdog. The daily AI limit still applies. Busy voice satellites,
insufficient camera headroom, Guest mode or a changed privacy/settings context
defer the work. An unavailable or invalid alternative can fall back to the
usual provider; two attempts at the same logical job are not two successful
results. The privacy log distinguishes attempts at local fault drafts; only
an accepted, labelled local draft without the ordinary provider call replaces
that draft request. This is not a measure of provider billing or model accuracy.
Switching off just local drafts retains existing reports; switching off write-ups
removes them as before.
