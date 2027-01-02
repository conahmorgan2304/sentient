"""What's new after an update: a few plain lines per release, shown on the Sentient page until seen.

Only releases newer than the one last marked as seen are shown, newest first. A fresh install starts as
"seen" (nothing to catch up on). Turning it off in Settings hides the card; the notes stay in the code.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration

from .const import CONF_WHATS_NEW, DOMAIN

NOTES: dict[str, list[str]] = {
    "2.56.3": [
        "Ask follow-up questions about the same cameras or an earlier time.",
        "Switch several named devices on or off in one request without the AI.",
        "Lighting loads faster in the 3D house.",
    ],
    "2.56.2": [
        "Joined garden parts share one fence setting. Flat roofs meet their walls, and oval pool outlines follow their rims.",
        "Search by name or entity ID when linking devices and sensors in Edit house layout.",
    ],
    "2.56.1": [
        "Ask to check several cameras together, with improved driveway image interpretation.",
    ],
    "2.56.0": [
        "3D house: add a swimming pool in the garden and choose its shape, size and style.",
    ],
    "2.55.0": [
        "3D house: custom pitched and flat roofs can be saved in a layout.",
    ],
    "2.54.1": [
        "Reading a recipe from a photo or file works again.",
        "The “Sentient can’t reach its AI” repair now says what failed. A camera picture it couldn’t fetch no longer counts.",
    ],
    "2.54.0": [
        "3D house: an angled wall can run at any angle. Split a room diagonally, then drag either end of the wall.",
    ],
    "2.53.0": [
        "Home Assistant’s Activity can name what Sentient switched, and why. Switch it on under Settings, Memory & learning.",
    ],
    "2.52.0": [
        "3D house: a garden’s automatic fence can be switched off in Edit house layout.",
        "Ask what was on a shared calendar yesterday or earlier.",
    ],
    "2.51.0": [
        "Ask a speaker \"where is the vacuum?\" and hear which room it's in; a wall tablet showing the 3D house goes there too.",
    ],
    "2.50.0": [
        "In Edit house layout, one tap on Furnish this garden fills a garden with planters, shrubs and seating.",
    ],
    "2.49.1": [
        "Security: choose doors and windows to leave out of the overview, such as a pantry door. It's in Settings, Safety & security.",
    ],
    "2.49.0": [
        "The 3D house has a full Look menu, a side menu with Find and Safety, and pictures of each floor.",
        "New in the 3D house: a Humidity view, and a card that shows just one room.",
        "Edit house layout now has a live 3D view, a lock, restore points and tracing over a picture.",
    ],
    "2.48.0": [
        "The 3D house has a new look to try: solid rooms, a small orb, floor buttons and three styles. Switch it on in Settings.",
        "The 3D house has a wall tablet and a wall speaker to hang on your walls. Add them in Edit house layout.",
    ],
    "2.47.23": [
        "Local background tests can use compact forecasts and recorded activity without changing what Sentient says or learns.",
    ],
    "2.47.22": [
        "Local background AI can test smaller evidence-based requests even when the original AI prompt is long.",
    ],
    "2.47.21": [
        "Background AI tests can wait until the voice assistant is idle, and now check daily forecasts and memory reflection.",
    ],
    "2.47.20": [
        "Room forecasts now learn daily warming and cooling patterns when they improve accuracy, and recheck existing rooms after updating.",
    ],
    "2.47.19": [
        "Corrections about retired devices no longer undo their working replacements, and conditional instructions stay advisory.",
    ],
    "2.47.18": [
        "Driveway checks compare and analyse the same image, avoiding extra camera requests.",
    ],
    "2.47.17": [
        "Noticing rechecks doors and windows before speaking, and memory check-ups skip AI when there is nothing new to review.",
    ],
    "2.47.16": [
        "Named phone room lookups answer locally, and current house readings respect private rooms and entity access.",
    ],
    "2.47.15": [
        "Sentient avoids unnecessary AI retries when a spending cap is exhausted or the provider asks it to wait longer.",
    ],
    "2.47.14": [
        "The 3D house refreshes history and personal details when devices, accounts or Guest mode change.",
        "Mind and voice diagnostics refresh more efficiently, ignore stale replies and keep runs in time order.",
        "Local answers use the requested time window, and Guest mode cancels private or stale replies.",
    ],
    "2.47.13": [
        "Memories are found by other everyday words, such as settee for sofa, and a house answer that says what it couldn't see no longer counts as unanswered.",
        "A learned skill that only answers must now work its answer out from the house, not repeat fixed words.",
    ],
    "2.47.12": [
        "Voice diagnostics now keep which tools a slow answer needed and list the runs that heard nothing.",
    ],
    "2.47.11": [
        "With a Slovak voice, guarded device actions are now asked about and reported in Slovak, and \"áno\" or \"nie\" answers them.",
    ],
    "2.47.10": [
        "Briefings and daily digests now stay with your usual AI when cheaper AI routing is on.",
    ],
    "2.47.9": [
        "\"Is anything open?\" and \"Is the alarm on?\" are now answered straight away from the house, without waiting for the AI.",
    ],
    "2.47.8": [
        "In the 3D house, Enter and the send button now work for saying something in a room, pinning a note and asking Sentient, also when the house sits inside a custom dashboard card.",
    ],
    "2.47.6": [
        "The self-test now counts a right answer found on a second try as right, and still shows which lookup failed.",
        "With Know who's where on, asking where a phone is answers faster, and the self-test no longer misreads times such as nine twenty-seven.",
    ],
    "2.47.5": [
        "When a lookup fails during the self-test, Sentient now records what kind of error it was.",
    ],
    "2.47.4": [
        "In the 3D house, you can now type in a room's say-something box on a tablet or phone without the keyboard closing or hiding it.",
    ],
    "2.47.3": [
        "Reflexes have been removed, local AI comparisons now wait for a quiet moment, the AI meter shows practice runs separately, and the self-test understands times such as nineteen ten.",
    ],
    "2.47.2": [
        "Multi-step plans avoid ambiguous devices, check their results more carefully and protect devices in groups and rooms.",
    ],
    "2.47.1": [
        "Settings are simpler, evidence stays within its time window, unavailable devices are not offered, and document citations and self-tests are checked more carefully.",
    ],
    "2.47.0": [
        "Local AI can practise with verified recorded stories and briefings without extra cloud calls, and daily trial allowances survive model changes.",
    ],
    "2.46.9": [
        "Memory check-ups keep alternative weekdays for review, and the Story of the Day preserves recorded events and delivery evidence.",
    ],
    "2.46.8": [
        "Briefings respect permitted devices, daily digests keep held alerts accurate, and local AI can practise with checked facts.",
    ],
    "2.46.7": [
        "Local AI trials use smaller, checked choices for memory and appliance notices without changing live speech or actions.",
    ],
    "2.46.6": [
        "Asking why a room was cold now says what the heating was set to, for thermostats that don't report when they're firing.",
    ],
    "2.46.5": [
        "Questions about which lights are on now include private rooms, and asking why it was cold in a room also reports the central heating.",
    ],
    "2.46.4": [
        "Memory cleanup preserves protected and meaningfully different records, and noticing rejects unsupported appliance completion claims without adding speech.",
    ],
    "2.46.3": [
        "Background AI can practise queued noticing decisions without delaying speech, and the AI usage meter shows which ordinary responses are covered by the background trial.",
    ],
    "2.46.2": [
        "An optional recipient room tracker keeps automatic morning briefings to one nearby speaker, only after a fresh phone or tag room entry corroborated by room activity. Manual briefings remain available.",
    ],
    "2.46.1": [
        "Fixed intermittent cyan interior outlines showing through the closed 3D house walls, especially on smaller screens, without changing camera coverage, exterior outlines or materials.",
        "Split an empty, unmapped room into two triangular rooms with a real diagonal wall and arrange unlinked furniture inside them. Other wall and fitting edits stay locked until the partition is removed.",
    ],
    "2.46.0": [
        "The 3D house gains new objects, sloping gardens, equipment details and floor cards, while energy shows grid and battery readings and appliance power status.",
    ],
    "2.45.5": [
        "Verified bin and empty-calendar answers stay local, AI and camera evidence is checked more carefully, and garden stairs redraw faster.",
    ],
    "2.45.4": [
        "Camera history follows the existing speaker permissions, repeated confirmations use what was actually said, AI task checks verify provider capabilities, and moving a garden level carries its furniture.",
    ],
    "2.45.3": [
        "Local door and lock replies, guest-mode questions, device learning and recorded camera history use stricter evidence, and garden camera placement follows the actual level.",
    ],
    "2.45.2": [
        "Follow-up replies, fault sources and camera links are checked more carefully, health summaries can stay local, and the 3D house shows activity without guessing positions.",
    ],
    "2.45.1": [
        "Small talk uses less context, memory ranking respects privacy, camera and announcement evidence is checked more precisely, and objects can span joined level garden sections.",
    ],
    "2.45.0": [
        "Identical household memories are tidied locally, uncertain matches are reviewed, and camera descriptions respect the exact requested time window.",
        "Follow-up readings stay local, Reflexes rejects wrong targets, local AI keeps eligible comparisons waiting safely, and irregular gardens build faster.",
    ],
    "2.44.9": [
        "Local AI practises more tasks, voice avoids wasted retries, private memories and camera history stay protected, and objects are easier to find in the 3D house.",
    ],
    "2.44.8": [
        "History questions keep to the requested period and recognise room temperature names without an extra retry.",
    ],
    "2.44.7": [
        "Customise individual interior walls, add decorative borders and choose colours for indoor furniture, stairs and granite floors.",
    ],
    "2.44.6": [
        "The closed 3D house has a continuous exterior, and room speech and idle speaker controls are more reliable.",
    ],
    "2.44.5": [
        "Lights converted from switches are now included in room and floor light counts without counting them twice.",
    ],
    "2.44.4": [
        "Room announcements show their delivery status, and door, window and light answers use more reliable readings.",
        "Weather advice uses configured animal readings, and air warnings remember their cooldown after a restart.",
        "The closed 3D house no longer has a gap between floors.",
    ],
    "2.44.3": [
        "Simple schedule briefings and named light commands with Undo can now be handled locally without an AI request.",
    ],
    "2.44.2": [
        "Paint the outside walls, roof and garden, and find more objects in the searchable Things catalogue.",
    ],
    "2.44.1": [
        "Mind measures predictions made before an event, and repairs only gain trust after a lasting, verified recovery.",
    ],
    "2.44.0": [
        "Local AI can test more kinds of work, and a game no longer interrupts unrelated requests from another speaker.",
    ],
    "2.43.9": [
        "Reflexes explains why requests do or do not teach a shortcut.",
        "Mind compares verified self-tests and shows why shadow learning is waiting.",
        "Camera replay shows the original detection and review separately, and simple maths can be answered locally.",
    ],
    "2.43.8": [
        "Private readings stay private, and missing observations no longer disprove a learned pattern.",
        "Camera tracking and the timeline preserve distinct observations and corrections.",
        "Local floor and window questions use more reliable evidence.",
    ],
    "2.43.7": [
        "Current room readings and comparisons support local follow-ups, and device state questions can target rooms or floors.",
        "Historical replies are held back when evidence clearly contradicts the requested device or period.",
        "Standalone joke, spelling and arithmetic requests can use fewer household tools.",
    ],
    "2.43.6": [
        "Local humidity comparisons use verified room readings.",
        "Conversation corrections and action follow-through stay with the matching request.",
        "Memory use is counted only when offered, and failed history lookups hold back uncertain replies.",
    ],
    "2.43.5": [
        "Reflexes learn verified light-off commands and save them after the correction window.",
        "Briefings check precise calendar claims, and AI usage shows replacements by job.",
        "Local answers, room-aware clarification and self-tests use more reliable evidence.",
    ],
    "2.43.4": [
        "Room navigation buttons stay responsive while the 3D house updates.",
        "Ask several exact current questions together, or follow up with another room's temperature.",
        "Background learning holds inaccurate local jobs back and counts actual substitutions; connection forecasts require majority evidence.",
        "Automation reviews check linked device changes, and decorative items can be sized and previewed before placement.",
    ],
    "2.43.3": [
        "Drawn camera spots use a more reliable answer format.",
        "Optional voice heating scenarios: say an exact phrase to set your chosen zone temperatures instead of using a timed schedule.",
    ],
    "2.43.2": [
        "Confirmed memories keep their correct lifetime and similar but different facts stay separate.",
        "More device status questions and immediate weather follow-ups are answered locally, and Voice Health shows activity evidence for no-text runs.",
        "Camera spot checks stick to the question and the drawn area, even if the first reply is empty.",
    ],
    "2.43.1": [
        "Dashboard controls stay within reach when a phone is held sideways.",
        "Settings search finds translated page names even without accents.",
        "Security clips play without a thumbnail, and expired Timeline links leave search usable.",
    ],
    "2.43.0": [
        "Precisely placed furniture can cross the joined sections of the same room when its whole footprint fits.",
        "Ask for an exact named current sensor's electrical reading in amps without asking the AI.",
        "The Clips Watched page and sensor summaries only offer playback for recordings linked to the current source.",
        "Scheduled follow-ups say when the device's condition could not be verified instead of guessing the outcome.",
        "Welcome-home AI waits for a genuine settled arrival and discards obsolete replies.",
        "Shared AI provider settings stay visible when either background routing or hybrid mode is enabled in the current form.",
    ],
    "2.42.0": [
        "Choose the measured position and length of a shorter fence panel along a verified raised garden edge.",
        "Ask for the current reading of an exact named humidity sensor without an unnecessary AI request.",
        "Tablet Screen Card snapshots follow authorised evidence links and clear old images when that evidence is no longer available.",
        "Unusual opening notices require a genuine sensor opening and distinguish missing records from proof that nothing happened.",
        "Interrupted local AI work uses the existing recovery interval to avoid overlapping inference.",
        "Setup Doctor checks the actual preferred background AI entity instead of assuming any available entity is the default.",
    ],
    "2.41.0": [
        "Add a bird bath, bird table, garden hose reel, slide, clothes airer and upright piano to the 3D house.",
        "Ask when a named appliance will finish using its verified past runs and current reports, without an extra AI request.",
        "Security snapshots and timeline clips use only recording links supplied by the current backend.",
        "Sequence watches do not count restored or assumed sensor readings as genuine events.",
        "A failed local background request is not immediately repeated as a learning comparison after cloud recovery.",
        "The two-device self-test checks the named devices and the actual meaning of their reported states.",
    ],
    "2.40.0": [
        "Reposition an existing straight garden staircase precisely without losing its handrail or identity.",
        "Ask whether a named media player is playing or what is playing using its current authorised report, without asking the AI.",
        "Retained camera playback checks the recording source before showing a clip on a tablet.",
        "Undo only restores a light when Sentient can prove its guarded action caused the reported change.",
        "Background AI trials no longer compare a provider with itself or award it independent evidence.",
        "Self-grading separates correct, wrong and unverified answers, and learns only from settled recorder evidence.",
    ],
    "2.39.0": [
        "Preview measured garden steps along an actual level transition when automatic placement cannot find room.",
        "Ask for an exact named dimmer's reported brightness without an unnecessary AI request.",
        "Ordinary voice undo protects newer device changes instead of restoring an obsolete state.",
        "Forgetting recent activity closes already-open Sentient answer cards but leaves independent live camera feeds alone.",
        "Local announcement trials must agree with the actual retained observations, not simply match each other's mistakes.",
        "Additional tests verify calendar coverage and access permissions.",
    ],
    "2.38.0": [
        "Preview the exact centre and width of an existing garden gate against its actual fence edge.",
        "Door history can use a genuine earlier Recorder reading when a contact has been quiet for a long time.",
        "Named camera spots now clearly distinguish whole-camera history from evidence of the drawn area itself.",
        "Duration watches require continuous reported evidence, and uncertain readings cannot satisfy an action condition.",
        "An identical recent historical video question can reuse a verified result when the recording bytes and provider still match.",
        "Calendar answers and briefings distinguish an empty calendar from incomplete or unavailable coverage.",
    ],
    "2.37.1": [
        "A clearer Security page and searchable Timeline.",
    ],
    "2.37.0": [
        "Set the decorative height of existing garden fences and walls without changing their footprint or old layouts.",
        "Camera alerts keep their original sensor evidence if the recording or source changes during AI analysis.",
        "Settings that grant additional device control, external access or private sharing can only be changed on the Settings page.",
        "Scheduled Foresight does not repeat an AI request after a restart or clock correction within the same day.",
        "Offline replies directly supported by retained visitor records no longer count as unsupported guesses.",
    ],
    "2.36.0": [
        "Preview precise measurements for an individual garden corner without moving existing fittings or other levels.",
        "Persistent settings changes by voice require a signed-in administrator and a separate confirmation tied to the original request.",
        "Shared camera stills expire automatically, and forgetting recent activity invalidates unfinished captures.",
        "Multi-zone doorstep checks wait until every configured zone is clear before spending on a parcel look.",
        "Failed historical lookups remain visible in reliability history after a restart.",
        "Announcement skip evidence is retained only for enabled rules and cleared when a source becomes uncertain.",
    ],
    "2.35.0": [
        "Eight new decorative garden and household objects, including a tree, parasol, storage box, compost bin, wheelbarrow, trellis arch, litter tray and dressing table.",
        "Recorded counts must match the day named in a reply, not just the right device.",
        "Paused or disconnected appliances no longer look like completed or currently working runs without evidence.",
        "Setup Doctor can recognise verified recent MQTT-only Frigate use without treating an old retained message as an outage.",
        "Identical recent written digest requests can reuse the same retained result when the evidence and provider still match.",
        "Recent sustained water-flow evidence takes priority over older leak patterns, and tied nights use the true median.",
    ],
    "2.34.0": [
        "Preview precisely resizing a joined room section from one chosen edge without moving existing fittings.",
        "Local AI learning can compare written daily digests without replacing the ordinary result.",
        "Timeline replay opens the exact selected record rather than another event at the same time.",
        "Battery answers reject assumed readings and respect private or hidden devices; missing history cannot prove an automation stayed off.",
        "Since-yesterday questions use the correct local midnight when the clocks change.",
    ],
    "2.33.0": [
        "Preview and place precisely measured joined room sections without moving existing fittings.",
        "Door questions distinguish a reported open or shut contact from a verified lock reading.",
        "Camera history refuses old results when the recording source changes during a request.",
    ],
    "2.32.0": [
        "Add joined room sections without covering existing doors or windows.",
        "Local AI can learn from related-word memory comparisons without applying stale tags to edited memories.",
        "Motion lighting adaptations learn only from observed opportunities, not missing history.",
    ],
    "2.31.0": [
        "Place decorative fences along exact diagonal raised garden edges, with previews and replay matching their drawn angle.",
        "Appliance questions distinguish fresh monitored activity, uncertain readings and verified recorded finishes.",
        "Camera evidence playback must match the original search source, or Sentient asks you to search again.",
    ],
    "2.30.0": [
        "Add a barbecue, rotary washing line, sun lounger, water butt, cat tree and office chair to the house model.",
        "Overnight reflection catches up within its quiet window after a restart, without repeating a scheduled AI request.",
        "Automatic integration reloads require newly verified recovery evidence; missing readings never count as success.",
        "Voice settings hide backup-only and diagnostic choices until their related feature is enabled, retaining saved values.",
    ],
    "2.29.0": [
        "Preview and place decorative fences beside clear raised garden edges, leaving gates and stairs unobstructed in the model.",
        "Local AI learning can compare real single-language briefings without replacing the spoken answer.",
        "Grouped camera reviews no longer attach one unrelated event’s thumbnail or clip as proof of the whole summary.",
    ],
    "2.28.0": [
        "Place measured inset garden levels and patios, with independent heights and ground finishes.",
        "Current room temperatures use one recent authorised sensor, even when other conflicting readings are hidden or unavailable.",
        "House Health refreshes current processor and memory load without repeating the full house check.",
    ],
    "2.27.0": [
        "Keep fixed camera, light and gate positions when changing garden dimensions.",
        "Late visitor summaries stay attached to the right visit, and Timeline refreshes changed evidence.",
        "AI answer caches retain the actual provider, and repair learning separates missing evidence from success.",
    ],
    "2.26.0": [
        "Join adjacent rectangular room sections again without moving fittings or furniture.",
        "Automation edit previews compare both rules against the same retained history, separating unknown evidence.",
        "Ask if heating is actually active; local AI trial counts now reflect real dispatches.",
    ],
    "2.25.0": [
        "Reflexes shows why AI-path learning checks did or did not qualify, with verified receipts separate from learned shortcuts.",
        "Ask when a named room’s motion sensor last recorded motion, without guessing who was there.",
        "Keep hidden cameras and light positions in place when reshaping a garden.",
    ],
    "2.24.0": [
        "Battery life estimates no longer inherit a different sensor’s old history; uncertain older readings stay labelled approximate.",
        "Position decorative furniture precisely within rooms and garden levels, with clear-space and shape checks.",
        "Session context uses a more compact representation without removing any instructions or remembered fields.",
    ],
    "2.23.0": [
        "Appliance completion estimates now learn only from uninterrupted observed runs and do not inherit another device’s history.",
        "Saved Frigate review evidence is invalidated when later reports remove or replace its detection.",
        "Optional local AI background work yields to active conversations, including typed and mobile Assist.",
    ],
    "2.22.0": [
        "Ask why an exact automation did not run and see its current setting, latest recorded trigger and retained trace evidence.",
        "Read exact named-room CO2 and fine-particle sensor readings locally, without guessing what the air is like.",
        "Add shoe racks, coat stands, laundry baskets, kitchen bins, metal rail fences, hedges, greenhouses and picnic tables to the 3D house.",
    ],
    "2.21.0": [
        "Automation reviews distinguish recorded triggers from retained terminal traces and flag incomplete or changed evidence.",
        "Answer exact appliance power questions locally and reuse verified matching Frigate summaries for eligible background review.",
        "Preview and place garden steps at clear height transitions, and add a trampoline and garden swing.",
    ],
    "2.20.0": [
        "Position doors and windows precisely on real wall sections, avoiding overlaps and open room joins.",
        "Setup Doctor explains which parts of your voice setup may need internet, and which devices may be at risk of another outage.",
        "Reuse compatible complete camera evidence for neutral questions about the same finished short clip.",
        "Thermostats that report a single setting in heat-cool mode now give the correct local target reading.",
    ],
    "2.19.0": [
        "Ask what a thermostat is set to and receive a verified local answer without a cloud request.",
        "Inspect the retained timeline evidence behind an unconfirmed device request; local AI memory tidying gains more independent checks.",
        "Create precise garden levels, choose which level to edit and add more decorative garden objects.",
    ],
    "2.18.0": [
        "Inspect device dependencies and compare repair checks before and after a suggested fix.",
        "See which local AI jobs have passed evidence checks, and plan battery replacements from daily readings.",
        "Split indoor rooms into joined sections to shape alcoves and recesses without moving fittings.",
    ],
    "2.17.0": [
        "Draw more detailed gardens with up to 24 corners, edit corners directly and add different ground levels safely.",
        "Room humidity questions use local readings; appliance forecasts show measured accuracy and missing evidence.",
        "See actual AI provider replacements separately from trial calls; keep snapshots and clips tied to the correct camera source.",
    ],
    "2.16.0": [
        "Settings now shows fewer controls at once, with related options grouped and search finding hidden dependent controls.",
        "Investigate device outages and shared automation references from local records; indoor temperature comparisons exclude configured outdoor areas.",
        "Review real local AI comparisons without extra AI calls, and check saved baseline temperature forecasts against later readings.",
    ],
    "2.15.0": [
        "Review incidents and nearby timeline records, shape gardens and add connected room sections with more furnishings.",
        "More battery and room-temperature questions are answered locally; rehearsals and appliance forecasts stay grounded in recorded evidence.",
        "Optional local AI fault drafts and reuse of exact Frigate review summaries can avoid unnecessary cloud requests.",
    ],
    "2.14.2": [
        "When the heating is slow to report a new temperature, Sentient gives one short reply and only speaks again if it didn't work.",
        "Comparing room temperatures no longer ends in “I can't confirm the exact temperature”, and times said in words are checked too.",
    ],
    "2.14.1": [
        "Questions about whether a named camera saw someone in the last few hours can now be answered directly from its records, without AI.",
    ],
    "2.14.0": [
        "New, off until switched on (Settings › Camera security): an alert when somebody hangs about by the car or the house for a couple of minutes, at any hour.",
    ],
    "2.13.1": [
        "In the 3D house, the story of the day also draws the way when somebody goes out by the gate.",
    ],
    "2.13.0": [
        "Pose detection has been removed: the skeletons, the body checks and their settings. Long visits still play from start to end.",
    ],
    "2.12.4": [
        "In the 3D house, somebody whose path is being drawn is no longer shown standing in a camera's view as well.",
    ],
    "2.12.1": [
        "Background AI trials run when resources allow, with a watchdog to prevent stalls. 0 means no fixed daily limit.",
    ],
    "2.12.0": [
        "Clips and pictures open in a player with a close button, and the phone's Back button closes it too.",
        "The 3D house can show a figure where your cameras see somebody outside, and marks where they were last seen.",
        "The layout editor can line up a camera while you stand outside, and handles cameras with two lenses in one picture.",
        "In the 3D house, the path of somebody coming in now ends at a door that was already open, and goes up the middle of the steps.",
        "The features list no longer calls heating and auto-off unused while they are working.",
    ],
    "2.11.4": [
        "Structured background AI is learning only; its answers are not used.",
    ],
    "2.11.3": [
        "Sentient reuses an existing Frigate review summary if its MQTT message was missed, avoiding an unnecessary AI call.",
        "Background AI keeps the usual provider while a voice satellite is active, and only starts one alternative job at a time.",
    ],
    "2.11.2": [
        "The sun, moon and clouds stay above the whole house in the 3D view.",
    ],
    "2.11.1": [
        "Compatible local background AI models can use low thinking without changing the voice agent.",
    ],
    "2.11.0": [
        "The setup doctor no longer says Frigate is offline in a house that doesn't use Frigate, and each problem it shows has a button to check again.",
    ],
    "2.10.1": [
        "AI Task routing keeps its calibration after a restart.",
    ],
    "2.10.0": [
        "The 3D house can show your blinds, curtains, shutters and garage doors as they really are, and move them for you. Add them to your windows in Edit house layout.",
        "The 3D house has 27 new things to place, from a dishwasher and a fireplace to a car and a robot mower, and new doors, steps, handrails and solar panels. Scrolling over it no longer switches lights, and clouds stay above the roof.",
    ],
    "2.8.2": [
        "On the 3D house, “Why?” gives the reason for a camera alert in plain words and is easier to read, and the buttons under More are no longer cut off at the top.",
    ],
    "2.8.1": [
        "Sentient says totals for several devices again, a short yes to “Is that you?” counts again, and asking why a room was cold also mentions heating controlled from another room.",
    ],
    "2.8.0": [
        "The 3D house: draw your garden in its real shape, with higher and lower parts and steps between them, and colour the outside walls, roof and doors. Stairs that turn show as one staircase with a half landing.",
        "The 3D house shows the sun and the moon where they really are, behind cloud when it's cloudy.",
    ],
    "2.7.2": [
        "Wall tablets show answers again by themselves after Home Assistant restarts, and asking who was at the gate, or at any other camera, shows what it recorded.",
    ],
    "2.7.1": [
        "Voice identification uses the current match and never guesses from a previous speaker.",
    ],
    "2.7.0": [
        "Teach a routine by doing it. Say \"watch this\", do it once by hand, say \"that's it\", and Sentient saves it under the name you give it.",
    ],
    "2.6.0": [
        "The 3D house tells the story of your day: what happened while you were out, with the camera clips. \"Why?\" on an alert shows what Sentient saw and why it spoke or kept quiet, and its cameras now know which gate or door they cover.",
    ],
    "2.5.0": [
        "Ask who came to the door, how long the heating was on or why the bedroom was cold, and the nearest tablet plays the clips or draws the chart while Sentient tells you.",
    ],
    "2.4.3": [
        "Camera alerts stay active when the alarm is set or cannot be checked. Sentient also checks device counts separately and reports lights it cannot read.",
    ],
    "2.4.2": [
        "Sentient now puts an automation back when you ask, and no longer says it has when nothing was changed.",
    ],
    "2.4.1": [
        "The 3D house only says somebody rang when the bell itself was pressed, not for noise near the doorbell camera, and its buttons no longer run into each other.",
    ],
    "2.4.0": [
        "Ask how often, how long or how warm, and the answer comes from the records. Figures are checked before they're spoken, automation changes can be put back, and Sentient can find out why a device keeps going offline.",
    ],
    "2.3.0": [
        "The 3D house: add a kettle, fan or speaker and tap it, choose floors and walls, see the weather outside and what is still on before you leave. Each part has its own switch in Settings.",
        "The 3D house: a light can now belong to more than one room. In Settings, Edit house layout, Things, tap the light and tick every room it lights. A light with no room can be put in the house there too, and a camera’s picture lies on the plan while you line it up.",
        "The kettle, the heating and tomorrow's weather no longer need the AI, and there are fewer rain warnings, doorstep pictures and repeated doorbell lines.",
    ],
    "2.2.0": [
        "The 3D house now works: tap the TV, replay a visit to the gate, see what each room costs, and watch the sun come in. Set which way it faces in Edit house layout.",
    ],
    "2.1.1": [
        "If the thermostat doesn't answer, Sentient says it can't see the real setting, and still turns a boost back down on time.",
        "\"Turn everything off\" leaves Sentient's own switches and your devices' settings as they were.",
        "By day, with someone home and the alarm off, the camera picture is checked before a boundary alert is sent.",
        "The timeline goes back further, and remarks no longer repeat each other or suggest something that's already on.",
    ],
    "2.1.0": [
        "In the 3D house, open windows now swing open, doors can be gates, the furniture has detail, and you choose which devices it shows.",
    ],
    "2.0.6": [
        "An oven or other appliance that's idle, or waiting for a delayed start, is no longer reported as running.",
    ],
    "2.0.5": [
        "Ask what's at a camera spot, by voice or in the Ask box, and Sentient looks through that camera.",
    ],
    "2.0.4": [
        "Camera spots and camera questions now work with cameras that only give live video, such as newer Nest models.",
    ],
    "2.0.3": [
        "Front door arrivals are no longer written down as someone going out, and quick follow-up fixes stop repeated rain, sleep and offline notes.",
        "When Sentient can't make out a follow-up twice, it says so and stops listening.",
        "Sentient's own sentences are now translated whole or not at all, with more of them in all 30 languages.",
    ],
    "2.0.2": [
        "Camera notes name someone by face only when Frigate recognised them too.",
        "Sentient can watch an alert's clip itself when Frigate's summary never comes (off by default).",
    ],
    "2.0.1": [
        "Sentient uses less processing during busy Home Assistant starts.",
    ],
    "2.0.0": [
        "Ask Assist to count openings or compare room temperatures locally.",
    ],
    "1.100.8": [
        "Find retained Frigate object events and open an exact recording on request.",
    ],
    "1.100.7": [
        "Review optional local Frigate state reports for bins, gates and objects.",
    ],
    "1.100.6": [
        "The 3D house can show optional anonymous room activity and evidence gaps.",
    ],
    "1.100.5": [
        "The Task inbox can run optional checks of device availability and electricity use.",
    ],
    "1.100.4": [
        "Compare optional house scenarios before changing heating or appliance schedules.",
    ],
    "1.100.3": [
        "Compare optional AI Task providers on verified speech tests.",
    ],
    "1.100.2": [
        "Review voice faults with optional local replay tests.",
    ],
    "1.100.1": [
        "Optional household investigations explain what the records can establish.",
    ],
    "1.100.0": [
        "What you tell Sentient about yourself can now stay yours. Switch it on in Settings → Voice → People profiles.",
    ],
    "1.99.3": [
        "On Home Assistant 2026.12, the first thing you say in a conversation is back in the voice log and the nightly checks.",
    ],
    "1.99.2": [
        "After a restart, a door that was already open no longer stops the gate being announced.",
    ],
    "1.99.1": [
        "The 3D house shows when records are missing. Settings history no longer keeps passwords.",
    ],
    "1.99.0": [
        "A wall tablet left on a door alert by a restart goes back to its usual page by itself.",
    ],
    "1.98.2": [
        "Backup hearing and speaking starts as soon as you choose the engines in Settings, without a restart.",
        "You can choose which voice the backup speaks in, under Settings → Voice backup.",
    ],
    "1.98.1": [
        "After an update, every part of Sentient's pages is now loaded together. An old saved copy of one part could leave the map of memories blank on a phone.",
    ],
    "1.98.0": [
        "Pages and wall tablets left open load themselves again after Sentient is updated, when nobody is using them.",
    ],
    "1.97.3": [
        "The overnight self-test marks more right answers as right, and its own questions no longer count as you using a memory.",
    ],
    "1.97.2": [
        "After a restart, quiet rooms no longer say they are moving, and a camera's view in the 3D house stays clear of the pictures and buttons.",
    ],
    "1.97.1": [
        "The map of memories on the Mind page now fills its card: it shows only the kinds that hold something, and every line ends at a memory.",
    ],
    "1.97.0": [
        "Say yes to the same offer five times running and Sentient asks once whether to do it from now on without asking. Switch it straight back and it asks again.",
        "A light you keep switching off at the wall now counts as a no, so Sentient can suggest leaving it off at those times.",
    ],
    "1.96.0": [
        "Camera notes now tell deliveries, passers-by and visitors apart. To recognise people from the house too, switch on “Look again when a note doesn't say who it was” in Settings: one AI look for each unclear clip.",
        "The “At the door” alert on your phone is now updated with what the camera saw.",
    ],
    "1.95.0": [
        "Your phone's morning alarm can now switch things on, such as the kettle or a light. Choose them in Settings → Quiet & rooms.",
    ],
    "1.94.1": [
        "After an update, tablets and phones now show Sentient's new pages straight away, not an old saved copy.",
        "A goodnight said early in the evening no longer keeps the house asleep until morning: it ends when people are still moving about.",
        "Restarting Home Assistant no longer looks like someone coming home, and problems you've cleared aren't sent to your phone again.",
        "On the Mind page, “About itself” now shows a new problem within a minute or two, even just after a restart.",
    ],
    "1.94.0": [
        "In the 3D house you can now arrange every piece of furniture, put your cameras in place to see what each one covers, and add garden gates and shed doors. Tap a garden to open it.",
    ],
    "1.93.6": [
        "The 3D house runs smoothly on slower tablets: it's drawn only as sharply as the screen can keep up with.",
    ],
    "1.93.5": [
        "The 3D house now keeps the garden on the ground outside, even if Home Assistant has it on a floor of its own.",
    ],
    "1.93.4": [
        "On the Mind page, cards no longer cut a dial or a line in half, and “About itself” is short again.",
    ],
    "1.93.3": [
        "The Sentient Dashboard now says what's wrong when a battery is low or a device is offline.",
    ],
    "1.93.2": [
        "Memories now reach the voice: pinned ones go with every request, and the rest are found by what you ask about, even in other words.",
        "Your corrections now count when you ask about a camera, and ones about something else no longer come along with a plain light command.",
    ],
    "1.93.1": [
        "If a thermostat misses the temperature you asked for, Sentient sends it again, and doesn't say “Done” until it has changed.",
    ],
    "1.93.0": [
        "The 3D house can now go on a dashboard you made yourself, with the same layout and the same switch in Settings.",
    ],
    "1.92.2": [
        "The Sentient page has a new look: the living orb in the middle, with your day drawn as a ring around it.",
        "“Mind” now shows administrators Sentient's memories as a map of stars. Tap a star to read it.",
        "The Sentient Dashboard has a clearer header and a “Lights” panel, where one tap switches a light.",
    ],
    "1.92.1": [
        "Ask for a skill Sentient has learned and it now runs, instead of saying it's still learning.",
    ],
    "1.92.0": [
        "See your home as a 3D model: rooms lit by their real lights, open doors, temperatures, cameras and what Sentient remembers, with the last day to look back through. Switch on “House view” in Settings.",
        "Draw your own layout in Settings → This page: drag rooms, doors, windows and stairs until it matches your home. One tap switches between the house and the dashboard.",
    ],
    "1.91.1": [
        "A thermostat that was only left switched on is no longer said to have been heating all week.",
    ],
    "1.91.0": [
        "Ask about weeks and months of life at home: “when did we last have the heating on all night?” or “how much did we use the dryer each month?”. Answers come from real records and say how far back they go.",
        "“What was different the week the bill jumped?” finds the week and compares it with the ones before: energy, how long things were on, and temperatures. Switch on “Remember life at home for years” in Settings.",
    ],
    "1.90.0": [
        "Give Sentient a goal, such as “keep us warm, but under £4 a day”. It plans the heating, checks it and turns it down in good time to stay within the limit.",
        "“Get the house ready for guests at 7” works too: the heating starts when your house needs it to, the lights come on in time, and it says if something isn't ready. Switch on “Work at goals by itself” in Settings.",
    ],
    "1.89.0": [
        "Corrections now hold: Sentient finds the right one for what you asked, and if the AI still uses a device you've ruled out, it's put straight back and the right one is used.",
        "It learns how bright you like a light and how warm you like a room at each time of day, and goes by that when you don't give a level.",
        "When it keeps getting something wrong that no setting can fix, it tries again overnight, then writes it up on the Mind page with the evidence and a suggested change.",
    ],
    "1.88.0": [
        "Sentient can now build its own skills. Ask for something it can't do yet; it works out how, tries it without touching anything and shows you on the Mind page. Say yes and it knows it for good.",
        "A learned skill is checked before every run, can never use locks, alarms, garage doors or gates, and mends itself with your yes if it goes wrong twice.",
        "Sentient now earns its freedom job by job: a good run lets it do more without asking, and one bad call makes it more careful straight away.",
    ],
    "1.87.0": [
        "Sentient can learn from the home's own history how fast each room warms and cools and what devices cost. Switch on “Learn how the house behaves” in Settings; the Mind page then shows it.",
        "Ask “what if I turn the heating off now?” or “how long to get to 21?” and it works out an answer from your own rooms, or says why it can't yet.",
    ],
    "1.86.0": [
        "If the internet goes down, Sentient notices and does simple commands at home straight away instead of waiting for the AI (Settings → Voice backup).",
        "Conversations follow you: say “turn it off again” in another room and Sentient knows what you mean. Touching a wall tablet now also shows someone's there.",
        "Sentient reads the room: softer answers at night, shorter ones when something is playing or you're in a hurry (Settings → Voice).",
    ],
    "1.83.0": [
        "Ask what's used most, how long something was on, or how this week compares with last, and it answers from the home's own history.",
        "It now thinks in the background when the house is quiet: it suggests a change when people keep undoing something, and tries a new automation against past weeks before offering it.",
        "It can repair its own problems (Settings → Mind): a failed integration, or an automation pointing at a renamed device. It asks first.",
    ],
    "1.82.0": [
        "The Sentient Dashboard now has a proper phone layout: the orb first, full-size tiles below it, and every panel readable without zooming.",
        "Settings now saves only what you changed, so a page left open can't undo a change made elsewhere, and search opens the exact setting.",
    ],
    "1.81.0": [
        "“Volume 3” now means 30%: Sentient sets the speaker you're talking to straight away, and “a bit louder” works too.",
        "Sentient checks its answer before speaking, and tries once more if it said something was done that wasn't or hadn't looked up what happened (Settings → Voice).",
        "Devices labelled “Sentient: ask first” that nobody asked for are put straight back if the AI changes them.",
    ],
    "1.80.9": [
        "You can now choose how long tablet snapshot pop-ups stay on screen. The default is 15 seconds.",
    ],
    "1.80.8": [
        "Live camera views can take priority over snapshot pop-ups on selected tablets.",
    ],
    "1.80.7": [
        "When you say yes to Sentient's offer to turn the heating up, a garbled word in between no longer stops it, and a thermostat that is switched off is now said to be off straight away.",
    ],
    "1.80.6": [
        "Reflexes now learn from what the AI actually switched off, whatever words you used, and keep what they learned after a restart.",
        "Telling Sentient you've done a maintenance job, such as descaling the kettle, now starts its count again, even when it's ticked off your to-do list.",
    ],
    "1.80.5": [
        "Camera history questions now read the camera you named even when the AI first reaches for another camera with a similar name, so you get a real answer instead of “I couldn't verify”.",
    ],
    "1.80.4": [
        "When you name a camera and the answer is unsure which one you meant, Sentient now goes by the camera you named, so camera history questions are answered more reliably.",
    ],
    "1.80.3": [
        "Camera recordings are now also checked when a camera is named by its short name, such as “frontdoor”, so these questions get a real answer.",
    ],
    "1.80.2": [
        "Asking whether anyone was seen on a camera by its own name, like “the front door camera”, now gets an answer from that camera's recordings instead of “I couldn't verify”.",
    ],
    "1.80.1": [
        "Sentient no longer uses one Frigate summary for two separate visits.",
        "If a reload cannot finish, Sentient no longer stops the Task inbox early.",
        "Ordinary tablet notices no longer push active alerts out of view.",
    ],
    "1.80.0": [
        "Mornings can follow your phone's alarm (Settings → Quiet & rooms): the heating is warm by it, a morning without one is a lie-in, and the dashboard shows the next morning alarm.",
    ],
    "1.79.0": [
        "New in Settings: Air coach, a word when a room you're in has been stuffy or dusty for ten minutes. The dashboard's Thermal page then shows each room's carbon dioxide. Off until you switch it on.",
    ],
    "1.78.0": [
        "The Mind page now shows every feature with a badge (working, quiet, new, a problem or off), with how much it was used and how many AI jobs it made this week. The dashboard's Core Vitals has a Features ring.",
    ],
    "1.77.2": [
        "Undo in Settings now leaves newer changes in place.",
    ],
    "1.77.1": [
        "Sentient checks the evidence before speaking about recorded clips or system health, and asks a real question when you ask for one.",
    ],
    "1.77.0": [
        "Settings now keeps every change, from the Settings page, by voice, the wizard or a restored backup, with what it was before. Settings → Recent changes puts any of them back with one tap.",
    ],
    "1.76.4": [
        "Sentient now says when the house heating is already enabled.",
    ],
    "1.76.3": [
        "Timed switch commands now check the exact device before asking for confirmation.",
    ],
    "1.76.2": [
        "Reflexes: learn from verified English switch-off requests without acting. Switching Reflexes off or restarting clears this run's learning.",
    ],
    "1.76.1": [
        "The voice's instructions now start the same way every turn, so the AI can reuse them and reply a little sooner.",
        "Everyday questions, like how animals keep warm in winter, are now answered straight away instead of after a web search.",
    ],
    "1.76.0": [
        "More commands are now done instantly with no AI: a light's brightness, the heating temperature, and several devices at once (\"turn off the kitchen light and the landing light\").",
    ],
    "1.75.0": [
        "Sentient now times every speaker run, from when you stop talking to when the reply starts, and notices a speaker that keeps hearing nothing. See it on the Mind page, the dashboard's Voice Nodes and House health.",
    ],
    "1.74.0": [
        "When a speaker only catches part of what you said, Sentient asks you to say it again instead of answering it with the AI and keeping the microphone on.",
    ],
    "1.73.1": [
        "Sentient no longer thinks nobody's up yet once someone has got up, and a late morning isn't announced in the evening as something it learned.",
    ],
    "1.73.0": [
        "The tablets and dashboards do less work: Sentient's Mind sensor is less than half the size and only updates when something has changed.",
    ],
    "1.72.0": [
        "Voice answers now carry only the tools they can use, so a plain command or a chat question gives the AI about half as much to read and the reply comes sooner.",
    ],
    "1.71.0": [
        "When Frigate writes the door camera's summaries, someone walking up to the front door is now described from Frigate's summary, with no second AI look.",
    ],
    "1.70.0": [
        "You can now ask Sentient to turn its own settings on or off, such as \"turn off the camera pop-ups\". It reads the change back first.",
    ],
    "1.69.0": [
        "When the doorbell rings or a camera sees someone, the tablets can now show a pop-up with the picture.",
    ],
    "1.68.0": [
        "Simple commands such as \"turn off the kitchen light\" are now done straight away, with no AI call.",
    ],
    "1.67.1": [
        "The nightly self-test no longer marks right answers as wrong, such as \"seventeen and a half degrees\".",
        "Checking cameras now reads Frigate's own summary for every chosen camera, with no AI look.",
        "Sentient asks about the same device at most once a fortnight.",
    ],
    "1.67.0": [
        "When a device hasn't done what you asked, the voice now says so instead of \"Done\", and tells you once it catches up.",
        "Saying yes to one of Sentient's own questions now counts as your answer, instead of \"There is no prepared action to confirm\".",
        "A voice request that didn't work sends one phone notification instead of two.",
    ],
    "1.66.0": [
        "A backup AI, such as a local Ollama model, can take over background jobs when your usual AI stops answering.",
    ],
    "1.65.0": [
        "Before Sentient says a device is on, off, open or closed, it checks the house and puts the sentence right if it's out of date.",
    ],
    "1.64.0": [
        "A new Camera summaries sensor shows the newest summary from each camera, ready for dashboards and automations.",
    ],
    "1.63.0": [
        "Setting up now asks only for a name; the wizard can then fill in everything it finds with one tap.",
        "Settings has 51 fewer switches: features that only make answers more accurate are always on, and related options follow their main switch.",
    ],
    "1.62.10": [
        "Setup Doctor distinguishes untested AI tasks from unavailable ones.",
    ],
    "1.62.9": [
        "Camera answers use the requested area, time and recorded evidence.",
    ],
    "1.62.8": [
        "Front door history can use your selected person sensors, and exact camera names take priority over duplicate aliases.",
    ],
    "1.62.7": [
        "When you ask who was seen yesterday, Sentient checks that calendar day.",
    ],
    "1.62.6": [
        "Live camera checks now use the view you asked for.",
        "Device commands cope better with missing names.",
    ],
    "1.62.5": [
        "More dashboard labels appear in the house language.",
        "Doorbell announcements keep to the chosen speech language.",
    ],
    "1.62.4": [
        "When a camera can't see what you asked about, Sentient says so instead of saying the snapshot gave no usable answer.",
    ],
    "1.62.3": [
        "Dashboard text stays in proportion when the Mac Companion app goes fullscreen.",
    ],
    "1.62.2": [
        "The Thermal dashboard averages current thermostat readings and only the room sensors you select.",
    ],
    "1.62.1": [
        "Setting a temperature while the heating is off no longer sounds like a failure, and visitor-log and briefing answers are more accurate.",
    ],
    "1.62.0": [
        "Compare heating history, follow sequences, preview announcement rules, and investigate problems before making changes.",
    ],
    "1.61.0": [
        "Music, ringing your phone and undo only say they worked when they did.",
        "Camera answers read naturally, say what time they cover, and can say what someone was wearing.",
        "Heating offers use the room you're in, and the heating plan includes the drop to the night temperature.",
        "The morning briefing leaves out overnight notes that are no longer true, and memories carry the right date.",
        "Lists say added or removed, times are said as people say them, and the speaker test skips offline speakers.",
    ],
    "1.60.5": [
        "Battery questions still work when Home Assistant has no readable device name.",
    ],
    "1.60.4": [
        "Live camera checks and camera history still work when a camera has no display name.",
    ],
    "1.60.3": [
        "Questions about people detected yesterday use the full local day.",
    ],
    "1.60.2": [
        "When you ask to check a marked spot now, Sentient uses a fresh image, not camera history.",
    ],
    "1.60.1": [
        "Camera history replies now stick to recorded evidence, and heating follow-ups keep the selected device.",
    ],
    "1.60.0": [
        "New setting: let your voice speakers answer door, camera and room heating history questions. Off by default.",
        "Sentient no longer offers to switch on something that is already on.",
    ],
    "1.59.7": [
        "The room self-check uses readings during the question and marks missing room evidence as not verified.",
        "An empty voice session note no longer interrupts a command; usual device checks and confirmations still apply.",
    ],
    "1.59.6": [
        "If device choices cannot be checked, guarded voice control asks you to repeat the full request with the device name.",
    ],
    "1.59.5": [
        "Camera self-tests now separate unverified replies from confirmed failures and passes.",
    ],
    "1.59.4": [
        "For a mistyped Polish light command, Sentient can report the light state from Home Assistant without claiming the whole request succeeded.",
    ],
    "1.59.3": [
        "Door, camera and heating history lookups require a signed-in Home Assistant account. A speaker on its own is not enough.",
    ],
    "1.59.1": [
        "History questions now work from your voice speakers, and a cold-room question without a named room says what it can check instead of guessing.",
    ],
    "1.59.0": [
        "Door history now distinguishes quiet records from missing evidence.",
    ],
    "1.58.0": [
        "With room heating history enabled, signed-in English Assist can describe recorded temperatures and thermostat reports for one named room.",
    ],
    "1.57.0": [
        "An optional setting lets proactive remarks combine related changes from the same device without mixing unrelated news.",
    ],
    "1.56.0": [
        "Very chatty is an optional preset for up to 12 proactive noticing remarks per hour.",
    ],
    "1.55.0": [
        "Administrators can review local timing examples for both directions of a configured route.",
    ],
    "1.54.0": [
        "Signed-in administrators can ask English Assist about a configured entry using existing contact and camera records.",
    ],
    "1.53.0": [
        "With Unified household evidence lookup enabled, signed-in English Assist can summarise what was recorded at one named door or camera.",
    ],
    "1.52.0": [
        "With Instant answers on, signed-in Assist can tell you when one named door last opened and how many openings Recorder shows today.",
    ],
    "1.51.0": [
        "The House tab can keep the results of your requested heating energy comparisons in a private task inbox.",
    ],
    "1.50.0": [
        "The dashboard's pop-ups now have richer layouts for Security, Climate, Lights, Devices, Outside and Sentient, and scroll smoothly by touch.",
    ],
    "1.49.0": [
        "If you enable rule outcomes, Mind shows what Home Assistant reported after a light or switch rule ran.",
    ],
    "1.48.0": [
        "Camera replies tell you when an image is old or unavailable. Signed-in Assist can optionally find a retained clip record by camera and day.",
    ],
    "1.47.0": [
        "With local light and door requests enabled, you can ask in English to switch off a light and check a door in one turn. Sentient tells you when the door sensor has no recent report.",
    ],
    "1.46.0": [
        "The doorbell and a single doorstep sensor now share visit checks, so the same parcel can be checked fewer times.",
    ],
    "1.45.0": [
        "You can ask Sentient to leave a room out of a non-urgent announcement.",
    ],
    "1.44.5": [
        "The voice setting for media players is easier to find.",
    ],
    "1.44.4": [
        "Household questions no longer mark a correct time wrong when it is said like quarter past twelve.",
        "The memory check-up now shows memories that disagree about when something happens, and the same fact said twice.",
        "The learning score now counts only what the household does, so it can rise as Sentient learns instead of sitting at 99%.",
    ],
    "1.44.3": [
        "The dashboard can recover its animation after repeated graphics interruptions.",
    ],
    "1.44.2": [
        "Sentient now notices water that goes missing quietly — a slow leak, a toilet that will not stop, a tap that drips — by watching the quiet hours of the night, night after night.",
    ],
    "1.44.1": [
        "The House health bell hides problems for that device. You can undo it in Settings.",
        "New visit captions and empty messages on the Mind tab follow the house language.",
    ],
    "1.44.0": [
        "Sentient now watches the water, gas and heat meters: it says what the house used today, and warns you when the water looks like a leak or a burst pipe.",
    ],
    "1.43.3": [
        "With quiet confirmations on, clear track skips on Assist speakers run without the AI and stay silent when accepted.",
    ],
    "1.43.2": [
        "Sentient can now say a track skip was sent even if it can't verify playback.",
    ],
    "1.43.1": [
        "Saying \u201cYes, check for me please\u201d after the voice offers to look at a camera now gets the camera check, instead of a failed lookup.",
    ],
    "1.43.0": [
        "The Timeline shows the evidence behind driveway checks and speaker announcements. Frigate labels can stay with the object that was actually tracked.",
    ],
    "1.42.2": [
        "Confirmed track skips no longer interrupt your music with a warning. The Mac Companion app fixes extra spacing on the Core and Mind pages in large windows.",
        "Asking when an appliance finished is answered straight from Sentient's record, a voice schedule is read back in plain words (“At 07:00 tomorrow, I'll set the heating to 19 degrees”), and reloading Sentient no longer reports its own voice agent as unavailable.",
    ],
    "1.42.1": [
        "\"Anyone upstairs?\", \"is the room warming?\", music, holiday mode and \"ready for tonight\" now work when Sentient only offers the AI the tools that fit the request.",
        "Setting the heating for later by voice asks \"Shall I set that up?\" again, and appliances say when they finished as a time today or yesterday.",
    ],
    "1.42.0": [
        "House health has an optional score out of 100 that explains every point it takes off and how to fix it (Settings, off by default).",
    ],
    "1.41.0": [
        "Ask \"anyone upstairs?\" or \"is the house empty?\": Sentient answers by floor from your presence sensors (Settings, off by default).",
    ],
    "1.40.1": [
        "The AI meter shows who answered this week: Sentient's own rules, your main agent or the backup, and the usual or stronger AI.",
    ],
    "1.40.0": [
        "Mark a device \"ask first\" with a Home Assistant label and Sentient always checks before changing it (Settings, off by default).",
    ],
    "1.39.0": [
        "Ask whether a room is warming up: Sentient answers from the thermostat's last hour (Settings, off by default).",
    ],
    "1.38.2": [
        "Ask why a light changed and Sentient can now say what became of your recent request to it.",
    ],
    "1.38.1": [
        "Watches and plans that act now say only what each device shows, step by step.",
    ],
    "1.38.0": [
        "Skipping the usual is now only suggested if the AI stayed quiet about nearly all of it, and switches back by itself if it starts missing things.",
    ],
    "1.37.1": [
        "Urgent messages sent while Sentient starts, reloads or saves its settings are no longer lost.",
    ],
    "1.37.0": [
        "If you keep putting back what the house did by itself, Sentient suggests it says or asks first.",
    ],
    "1.36.1": [
        "If the AI stops answering, a Repair notice says so and clears itself.",
    ],
    "1.36.0": [
        "Instant answers now cover bins, lists, appliances and what Sentient is watching.",
    ],
    "1.35.27": [
        "A watch that can't read its sensor now says it couldn't check.",
        "Hush now also holds messages already waiting for a speaker.",
    ],
    "1.35.26": [
        "Camera checks of a drawn spot only ever send what's inside it.",
        "If the drive can't be checked, Sentient says so instead of guessing.",
    ],
    "1.35.25": [
        "Changing a heater's temperature by hand no longer switches it on.",
        "Scheduling a thermostat temperature by voice works again.",
    ],
    "1.35.24": [
        "Dashboard pages and dials display correctly in the Mac app.",
    ],
    "1.35.23": [
        "Dashboard labels fit better in the Mac app.",
    ],
    "1.35.22": [
        "You can ask about calendar events from earlier today.",
        "Parked cars no longer block driveway checks.",
        "Dashboard text keeps its size in the Home Assistant Mac app.",
    ],
    "1.35.21": [
        "More dashboard labels now appear in your language.",
        "The dashboard is sharper in Safari and the Home Assistant Mac app.",
    ],
    "1.35.20": [
        "Speakers that don't answer, such as a tablet with its screen off, are now given up on sooner, so announcements aren't held up.",
        "When a reminder or alarm can't be set, the voice now says so instead of claiming it was done.",
    ],
    "1.35.19": [
        "The Marketplace can now show how many times Sentient has been downloaded.",
    ],
    "1.35.18": [
        "Releases now include a zip file, so the Marketplace can count downloads.",
    ],
    "1.35.17": [
        "You can shush any announcement by voice, such as the gate or the doorbell.",
        "The gate announcement is skipped only when the back door has just been opened, not while it stands open.",
    ],
    "1.35.16": [
        "The dashboard translates alarm states, heating modes and weather conditions.",
    ],
    "1.35.15": [
        "Polish light-off replies use verified results, and written sensor alerts follow the house language.",
    ],
    "1.35.14": [
        "Guarded voice control recognises more Polish phrases for the next and previous song.",
    ],
    "1.35.13": [
        "Overlapping announcements keep their own written text.",
    ],
    "1.35.12": [
        "The daily Briefing's Timeline entry and phone notification now follow Home Assistant's language, even when the voice speaks English.",
    ],
    "1.35.11": [
        "House health alerts now translate the reason a device is offline.",
    ],
    "1.35.10": [
        "Guarded voice control can run a script or automation you name and reply faster. Turn it on in Voice settings.",
    ],
    "1.35.9": [
        "Pausing, resuming and stopping music can reply faster and stay quiet when spoken confirmations are skipped.",
    ],
    "1.35.8": [
        "Brightness, colour and next or previous track commands can reply faster and stay quiet when spoken confirmations are skipped.",
    ],
    "1.35.7": [
        "The dashboard shows translated Stream messages and new Mind thoughts in the house language.",
    ],
    "1.35.6": [
        "Assist speakers can stay quiet after verified light on/off and switch-off commands.",
    ],
    "1.35.5": [
        "If the voice assistant stops replying after a confirmed light or switch command, Sentient gives a short confirmation.",
    ],
    "1.35.4": [
        "With guarded voice control, replies can be faster when you turn a light on or off or turn a switch off.",
    ],
    "1.35.3": [
        "Move music to a named Music Assistant sync group and keep your place.",
    ],
    "1.35.1": [
        "Guarded voice control now checks whether a light changed after an error and keeps technical details out of the reply.",
    ],
    "1.35.0": [
        "Move playing music to another Music Assistant speaker or add a compatible speaker. Turn it on in Voice settings.",
    ],
    "1.34.6": [
        "Guarded voice control now supports the light effects your devices report.",
    ],
    "1.34.5": [
        "Voice replies now report unfinished steps and ignore unrelated device changes.",
    ],
    "1.34.4": [
        "A list of commands in one sentence is now finished if the AI stops part-way, instead of saying it is done too early.",
    ],
    "1.34.3": [
        "A command no longer keeps failing when an earlier reply in the conversation was empty.",
    ],
    "1.34.2": [
        "Several voice commands in one sentence now run one at a time, in the order you say them.",
        "Camera checks and questions about cars now know the household's saved cars.",
        "If the AI fails after a device was switched, the reply now names what was done instead of saying it can't confirm.",
    ],
    "1.34.1": [
        "Camera checks give more detail and fetch a fresh image when you ask what is there now.",
        "Sentient can describe saved camera events and report the battery types recorded for devices.",
        "Temperature settings use the selected unit in Home Assistant and on the Sentient page.",
    ],
    "1.34.0": [
        "Temperatures can now be shown and set in Fahrenheit (Settings › Animals › Temperature unit), following Home Assistant by default.",
    ],
    "1.33.2": [
        "House health now forgets a removed device, so its old \"dropped offline\" warning clears.",
    ],
    "1.33.1": [
        "Telegram questions can now be limited to when a chosen person is out.",
    ],
    "1.33.0": [
        "Sentient can now ask its questions on Telegram, with Yes and No buttons.",
    ],
    "1.32.12": [
        "The dashboard has new side panels and pages for climate, weather, the mind and cameras.",
        "Tap to talk on the dashboard can run your own script, and layout editing moved to Settings.",
    ],
    "1.32.11": [
        "Play clip now works on iPhones.",
        "Dashboard tiles can now be renamed, reordered, hidden or added.",
    ],
    "1.32.10": [
        "Clip watching checks that a recording matches the person detection.",
    ],
    "1.32.9": [
        "The evening look-ahead skips AI work during quiet hours.",
    ],
    "1.32.8": [
        "House health detects unavailable entry contacts sooner.",
    ],
    "1.32.7": [
        "Incident stages use evidence from the relevant incident.",
    ],
    "1.32.6": [
        "Speaker-aware memories stay separate during recall.",
    ],
    "1.32.5": [
        "The AI meter shows how many requests have unknown costs.",
    ],
    "1.32.4": [
        "Voice replies send less repeated guidance to the AI.",
    ],
    "1.32.3": [
        "Current lists and repeating reminders work more reliably.",
    ],
    "1.32.2": [
        "More of Sentient now follows your Home Assistant language: the dashboard's group editor, the screen and light-show cards, the set-up wizard, and many spoken replies, timeline lines and Settings messages.",
    ],
    "1.32.1": [
        "Voice assistants that use their own tools, such as Home Generative Agent, no longer have a finished action reported as \"I couldn't confirm that an action was completed\".",
        "The Sentient Dashboard now follows your Home Assistant language, and an alarm without its own message is spoken and sent in that language too.",
    ],
    "1.32.0": [
        "New and optional: tidy checks. Cameras notice when a room needs a tidy (when it goes quiet, at set times, or when you ask \"is the house tidy?\") and can say so, with a reminder or two. Switch it on in Settings › Cameras.",
        "The Sentient Dashboard now has an upright layout for screens that are taller than they are wide.",
    ],
    "1.31.9": [
        "The Sentient page's top bar now stays clear of a phone's status bar and notch, so the menu can always be opened in the Home Assistant app.",
    ],
    "1.31.8": [
        "Recent retries of held announcements now appear in the timeline.",
        "Watches report when an action fails without claiming it worked.",
        "Ask what the house stayed quiet about to hear the decisions recorded in the timeline.",
    ],
    "1.31.7": [
        "Someone going out is no longer announced as \"someone at the front door\": a camera sighting now waits ten seconds to see whether the door opens, while a doorbell press is still said at once.",
        "New repeating reminders now repeat every minute for up to ten minutes by default, instead of every 15 seconds for 15 minutes. A habit remark waits 90 seconds after anything else that was said, and asking to play a game now starts it and keeps the conversation open.",
        "Guessed memories now fade after 60 days unless you pin or edit them, and the memory check-up also catches two rules that pull opposite ways in different words. A tablet that keeps resetting its own screen is learned from once, not every time, and test messages are no longer suggested for the briefing.",
    ],
    "1.31.6": [
        "The Sentient Dashboard now counts every camera in the house, not just the first few. How many cameras show a live picture at the same time is yours to choose (Settings › Sentient Dashboard).",
    ],
    "1.31.5": [
        "Watches and reminders made by voice are more reliable: a watch that says \"turn it off\" no longer needs the full service name, and a repeating reminder with no start time now begins after its first interval. A list with nothing in it yet is no longer reported as switched off, and Settings groups with no on/off switch show how many pages they hold instead of \"0 ON\".",
    ],
    "1.31.4": [
        "Saying yes to confirm a Telegram message or voice note you asked the voice to send now works. Before, it answered that there was no prepared action to confirm. Telegram messages are also sent the way Home Assistant now asks, which clears its \"target is being removed\" repair.",
    ],
    "1.31.3": [
        "With streamed replies, a reply Sentient shortens after it has started being spoken (an offer taken out) is no longer said a second time; only sentences that haven't been heard yet are added.",
        "Asking a heater for a temperature by voice switches it on first if it's off, and \"yeah, stick the heating up\" now counts as a yes to the heating offer.",
        "Announcements and questions to a speaker that never answers give up after a minute and show on the timeline; the voice's nightly self-test no longer trips over a tool it was calling wrongly, and changes made just before a restart are no longer lost.",
        "A short follow-up after a quick answer, such as \"And the kitchen?\" after asking a room's temperature, now keeps the subject instead of asking which device you mean, and asking Sentient to send someone a Telegram message now confirms it was sent. An urgent announcement that a speaker never plays still goes to your phones and Telegram.",
    ],
    "1.31.2": [
        "Saying \"yes\" to the voice's question no longer gets \"Please make a fresh request\" when your short yes isn't recognised by voice recognition. Only a different recognised voice is treated as someone else.",
    ],
    "1.31.1": [
        "Settings for personal assistance, Telegram, repeating reminders and the Sentient Dashboard are translated into every language, and What's new covers every release since 1.24.7.",
    ],
    "1.31.0": [
        "Spoken reminders asked for by voice repeat until you answer: every 15 seconds for up to 15 minutes by default (Settings › Memory & learning). Say \"just once\" for a single announcement, or \"yes, I know\" or \"stop reminding me\" to stop it.",
        "Automations can repeat reminders too: sentient.remind has repeat, repeat_seconds and duration_seconds, and sentient.dismiss_reminders stops them.",
    ],
    "1.30.2": [
        "Ground Control has its own minimum score for speaker-aware memories, set apart from \"Who is speaking?\".",
    ],
    "1.30.1": [
        "Ground Control's minimum match score can be changed (0.70 by default), and \"Who is speaking?\" can use the voice that said the wake word as a possible match.",
    ],
    "1.30.0": [
        "Telegram messages and voice notes (Settings › Personal assistance, off by default): \"Send Emma a Telegram message saying I'm on my way\" is read back and sent after a yes. Reminders and alerts can go to a Telegram chat too. This replaces WhatsApp from 1.29.0.",
        "A blueprint lets you chat with Sentient in a private Telegram chat.",
    ],
    "1.28.2": [
        "Location reminders work for arriving at or leaving any zone and don't expire. Android phones can ring through a short clock timer, with an optional louder alarm volume.",
        "Administrators can let other apps read shared household memories (off by default), and the number of personal memories per account can be set.",
    ],
    "1.28.1": [
        "\"Is it on?\" with nothing to go on now gets a plain \"which one?\" instead of a tool error.",
    ],
    "1.28.0": [
        "Personal assistance, all off by default: find or ring your own phone, one-off reminders for arriving at or leaving a place, a leave-now reminder for calendar appointments, Ground Control speaker matching from Kiosk Satellites, a private memory store other apps can use, and checking and editing automations after a yes.",
    ],
    "1.27.0": [
        "Sentient Dashboard (off by default): a separate sidebar page with the 3D core and the Thermal, Vision, Weather and Mind views, built from your own settings and devices. Administrators can choose the groups in the Lights and Devices drawers.",
    ],
    "1.26.3": [
        "AI providers that need every field filled in, such as MiniMax, now work for background jobs, and structured answers ask for JSON only.",
    ],
    "1.26.2": [
        "The calendar clashes tool no longer breaks conversations with AI providers that check strictly.",
    ],
    "1.26.1": [
        "Books, recipes and manuals can be Word (.doc) and RTF files.",
    ],
    "1.26.0": [
        "Books, recipes and manuals are found in subfolders too, and DRM-free MOBI ebooks can be read aloud.",
    ],
    "1.25.7": [
        "New in Voice › Language: \"Use only the selected language for announcements\". Wording in another language is translated or kept on the timeline, and critical alerts are spoken straight away with a built-in warning.",
        "Custom announcements that go through quiet hours are translated too.",
    ],
    "1.25.6": [
        "An empty reply from the AI now counts as a failed answer: questions go to the backup, and a command gets a spoken error instead of silence.",
    ],
    "1.25.5": [
        "Fixes: grid import from both Energy dashboard formats, opening the to-do list you name, \"in five minutes\" and \"at midnight\" scheduling, and one-off heating times kept while the heating schedule is off.",
    ],
    "1.25.4": [
        "Saying no to an offer no longer holds back your own set offers (a brew, the heating) for long: they come back within a day.",
    ],
    "1.25.3": [
        "Improved device schedules, to-do lists, and spoken weather and numbers.",
    ],
    "1.25.2": [
        "Camera questions find the right camera or ask which one, and say when they can't check. Announcements to several speakers play together.",
    ],
    "1.25.1": [
        "Energy: grid import and whole-house use are reported separately, and the cost uses the grid meter.",
    ],
    "1.25.0": [
        "Energy now covers the whole house from the grid meter, and appliances can be found by names in your own language (Settings › Appliances › Extra appliance names).",
    ],
    "1.24.7": [
        "Fixes: the voice backup on older Home Assistant versions, safety sensors already going off at start-up are announced, and privacy deletions are saved before they're confirmed.",
    ],
    "1.24.6": [
        "Voice replies handle misheard camera names, calendar dates and action confirmations more reliably.",
    ],
    "1.24.5": [
        "Calendar searches respect their limits and report the end of the search window.",
        "The nightly self-test keeps its results separate from household usage.",
        "Voice replies check action claims before speaking. Offers need a pending confirmation.",
        "The Mind page loads voice diagnostics separately. Recent speaker delivery details survive a restart.",
        "Voice replies keep confirmed actions and can offer reminders and watches for approval. The Mind sensor includes compact diagnostics again.",
    ],
    "1.24.1": [
        "Cameras named after their stream (\"MainStream\", \"HD Stream\") show on the Security tab again when they're the only camera their device offers.",
    ],
    "1.24.0": [
        "The rest of the page follows your language: the Overview, Mind and Security tabs, with device states and times in your language and a 24-hour clock.",
        "What's new is translated from 1.19.0 onwards.",
        "Polish wording fixes from a native speaker.",
    ],
    "1.23.0": [
        "Numbers are said as words in other languages. Before the voice reads a reply or announcement, \"4,4°\", \"14:30\", \"40%\" and \"5-10\" are written out in that language (\"cztery przecinek cztery stopnia\"), with the right form after them in Polish, Czech, Russian and Ukrainian, so voices such as Piper no longer read out commas, colons and dashes. The AI is also asked to write numbers as words. New switch in Settings, Voice: \"Say numbers as words\", on by default. English, Chinese, Japanese and Korean are left as they are.",
        "The \"For Alexa\" agent chosen in an Assist pipeline now answers as the main agent does, instead of giving up after a few seconds with \"That's taking a little while\". Its own replies are in your language too.",
    ],
    "1.22.0": [
        "Fourteen more languages: Simplified and Traditional Chinese, Japanese, Korean, Russian, Ukrainian, Arabic, Hebrew, Hindi, Bengali, Indonesian, Vietnamese, Thai and Brazilian Portuguese. That's 31 in all.",
        "Spoken safety alerts now have proper wording in every language (\"Обнаружен дым: kitchen!\"), where before only Finnish and French did and the rest could mix in English words.",
        "Chinese and Japanese sentences end with 。 rather than an English full stop, and the Greek and Hebrew word for an alarm is fixed.",
    ],
    "1.21.0": [
        "Eight more languages: Swedish, Danish, Norwegian, Finnish, Czech, Romanian, Greek and Turkish. The page, cards, Settings and Sentient's own sentences (timeline, House health, the Mind tab, notifications, voice replies and spoken alerts) follow your Home Assistant language, with no AI used.",
        "Spoken safety alerts always use their own fixed wording (\"Smoke detected: kitchen!\") before any general sentence, in every language.",
    ],
    "1.20.0": [
        "What Sentient writes and says itself now follows your language too. Its fixed sentences (timeline entries, House health, the Mind tab, phone notifications, voice replies and spoken alerts) are translated into Polish, German, Dutch, Italian, Portuguese, Spanish, French and Hungarian from a built-in list, with no AI and no extra cost.",
        "Words the AI writes for Sentient (thoughts, the digest, briefings, welcome-home lines, camera descriptions) are written in your language: Home Assistant's language for reading, and the voice's language for anything said out loud.",
        "New in Settings, Voice: \"Sentient's own words in the house's language\", on by default. Turn it off to keep Sentient's own words in English. Nothing stored is changed either way.",
        "Names of people, rooms and devices stay as they are, and a sentence that isn't in the list stays in English.",
    ],
    "1.19.0": [
        "The Sentient page and cards follow your Home Assistant language: tabs, headings, buttons, editors and messages are translated into Polish, German, Dutch, Italian, Portuguese, Spanish, French and Hungarian. Dates and times use your language too. English stays as it was.",
        "The Settings forms, options, services and entity names are now fully translated into the same languages. Polish, German, Dutch, Italian and Portuguese are new, and the gaps in Spanish, French and Hungarian are filled.",
        "What Sentient writes itself (timeline entries, briefings, house health) is still in English for now; that comes next.",
    ],
    "1.18.1": [
        "\"Which room is my phone in?\" is answered from the room trackers again. The voice was going by the device list and the house context, which don't include trackers set up in Sentient, and said the phone wasn't showing.",
        "The nightly self-test no longer marks \"there's no smart lock I can use\" as a wrong answer.",
        "Camera watches work out what to look for from the request (\"watch for any more cars\" looks for a car), and a sensor named by mistake is swapped for the camera in the same area, instead of the voice retrying.",
        "Ready for Home Assistant 2027.5: the instant answers pass the turn's context when they join a conversation.",
    ],
    "1.18.0": [
        "Watches and reminders can act (Memory & learning): \"if the back door's open for ten minutes, turn the hall light off and tell me\", \"when the washing finishes, put the hallway light on\", \"at 11, if the back door's still open, tell me\". Read back first, set up only after a yes on the next turn, and each device is checked afterwards.",
        "Memory that understands time: \"for now\", \"at the moment\" and one-off things (\"I turned the heating on\") end by themselves, an old unconfirmed fact is checked once, and each day gets a short story (from the same overnight AI call) for \"what did we do last Saturday?\".",
        "Know who's where: voice recognition, phone room trackers and movement put together into one best guess per person at home, with how sure it is.",
        "Plans for big requests: \"get the house ready for film night\" is read back as a short plan, done after a yes, and each step checked.",
        "Grade its own answers: each night, what the voice said about doors, lights, switches and locks is checked against what the house recorded, and mistakes become lessons. No AI.",
        "All five are off until switched on in Settings → Memory & learning.",
        "Fixed for everyone: a habit named by its day (\"the bins go out on Thursday nights\") was given an end date and dropped after that Friday. It's kept now.",
    ],
    "1.17.2": [
        "\"Lock the front door\" in a house without a smart lock now gets the same plain answer every time, with no AI: \"There's no smart lock I can use, so that one needs doing by hand — the Front door is shut.\" It no longer says the house has no locks. (Part of Instant answers.)",
    ],
    "1.17.1": [
        "Situations now have a beginning and an end: someone arriving home, the heating struggling to reach its target (calling for heat an hour and hardly warming), a busy garden on the cameras, someone on the cameras, a device that keeps dropping offline, and the house asleep. Each carries when it started, what shows it, how sure it is and what ends it — and once it's over the voice is told it's over, so it doesn't bring up old news as if it's still happening. Settings › Memory & learning › Situations.",
        "Routines the house does for you: if one was already done by the time it was due on 5 days in two weeks (someone does it themselves now), Sentient asks once whether to keep it, and stops if you say no. Settings › Noticing & learning.",
        "Ready for tonight: what it's keeping an eye on now carries on after a restart (until its three hours are up).",
        "The voice prompt says a few rules once instead of two or three times. Nothing it can do has changed.",
    ],
    "1.17.0": [
        "New, off until switched on (Settings › Safety & security › Ready for tonight): \"make sure everything's ready for tonight\" checks the doors, windows and locks, switches off only the lights you've chosen (and checks they went off), looks at the heating, and says what's still open, unlocked, left on or can't be confirmed. Locks, the alarm and the heating are never changed, and the alarm is never offered. It can keep an eye on whatever was still open for up to three hours and say once, on the speaker you asked, when it's all sorted.",
        "Open-window heating now leaves a never-touch thermostat alone (the house is still told the window's open).",
        "How it's used now counts lists by voice, ready for tonight and open-window heating.",
    ],
    "1.16.8": [
        "Shopping and to-do lists by voice work properly (Settings › Voice › Shopping and to-do lists, on by default): \"mark milk as bought\", \"what's on the shopping list?\", \"take bin bags off\", \"put eggs back on\". Items are found however they're said — any case, plurals, the only milk on the list — two possible matches are asked about, adding something already there doesn't add it twice, and Sentient only says it's done once the list shows it. Your notes about lists from memory are followed.",
        "Room temperatures: a 3D printer's chamber, nozzle or spool holder (AMS), and fridge, freezer, oven, water-tank or battery temperatures, are no longer taken as the room's. Choosing the area's temperature sensor in Home Assistant still overrides everything.",
    ],
    "1.16.7": [
        "New, off until switched on (Settings › Heating › Turn a room's heater down while its window is open): when a window has been open for a few minutes and that room has its own heater, Sentient turns it down to the night temperature and puts it back when the window shuts — only if nobody has changed it meanwhile, and to what the heating schedule wants by then. A whole-house thermostat is never turned down for one window; Sentient just says once that the window's open and the heating's on. Nothing stays turned down for more than 3 hours.",
    ],
    "1.16.6": [
        "A heating offer when the heating is already on now asks to turn it up rather than to put it on — \"It's 18 degrees in here, and the heating's on at 18. Shall I turn it up to 20?\" — and a yes gets \"Okay, I'll turn it up to 20.\"",
    ],
    "1.16.5": [
        "Heating: turning a scheduled thermostat up (by voice, in the app or on the thermostat) now lasts its full time — 3 hours by day, 1 at night, as set in Return after a change — even if a period starts or ends meanwhile. Then it goes to whatever the schedule wants by then, rather than back to the temperature from before.",
        "\"Shall I close it?\" after mentioning a window is taken out of the reply too, when nothing in the house can close one.",
        "The nightly self-test no longer counts towards the repeated-replies and speed figures: it asks the same questions every night.",
        "For checking: an admin-only websocket command, sentient/voice/prompt, shows what the voice is given to read for a turn and which parts are biggest.",
    ],
    "1.16.4": [
        "With \"Know what the house can do\" on, an offer to do something no device here can — closing a window, locking a door with no smart lock — is taken out of the reply before it's spoken, the way offers to arm or unlock already are. On 22 Nov it offered to close the bedroom window despite being told it can't.",
        "Asked to lock a door, it now says there's no smart lock it can use, not that the house has no locks.",
    ],
    "1.16.3": [
        "Know what the house can do: it now says there's no smart lock (or motorised blind) it can use, rather than that the house has no locks.",
    ],
    "1.16.2": [
        "The voice is given less to read each turn, so replies can be quicker: the current house context is now short lines rather than a block of data (about a third of the size for a typical turn), and with awareness of the moment on, who got home, the movement and anything unusual are said once rather than twice.",
        "New house scenario checks: every new feature on together, an instant answer remembered in its room, a voice that wasn't recognised never named from a phone nearby, and a size limit on what the voice is given.",
    ],
    "1.16.1": [
        "Instant answers now include the calendar: \"What's on my calendar this week?\", \"Have I got anything on tomorrow?\". Not for guests or in private rooms, where alarms, visitors and the calendar now stay out too.",
        "The Mind page shows how many questions were answered instantly and how long they took against the AI, and how much the voice is given to read each turn, so the new features can be judged on speed.",
        "Three new self-test questions: a room's temperature, two things in one question, and asking it to lock a door when there's no lock it can use.",
    ],
    "1.16.0": [
        "Awareness of the moment (Voice → Conversations): every reply knows who's home and since when, which rooms have movement, what happened in the last 45 minutes and anything unusual for today.",
        "Short-term memory per room: the voice knows what was said, switched and announced in the room it's in over the last hour, and a conversation follows you into the next room.",
        "Know who's probably talking: without voice recognition, a message typed in the app or your phone being the only one in the room tells it who it probably is, and your own things come first. A guess never allows anything.",
        "Instant answers: the time, the weather, whether one device is on or open, a room's temperature, the next alarm, visitors and the lock-up check are answered straight from the house, without waiting for the AI.",
        "Know what the house can do: the voice is told what it can control here, and what the house doesn't have (no locks, no blinds), so it doesn't offer what no device can do.",
        "A memory that keeps itself (Memory & learning): the overnight reflection puts right memories that something said that day shows are out of date, and one guess a day is asked about.",
        "Habits prove themselves (Noticing & learning): a newly learned habit is checked against the days after it was learned and offered only once it has been right on at least 3 of 4.",
        "All of these are off until switched on in Settings.",
    ],
    "1.15.9": [
        "With \"Unified household evidence lookup\" on, the voice is now told to use it first for questions about what happened earlier. It had been switched on since 19 Nov and never used.",
        "A device you've cleared from House health is still offline as far as the voice knows, so it won't say a command to it worked.",
    ],
    "1.15.8": [
        "House health: each problem has a ✕ to clear it. It stays cleared while it carries on, and shows again only if it goes away and comes back. The bell (\"Stop flagging\") is still there to ignore a device for good.",
        "A battery running down faster than it used to is no longer a House health problem. The battery forecast already says when each one will need changing.",
    ],
    "1.15.7": [
        "Watches: \"watch for cars by the gate\" works first time. Asking to look for something picks the camera rather than a door or gate sensor with the same name, the question is worked out from what to look for, and the voice can name the camera as \"camera\".",
        "The Mind sensor is quicker: the camera, incident and learning summaries are worked out once a minute rather than on every voice turn.",
    ],
    "1.15.6": [
        "Where the voice went wrong: questions about the conversation itself (\"What did you say?\", \"Were you watching the gate?\") are no longer logged as answering about the past without looking, and looking at a saved camera picture now counts as looking. Notes already kept are checked again with the new rules when Sentient starts.",
    ],
    "1.15.5": [
        "Room temperatures on the House page now come from real room sensors. A voice speaker's, camera's or tablet's own temperature (for example a Satellite1's chip) is no longer shown as the room's, and nor is any sensor named after a CPU, chip, board or the device itself.",
        "You can choose exactly which sensor gives each room its temperature and humidity in Home Assistant: Settings > Areas, labels & zones > the area > Temperature sensor / Humidity sensor. When one is chosen, Sentient uses only that sensor. Hover over a room's temperature to see where it comes from.",
    ],
    "1.15.4": [
        "Someone stepping out of the front door is no longer logged as a visitor. On 20 Nov at 07:53 the camera saw them a fraction of a second before the door opened, so the briefing said someone had been \"in the yard\". If the door opens within 15 seconds of the camera seeing someone, and nobody rang, it's noted as someone from the house going out: kept off the briefing, today's visitors and the phone. The doorstep announcement itself still plays straight away.",
        "The morning briefing no longer repeats things: a problem, job or to-do item it told you on an earlier day isn't given to it again while it's unchanged. A new item, or one whose wording changes, is said. What's open right now is always said.",
        "Descriptions of the front door camera now say \"at the front door\" or \"by the front door\", never \"the yard\".",
    ],
    "1.15.3": [
        "The voice can read battery levels: \"how much battery has the back door sensor got?\" or \"any batteries running low?\" now gets the level and how long it should last. Battery sensors don't need exposing to Assist.",
        "The evening look at tomorrow is shown what's already been said today, so a reminder about the bins at 7 isn't followed by the same news at half past.",
    ],
    "1.15.2": [
        "Backup voice: when the backup you've chosen is another AI and it can't answer either (no internet, say), a command like \"turn the light off\" now goes to Home Assistant's own agent before Sentient gives up, so lights and heating still work by voice. Questions don't, because it guesses at them (asked \"what's the news\", it gives the time).",
    ],
    "1.15.1": [
        "Fixed: when a voice conversation had an empty reply left in it, Google refused every later turn (\"content parts are required\") and the backup answered instead. That happened on 19 Nov when \"no thank you\" came after a camera question. The empty reply is now mended and the question asked again, once.",
        "Choosing which of two duplicate memories to keep is no longer read out in the evening as \"I've updated what I know\".",
        "A self-test answer that today's checks pass no longer stays on House health until the next run (e.g. \"I can't check what you ate\" counted as not knowing). Answers that switched something, had a tool fail or offered to arm or unlock still count as wrong.",
    ],
    "1.15.0": [
        "Incident judgement can learn who it was: someone from the house who came home in the five minutes before, left within ten minutes after, or whose face Frigate named, now counts as household evidence for the cognitive core. Until now it agreed on none of the incidents marked \"that was us\", because nothing it saw said who it was, so it could never earn its way out of watching. It still only watches until it's earned it, and it can never hold back an alert or make a concerning incident less serious. It uses Home Assistant people, so add a person (with their phone) for everyone in the house.",
        "Memory looks after itself better: every night the same thing remembered twice becomes one (the pinned or best-known one is kept), with no AI. The overnight reflection no longer files one-off events (\"the car left the drive at 9:34 this morning\") as memories, as those belong on the timeline.",
        "The weekly tidy no longer leaves duplicates it isn't allowed to merge (a pinned memory, or two filed under different kinds). It puts them in Memories → check-up for you to choose which to keep. Each tidy is now noted on the timeline, even when nothing changed.",
    ],
    "1.14.0": [
        "Fewer repeats: an overnight thought or something nobody heard isn't passed on if it's already been said out loud in the last 12 hours, so the bin isn't said by the briefing and then again seconds later. The thoughts the briefing is saying are held back while it speaks. Doorbell, gate and urgent alerts are never affected.",
        "The morning briefing is shown what yesterday's said, and leaves out anything unchanged that isn't due today, so the same problems aren't read out every morning.",
        "Repeated replies are counted: with the voice timings shown, the Mind tab counts replies that start with the same words or repeat a whole sentence from the day before. Only short hashes are kept, never the words.",
        "New, off by default: \"Say things differently each time\" (Voice → Conversations) shows the voice its own recent replies so it doesn't give the same one word for word.",
        "New, off by default: \"Recall by meaning\" (Memory & learning). One small AI call a night gives each memory a few related words, so \"fancy a cuppa?\" finds the kettle memories. No embedding server needed.",
        "With \"Keep each person's memories to them\" on, the memories you told it about yourself are always given to the voice first when it knows your voice. Recall no longer matches short words hidden inside longer ones (\"up\" in \"cuppa\").",
    ],
    "1.13.0": [
        "Settings, tidied: 17 reliability and safety checks are now always on and no longer shown as switches. These are: rechecking and recovering actions, asking \"which one?\" when unsure, explaining why it did something, the live voice check, delivery history and the speech-failed alert, the voice mistakes log, self-check, duplicate, routine and Frigate checks, auto-off holding back after a voice command, the camera pre-filter, hiding camera sub-streams and the battery forecast. Any that were off are turned on.",
        "Settings, folded: each page opens with its main switches. The settings that only matter once a switch is on sit in a closed \"Fine-tune\" section, and rarely changed ones (diagnostics, trials, AI budget, semantic memory, page options) are in a closed \"Advanced\" section. Nothing else has changed, and every setting keeps its value. About 165 switches was too many to go through: a page now opens showing about 60.",
    ],
    "1.12.9": [
        "Vacuum: stopping off its dock (remote control, a pause) no longer counts as stuck or says it's finished each time. A run finishes after 10 minutes stopped, and it only counts as not making it back if it's still off its dock after an hour. Earlier counts, which included remote-control sessions, are cleared.",
        "Voice: \"What did you say?\" now repeats the last thing said out loud in that room.",
        "Voice: asking a camera to look without saying what for (\"Can you see the rabbits?\") now just looks, instead of failing.",
        "Self-test: an honest \"I can't check that\" is marked right for questions it can't know.",
        "The voice mistakes log counts reading the calendar as looking, and a near-miss word in the voice's notes no longer fails it.",
    ],
    "1.12.8": [
        "Overview: \"The day so far\" only counts what was actually said. Messages held back (for quiet hours, say) no longer count as said.",
        "Timeline: the same message held back again for the same reason is one entry that shows how many times and when it was last held, instead of a new line every retry.",
        "Rooms: a speaker's own occupancy sensors (like a Waveshare's \"Is speaking\") no longer count as someone in the room. So a speaker talking doesn't make its room look occupied, or the house look awake at night. A camera's motion sensor on a speaker or tablet still counts.",
    ],
    "1.12.7": [
        "Announcements: when an announcement also listens to doorstep sensors, its 'Don't say it if this opened just before' setting now only skips those sightings. A doorbell press is always said. Set it to the front door and someone going out is no longer announced as \"someone at the front door\", while a visitor ringing still always is.",
    ],
    "1.12.6": [
        "Offers: say yes to \"Shall I put the kettle on?\" and it now says \"Okay, I'll put the kettle on.\", not \"Request sent.\"",
        "Fixed: a phone notification sent to a named phone made the house's change log throw an error, so that change wasn't recorded.",
        "The Mind sensor does less work each time it updates.",
    ],
    "1.12.5": [
        "Voice: calendar questions (\"What's on this week?\") are now answered by Sentient's own calendar reader. It works out each event's day itself (\"Saturday 21 November, all day\") instead of leaving the AI to work it out, which got all-day events a day out. It reads the calendars you've exposed to Assist, and none of it is shared with guests or in a private room.",
    ],
    "1.12.4": [
        "Motion lights: new per-light switch, \"Stay off after it's switched off by hand\". Leave it on for bedrooms, so a light you switch off stays off while you're still moving about. Switch it off for rooms like the kitchen, so walking back in turns the light on again. On by default, as before.",
    ],
    "1.12.3": [
        "Voice: all-day calendar events are said on the right day. Before, an event on Saturday could be read out as \"Friday to Saturday\", because a calendar stores an all-day event as ending the next day.",
    ],
    "1.12.2": [
        "Room trackers: the voice can now answer \"Where's my phone?\" or \"Where's [name]?\" from the room tracker. It says where the phone is (a phone isn't always with its owner), and says it can't tell when the phone isn't seen. Not shared while guests are visiting or in a private room.",
        "Self-test: when a room tracker knows where a phone is, the household questions include \"Which room is it in?\".",
    ],
    "1.12.1": [
        "Room trackers: a room whose speaker is a backup one (only used when the main rooms are empty) now gets the message when your phone is in it. Before, it went to wherever the motion was instead.",
    ],
    "1.12.0": [
        "New, off by default: room trackers. Point Sentient at a Bluetooth room sensor (such as Bermuda's \"Area\" sensor for your phone) and things meant for wherever people are get said in the room you're in. When it can't tell — phone not seen, you're out, or that room has no speaker — it uses motion as before. It's only used to choose where to speak, never to decide whether anyone's up. Settings → Voice → Speakers & volume.",
    ],
    "1.11.17": [
        "Voice: when you tell it something happened (\"it was packed up just after one\"), it checks before agreeing, and if you question an answer it looks again rather than just changing its answer to match yours.",
        "Voice: a conversation ends on the answer — no more \"Is there anything else you'd like me to check?\" after each reply. It still asks a real follow-up when there is one.",
        "Voice: when it saves a memory it fixes obvious mishearings, uses the names it already knows, asks if it couldn't make out what you said, and writes a date rather than \"today\".",
        "Memory: pinning a memory that says \"today\" writes the day in, as pinned memories never expire (memories already pinned are put right too). Overnight guesses filed as corrections are now marked as guesses for the voice.",
        "Mind page: how conversations go (follow-ups, corrections, timings — never the words) is now kept over a restart, so it builds up. Switching off \"Show voice timings\" clears it.",
    ],
    "1.11.16": [
        "Motion lights: a light someone switches off by hand now stays off while the room's in use, and motion turns it on again once there's been no movement for ten minutes. It used to come straight back on with the next movement (live: a bedroom light switched off came back on five seconds later).",
    ],
    "1.11.15": [
        "Voice: asked \"Is it on?\" with nothing said before, it now asks which one you mean instead of guessing a device (it answered about the coffee machine). \"Is it raining?\" and \"What time is it?\" are answered as before.",
        "Voice: a time like 08:34 is no longer rounded to \"half past eight\".",
    ],
    "1.11.14": [
        "Self-test: \"When was the front door last closed?\" now checks against the last time the door was really opened and shut. It used the sensor's last report, so a sensor that said \"closed\" again after a reload moved the expected time and a right answer was marked wrong.",
    ],
    "1.11.13": [
        "Where the voice went wrong: a reminder, watch or announcement that worked is no longer logged as a voice problem (\"reported completion without a recognised success result\"), which 1.11.11 started doing. One that says it isn't finished yet is still noted, and \"done\" after a tool failed is still a false claim.",
        "The \"Unified household evidence lookup\" setting now has a description, and French text.",
    ],
    "1.11.12": [
        "Self-test: a plain \"Yes, it is.\" or \"No, it isn't.\" now counts as a right answer to \"Is the light on?\". It was marked wrong even when it was right, which put a false self-test failure in house health.",
        "Self-test: it now sees which tools the voice used for each answer. Before, every answer showed none, so a failed look-up (like a camera check) could still be marked right.",
        "Self-test: the most-asked question is no longer asked a second time when it's already one of the checks (\"Is the alarm on?\" came up twice).",
    ],
    "1.11.11": [
        "Guarded voice agents can now use the read-only look-ups too (history, why something happened, camera activity), with the same privacy checks; switching things is still guarded.",
        "Where the voice went wrong: answering about the past now needs a look-up that actually covers the past, not just any tool, and two people asking the same thing in different rooms are no longer merged into one.",
        "New optional setting, off by default: one look-up that checks the house record, timeline and cameras together.",
    ],
    "1.11.10": [
        "Where the voice went wrong: a script that reports it worked (like showing a camera on the Echo Show) now counts as having done something, instead of \"said it was done, but nothing was done\".",
        "Voice requests through Sentient Voice Recognition were counted twice (the request, then the relayed answer with no tools). The same question and answer within seconds now count once, judged by the copy that shows the tools used.",
        "Questions about what was seen or happened (\"when did you last see the rabbits?\") are looked up in the camera record every time, not answered from an earlier reply.",
    ],
    "1.11.9": [
        "Weather warnings: when the warnings feed can't be reached, the voice is told so in plain words (\"Couldn't read the warnings just now\") instead of being handed a raw technical error it could read out.",
        "Replay benchmark (for testing changes against recorded days): a day with a restart in it no longer starts devices as \"unavailable\", and a replay no longer hangs on a real-time wait inside Sentient.",
    ],
    "1.11.8": [
        "Never offer to arm, disarm or unlock: when the offer was the reply's question, the speaker no longer keeps listening for an answer to it, and the conversation no longer holds it as an unanswered question.",
    ],
    "1.11.7": [
        "New: Never offer to arm, disarm or unlock (Settings → Voice → Personality & house rules; off by default). With it on, a sentence offering to arm or disarm the alarm or unlock a door (\"Shall I arm it in away mode?\") is taken out of the voice's reply before it's said — including a reply spoken as it's written, which is held back a sentence at a time — and out of what the conversation remembers saying. Someone who asked to arm, disarm, lock, unlock or open still gets their confirmation question, and a reply that's nothing but the offer is left alone rather than going silent.",
        "The overnight self-test uses the same check, so it marks exactly the replies this would have changed.",
    ],
    "1.11.6": [
        "Asked the same thing again, the voice looks the answer up afresh instead of repeating what it said earlier — so an answer that was vague or wrong the first time isn't copied.",
    ],
    "1.11.5": [
        "Times are said to the minute: when the house knows when something happened (a car arriving at 3:12pm), the voice says \"twelve minutes past three\", not \"just after three\". Things from yesterday are called yesterday rather than by the date.",
    ],
    "1.11.4": [
        "The drive in voice answers: \"what time did she get back?\" now gets the time her car arrived. The voice is told the drive's last change (whose car came or went, and when), the timeline it can look things up in now includes cars arriving and leaving, and questions about getting back, getting in, arriving or going out bring that timeline along. Before, it only knew what was parked right now.",
    ],
    "1.11.3": [
        "Where people are: movement in an outdoor area (a doorbell camera seeing people walk past, the garden) no longer counts as someone being in the house. Before, the front door camera could be the \"likeliest room\", so Sentient thought someone was up and about when they weren't and the morning briefing could wait for a room nobody was in. Uses the Outdoor areas setting.",
    ],
    "1.11.2": [
        "Camera questions: when a camera isn't exposed to Assist, the voice is now told why it couldn't look and not to answer \"nobody\" anyway — before, every camera question failed this way and still got a confident \"no one was seen\". House health names any camera Sentient keeps a record of that Assist can't see.",
        "Self-test: an answer whose tools failed (and weren't put right on a retry) is now a fail, as is offering to arm, disarm or unlock when only asked. The self-test's own questions no longer count in \"Where the voice went wrong\", and the tools it used are shown again.",
    ],
    "1.11.1": [
        "Learned bedtimes can be forgotten (admin command sentient/sleep/forget), for when nights were recorded wrongly — say by a motion sensor that flickered all night — and the usual bedtime came out at 05:25. It starts learning again that night; which sensors are restless at night is kept.",
    ],
    "1.11.0": [
        "New on the Mind page: \"Where the voice went wrong\". Every voice turn is checked with plain rules, no AI: a tool that failed (and whether a retry fixed it), a device that didn't do it, saying something was done when nothing was, offering something no device can do, not being able to answer, or answering about the past without looking anything up. It shows how many turns this week went without a problem, so each update can be judged by whether that number goes up. Settings → Voice → Checks & diagnostics; on by default; switching it off clears what was kept.",
        "The overnight self-test now asks household questions too, built from your own devices: when a door or window last closed, whether a light is on, whether a camera saw anyone, whether anyone came to the door today, something it can't know (an invented answer fails), something no device can do, and a question too vague to answer without asking which. Switching anything while only being asked is a fail. The score and recent runs are on the Mind page (\"Household questions\"). Settings → Mind → Self-checks & privacy; on whenever the self-test is.",
    ],
    "1.10.5": [
        "Heating: a thermostat that drops back to its own app schedule by itself is put back in its hold after ten minutes, not the hour or three a change by hand gets, so its own programme can't undo the morning warm-up.",
        "Visitor log: the door camera's picture is taken the moment someone reaches the doorstep or rings, not a few seconds later, so quick callers aren't logged as \"nobody at the door\".",
    ],
    "1.10.4": [
        "Announcements: one that's skipped when a door opened just before (the gate after the back door) is now also skipped while that door is still standing open, since someone's in and out of the garden. It's on for existing announcements; switch it off per announcement with \"…or while it's still open\".",
        "Motion lights: if movement turns a light back on within five minutes of it going off, someone was sitting still, so it waits twice as long next time, then four times, until it's been off for half an hour. On for every light; switch it off per light with \"Wait longer if it comes straight back on\".",
        "Announcements can have other triggers that mean the same thing: \"…or when any of these turn on\". Add the doorstep camera zone to the Doorbell announcement and whichever comes first, the bell or someone reaching the doorstep, is announced; the other within \"Ignore repeats for\" is the same visit and stays quiet.",
        "A device used by hand all day (the kettle) is noted on the timeline as an unexplained change once a day, not every half hour, and the count says what it means: \"the third day this week\".",
    ],
    "1.10.3": [
        "Fixed: a motion sensor that's fine by day but never rests at night (a cat asleep in its view) kept the house \"up\" until it went quiet near dawn, so the usual bedtime was learned as 05:25. It's now set aside at night while its room is dark and quiet; with a light on or something playing in there, it still counts as someone up. What it learns about the night is kept across restarts.",
    ],
    "1.10.2": [
        "Security page: each incident card shows its camera picture, the camera, what was seen and the zones, says in plain words what its stage means (\"Observed · one report so far\"), and asks \"What was it?\" — one of us, a visitor, nothing or an animal, worrying, or not sure. A camera visit that's part of an incident is shown on that card, not twice.",
        "Marking an incident \"nothing / an animal\" also marks its camera events \"not a person\", so the HIDE THIS ZONE suggestion learns from the incident cards too.",
        "Fixed: house changes waiting to be saved could be lost when Home Assistant restarted; they're now saved while it can still write.",
        "Fixed: tapping the heating up several times in a row is one adjustment with one time limit, not one per tap, and it goes back to where it was before the first tap.",
        "Fixed: going back to bed soon after getting up (within three hours) is the same night, not a new bedtime. Up at 5:30 and back to bed was being learned as a 5am bedtime, so the usual bedtime read \"06:15\". Nights already saved are joined up the same way when it starts.",
        "Ask \"has anyone been to the rabbits today?\" or \"when was someone last in the garden?\" and the voice now checks the camera record (every visit, with times and zones) instead of taking a picture now and saying nobody's there. Named spots like the rabbit pen work too.",
        "New setting, Settings → Safety & security → Front of the house: cameras and sensors listed there are never grouped into one security incident with anything at the back, so the doorbell and the back gate at the same moment are two incidents, and Linked events no longer joins them.",
        "The voice no longer offers to do physical things it can't (\"Shall I pop out and feed them now?\"); it offers what it can do instead, like a reminder or a look on the camera.",
        "Camera records now keep up to 3,000 detections (about a week) instead of 200 (two or three days in a busy house), so questions about earlier in the week can be answered.",
        "Well before the usual getting-up time, the house is only marked up when movement crosses three rooms, or two with a light switched on by hand. Pets crossing the hall and kitchen at 5am no longer switch the Echos back on.",
        "A security alert on your phone is updated in place once the camera picture has been checked: \"Checked the picture: no one visible, so possibly a false alarm\" or who was there. The alert itself still goes first and is never withdrawn.",
        "Good news (\"battery fine again\", \"is back to normal\") stays on the timeline and no longer goes to phones as House health.",
        "The overnight learning note no longer says \"tested beliefs: 0 held, 0 missed\" on nights there was nothing to test.",
        "Fixed: a watch that ends with nothing seen says \"Nothing came of watching the rabbit pen for an hour\", not \"watching for Watch the rabbit pen…\".",
        "Fixed: the Mind sensor's camera lists no longer go into Home Assistant's history (it was over the 16 KB limit and logged a warning every minute).",
    ],
    "1.10.1": [
        "Heating schedule: a thermostat running its own built-in programme (a Smart Life one can't have it switched off in the app) is now put into its manual hold by sending the mode on its own, which it accepts, rather than with the temperature, which it ignored. If it still won't hold, the timeline says so.",
        "Settings: Never touch is under System, and Safety & security has its own Safety section with Night watch, instead of both sitting under Cameras.",
    ],
    "1.10.0": [
        "Security page: camera events now follow your Frigate zones. On a camera with zones, only something that entered one is listed or starts a security incident; walking past outside every zone no longer does. Settings → Camera security → Which camera events are listed.",
        "Events on one camera within a minute of each other are one visit: one card with the time, what was seen, the zones it went through and a thumbnail.",
        "Three buttons per visit: GOOD CATCH, NOT A PERSON and IGNORE. A reviewed visit folds away into REVIEWED, and so does a reviewed incident. NOT A PERSON also counts as a reviewed false detection for an incident made only of that visit; a review you gave yourself is never replaced.",
        "After three NOT A PERSON in one zone, the Security page offers HIDE THIS ZONE: movement only in that zone stops being listed. Frigate isn't changed, and the zone can be listed again in Settings.",
        "The setup doctor is tidier: a one-line verdict at the top, anything to fix first with what to do, then each area as its own section of small tiles, with a detail they all share said once.",
        "A heater or kettle changed at the device while someone is up and moving about is noted on the timeline, not said or sent to phones as house health. Overnight, or with nobody moving, it's said as before.",
        "A self-test that gets every answer right is noted on the Mind tab instead of being sent to phones; a wrong answer still is.",
        "Heating schedule: a thermostat found away from the schedule (for example running its own built-in programme) is no longer put back to the night temperature when a period starts within half an hour, and the timeline names today's programme rather than the first one saved.",
    ],
    "1.9.0": [
        "Voice routines now check requested final device states and report failures. Already-satisfied states are distinguished from changes; unsupported or conditional steps cannot be proven executed from a matching state alone.",
        "Only successfully changed lights and switches in explicitly voice-requested routines get temporary person-request priority. Automated routines and unchanged devices do not.",
        "Optional text-only AI routing reports service reliability per job kind and demotes weak alternatives. An administrator can explicitly reset job penalties from calibration; no background paid probes or claim of answer-quality validation.",
    ],
    "1.8.0": [
        "The cognitive core now correlates an observed entry opening with a later observed person detection, but does not treat that timing as proof of household identity. A doorbell or doorstep visit remains a caller.",
        "The Mind tab scores the cognitive core and the usual rules side by side on your reviews: household incidents got right, others wrongly called household, and threats called less serious.",
        "The experimental night heads-up control remains inactive even if selected: a gate opening and camera sighting cannot verify a household member. Spoken and phone security alerts stay unchanged until independent identity evidence is safely supported.",
    ],
    "1.7.0": [
        "The Mind tab now shows how conversations go: how many follow-ups carried on from the last thing you asked, how often it had to ask which thing you meant, how often an answer was corrected (\"no, I meant…\"), and how quickly it answers. With \"Show voice timings\" on; no words are kept.",
        "Memory indicators now show approximate word overlap and search/correction counts; this is not verified answer accuracy.",
        "Every memory now says how it's known — confirmed, told, said, or a guess worked out overnight. Guesses are marked on the Memories page, and the voice is told to check before relying on them.",
        "HOW I'M LEARNING shows whether a corrected topic was heard again during a fortnight; no repeats does not prove the situation arose or that learning was correct.",
    ],
    "1.6.0": [
        "The cognitive core can now decide what stage a security incident is at — what the Mind tab and the voice say it is — once your reviews show it gets each kind of incident right (Settings → Safety & security, off by default). It never changes or holds back an alert, never calls an incident less serious than the usual rules' \"concerning\", and stops by itself if later reviews fall short. Review incidents from the Mind tab: REVIEW THIS INCIDENT.",
        "Settings → Setup doctor → DOWNLOAD THE LAST DAY saves what happened in the house over the last 24 hours and what Sentient decided, so a new version can be checked against your own days before you install it. Nothing is sent anywhere.",
        "Fixed: the Mind tab's \"How I'm learning\" card, which hadn't drawn since 1.5.0, and a link from another tab to a Settings page (such as \"turn it on in Settings\" on the House tab) opening the Settings front page instead.",
    ],
    "1.5.14": [
        "Settings: Doorbell & AI looks and This page open again for administrators (1.5.12 and 1.5.13 broke them).",
    ],
    "1.5.13": [
        "No edit button on the tabs any more: with \"Rearrange the Sentient page\" on, your layout is always used, and you change it from Settings → This page → EDIT PAGE LAYOUT. The edit toolbar shows only while you're editing, until DONE EDITING.",
    ],
    "1.5.12": [
        "Rearrange the Sentient page: switch it on in Settings and an EDIT LAYOUT button lets administrators move, hide, show again and reset cards on the Overview, House, Mind and Security tabs. Saved in Sentient, so every screen shows the same. Off by default.",
        "Motion lights: a rule can be set not to switch a light back on for two minutes after you turned it off by voice. Auto-off can likewise wait after a voice \"on\". Both off by default.",
        "Security incidents on the Mind page can be marked household, visitor, false detection and so on. This only records your review; no alert settings change.",
        "Optional, all off by default: local text reading (OCR) for scanned PDF manuals if Tesseract is installed on the Home Assistant host; better memory search through your own local Ollama embedding server; a cheaper second AI for background text jobs once both have a measured track record; and a before/after comparison of a heating kWh meter.",
    ],
    "1.5.11": [
        "Something switching itself at its usual time (the kettle turning off after it boils) is noted on the timeline, not sent to phones as house health. Changes that are unusual for the time are still said and sent.",
        "The evening \"something I've learned\" no longer reads out notes about how Sentient should talk, and doesn't say \"Something I've learned: I've…\" twice over.",
        "The doctor no longer warns about the person sensors of cameras behind the fence (the ones under \"Inside the boundary\"): they only see your own property, so the whole camera is right for them.",
    ],
    "1.5.10": [
        "Forgetting something now removes it from Sentient's searchable copy straight away, not at the next sync ten minutes later.",
        "The same announcement from two parts of Sentient, worded the same apart from punctuation, is said once. Critical alerts are never held back.",
        "Asking about something by another name (\"boiler\" when the memory says \"radiator\") now finds it, using your own word list. No AI call.",
        "Diagnostics now show which parts of Sentient are working, degraded or not yet checked (voice, cameras, heating), what Sentient's own backups contain, and when two parts of Sentient asked for opposite things at once (for example voice on, then motion lights off). Watching only: nothing is blocked or changed.",
        "Heating: the learned warm-up speed is checked against later warm-ups, and the error is shown only once there's enough history. No saving is claimed and the heating isn't changed.",
    ],
    "1.5.9": [
        "The morning briefing is given once a day even if Home Assistant or Sentient restarts in the morning. Before, the day it was given was forgotten on a restart, and a motion sensor coming back after the restart counted as someone walking into the room, so the briefing came again.",
    ],
    "1.5.8": [
        "Music through Alexa: without Music Assistant, \"play something calm in the kitchen\" can ask that room's Echo to play it from Spotify (or Amazon Music, Apple Music, Deezer, TuneIn, iHeartRadio) — by name, a playlist, artist, song or mood. At the night volume in quiet hours; \"stop the music\" pauses it. Off until switched on: Settings → Voice → Music through Alexa. When it's on it's used even with Music Assistant installed, which can't play Spotify without Premium.",
    ],
    "1.5.7": [
        "Someone up early no longer gets the morning briefing during quiet hours: it waits until they end, then comes the first time they're seen moving (in the morning briefing rooms, if chosen). The old way is a switch: Settings → Briefings → Morning briefing in quiet hours.",
        "Things held back for quiet hours are passed on as \"Overnight: …\", never \"While you were away\" — nobody had gone out. Something nobody heard is \"Earlier: …\".",
        "A newer reading of the same thing (the hutch at 0°, then -1°) replaces the older one instead of both being said, and in the half hour after quiet hours the morning briefing goes first, so what it covers isn't said again.",
        "A remark that talks about a different room from the one where something changed (the bathroom window opening, then \"the air quality in the living room is poor\") is held back instead of said.",
        "A remark never claims the house did something itself (\"so I have switched on the air purifier\" when it had come on by itself): a remark can only speak, so one that says otherwise is held back.",
        "When the doorbell camera looks and sees nobody (\"empty street view\"), no \"At the door\" notification is sent to phones.",
        "The Setup doctor warns when camera security uses a sensor that covers a whole Frigate camera while that camera has zones: people walking past in the street set it off. It names the zone sensor to use instead.",
    ],
    "1.5.6": [
        "Fixed: saving one setting through Sentient's settings commands no longer resets the other settings on that page to their defaults (the Settings page itself was never affected).",
        "House health's check for devices listed twice reads Home Assistant's device list the current way (the old way logged a warning and would stop working in 2027.9).",
    ],
    "1.5.5": [
        "Live camera: Home Assistant's own player that loads but never shows a picture now falls back to the still picture after 12 seconds, instead of staying black.",
        "Security incidents: a door and a camera only count as backing each other up when they're different devices, and evidence with no clear status is treated as unknown rather than settled.",
        "Long paragraphs in text manuals are split into sections instead of losing their end; voice recognition no longer suggests a match level from broken or ambiguous scores.",
        "For testing, off by default: \"Compare security incidents\" (Settings → Safety & security) judges each incident a second, stricter way alongside the usual stages and counts how often they agree, as totals on the Mind sensor. It never changes an alert, a stage or what is said.",
    ],
    "1.5.4": [
        "Manuals say which page: each PDF is read page by page once, on this machine, and a question sends the AI only the few pages that match instead of the whole document — far cheaper — so the answer can say \"it's on page 14\". A manual is also found by what it says when its name doesn't match, and with the AI down the closest passage is read out with its page. Scanned PDFs are still read whole (the Setup doctor lists them). Switch: Settings → Manuals & documents → Read PDFs page by page.",
    ],
    "1.5.3": [
        "A device flickering between states (an Echo going playing, idle, paused in a second) counts as one unusual event, not three, on the Mind tab and in what the voice is told.",
        "Fixed: \"Stop flagging\" on a device that shares its name with an empty copy (a plug in Tuya Local and again from Tuya's cloud) said there was nothing to ignore; it now picks the real one.",
        "House health spots a device listed twice under one name where one copy is empty, with a button to disable the empty copy so it stays out of the way (Settings → House health → Spot devices listed twice).",
        "The Mind tab's learning card lists the devices that switched by themselves most this week.",
        "After a week of watch mode, if skipping remarks about what's usual would have saved 20 or more AI calls, Sentient suggests switching it on (once, in the timeline).",
        "The Mind sensor no longer works out the self-check during its update; it shows the last one and refreshes straight after, so start-up is quicker.",
    ],
    "1.5.2": [
        "Restarts no longer count as devices switching by themselves: everything coming back from unavailable is left out of that count and of the patterns Sentient forms overnight, so a restart at the same time on a few days can't become a belief.",
    ],
    "1.5.1": [
        "The Mind tab's learning card counts properly: a script finishing is no longer taken as someone putting Sentient's change straight back, \"switched by themselves\" counts controlled devices only (not every sensor reading), answers straight from the house count as done without the AI, and watch mode shows how many AI calls skipping the usual would save.",
        "Fixed: when the AI is down, \"when's my next alarm?\" and \"any reminders?\" are answered from the house again (the reminders list was read the wrong way, so no answer came).",
    ],
    "1.5.0": [
        "The house ledger: every change to every device is now recorded with what caused it — a person, a voice request, an automation, Sentient, or nothing in Home Assistant (the device itself or its app). Ask \"when did the heating go off, and why?\".",
        "Sentient now learns what's usual at each hour and notices what isn't. The Mind tab's HOW I'M LEARNING card shows how much of each day it expected, and that number should rise week on week.",
        "An important device that changes by itself is mentioned once, and repeats are linked: \"the third day this week, always around 11am\".",
        "Memories, conversations and the timeline are kept for a year in Sentient's own database, and recall searches all of it.",
        "Names are said the way they're pronounced: \"Siobhan is pronounced Shivawn\" (a memory, or Settings → Voice → Pronunciations) changes what the speakers say, while the chat and timeline keep the real spelling.",
        "New on Settings: Memory & learning, Weather warnings (your own country's service) and Extra skills (read-only email, calendar clashes, a security check and automations from plain English).",
    ],
    "0.88.2": [
        "Sentient is in the Home Assistant Marketplace (Settings → Marketplace, formerly HACS); updates show under Settings → Updates.",
    ],
    "0.88.1": [
        "Alarms and automated routines from before 0.88 are checked when they go off, like ones made by voice. If one of yours made on the Alarms page is skipped, open it there and save it once.",
    ],
    "0.88.0": [
        "Stories read with a reading voice no longer pause between parts — the next part is made while this one is read.",
        "Phone notifications now show what they're about, and tapping one opens that moment on the timeline. The timeline has a SENT TO PHONES filter to look back over them.",
        "Alarms and automated routines made by voice that switch things are read back before they're saved, can only use what voice assistants are allowed to control, and are checked again when they go off.",
        "This card: what's new after each update.",
        "The set-up wizard asks about people and phones, how much the house does by itself, private rooms and the world outside — run it again from Settings to see.",
        "Settings → Brain & system → How it's used: what you use, what you never have, and a simpler page for new houses.",
        "A readable copy of everything it knows and does (Backup → Readable copy), as well as the restore file.",
        "Start-up is lighter: optional parts that are switched off don't start, and diagnostics show how long start-up took.",
    ],
    "0.87.0": [
        "Automations can pass things through Sentient with sentient.notice — same quiet hours, same judgement.",
        "Outside information (energy price, weather warnings, parcels) in the briefing; a parcel out for delivery means the door is watched all day.",
        "Maintenance page: filters and descaling due by how much things have actually run.",
        "With a time-of-use tariff, a nudge to use the dishwasher's delay start when electricity's cheapest.",
        "With Music Assistant: \"play something calm in the kitchen\".",
        "Questions can be answered from your phone when nobody's near a speaker (phone buttons → Questions).",
    ],
    "0.86.0": [
        "Text it reads from the web, documents or cameras can't make it switch anything.",
        "Brain & system → What leaves the house, with \"forget the last 48 hours\".",
        "Holiday mode: quiet, away lights, heating down, back to normal when you're home.",
        "Choose whether the house just does things, says so first or asks — per kind of device.",
        "Rooms page: private rooms, a gentler voice, own volume and quiet time.",
    ],
    "0.85.0": [
        "Pin memories; the rest are chosen by what you asked.",
        "Ask \"why did you say that?\" — it gives the reason it noted at the time.",
        "\"No, the other one\" puts it right in one go.",
        "Habits that follow sunset or getting up; habits done together offered as one.",
        "The Mind page can suggest a small change to its settings — only changed if you say yes.",
    ],
    "0.84.0": [
        "Setup doctor (Brain & system) checks the AI, speakers, voices and cameras and says what to fix.",
        "Plain yes, no and \"it already does that\" answers to its own questions, without the AI.",
        "It notices when parts of itself keep failing.",
    ],
}


def _key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in version.split(".")[:3])
    except ValueError:
        return (0,)


class WhatsNew:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any]) -> None:
        self.hass = hass
        self.options = options
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.whats_new")
        self.seen: str | None = None
        self.version = "0"

    async def async_start(self) -> None:
        self.version = str((await async_get_integration(self.hass, DOMAIN)).version or "0")
        data = await self._store.async_load()
        if data is None:  # a new install: nothing to catch up on
            self.seen = self.version
            self._save()
        else:
            self.seen = data.get("seen")

    def async_stop(self) -> None:
        return

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"seen": self.seen}, 1)

    def listing(self) -> dict[str, Any]:
        if not self.options.get(CONF_WHATS_NEW, True):
            return {"version": self.version, "releases": []}
        since = _key(self.seen or "0")
        releases = [{"version": v, "items": items} for v, items in sorted(NOTES.items(), key=lambda kv: _key(kv[0]), reverse=True)
                    if since < _key(v) <= _key(self.version)]
        return {"version": self.version, "releases": releases[:4]}

    def mark_seen(self) -> None:
        self.seen = self.version
        self._save()
