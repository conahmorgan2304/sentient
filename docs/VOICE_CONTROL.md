# Conversation sessions, guarded control and security evidence

These additions are opt-in. Existing Assist + Sentient agents keep their current behaviour unless you enable them. No realtime API is required: your existing speech recognition, conversation model and TTS are used. The control checks, sessions, undo and incident grouping do not make their own AI calls.

## Set up conversation sessions

1. In Sentient Settings → Voice backup, select your main AI conversation agent.
2. Point the Home Assistant Assist pipeline at **<persona> with backup**.
3. In Sentient Settings → Voice, enable **Conversation sessions**. Start with the 60-second inactivity timeout.
4. Ask for information, security, health or system status, or say “let's talk” or “help me sort the heating”. The voice keeps the same topic, selected devices and unanswered question across turns. “And upstairs?” is interpreted with that context; ambiguous targets should still be clarified.
5. A completed single command stops listening unless **Sentient's spoken reply ends in a question**. This is based on the reply, not a question mark in your request or a provider's keep-listening flag. Clarification and confirmation questions reopen listening.
6. Information, security, health and system discussions stay open. After an answer, Sentient asks “Is there anything else you'd like to know?” unless its answer already ends in a question. Once a discussion is active, a command within it does not end the discussion.
7. Say “no thankyou”, “no, thank you”, “that's all”, “that is all”, “enough”, “that's enough”, “stop listening”, “stop”, “nothing else” or “no thanks” to finish. These must be standalone endings: “stop the vacuum” remains a device command. Ending cancels pending actions. Errors and empty replies do not reopen listening.

Clear commands and information questions are routed locally; less obvious wording can be classified through the existing model's session tool. There is no extra classification model call. The session tracks its goal, selected entities, missing details and task state. Clarification replies keep the previous goal; the model can refine it for corrections. Task completion does not close an active discussion. Target interpretation and correction quality still depend on the conversation model, and expired confirmations are never restored.

Follow-up listening uses Home Assistant's `continue_conversation` signal. Your satellite/pipeline must support it. The physical microphone's silence timeout is controlled by the device; Sentient does not keep it permanently open. Active session context and action permissions expire lazily when inspected or used after the configured timeout. With Conversation sessions enabled, bounded unfinished discussion bookmarks can be resumed for up to 24 hours as described below. Restarting or reloading Sentient, or changing its settings, discards sessions, pending actions, topic bookmarks and conversation diagnostics. Expiry does not delete your underlying AI agent's own chat history.

Managed sessions use completed responses rather than streaming so Sentient can apply the final listening decision and replace an unsafe model confirmation before it is spoken. This may increase perceived response time compared with streaming.

The Mind section shows the current goal, unanswered question, missing details, why listening continued or stopped, and whether undo is available. Sessions are isolated by conversation ID, device, satellite and Home Assistant user; there is no automatic hand-off to a different speaker. Voice recognition is not speaker identification.

## Enable enforced confirmation

Use a **dedicated AI conversation agent** if you want to retain another agent's unrestricted routines and scenes.

1. Configure an OpenAI Conversation, Google Generative AI Conversation, or Ollama conversation agent.
2. Under that agent's **Control Home Assistant**, select **only Sentient guarded**. Remove both **Assist** and the ordinary **Sentient** API from this agent. Native device-control APIs would bypass this guard.
3. Choose that agent as Sentient's main voice agent, keep the pipeline on **<persona> with backup**, turn off the pipeline's **Prefer handling commands locally**, and enable **Enforced voice confirmation** under Sentient Settings → Voice.
4. Expose the intended entities to Assist in Home Assistant. Guarded actions also check the Home Assistant user's entity-control permission when a user ID is present.
5. Try an exposed light first. For a lock or cover, Sentient reads the exact requested action and waits for a separate “yes”, “yes please”, “confirm”, “go ahead” or “do it”. “No” or another request discards the pending action.

The guard is enforced in code: a model-supplied `confirmed: true` cannot authorise anything. A pending batch expires after 60 seconds (or earlier when the session expires), belongs to that conversation/speaker/user, and is consumed before execution. The device state and permissions are checked again. If a device changes while waiting, ask again. A new request cannot silently replace a pending batch.

