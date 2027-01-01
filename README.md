# Sentient

**The household brain for Home Assistant: it remembers, speaks in the right room, notices what's going on and learns how your home works.**

Home Assistant knows what every device is doing. Sentient adds what usually sits between them: memory, judgement and a voice. Ask whether the kitchen window is still open and it checks. Have a reminder spoken in the room you're using, not the whole house. Hear what changed while you were out, or ask why the heating came on.

There is one brain, shared by every voice assistant and automation in the house. It uses the AI you already have in Home Assistant, so there is no extra account or API key, and plain rules do as much as they can before any AI is asked.

[![Open Sentient in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=conahmorgan2304&repository=sentient)

**[Install](#install)** · [Set-up guide](docs/SETUP.md) · [Privacy and cost](#privacy-cost-and-control) · [Actions](#actions) · [Release notes](https://github.com/conahmorgan2304/sentient/releases) · [Résumé en français](README.fr.md)

![The Sentient Dashboard: a glowing orb in the middle with tiles for security, lights, heating, cameras and the kitchen around it, and panels for doors, music, lights and voice speakers at each side](docs/images/sentient-dashboard.webp)

*Every picture here shows the real screens filled with a made-up demo household. The people, readings and drawn camera scenes are invented. What you see depends on the devices you have and the features you switch on.*

## Contents

| Talking to it | Looking after the house | Seeing what it does |
| --- | --- | --- |
| [Voice and conversation](#voice-and-conversation) | [Rooms and presence](#rooms-and-presence) | [The Sentient page](#the-sentient-page) |
| [Announcements and quiet](#announcements-and-quiet) | [Heating](#heating) | [The Sentient Dashboard](#the-sentient-dashboard) |
| [Memory](#memory) | [Lights, routines and rules](#lights-routines-and-rules) | [The 3D house](#the-3d-house) |
| [Reminders, watches and plans](#reminders-watches-and-plans) | [Cameras, visitors and parcels](#cameras-visitors-and-parcels) | [Cards and wall tablets](#cards-and-wall-tablets) |
| [Briefings](#briefings) | [Security and safety](#security-and-safety) | [On a phone](#on-a-phone) |
| [Music, books, recipes and games](#music-books-recipes-and-games) | [Energy, water and appliances](#energy-water-and-appliances) | [Settings and set-up](#settings-and-set-up) |
| [Phones, Telegram and Alexa](#phones-telegram-and-alexa) | [Outdoors, pets, bins and weather](#outdoors-pets-bins-and-weather) | [House health and repairs](#house-health-and-repairs) |
| [Finding things out](#finding-things-out) | [Learning and thinking](#learning-and-thinking) | [When the internet goes down](#when-the-internet-goes-down) |

Some features work from the start. Others stay off until you choose them, and those are listed at the end of each section. Everything optional has its own switch in **Settings**.

## Voice and conversation

Sentient works inside Home Assistant's own voice assistants. Tick it for a conversation agent and that agent gets the house's memory, history, cameras, routines and house rules.

> "Is the back door still open?" · "And upstairs?" · "Why did the heating come on?" · "Turn it off again" · "No, the other one"

- **Simple things are instant.** The time, the weather, whether a named device is on or open, and plain commands such as "turn off the kitchen light", "lamp to 40%" or "volume 3" are done on the spot with no AI call.
- **It checks its own answers.** Before a reply is spoken, Sentient compares it with what really happened. "Done" is not said for something no tool did, and a device that didn't respond is reported as such.
- **It understands corrections.** "Not that light, the lamp" puts the first one back and does the right one.
- **It carries on between rooms.** "Turn it off again" in another room within five minutes continues the last conversation, when it is clear which one. It never does this across two recognised people or a private room.
- **It reads the room.** Answers are shorter when something is playing or requests come quickly, and quieter at night if you set a night volume. When a speaker catches only half a sentence, it asks again.
- **It has the manner you choose.** Pick calm, dry, warm, cheeky or composed, set how chatty it is, teach it how names are pronounced, ban words, and add house rules in plain sentences. "Say it differently" on anything it said teaches it your style.
- **It asks before acting where you want it to.** Put a label on a device and Sentient asks first. If the AI switches on a labelled device nobody mentioned, it is put straight back. A **Never touch** list rules devices out completely.
- **You can change settings by voice.** "Turn off the camera pop-ups" is read back and only done after a yes.

**Off until you switch it on:** full conversation sessions with natural follow-ups, clarifying questions and sign-offs; [enforced confirmation](docs/VOICE_CONTROL.md#enable-enforced-confirmation) through a guarded agent; unlocking by voice; running scripts by voice; undoing recent light changes; replies spoken while they are still being written; carrying on after a fresh wake word; and knowing [who is speaking](#voice-recognition-setup).

[Conversations and guarded control](docs/VOICE_CONTROL.md) · [Which device did you mean?](docs/SPECIFIC_CLARIFICATION.md)

## Announcements and quiet

Anything that wants to speak goes through one place, so two automations never talk over each other. Your own automations can use it too, with [`sentient.say`](#actions).

- **The right room.** Announcements go where people are, worked out from movement, or to every occupied room. Something nobody was there to hear is passed on when someone next walks into a room with a speaker.
- **The right moment.** Quiet hours, an hour's hush, guest mode, a meeting calendar or a sleeping house hold back what can wait. Smoke, carbon monoxide, gas and leak alerts always get through.
- **The right volume.** Music and TV are turned down while it talks, then put back. Speakers with a loudness sensor speak up in a noisy room, and there are separate day and night volumes.
- **No nagging.** Repeats are dropped, lower-priority remarks wait their turn, and a thumbs down makes that sort of remark rarer.
- **Most speakers.** It uses Assist satellites, media players and Echos through Alexa Media Player. Echos can be kept for alarms and reminders only.

**Off until you switch it on:** built-in sentences translated into the house's language, and room trackers such as Bermuda for Bluetooth phones.

[Rooms](docs/SETUP.md#3-rooms) · [Room loudness](docs/SETUP.md#6-room-loudness-esphome) · [Checking deliveries](docs/VOICE_DELIVERY.md)

## Memory

Tell one assistant and they all know. Memories are sorted into facts, preferences, people, routines, notes and corrections, and you can read, search, edit, pin or forget any of them.

> "Remember the spare key is with next door" · "What do you know about the boiler?" · "Forget that"

![The Memories page, listing remembered facts, preferences, routines and corrections with their type, date and how often each was used](docs/images/sentient-memories.webp)

- **The right memories come up.** Pinned ones go with every request. The rest are brought in when they fit what was asked, so "where are the rabbits?" finds the note about the hutch.
- **It understands time.** "This week" and "until Friday" get an end date by themselves.
- **Corrections are kept to.** Say "the heating means the boiler, not the fan heater" and, if the AI uses the wrong one again, it is put back and tried properly.
- **It tidies itself.** Overnight it spots duplicates and contradictions and offers to merge them.
- **It keeps confidences.** Personal memories can be limited to the person they are about, and guest mode keeps the household's memories private.

**Off until you switch it on:** finding memories by meaning as well as by word ("fancy a cuppa?" finds the kettle), with an optional local Ollama model for ranking.

## Reminders, watches and plans

> "Remind me in 20 minutes to check the pizza" · "Tell me when the parcel comes" · "Tell me if the oven is left on for half an hour"

- **Reminders** are spoken where you are and repeat for a while, or until someone says "yes, I know". Alarms, repeating announcements and counted maintenance jobs, such as descaling the kettle every 200 boils, have their own pages.
- **Watches** look out for a device, a reading or something on a camera, and say so when it happens or when time runs out.
- **Follow-ups** check back. If it turns the heating up, it can look an hour later to see whether the room warmed.
- **Lists.** Add to, read and tick off your Home Assistant shopping and to-do lists.

**Off until you switch it on:** watches that act as well as speak ("if the back door's open for ten minutes, turn the heater off"); watches for steps that should follow each other; plans for big requests such as "get the house ready for film night", read back before anything is switched; and asking how something you mentioned went.

## Briefings

> "Give me a briefing" · "What happened while I was out?" · "Anything I should know?"

A briefing can cover the weather, reminders, calendar, to-do lists, visitors, open doors and windows, energy, security and system news. You choose the sections. It can run at a set time or when someone is first up. Each evening Sentient looks at tomorrow and speaks up only if there is something to do tonight. A weekly report goes on the timeline on Sundays.

**Off until you switch it on:** the automatic morning briefing, and a welcome home that sums up what you missed.

## Music, books, recipes and games

- **Music by asking.** With Music Assistant, "play something calm in the kitchen" picks from your own playlists and stations. You can also [move or share what's playing](#moving-music-between-speakers) between speakers. Without Music Assistant, it can ask an Echo to play instead.
- **Books.** Ebooks and your own stories are read aloud and audiobooks played, with a separate place kept for each speaker, a different reading voice if you like, and "read for 20 minutes".
- **Recipes.** Recipes from a folder, Mealie or Tandoor are read a step at a time: "next", "repeat that", "add the ingredients to the shopping list".
- **Light shows.** Disco, party, rainbow, chill, Halloween and Christmas can follow the music, then put every light back exactly as it was.
- **Story games.** Sentient can run an escape-the-house adventure or a game you write yourself. It remembers where everyone is, what they have found and what they chose, for next time.

![A story game called Escape the house, with its setting, its rules and a list of what the game remembers](docs/images/sentient-story-games.webp)

**Off until you switch it on:** books, recipes, story games, moving music, and music through Echos.

## Phones, Telegram and Alexa

- **Phone notifications** can carry the camera picture and buttons such as Snooze, Done, Yes and No.
- **Telegram.** Send messages and voice notes by voice, get questions in a chat with buttons instead of out loud, or chat with Sentient itself. The chat blueprint needs Home Assistant 2026.7 or newer. [Telegram set-up](docs/TELEGRAM.md)
- **Ask through Alexa.** With an Alexa skill, any Echo can ask Sentient, and a slow answer is spoken on that Echo when it is ready. [Alexa set-up](docs/ALEXA.md)
- **Personal help.** Find and ring your phone, get reminders when you arrive or leave somewhere, and be told when to set off. [Personal assistance](docs/PERSONAL_ASSISTANCE.md)

**All of these are off until you set them up.**

## Finding things out

> "When did we last have the heating on all night?" · "What's been used most this week?" · "What filter does the air purifier need?"

- **The house's history.** Sentient keeps a record of what changed and what caused it: a person, a voice request, an automation, Sentient itself or something Home Assistant can't see. Ask why something happened, or which device was used most. Switch on **Name Sentient's actions in Activity** and Home Assistant's own Activity also says what Sentient changed and why. [How it explains things](docs/BEHAVIOUR_EXPLANATIONS.md)
- **Life at home, for years.** One line a day per device answers questions far older than Home Assistant's own history.
- **Your documents.** Put manuals, warranties and receipts in a folder and ask about them. The answer says which page it is on.
- **The web**, through the Voice Satellite LLM Tools companion or your own SearXNG.
- **Email and calendars.** Read-only email through Home Assistant's IMAP integration, and warnings when two events clash.

**Off until you switch it on:** history answers from voice speakers, life at home for years, documents, web search, email and calendar clashes.

## Rooms and presence

![The House tab: a row of room tiles with temperature, lights and movement, then heating graphs and schedules, routines and habits, alarms and motion lights](docs/images/sentient-house.webp)

- **Rooms at a glance** shows each room's temperature and humidity, the lights that are on, open doors and windows, when someone last moved there and what's playing.
- **Where people are** comes from motion, and optionally room trackers, recognised voices and tablet touches. Hallways count for less, so walking past doesn't steal an announcement. When it is guessing, it says so.
- **Asleep or awake.** The house counts as asleep after a bedtime routine, or in quiet hours once nothing has moved. You can attach actions to either.
- **Holiday mode** keeps the house quiet except for safety alerts, turns chosen thermostats down to frost protection and puts everything back when you're home.

**Off until you switch it on:** "is anyone upstairs?", "who's where?", mornings that follow your phone's alarm and can put the kettle on when it rings, and away lights that copy last week's use while you're out.

## Heating

> "Turn the heating up" · "Is the lounge warming up?" · "What if I turn the heating off now?" · "Keep us warm, but under £4 a day"

- **A schedule** for each set of days, with a graph of the last 24 hours against what was asked for. Change the heating by hand and Sentient leaves it alone for a while, then goes back to the schedule.
- **Warm by the time you're up.** It learns how fast each room warms and starts early enough.
- **What if?** It learns how each room gains and loses heat, then answers questions about the next few hours. It says how far out its forecasts have been, and never makes up a cost.
- **Goals.** Agree a comfortable temperature and a daily limit, and it works out how to keep to both.
- **Open windows.** A room's own heater is turned down while its window is open.
- **Did it work?** After a change it reads the thermostat back, sends a lost command once more, and says so if it still hasn't taken.

**Off until you switch it on:** the schedule, warming up early, "is the lounge warming up?", open-window control, learning how the house behaves, and goals.

## Lights, routines and rules

![The Motion lights page, with three lights and their timers, above the Voice routines page with Goodnight, Good morning, Leaving and a lamp fade](docs/images/sentient-routines.webp)

- **Motion lights** come on with movement after dark, dim late at night and go off when the room is empty. A light someone switched on by hand is left alone.
- **Voice routines** such as "goodnight" or "leaving" run their steps, check for anything left open, on or unlocked, and say what didn't work.
- **Habits.** Sentient notices what you do at about the same time most days, or around sunset, and offers to take it over. Each new habit is watched first, and only offered once it has held up. After five yeses in a row, over at least three days, it asks whether to stop asking. Switch it straight back and it asks again.
- **Auto-off** switches things off after a time, or when a room is empty.
- **Your say on independence.** For lights, plugs, blinds and heating, choose whether it just does it, says so first or asks. One bad call drops that type of job a step until it earns the trust back. Garage doors and gates always ask. It never works locks or alarms on its own.

**Off until you switch it on:** "when this happens, do that" rules made by voice or on a page; asking whether a routine you no longer need should stop; and building or editing real Home Assistant automations from plain English. A new automation is tried against the last four weeks first, so you hear how often it would have run.

[Learned automation and its limits](docs/LEARNED_AUTONOMY_REVIEW_0986.md)

## Cameras, visitors and parcels

> "Has my parcel come?" · "Is the car on the drive?" · "What happened at the gate last night?"

![The Camera spots page: a front door picture with a box drawn round the front step and fields to name it](docs/images/sentient-camera-spots.webp)

- **Ask a camera anything.** Draw a named spot, such as "the front step", and only that part of the picture is sent to your AI.
- **Visitors.** When the doorbell rings, one look records who came. Sentient can announce them, and looks again later for a parcel.
- **The drive.** It keeps track of which cars are home, and can tell whose has arrived.
- **Event clips.** With Frigate, the AI watches a finished recording once and writes a sentence about what happened.
- **Who it was.** With Frigate's own summaries, deliveries, passers-by, animals and vehicles are told apart with no AI call. The alert on your phone is updated with what was seen, without a second sound.
- **Faces.** Names from Frigate's face recognition go on the timeline. If you like, it asks you privately who an unknown face was.
- **Camera checks and tidy checks.** "Is there a delivery van?" or "is the house tidy?", on request or at set times. Battery cameras can be woken first.

**Off until you switch it on:** announcing visitors, face names, event clips, a second look when a note doesn't say who it was, tidy checks and camera pop-ups on tablets. Cameras need an AI Task entity that accepts pictures. Clips and faces need Frigate.

[Sentient Vision](docs/SENTIENT_VISION.md) · [Camera spots](docs/SETUP.md#5-camera-spots) · [Frigate events](docs/SECURITY_EVENTS_09812.md)

## Security and safety

![The Security tab: a live camera, a chart linking events between cameras, recent snapshots, visitors and the details of an incident](docs/images/sentient-security.webp)

- **Safety alerts.** Smoke, carbon monoxide, gas, leak and tamper sensors are found automatically and announced on every speaker, through quiet hours and guest mode.
- **Night watch** learns when each door and gate normally opens, and alerts you if one opens at an odd time with nobody up.
- **Following people between cameras.** Sightings are linked into one incident, and you can be told when someone is in the garden though no gate opened.
- **Left open.** It mentions doors and windows left open, and checks for them when everyone goes out. Contacts such as a pantry door can be left out of the Security overview.
- **Ready for tonight.** Ask it to check doors, windows and locks and switch off the lights you've chosen.
- **It learns from you.** Mark an event a good catch, a visitor or nothing.

**Off until you switch it on:** following people between cameras, grouped incidents, "ready for tonight", and saying night-watch alerts out loud during quiet hours.

Sentient helps you notice things. It is not a certified alarm, and a camera or an AI can miss something.

[Frigate health](docs/FRIGATE_HEALTH.md) · [Incidents](docs/VOICE_CONTROL.md#group-security-incidents)

## Energy, water and appliances

- **Energy.** Today's use of each device on your Energy dashboard against its usual, with the cost if you give a price. On a time-of-use tariff it suggests a cheap time for the washing machine.
- **Water, gas and heat.** What the house used today, and a warning when water looks like a leak, such as a steady flow all night.
- **Appliances.** It learns how long each one takes, says when it has finished and mentions one that seems stuck.
- **Heating comparisons.** Compare energy use before and after a change, over matching weekdays.

Energy needs devices on Home Assistant's Energy dashboard. Appliances need a power or status sensor.

## Outdoors, pets, bins and weather

- **Rain warnings** when rain is due within the hour and a window is open.
- **Official weather and flood warnings** for your country.
- **Animals.** Hutch or kennel too cold or too hot, frost the evening before, a look at dusk to see they are shut in, and a night watch for cats.
- **Bins.** The evening before collection, one camera look to see whether they are out.
- **Air coach.** A word when the room you're in is stuffy or dusty and no window is open.

**All of these are off until you set them up.**

## Learning and thinking

![The Mind tab: what Sentient is thinking, a star map of 148 memories, learning figures, and a report on itself and the voice](docs/images/sentient-mind.webp)

The **Mind** tab shows what it is thinking, what it knows and how well it is doing. Each star on the map is a memory.

- **What's normal.** It learns when things usually happen, so the usual goes unremarked and the unusual stands out.
- **Curiosity.** At most once a day it asks about something it can't explain, and remembers the answer.
- **Overnight reflection.** One AI call goes over the day and keeps what is worth remembering.
- **How you like it.** It learns the brightness and temperature people choose at each time of day, and uses them when nobody gives a level.
- **New skills.** Ask for something it can't do, such as "fade the lamp to off over ten minutes". It works out the steps, tries them without touching anything and shows you. An administrator's yes keeps the skill.
- **Background thinking.** While the house is quiet it looks for lights people keep switching back off, habits worth automating and devices starting to fail. This uses no AI.
- **Goals and forecasts.** It learns what your devices cost, how rooms behave and how a goal is going.

![Three cards: How I'm learning, with its scores and trend; How the house behaves, with each room's warming rate and each device's cost; and Goals](docs/images/sentient-learning.webp)

**Off until you switch it on:** learning how the house behaves, goals, and letting it quieten its own remarks.

## The Sentient page

Sentient adds one page to the sidebar with six tabs: **Overview**, **House**, **Mind**, **Security**, **Timeline** and **Settings**. You can type a question at the top of any of them.

![The Overview tab, with an answered question about a parcel at the top, the orb inside a ring showing the day hour by hour, and cards for the house, health, reminders and what's coming up](docs/images/sentient-overview.webp)

**Overview** is the house right now. The ring shows the day hour by hour: movement, what was said, what happened outside and what you asked.

![The Timeline tab: a summary of the day, filters, and entries for a car arriving, a spoken rain warning, a courier and a finished washing machine](docs/images/sentient-timeline.webp)

**Timeline** is what happened and why, including the things it decided not to say. One tap sums up the day or the week.

## The Sentient Dashboard

A separate, full-screen dashboard for a wall tablet, built from your own devices. It makes no AI calls. Tap the orb to talk. Switch it on in **Settings → System → This page → Enable Sentient Dashboard**. **Core** is the picture at the top of this page, and these are the other views:

| | |
| --- | --- |
| ![Thermal view with a temperature dial and a grid of rooms](docs/images/sentient-dashboard-thermal.webp) | ![Vision view with three cameras, person detection, incidents and recent visits](docs/images/sentient-dashboard-vision.webp) |
| **Thermal.** The heating dial, and every room's temperature, humidity and air. | **Vision.** Live cameras, person detection, incidents and visits. |
| ![Weather view with current conditions, a 24-hour chart and a seven-day outlook](docs/images/sentient-dashboard-weather.webp) | ![Mind view with self-checks, a knowledge graph, response times and current thoughts](docs/images/sentient-dashboard-mind.webp) |
| **Weather.** The next 24 hours, seven days, daylight and collections, with an optional rain radar. | **Mind.** Self-checks, response times, thoughts and lessons. |

Core also lists what needs attention, such as a low battery or a device that has gone offline, and says what is wrong. Tap a tile for its controls. You can choose the tiles, their order and the light and device groups.

![The Security pop-up over the dashboard, with a sweep of the doors and windows, the alarm keypad and each contact](docs/images/sentient-dashboard-popup.webp)

## The 3D house

An optional **House view** beside the dashboard shows your home as a 3D model, lit by its real lights, with its gardens around it and its cameras and open doors, windows and gates marked. The sun and the moon stand where they really are, behind the day's cloud. Tap the house and it opens into its floors.

Blinds, curtains, shutters and garage doors stand on it as they really are, and a tap moves them. Add one to a window in **Edit house layout**, where you'll also find appliances, garden pieces, cars, steps and solar panels to place.

![The house as a closed 3D model in the rain, with two open windows and a camera marked, a fenced garden with a shed, pond and trampoline, and the orb beside it](docs/images/sentient-house-view.webp)

![The house opened into two floors either side of the orb, with furnished, lit rooms, a button for each light and the day's activity along the bottom](docs/images/sentient-house-view-open.webp)

Tap a room to light it, slide across it to dim, or drag along the bottom to look back over the last day. Looking back never switches anything. There are four views:

- **Light:** each room at its real brightness and colour, with the lamps and plugs in it.
- **Warmth:** every room's temperature, which is coolest, and the heating.
- **Watch:** open doors and windows, where something last moved, and the ground each camera covers. Tap a camera for its live picture.
- **Mind:** what Sentient remembers, in the room it's about.

When a Frigate camera placed on the layout sees somebody outside, a figure stands where their feet are and walks as they do. It only goes where a camera really saw them, has no name, and leaves a “last seen here” mark for a minute after they’ve gone. If their feet are out of the picture, the camera’s area lights up instead.

Any room opens up close with its own controls. Tap a garden's name to open that too.

Come home and it can play back what happened while you were out: the house turns to each place, with the camera's clip beside it and Sentient telling the story. Tap **Why?** on an alert to see what Sentient saw, what it did, and why it spoke or kept quiet.

![Six pictures: rooms coloured by temperature, movement and cameras, memories as points of light, a living room and a child's room with a bunk bed up close, and the garden with the area its camera covers](docs/images/sentient-house-view-lenses.webp)

The first layout comes from your Home Assistant floors and areas, with rooms furnished to suit what they are. In the editor you can make it match your home:

- **Rooms:** drag, resize, add or remove rooms and floors, with gardens at the back and the front.
- **Gardens:** drag the corners to draw the real shape, add higher and lower parts with steps between them, and choose what the ground is made of. The automatic fence round a garden can be switched off.
- **Outside:** painted, brick, stone or boarded walls, and a colour for the roof and the doors.
- **Doors and windows:** put them where they are, including gates in the fence and shed doors, and choose the sensor for each.
- **Furniture:** 27 kinds, from corner sofas to bunk beds, to drag, turn and resize.
- **Things:** place lights, plugs, stairs, sheds and ponds. Set where each camera is fixed, which way it looks and how far it sees.

![The layout editor twice: the Furniture tab with a floor plan of furnished rooms, and the Things tab with lights, plugs and three cameras with the areas they cover](docs/images/sentient-house-view-editor.webp)

**New look (off until you switch it on).** **Settings → System → This page → New 3D house look** draws the rooms solid, moves the orb to the bottom corner, and adds buttons for one floor and a **Look** menu with three styles (Neon solid, Warm home, Blueprint). Switched off, the house is drawn as before. Edit house layout also has a **wall tablet** and a **wall speaker** to hang on your walls; a wall speaker can be given its media player.

**Off until you switch it on**, in **Settings → System → This page → House view**. **Cameras in the House view** has its own switch, and a camera appears only once you've put it in place. To show one room only, for a tablet in a bedroom, give the house card `house_room:` with the room's area id or its name. To use only the house on your own dashboard, add `/sentient_frontend/sentient-dashboard-card.js` as a dashboard resource (JavaScript module), then a card with `type: custom:sentient-dashboard-card`, `view: house` and `back: /your-dashboard/page`. Use `house_view: interior` to open the floor plans on load and optionally `house_floor: Upstairs` (the exact saved floor name, or a zero-based floor index) to show a single floor. Omit both for the exterior and all floors when opened. On regular dashboard views, `house_height: 640` (480–1600 pixels) sets the embedded card’s height. The **Sentient 3D House** card is also available in the card picker (the resource is registered automatically for storage-mode dashboards; for YAML-mode resources use the same module), or use `type: custom:sentient-house-card` directly (no `view: house` needed). The Technical equipment view under More shows linked equipment and opens its Home Assistant details without switching it.

## Cards and wall tablets

Three more cards work on any Home Assistant dashboard. [Card set-up](docs/SETUP.md#4-dashboard-cards)

**Screen** (`custom:sentient-screen-card`) turns a wall tablet into the house's display. It is calm most of the time, and changes by itself for an alert, a notice or the morning.

![Four states of the Screen card: the house at a glance, a red alert with a garden camera, a parcel notice with the front door camera, and a good morning summary](docs/images/sentient-screen-card.webp)

**Hub** (`custom:sentient-hub-card`) puts a talk button, the last thing said, your speakers, quick buttons, today's numbers and a feed in one card.

<img src="docs/images/sentient-hub-card.webp" alt="The Hub card: a talk button, the last thing said, three speakers, quick buttons, what's next, today's numbers and a feed" width="560">

**Shows** (`custom:sentient-shows-card`) has a button for each light show you've chosen.

<img src="docs/images/sentient-shows-card.webp" alt="The Shows card with buttons for disco, party, rainbow, chill, Halloween and Christmas, with Christmas running" width="560">

## On a phone

The dashboard, the 3D house and the Sentient page each have their own phone layout.

![Four phone screens: the dashboard, the 3D house with one floor above the other, the Overview and the Mind tab](docs/images/sentient-phone.webp)

## Settings and set-up

Every switch is in one place, grouped by topic and searchable. Recent changes can be undone. The **Set-up wizard** fills in speakers, rooms, AI and cameras from your own house.

![The Settings front page with the set-up wizard, Setup doctor and backup, then groups of settings and recent changes with undo buttons](docs/images/sentient-settings.webp)

**Setup doctor** checks the AI, voice pipelines, speakers, cameras and folders, and tells you what to fix.

![Setup doctor with 13 of 14 checks passed and advice about a speaker whose volume is set to zero](docs/images/sentient-setup-doctor.webp)

You can download or restore everything Sentient knows, or have a backup made every week.

## House health and repairs

- **House health** lists low and fading batteries, devices offline, stuck sensors, duplicates, failed integrations and waiting updates, with a score out of 100 and what would raise it.
- **Repairs.** It can reload an integration that has failed, or fix an automation that points at a renamed device. It asks first unless you say otherwise. Locks, alarms, sirens and valves are only ever reported.
- **It checks itself.** It times every speaker, records where the voice went wrong and grades its own answers each night. A fault it can't fix is written up with the evidence, for you to pass on.
- **What's in use.** The **Features** page shows which features are working, which have gone quiet and which are off.

**Off until you switch it on:** the overnight self-test, automatic repairs without asking, weekly backups, and checks for new Sentient versions.

## When the internet goes down

Use the **With backup** agent in your Assist pipeline. If your AI can't be reached, simple commands go straight to Home Assistant's own agent, and common questions, such as whether the house is locked up, are answered from the house itself.

**Off until you switch it on:** Sentient's own speech-to-text and text-to-speech, each with a main engine and a local backup such as Whisper or Piper.

[Voice and backup set-up](docs/VOICE_CONTROL.md) · [Language and recovery](docs/LANGUAGE_AND_RECOVERY.md)

## Install

**Requirements.** Home Assistant **2025.10 or newer**. For voice, configure a compatible Home Assistant conversation agent that can use Assist tools. Google Gemini, OpenAI and Ollama are examples. Spoken output needs a supported Assist satellite or media player and voice setup. Camera analysis and many background AI features also need a compatible **AI Task** entity. Provider fees and model capabilities depend on the integration you choose.

1. On **2026.11 or newer**, open **Settings → Marketplace** and install **Sentient**. On **2025.10–2026.10**, search for it in **HACS**, download it and restart Home Assistant.
2. If setup hasn’t started, open **Settings → Devices & services → Add integration → Sentient** and give your assistant a name. That’s the whole first step.
3. For standard voice setup, open **Settings → Voice assistants**, select the conversation agent and enable **Sentient** alongside **Assist** under **Control Home Assistant**. Follow the dedicated instructions if you want enforced confirmation via a separate guarded agent. [Guarded voice setup](docs/VOICE_CONTROL.md#enable-enforced-confirmation)
4. Open Sentient’s sidebar. The **Set-up wizard** opens by itself: press **Use everything suggested** to fill in speakers, rooms, the AI and cameras from your house in one go, or step through it. **Setup doctor** checks the configuration and points out missing inputs. [Full set-up guide](docs/SETUP.md)

Install updates through Marketplace or HACS and restart Home Assistant when prompted. [Update behaviour](docs/UPDATES.md)

## Privacy, cost and control

- **Choose what participates.** Rooms, speakers, cameras and devices come from your Home Assistant setup. Review which entities your agents can access and which optional features are enabled. Guest mode can limit personal context and announcements. [Permissions and guest behaviour](docs/VOICE_CONTROL.md)
- **Know what a provider can receive.** Depending on the enabled feature and request, your configured provider may receive relevant device states, memory, document excerpts or images. When privacy logging is enabled, **What leaves the house** shows usage metadata for Sentient’s outbound AI tasks and searches. Background budgets apply to eligible Sentient work. Interactive requests and the provider’s own billing or retention follow separate rules. [AI work and limits](docs/AI_WORK_REVIEW_0983.md)
- **Enable enforced confirmation where you need it.** **Sentient guarded** checks supported device actions through its dedicated agent and requires a separate confirmation for sensitive actions. That enforcement applies to requests routed through that setup. Device verification uses states reported to Home Assistant. [Supported actions and boundaries](docs/VOICE_CONTROL.md#enable-enforced-confirmation)

## Actions

Send an announcement from any Home Assistant automation that can call `sentient.say`.

```yaml
actions:
  - action: sentient.say
    data:
      message: The washing has finished.
      priority: low
```

All actions are in the `sentient` domain. The main groups:

| Area | Actions |
| --- | --- |
| Speaking | `say`, `ask`, `remind`, `dismiss_reminders`, `hush` |
| Memory | `remember`, `forget`, `tidy_memories` |
| Watches and follow-ups | `watch`, `cancel_watch`, `follow_up`, `cancel_follow_up`, `notice`, `wonder` |
| Routines | `run_routine`, `adopt_routine`, `forget_routine` |
| Summaries | `briefing`, `weekly_report`, `morning_card`, `look_ahead` |
| Screens | `show_on_screen`, `clear_screen` |

Others cover `party`, `game`, `stop_reading`, `set_asleep`, `maintenance_done` and `check_now`. Open **Developer tools → Actions** for the fields supported by your installed version. [Action definitions](custom_components/sentient/services.yaml)

Spoken reminders requested by voice repeat every 15 seconds for up to 15 minutes by default. Change the interval and duration for new reminders in **Settings → Memory & learning**, or specify them by voice, such as “Remind me in 20 minutes to check the pizza, every two minutes for ten minutes.” Say “just once” for a single announcement. Say “yes, I know” or “stop reminding me” to end active repeats and keep upcoming reminders scheduled.

In automations, set `repeat: true` on `sentient.remind` and optionally override `repeat_seconds` and `duration_seconds`. Call `sentient.dismiss_reminders` to stop active repeats. The **Repeat spoken reminders** setting controls repeating reminders for the whole house.

## Moving music between speakers

In **Settings → Voice → Conversations**, turn on **Move or share playing music**. With Music Assistant selected and both of its speakers exposed to Assist, say “Move the music from the lounge to the kitchen” or “Also play the lounge music in the kitchen”. If just one speaker has an active queue, you can leave out the source. Use the speaker's full name when a room has several players.

A move carries the current Music Assistant queue and its position. A paused queue moves without starting playback. Use an idle, ungrouped destination and an individual source speaker on the same server. Adding a speaker requires a powered-on destination, a reported compatible pair on the same Music Assistant provider, and a single native audio output per speaker. This avoids grouping that would switch the source's audio output mid-track. Existing groups and Alexa playback are outside this setting. Turning it off disables the commands. Sentient stores no listening history for them.

## Voice recognition setup

Speaker matching is optional. **Sentient Voice Recognition** needs a separate integration and supported audio. **Ground Control Voice Match** uses compatible Kiosk Satellites and a configured Assist pipeline. These matches can personalise replies or scope memories. Actions that need a signed-in account or confirmation still require it. [Sentient Voice Recognition](https://github.com/conahmorgan2304/sentient-voice-recognition#ask-sentient-who-is-speaking) · [Ground Control setup](docs/PERSONAL_ASSISTANCE.md#use-ground-control-voice-match)

## Languages

The sidebar, cards and many built-in phrases follow the Home Assistant language where a translation is available. Speech recognition and spoken replies depend on the STT, conversation and TTS integrations in your pipeline. Translation corrections are welcome. [Language setup and limits](docs/LANGUAGE_AND_RECOVERY.md) · [Frontend translation files](custom_components/sentient/frontend/i18n)

## Checking a new version against your own house

The repository tests integration behaviour and opens the sidebar and dashboard in a browser with demo data. The replay benchmark can compare two versions against the same recorded day, using a simulated clock and mocked device actions and AI calls. Keep your own replay exports private. [Replay runner and usage](scripts/replay.py) · [Validation workflow](.github/workflows/validate.yml)

## Roadmap and release notes

See the [roadmap](docs/ROADMAP.md) for feature history and plans and [GitHub releases](https://github.com/conahmorgan2304/sentient/releases) for published versions. Report reproducible problems or suggest improvements in [GitHub Issues](https://github.com/conahmorgan2304/sentient/issues).

## Contributing and licence

Pull requests are welcome. Read [CLAUDE.md](CLAUDE.md) and [AGENTS.md](AGENTS.md) first: they cover the project principles, tests, translations and release notes. Sentient is released under the [MIT licence](LICENSE).
