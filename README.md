# Sentient

**The household brain for Home Assistant: it remembers, speaks in the right room and notices what's going on.**

Home Assistant knows what every device is doing. Sentient adds what usually sits between them: memory, judgement and a voice. Ask whether the kitchen window is still open and it checks. Have a reminder spoken in the room you're using, not the whole house. Hear what changed while you were out, or ask why the heating came on.

- **It remembers.** Household facts, preferences and corrections are shared between your Assist agents, and you can review, edit or forget them from the sidebar.
- **It speaks sensibly.** Announcements go to the room you are in, respect quiet hours, avoid repeating themselves and wait their turn when someone is talking. Questions can reach you on a speaker, the Companion app or Telegram.
- **It notices and learns.** Sentient watches the readings you choose, spots routines and odd one-offs, and offers them back to you as a suggestion to accept or refuse.
- **It looks after the house.** Doors, windows, cameras, heating, appliances, bins, batteries and parcels each get an optional, switchable feature, plus a timeline of what happened and a health check that tells you when something has gone quiet.
- **It shows its working.** A Mind page and **What leaves the house** show what it has learned, what it is wondering about and which AI requests it has made.

Assist agents with Sentient enabled share the same memories and tools, and automations can use the same speech rules through Home Assistant actions. Sentient uses the AI provider you already configure in Home Assistant and needs no separate Sentient account or API key. Every feature is optional and has its own switch in **Settings**.