Always-confirm actions are locks, opening/closing covers, starting a vacuum, turning on a switch, and raising a thermostat more than 2°C/3.6°F or above 22°C/71.6°F. Light changes, fan on/off, stop/off actions and smaller heating adjustments run without confirmation. The ordinary “Ask shall I before” setting remains an AI instruction on the original API; the guarded API has the minimum checks above regardless of that setting.

Guarded control deliberately supports explicit light, switch, fan, lock, cover, thermostat and vacuum operations. It does not execute scenes, scripts, alarm arming/disarming, arbitrary services, adopted routines or rule creation. Scene-like lighting can be expressed as explicit light settings, which are eligible for undo. Memory, questions, reminders, watches, briefings and incident queries remain available. Some other device types are not supported yet.

Ask which effects an exposed light supports, or ask to set one by name. Sentient uses the effect list reported by that light, sends the effect on its own, and confirms it when Home Assistant reports the selected effect. A light may advertise a named option for steady lighting.

A wrong API selection or an unsupported agent fails closed with setup instructions. In guarded mode, an AI error or timeout **never replays the request on the backup agent**: a partly completed action must not run twice. Already completed actions are not automatically rolled back. State reports are checked briefly after each call and labelled **verified**, **attempted** or **failed**. “Verified” means the device reported the target state, not independent physical proof. Home Assistant can handle custom sentence-trigger automations before calling the conversation agent, even with local intent preference off. Remove any conflicting sentence triggers for guarded actions. These triggers, other pipelines and existing automations remain outside this guard; Sentient cannot intercept requests that never reach its agent.

## Undo light changes

Enable **Undo recent light changes** under Voice, with guarded control enabled. Say “undo that”, “undo what you just did” or “put it back”.

The most recent action turn's verified lights are restored to their previous on/off state, brightness and supported colour setting. Changes from multiple control calls in that turn are grouped. Undo is scoped to the same conversation/speaker/user, lasts at most five minutes and also expires with the shorter session timeout. Devices changed since the action are skipped; exposure and permissions are rechecked. Locks, covers, heating and appliances are never rolled back. A restore request is reported as attempted rather than claiming unverified success.

After an effect change, Undo can turn a previously off light back off or request its previous effect by name if the light still advertises it. If the light was on and Home Assistant reported no previous effect, Undo skips that light.

## Evidence and uncertainty

Enable **Explain evidence and uncertainty** under Voice. The prompt tells the model to separate observations, inferences, attempted actions and verified reports. Guarded device queries provide report timestamps, ages and unknown/unavailable states. Security checks include the last usable reading cached locally for up to 1,000 security entities, including after a restart.

Name a device, area or diagnostic sensor to ask for its current status. Sentient can read ordinary Home Assistant diagnostics outside Assist's control list while respecting the account's read permissions. For a replacement battery, ask “What type of battery does the bathroom thermostat take?” Sentient reports levels and replacement details recorded in Home Assistant, including Battery Notes when installed. It needs five daily readings across at least four days after a large rise before it can estimate battery life again.

With **Unified household evidence lookup** enabled, an investigation of a specific diagnostic sensor can use the last 24 hours of Home Assistant Recorder state changes when those records are available. The result shows the Recorder time window alongside Sentient's own ledger and timeline.

An unavailable lock or opening sensor prevents an “everything is secure” answer even when the option is off. A house with no security sensors is also unknown. An old but unchanged event-driven contact sensor is not automatically labelled stale just because it has been quiet. The stored last-known reading never overrides a current unknown state.

## Group security incidents

Enable **Group security incidents** in Sentient Settings → Safety & security. Select entry-contact entities and person sensors in Camera security; enable Camera security itself for alerts. The incident collector groups those sensor changes, camera-security alerts and available clip summaries. It does not analyse new video or identify people by itself.

Related events within three minutes are put in one episode. This is a possible temporal link, **not proof of the same person**. Ambiguous matches are kept separate; delayed clips must match a known camera and the original event time. All evidence is retained even when a repeated alert is suppressed. Alerts repeat only for escalation from night detection to an unconfirmed entry route or loitering, or for a new incident. Smoke, CO and other critical alerts are unaffected.

The Mind section shows recent incident evidence. Ask “what happened after the gate opened?” or “what happened in the garden?”; the `sentient_incidents` tool returns the grouped records and uncertainty. Records are stored locally, retained for seven days and capped at 100 incidents with 50 evidence entries each. Switching the feature off stops new collection and hides its results; stored records age out when next loaded or accessed.

## Validation limits

Automated tests cover session isolation/expiry, separate-turn confirmation, exact pending batches, permissions, changed devices, cancellation, failure without fallback, safe undo, unavailable readings, incident correlation, escalation and retention. Live microphones, STT accuracy, TTS latency and physical device behaviour still need checking on your installation before relying on them.

## Share music on a saved Music Assistant sync group

Turn on **Move or share playing music** in Voice settings. Say “Play this on the Downstairs pair too” or “Move the paused music from the lounge speaker to the Downstairs pair”. Use the sync group's exact name or Assist alias. If more than one queue is active, name the source speaker as well.

Sentient can hand the queue from an individual speaker into a fixed **Sync Group Player** configured in Music Assistant 2.10.14 or 2.10.15. The group must include the source speaker, have an empty queue, and report all its members in both Music Assistant and Home Assistant. Members must be available, use the same native player provider and output, and be free of other playback groups. Each additional member must be idle. This path covers position-aware tracks from the official Local Files, Spotify and YouTube Music providers in these versions.

Sentient checks Assist exposure, permissions, never-touch rules and room quiet times for the group and every speaker. During house quiet hours, a playing handoff requires every member to already report a volume at or below the configured night volume. A paused handoff parks the queue with autoplay off so it can be resumed later in Music Assistant.

Music Assistant owns the transfer. It takes the current playback position for a playing track or the saved resume position for a paused track. Sentient confirms playing only when the group owns the transferred queue and every member reports taking part. A parked queue can be confirmed while the speakers are idle. If the reports are incomplete, Sentient says the request was accepted and the change is unconfirmed. [Home Assistant's transfer handler](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/components/music_assistant/media_player.py#L676-L699), [Music Assistant's queue transfer](https://github.com/music-assistant/server/blob/2.10.15/music_assistant/controllers/player_queues/controller.py#L968-L1088), [fixed sync group membership](https://github.com/music-assistant/server/blob/2.10.15/music_assistant/providers/sync_group/player.py#L114-L131).

Dynamic, universal and Home Assistant helper groups, live radio, and adding a speaker to an already-playing group are outside this feature. Extending it needs a versioned provider API that exposes the full affected membership and queue owner, and a hardware run showing a non-zero playing position carried across, every intended speaker joining, and a paused queue staying silent and later resuming at its saved point. The named-group tests use synthetic speakers and service reports.

## Conversation replay checks

Run `pytest -q tests/test_conversation_replay.py` to replay commands, clarification replies, information discussions, topic changes and explicit endings without a microphone or an extra model call. The assertions check the spoken follow-up, retained goal, task state and listening decision. These deterministic tests cover the controller policy, not live model interpretation or microphone behaviour.

## Corrections and conversational troubleshooting (0.64.0)

A correction such as “no, the landing”, “I meant the other light” or “actually, the lamps” carries the previous goal, selected entities, pending proposal and last recorded guarded action into the next turn. The model refines that task or asks for a precise target; it must not guess an ambiguous device. A corrected pending proposal replaces the old one and needs its own confirmation when sensitive.

If a guarded action was already sent, Sentient reads back its recorded outcome before the correction proceeds. A replacement device action requires a fresh confirmation even for lights. Say “undo that” first to request restoration of eligible lights; this cancels the replacement proposal, skips subsequently changed lights, and never restores locks, covers or appliances. Ask for the corrected action again after undo. There is no automatic rollback. Ordinary unrestricted Assist actions are not recorded by this guarded controller, so acknowledgement and correction handling for those actions depend on the underlying agent.

For “why didn't the gate announcement play?”, the existing `sentient_why` tool now returns source-labelled timeline entries, incident evidence when enabled, current readings, cached health issues, delivery failures, explicit gaps and one useful next question. The session remembers the investigation subject for follow-ups. New investigation calls retrieve fresh evidence; a stored summary is not presented as current state.

A held message's recorded reason applies to that message only. A sent message is not proof it was audible. Matching words or nearby events do not establish a shared cause, and a current unavailable sensor cannot prove it was unavailable earlier. No matching record means missing evidence, not that nothing happened. The tool reads only retained local records, does not run a live hardware probe, and does not change devices or settings. Results and time windows are bounded; model interpretation and speech still require live testing.

## Resume an unfinished topic (0.65.0)

With **Conversation sessions** enabled, say “back to the gate issue”, “let's get back to the heating”, or “continue our conversation”. This uses bounded in-memory bookmarks from the same device, satellite and Home Assistant user. If several topics match, Sentient asks which one; answer with the topic or “first”, “second” or “third”. “Resume the vacuum” remains a device command.

A bookmark contains the discussion subject, goal, selected entities, previous reply and unanswered question. The previous reply is historical model output, not verified current fact. Resumption starts fresh agent history, reads current exposed entity states subject to user read permissions, and asks what to check next. It does not call the model or control a device in the resumption turn. Other evidence is fetched when the next question needs it.

Pending actions, confirmations, undo records and earlier action outcomes are never restored. A bare “yes” immediately after resumption asks for a new explicit request. Archived discussion text is not permission to execute an action.

Bookmarks are kept for at most 24 hours, with a maximum of eight per device/satellite/user scope and 40 overall. Ordinary completed commands and pending confirmations are not bookmarked. Explicit endings such as “that's all” remove the current discussion's bookmarks. Reloading, restarting or changing settings clears them. Guest mode prevents resumption and new bookmark/diagnostic collection; unidentified requests with no device, satellite or user cannot resume topics. This is scoped context, not voice identification or automatic cross-speaker hand-off.

## Conversation diagnostics

The Mind panel shows the last three exchanges, with an expandable reply, interpreted goal, selected entities, and the reason listening continued or stopped. The Mind sensor exposes the latest ten diagnostic records. These are recorded controller decisions, not a model's internal reasoning.

Diagnostics retain at most 40 exchanges for 24 hours in memory, with truncated request/reply text. They are hidden while guest mode is enabled and excluded from Home Assistant recorder along with the live voice-session attribute. The underlying conversation provider and other Home Assistant logging may retain their own history independently.

Replay tests cover timeout resumption, ambiguous topics, owner isolation, expired bookmarks, current readings, revoked exposure, pending-action exclusion, bare-yes rejection, guest privacy and storage limits. Live model interpretation and microphone behaviour still need installation testing.

## Ending a discussion reliably (0.65.1)

Stop detection tolerates punctuation, repeated spaces, “thankyou”/“thank-you”, and addressing the configured persona by name. “No thankyou”, “No, thank you”, “that's enough”, “I'm finished” and similar complete endings are handled locally: no model call, no new anything-else question, and listening stops. Pending confirmations and the current discussion's bookmarks are discarded.

A bare “no”, “nope” or “nah” closes a generic anything-else follow-up. After a specific question such as “Can you hear the kitchen speaker?”, it remains an answer for the model to interpret. Corrections and commands such as “no, the landing” or “no thanks, check the gate instead” are not swallowed as sign-offs.

## Unlocking by voice (0.98.14)

Enforced voice confirmation can lock doors and close covers as before. **Unlocking a door by voice is its own setting, "Allow unlocking by voice", off by default**, because the separate "yes" does not prove who said it. With it off, an unlock request is refused with a plain explanation; locking is unaffected. Turning it off keeps no data and changes nothing already saved.

## Who can open the Sentient page (0.98.14)

"Only administrators can open this page" (Settings, This page) hides the sidebar page from other users and makes the page's read-only commands refuse non-administrators. It is off by default so the household keeps access; it deletes nothing.

## Room-to-room conversation handoff

Enable **Room-to-room conversation handoff** under **Settings → Voice**, alongside **Conversation sessions**. After discussing heating on one device, ask another device using the **Sentient with backup** Assist agent “carry on with the heating”. Each request needs a device or satellite identifier and the same active Home Assistant user account. Internal system accounts cannot transfer discussions. A shared wake word cannot identify a person. If a voice pipeline supplies a device without a user ID, same-device resume remains available and handoff is unavailable.

A matching bookmark supplies the topic and entity references. Sentient checks each entity's current Assist exposure and read permission, speaks fresh Home Assistant reports, and starts a fresh conversation. It leaves the old transcript and action permissions behind. If several topics match, include more detail in the handoff phrase. Guest mode blocks handoff.

## Verified downstairs bedtime

Enable **Verified downstairs bedtime** under **Settings → Quiet & rooms**. Select individual lights and door, window or other opening contacts exposed to Assist. Use **Sentient with backup**, with or without Conversation sessions. Sentient only attempts to switch off lights, checks the Never touch list and applies the caller's Home Assistant permissions. Contacts are read only.

Say “run downstairs bedtime”. Sentient checks the reported result and names outstanding checks, such as an open door, an unavailable contact or a light that has yet to report off. Ask “downstairs bedtime status” to recheck the same configured steps. Status checks do not send commands. “Cancel downstairs bedtime” clears the check without undoing any earlier light changes. A fresh explicit start can retry outstanding lights.

Checks stay in memory for up to two hours, scoped to the initiating Home Assistant user or, for a request without a user ID, the initiating Assist device/satellite. Turning off the feature, changing settings, entering Guest mode, forgetting recent data, or restarting clears the checks. The task uses local Home Assistant reports and does not need a model to plan, run or verify the task. Existing spoken translation settings still apply.

## Speaking replies as they're written (1.3.1, trial)

Home Assistant can start speaking a long reply while the AI is still writing it. Sentient turns that off whenever conversation sessions are on, because sessions can change what the model said (a confirmation question, the outcome of an action, a correction notice). Switch on **Speak voice replies as they're written (trial)** in Settings → Voice to allow it. Guarded control and translated speech still wait for the whole reply.

When a reply has already started being spoken and Sentient then changes it, the words already spoken can't be taken back: the replacement (or the extra tail) is added to the chat log and spoken straight after. Short replies are not streamed by Home Assistant (about 60 characters or fewer) and are spoken whole as before. Nothing is stored; switching it off returns to waiting for the whole reply.

## Compare AI Task providers for prepared speech

Settings → Doorbell & AI looks → Compare AI Task providers observes the generic Finnish, French, German and Spanish household phrase-pack job that already runs when **Automatic language** and **Say built-in sentences in the house's language** are on. It does not add model calls. Save and reopen this group to see the existing alternative AI Task and cost estimate fields when ordinary AI routing is off.

The comparison uses exact local references for speech, endings and safety labels. It records the attempt count, elapsed time, reference match and tool count for this job in Mind. Providers receive the fixed phrase preparation instructions and target language. No conversation, diagnostics, recordings, entity names or device tools are included. Cost fields are configured estimates per comparable job. The AI Task result does not expose billing or billed tokens.

The candidate must have three measured runs for the same language, all matching the reference. Its measured p95 must be within the configured limit and no slower than the primary, and its configured cost estimate must be lower. Existing work sent while each entity serves as primary supplies the measurements. The comparison can run by itself. **Use the verified AI Task candidate** allows the measured choice. Missing, unavailable or unqualified candidates leave the usual route in place. A failed candidate response leaves the built-in wording available and ends the preparation attempt. Candidate calls cannot change the primary provider's outage, recovery or retry timing. General conversation routing would need verified dialogue outcomes and a way to enforce identical permissions across agents. This comparison covers prepared speech. Home Assistant's existing conversation-agent, local intents and backup paths still handle ordinary Assist turns. Turning the comparison off clears its measurements.

### Local Speech test pipeline

The existing **Local Speech** Assist test pipeline is the reference for end-to-end hearing, conversation and speaking checks. Sentient's **Hearing** and **Speaking** wrap the chosen HA speech engines, and the configured backup voice is independent of the main voice. Repository tests cover pipeline intent and mocked AI Task calls without a live model. Run `pytest tests/test_hybrid_model.py tests/test_automatic_language.py tests/test_stream_voice_pipeline.py` in the test environment.

### Future NUC validation

After separate approval, verify the installed NUC provider is represented by an AI Task entity in Home Assistant. Use the existing Local Speech pipeline to measure STT, conversation and TTS independently. Collect comparable prepared-speech runs, verify correctness against the local references and review actual provider charges separately before enabling candidate routing. Verify the primary path again with the candidate unavailable. These checks require access to the test installation and will not be run by a repository test.

## Local household questions

Turn on **Unified household evidence lookup**, then **Local household questions** under Settings → Voice → Advanced. Use signed-in English or French Assist. The reply uses Home Assistant's local records and the requesting account's permissions.

- “How many times did the back door open today?”
- “Compare opening and closing reports for the back door today and yesterday.”
- “How many times did the back door close from 20 December 2026 to 23 December 2026?”
- “Compare la température du salon et de la chambre.”

Use the exact name of a contact or room. Date queries support the recent seven-day Recorder window, including ISO dates. Missing readings and reconnects are reported as gaps. If Conversation sessions is on, a short “And yesterday?” can continue the same contact question in the same session. A new question, expired session or change of access clears the follow-up. No request here can change a device.