[![Open Sentient in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=conahmorgan2304&repository=sentient)

[Install](#install) · [What it does](#what-it-does) · [Screenshots](#screenshots) · [Actions](#actions) · [Set-up guide](docs/SETUP.md) · [Résumé en français](README.fr.md)

![Sentient Dashboard Core view showing door status, lights, heating, weather and voice nodes around the central Assist control](docs/images/sentient-dashboard.webp)

*The optional Sentient Dashboard Core view, shown with demo data.*

## What it does

### Voice and announcements

- **Give Assist a shared memory.** Ask a configured agent to remember which day the bins go out, then recall it from another agent with Sentient enabled. Review, edit or forget saved memories from the sidebar. [Set-up guide](docs/SETUP.md)
- **Speak where it makes sense.** Send a reminder or an automation announcement through Sentient. It can choose from configured speakers using recent room activity, respect quiet hours and suppress duplicates. Room selection depends on the sensors and areas you set up. [Room and speaker setup](docs/SETUP.md#3-rooms) · [Delivery diagnostics](docs/VOICE_DELIVERY.md)
- **Follow a conversation.** With conversation sessions enabled, supported Assist pipelines can keep context for an “And upstairs?” or ask which device you mean. The *With backup* agent can route eligible requests to a backup if the main agent fails. Live listening, response quality and latency depend on your pipeline and provider. [Conversation and backup setup](docs/VOICE_CONTROL.md) · [Device clarification](docs/SPECIFIC_CLARIFICATION.md)
- **Use supported Echo speakers.** Alexa Media Player can handle Echo announcements. Asking Sentient questions through Alexa uses a separate skill setup. [Alexa setup](docs/ALEXA.md)

### Around the house

- **See what happened.** The Timeline records selected changes, announcements, watches and events. Ask about a change and Sentient can use the readings and history it has. Some causes remain unknown when Home Assistant has no matching record. [Behaviour explanations](docs/BEHAVIOUR_EXPLANATIONS.md) · [Current house context](docs/CURRENT_HOUSE_CONTEXT.md)
- **Set reminders, watches and routines.** Ask for a timed or device-state reminder, set a schedule, or build a named routine. Optional learning looks for recurring patterns in selected device history and can offer a routine for you to adopt. [Routines and optional setup](docs/SETUP.md) · [Learned automation and limits](docs/LEARNED_AUTONOMY_REVIEW_0986.md)
- **Message by Telegram.** Send a Telegram message or voice note by voice, mirror watches and reminders to a chat, have Sentient's questions arrive there with Yes and No buttons instead of being spoken, or chat with Sentient in a private Telegram conversation using the included blueprint (the blueprint needs Home Assistant 2026.7 or later). Uses Home Assistant’s Telegram bot integration. [Telegram setup](docs/TELEGRAM.md)
- **Bring cameras into the conversation.** With compatible cameras and an AI Task entity, ask about a current image or set up a watch driven by sensor events. Frigate can supply events and clips when configured. Camera and model results can be incomplete, and an earlier event describes what was recorded at the time. [Cameras and AI Tasks](docs/SETUP.md#2-an-ai-task-entity-camera-and-background-jobs) · [Frigate events](docs/SECURITY_EVENTS_09812.md)
- **Add the tools you’ll use.** Optional features cover heating schedules, motion lights, appliance reminders, energy summaries, water, gas and heat meters (with a warning when the water looks like a leak), books, recipes and document search. Personal features include ringing a linked Companion phone, zone and departure reminders, and account-scoped memories. Each feature needs its own inputs and setup. [Set-up guide](docs/SETUP.md) · [Personal assistance](docs/PERSONAL_ASSISTANCE.md) · [Feature notes](docs/ROADMAP.md)

## Screenshots

These screenshots show the current Sentient frontend with a demo household (the Sentient repository's own test data, not a real home). The devices, readings and controls you see depend on your configuration.

### House

The **House** tab brings rooms, heating and energy readings together with shortcuts to routines, alarms, motion lighting and maintenance.

![Sentient House tab with two rooms, heating status, routine and alarm editors, and energy usage](docs/images/sentient-house.webp)

### Settings

**Settings** groups controls by topic and includes search, a set-up wizard, Setup doctor and backup. The same sidebar also has **Overview**, **Mind**, **Security** and **Timeline** tabs.

![Sentient Settings home with search, setup tools, and Voice, Speaking, System and optional feature groups](docs/images/sentient-settings.webp)

<details>
<summary>See Setup doctor</summary>

Setup doctor flags missing inputs and shows what to check next. In this demo it shows that the speaker is available and the voice pipeline and AI still need setting up.

![Setup doctor showing example configuration checks for a voice agent, an AI Task entity and a speaker pipeline](docs/images/sentient-setup-doctor.webp)

</details>

### Dashboard and cards

Enable **Settings → System → This page → Enable Sentient Dashboard** to add a separate dashboard with **Core**, **Thermal**, **Vision**, **Weather** and **Mind** views. The side panels show what needs attention, who is around, the music playing, system vitals and the next collections. It displays configured Home Assistant data, can open Assist from the centre orb (or run your own script, button, automation or scene) and makes no AI calls itself. An optional **House view** shows your home as a 3D model lit by its real lights, one tap from the dashboard, with a layout you draw yourself. To put the house on a dashboard of your own, add `/sentient_frontend/sentient-dashboard-card.js` as a dashboard resource (JavaScript module) and use the card `type: custom:sentient-dashboard-card` with `view: house` and `back: /your-dashboard/page`. You can also add the **Hub**, **Screen** and **Shows** cards to your own Home Assistant dashboards. [Dashboard and card setup](docs/SETUP.md#4-dashboard-cards)

| | |
| --- | --- |
| ![Thermal view with a temperature dial, set-point and mode buttons and a grid of rooms](docs/images/sentient-dashboard-thermal.webp) | ![Weather view with current conditions, a 24-hour chart, daylight arc and a seven-day outlook](docs/images/sentient-dashboard-weather.webp) |
| **Thermal.** A dial with set-point and mode buttons, plus every room's temperature and humidity. | **Weather.** Conditions, the next 24 hours, daylight, a seven-day outlook and an optional rain radar that loads only when you tap it. |

![Mind view showing self-checks, reasoning quality, a knowledge graph of what Sentient has learned and its current thoughts and lessons](docs/images/sentient-dashboard-mind.webp)

**Mind.** Self-checks, how well its reasoning has held up, what it has learned and what it is wondering about.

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
