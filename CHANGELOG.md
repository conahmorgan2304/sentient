# Changelog

## 2.56.3

- **Camera follow-ups.** Assisted camera checks remember exactly which feeds were selected in the current conversation. Rechecking takes fresh images. Supported person-detection questions search each selected camera for the requested calendar day or rolling window, with uncertainty reported per camera.
- **Instant device commands.** A request with separate on/off instructions for several named devices can run locally. Sentient checks the whole request before sending any part of it.
- **3D house.** Lighting calculations skip furniture that a ray cannot reach. The same geometry and shadow checks determine the result.

## 2.56.2

- **3D house garden fences** (#664). Automatic fencing uses the parent garden's setting for every joined part. Explicit fences, gates and railings keep drawing independently. The layout editor reports invalid parent references when saving.
- **3D house flat roofs and pools.** Flat roofs meet the outside walls without a gap and share a single surface with the ceiling at the same height. The outlines of oval pools follow the rendered rim and water.
- **3D house entity search** (#666). In Edit house layout, search by name or Home Assistant entity ID when linking devices, power sensors, starters, contact sensors or covers.

## 2.56.1

- **Live camera questions:** a direct request to check two to four named cameras together gets separate, fresh observations, with individual failures reported instead of substituting detection history. The session/guarded Assist route supports this in English.
- **Driveway checks:** recognise visible exterior vehicle details in a tight outdoor crop. If the provider returns an empty structured answer, retry the same masked image once in plain text; no wider view or guessed identity.

## 2.56.0

- **3D house, swimming pools** (#662): add a swimming pool under Things, resize it, choose a rectangular or round/oval shape, and choose an above-ground or in-ground appearance. The pool is a decorative garden object with no linked devices or controls; it does not excavate terrain.
- **Room tracker self-test:** differently capitalised Home Assistant room labels no longer make an otherwise correct answer fail. Wrong, ambiguous and negated room claims still fail.

## 2.55.0

- **3D house, custom roofs:** layouts can save pitched or flat rectangular roof parts at different heights and directions, including wings and dormers. Existing layouts keep the original roof; the editor preserves saved custom roofs but does not yet edit them. Thanks to fdebrus (#660).

## 2.54.1

- **Recipes from a photo or file:** Home Assistant refused Sentient's request before it reached the AI, so these could not be read at all. They can now.
- **"Sentient can't reach its AI":** the repair now names the job and the AI Task, and the Home Assistant log gets the error as a warning, once per outage, with keys and passwords removed. Before, it was only logged at debug level. A camera picture or file that Home Assistant couldn't fetch, and a request it refused before asking any AI, no longer count towards it.

## 2.54.0

- **3D house, angled walls at any angle** (discussion #538): in Edit house layout, split an empty room diagonally, then drag either end of the wall round the room's outline. The two rooms can have three, four or five corners. A room on the same floor can be split too. Angled rooms still can't have doors, windows, lights, devices or a Home Assistant area. Layouts already saved are unchanged. Before going back to an older version, remove any wall you have moved off the corners.

## 2.53.0

- **Sentient named in Activity** (#656, off until you switch it on, Settings, Memory & learning, Advanced): when Sentient changes a device by itself or from its own routines, Home Assistant's Activity gets a line such as "Sentient changed Porch: motion lights". It is written only once the device has changed. What a person or their own automation did is never named as Sentient, and no account or permission changes. The reason is in English.

## 2.52.0

- **3D house, gardens without the automatic fence** (#654): each garden has a **Fence round this garden** tick in Edit house layout, on by default. Untick it for an open boundary or your own walls and fences. Only the drawn posts and rails go: the garden, its outline, retaining walls, fences you placed, gates and their sensors stay. A fence between two gardens goes when both are unticked.
- **Earlier days on a calendar:** the voice can now read a shared calendar up to 31 days back ("what was on yesterday?"), not only today and what's coming. It still reads only calendars shared with the voice, and not for guests or in a private room.

## 2.51.0

- **"Where is the vacuum?" by voice:** ask a speaker or Assist and Sentient says which room it's in, without the AI. A wall tablet showing the 3D house goes there too. It finds things exposed to voice, by name, using the room they're drawn in on your house layout, else their Home Assistant area. Not people or phones, and English only for now. Switch it off under Settings with **Find things by asking**.

## 2.50.0

- **Edit house layout on a phone:** the 3D view shows (the plan only shrank), and the editor opens with the phone on its side.
- **Edit house layout:** a wall tablet can be saved. Saving one used to say "That isn’t a house layout", and with it nothing else changed at the same time was saved.
- **3D house:** the side buttons no longer cover the weather and power lines, and "Dampest room" means a room, not the garden.
- **Edit house layout, Furnish this garden:** choose a garden and one tap puts planters, shrubs, a tree, seating, a barbecue and a bin round it, clear of the house. Move or remove any of them afterwards. It has its own switch in Settings.

## 2.49.1

- **Security overview:** a new list, **Leave out of the Security overview** (Settings, Safety & security), for contact sensors such as a pantry door (#650). They drop out of the overview's open, unknown and total counts, the Sentient Dashboard's perimeter, the "is the house locked up?" answer and the briefing's security line. Reminders, the check when everyone goes out, alarms, direct questions and the 3D house still include them. Empty by default.

## 2.49.0

- **3D house, the menus as drawn (new look):** the Look menu shows a picture of each style and has wall height (Low, Half, Full), Warm home after sunset, Furniture, Device buttons and labels (Names, Temperature, Off). Find, Look, Safety, Dashboard and Close sit down the right; floors on the left have pictures, with a Gardens button. A room's panel has its lights, blind, devices in a grid, scenes and Lights off.
- **3D house, Find:** type a room or a device and the house goes to it. "Where is the vacuum?" in the box along the bottom does the same, with no AI call.
- **3D house, Humidity:** a view beside Warmth from your rooms' own sensors, with a switch in Settings.
- **3D house card:** `house_room:` shows one room only, for a bedroom tablet.
- **Edit house layout:** a live 3D view beside the plan, a layout lock, tracing over a picture or vacuum map scaled with a ruler, and restore points (the last ten saved layouts).

## 2.48.0

- **3D house, new look (off until switched on):** solid walls and furniture with darker corners, a small orb in the bottom corner instead of the big one in the middle, buttons to show one floor, a Look menu (Neon solid, Warm home, Blueprint, room names, device buttons) remembered on each screen, and a room's controls on a card. Settings, This page, "New 3D house look". Switched off, the house is drawn as before.
- **3D house, wall tablet and wall speaker:** two new pieces in Edit house layout that hang on the nearest wall. A wall speaker (such as an Echo) can be given its media player and shows when it is playing.

## 2.47.17

- **Noticing:** ordinary opening-class binary sensor remarks recheck the current contact report before spending on AI and again before using the decision. If a door or window has changed again or become unavailable, stale current-state remarks and learning are held; unrelated current observations remain eligible. Historical ledger records and explicit automation notices are not changed. For a single exact contact-state decision, the existing local AI shadow comparison can choose between reporting that fact and staying quiet, rather than generating unconstrained wording. No shadow answer gains speech authority.
- **Memory check-up:** a bounded local preflight uses the existing review acceptance rule off the Home Assistant event loop. No AI is called when all possible new pairs are already handled locally, reviewed, awaiting review, or the existing suggestion queue is full. Privacy and memory changes during that scan cancel the result. Trial evidence rejects already-reviewed pairs rather than counting them as useful review output.

## 2.47.16

- **Local voice:** exact configured named phone, tag and watch room lookups now answer directly from a current room report without an AI call, leaving personal phone ownership and historical requests to their existing paths. Missing, duplicate, stale or private readings cannot establish a current room.
- **House evidence:** current open-door, cover, stale-sensor and unusual-event context respects the existing target privacy checks and read permissions. Room tracker prompts and current house context omit private destinations and unsuitable reports, and tracker movement does not enter the current context history.

## 2.47.15

- **AI retry decisions:** voice and background jobs share the same interpretation of exhausted spending caps and explicit provider cooldowns. Ordinary transient overloads still receive their normal retry; exhausted caps and long cooldowns go straight to the existing fallback rather than repeating a request that cannot yet succeed.

## 2.47.14

- **3D house:** history, saved views, personal notes and energy totals now refresh when their device or signed-in account scope changes. Guest mode and changes of user or role discard stale requests, and saved views cannot be edited until the current account's list has loaded.
- **Mind and voice diagnostics:** a lone diagnostic event causes one state update instead of two. Compact voice statistics avoid rebuilding the seven-day report; late-finishing runs stay in start-time order. Delayed diagnostic replies cannot overwrite newer or private data. Voice diagnostic runs spanning a Guest mode transition are excluded from later household statistics.
- **More accurate local answers:** visitor and parcel records are matched to the requested local day, and current security readings are not used for historical or compound questions. Confirmed yesterday visitor or parcel records can answer locally without another AI call, without guessing missing visits or whether a parcel is still there.
- **Privacy and offline answers:** Guest and private voice requests cannot retrieve the visitor log. A Guest transition discards stale local and offline answers and queued or pending AI notices, even if Guest mode has ended before the result arrives. Already accepted speech cannot be recalled. Battery lookups still respect actual device, satellite and voice privacy.

- **Device availability:** Mind, House health and ongoing situations use the same rolling seven-day dropout evidence, ignoring invalid and future rows. Old drops no longer reduce device trust indefinitely or imply that an offline device has recovered.

- **Local AI and camera headroom:** background comparisons and local fault drafts now check all cameras in passive Frigate telemetry, not just the mapped dashboard cameras. A previously proven MQTT-only feed must also have current healthy readings before dispatch; missing, stalled or invalid measurements defer work. No new polling or changes to camera mappings.

## 2.47.13

- **Learned skills can't answer from memory:** a skill that only answers must now work its answer out from the house. One with fixed words (such as "Yes, the window is shut") is refused when it's worked out, when you approve it and when it runs, so it can't go on saying something that is no longer true.
- **Other everyday words:** memories are now found when you say settee for sofa, washer for washing machine, internet for broadband, loo for toilet or vacation for holiday.
- **Honest partial answers:** an answer Sentient looked up itself that adds "I can't verify all devices in that scope" is no longer logged as "Couldn't answer", so it isn't picked up overnight as something to learn.

## 2.47.12

- **Finding slow and missed voice requests:** each timed speaker run now keeps the names of the tools the answer needed and how many times the AI was asked (never what was said, passed to a tool or returned). The detailed voice figures list the last day's slow answers and the runs that heard no words, with how long the microphone was open. Nothing changes in how Sentient listens or answers.

## 2.47.11

- **Slovak confirmations (#632):** with "Enforced voice confirmation" and "Say built-in sentences in the house's language" on, a Slovak device action is read back and its result reported in Slovak with fixed wording. Only exact replies such as "áno", "nie" or "zruš" count. Other Sentient sentences and the settings pages are not translated into Slovak yet.

## 2.47.10

- **Briefings and daily digests stay with your usual AI:** automatic AI routing no longer hands them to the cheaper alternative. In house tests a small local model left out open doors and appointments. Welcome-home lines can still move, and the learn-only comparisons carry on.
- **Home Assistant 2027.10:** house health no longer reads a device property that release removes.

## 2.47.9

- **Quicker answers:** "Is anything open?" (and doors or windows) and "Is the alarm on?" are answered from the house with no AI, when instant answers are on. Guests, private rooms and houses with several alarm panels still go to the AI.
- **Translations:** removed a repeated 2.47.4 line in six languages.

## 2.47.8

- **3D house, Enter and the send button:** saying something in a room, pinning a note and the ask bar did nothing when the house was inside a `custom:button-card` (such as a House page on your own dashboard). That card cancels every press that reaches it, and a cancelled press never sends. Presses now stop at the house.

## 2.47.6

- **Self-test:** a right answer reached after a failed lookup, with a later lookup working, now counts as right ("correct after retry"). The failed lookup is still shown beside it.
- **Where's my phone:** with "Know who's where" on, the voice is told where tracked phones are again, so it no longer searches the device list and fails first.
- **Self-test:** "nine twenty-seven" was read as seven minutes past eight and marked wrong; it is now read correctly.

## 2.47.5

- **Self-test:** a failed lookup now records the name of the error Home Assistant reported (never its message), shown beside the tool on the Mind page.
- **AI calibration:** the calibration command accepts `brief` to return only the sample counts.

## 2.47.4

- **3D house, saying something in a room:** the box now stays open while you type on a tablet or phone. A change anywhere in the room used to redraw the panel and shut the keyboard before anything was typed, and the keyboard squeezed the box out of sight. While you write, the box moves to the top of the screen under the room's name. Pinning a note works the same way.

## 2.47.3

- **Reflexes removed:** they only learnt switch-off requests that local commands already handle, and had learnt nothing. The setting, Mind card and saved counts are deleted on upgrade.
- **Local AI comparisons:** a comparison that meets a voice request, a busy runner or a recovery pause now waits (in memory only, up to 30 minutes, four at most) instead of being dropped. One interrupted part way is retried once without paying for the usual AI again. Privacy clears, guest mode and switching the trial off still discard everything.
- **AI meter:** shows how many of today's attempts were practice runs and how many went to the alternative AI.
- **Self-test:** times said on the 24-hour clock ("nineteen ten", "twenty one fifteen") are read correctly, so right answers are no longer marked wrong.

## 2.47.2

- **Guarded plans:** require unique, domain-correct device targets; reject duplicate immediate actions before any service call. Recheck previously satisfied steps at dispatch, and do not claim brightness or other attributes from a power-state change alone.
- **Routine verification:** check only the final expected state of repeatedly addressed devices, label intermediate steps unchecked, and never credit restored or assumed state as confirmation.
- **Never-touch protection:** resolve static area, device, floor, label, all and group targets, including nested group membership. Recheck protection after asynchronous validation. Regression fixtures use synthetic devices only.

## 2.47.1

- **Settings and onboarding:** honour the existing simple Settings mode on the front page as well as the sidebar; advanced pages remain reachable via search and Show Everything. Load individual records only when their existing editor or management page opens, rather than fetching unrelated private lists on Settings entry. Link existing feature-health and usage views directly.
- **Evidence and capability:** keep root-cause queries within their requested window; include held/unsaid timeline events and refuse opaque timelines to accounts lacking full read permission. Recheck Recorder access after other sources finish. Capability awareness responds immediately to exposed devices going offline or returning, recognises cover classes, and declines impossible-only offers rather than repeating them.
- **Self-test and manuals:** contradictory numeric readings no longer earn a positive check, and explicit incompatible units are rejected. Validate indexed numeric document citations against the supplied pages or sections, keep unsupported citations as quoted evidence only without another paid call, and ask when document selection is tied.
- **Replay:** the existing benchmark tool can report aggregate counts without private replay text, timestamps, causes or filenames. The roadmap distinguishes implemented features from real-world evidence still needed.

## 2.47.0

- **Local AI learning:** complete, source-bound English Story of the Day and already-delivered, verified morning briefing output can be compared on a confirmed local runner without a cloud reference call. The comparison cannot change the delivered answer or earn serving authority; existing voice, privacy and resource guards remain in place.
- **Trial reliability:** retain the daily dispatch allowance across provider profile changes and restarts without carrying model-specific evidence over to another model; show recorded-output diagnostic matches separately from actual paired readiness evidence.

## 2.46.9

- **Memory check-up:** explicit alternative weekdays for the same recurring household event stay available for review rather than being merged or rewritten; complete bounded weekday-only reviews can run without AI. Local trial choices preserve the original evidence and do not grant serving authority.
- **Story of the Day:** preserve distinct recorded events, retry times, actual speaker and phone delivery evidence, missing coverage and access restrictions. Discard stale playback when evidence is withdrawn. Simple complete English stories can use exact recorded wording instead of paying for a paraphrase; richer and other-language narration retain the existing model path.
- **Local AI diagnostics:** compare separate, verified speaker and phone outcomes using the same bounded story contract as the synthetic rehearsal. The revised suite does not grant live serving credit.

## 2.46.8

- **Briefings:** honour entity read permissions and exposure across configured readings, watches, tasks and energy; keep unresolved lock readings out, distinguish unlocked from open, and omit opaque household history for restricted accounts, recheck access after asynchronous providers and do not confirm assumed security readings. Complete short, ordinary English schedule-and-weather briefings can use recorded facts without AI; custom rules and richer content retain the model path.
- **Daily digest:** use the latest recorded held-alert occurrence without attributing an out-of-window retry count to the period, reject unsupported full clock and explicit delivery claims, and give a localised verification fallback rather than reporting a quiet period when the request returned evidence. Discard pending fallback output if Forget Recent changes the privacy generation.
- **Local AI diagnostics:** select checked briefing and digest clauses with source-bound fields, without credit for live serving or unsupported custom-rule compliance. The revised synthetic suite uses the same bounded contracts.

## 2.46.7

- **Local background trials:** keep exact memory IDs in separate local schema fields and use bounded known search vocabulary where available. Review candidates can choose corroborated pairs without proposing deletion or rewriting; supported ordinary appliance completion candidates choose one grounded topic or silence instead of inventing speech. Decode into the original response contract and check the original evidence; partial tagging comparisons and synthetic rehearsals cannot grant authority. Preserve the ordinary provider, privacy, resource and speech guards.
- **Memory review evidence:** check the current review-only task rather than the old duplicate-deletion contract, and update the local fixture suite without crediting old prompts.

## 2.46.6

- **Why was it cold, with the screen answers on:** a thermostat that never reports when it is firing no longer drops the heating out of the answer. It now says what the thermostat was set to while the room cooled, names the room it is in, and gives that as the likeliest reason only when the setting was no higher than the room got to.

## 2.46.5

- **Lights in private rooms:** "Are all the lights off upstairs?" and the other room and floor questions now count the current state of shared lights in private rooms, as they already do for windows. Guest mode, private speakers, sharing and permissions still apply.
- **Why was it cold:** where one central thermostat heats rooms that have no zone of their own, the answer now reports it, named by the room it is in, alongside the room's own heater. "Why was it cold in the living room this morning?" is understood too.

## 2.46.4

- **Memory check-up:** preserve pinned and explicitly retained records, including distinct provenance, timing, tags and entity links. Merge only equivalent compatible copies; keep their usage evidence and treat locally corroborated model suggestions as possibilities for human review rather than confirmed duplicates.
- **Noticing evidence:** reject unsupported appliance completion wording, ambiguous grouped subjects and invalid or misleading quiet decisions before speech or learning credit; retain existing delivery and permission guards.

## 2.46.3

- **Local AI learning:** retain a bounded, source-checked noticing comparison during another local shadow trial, without delaying speech or adding a paid reference request. Cancel on privacy, settings, resource or context changes.
- **AI usage:** show ordinary completed trial-family text, media and other responses, including trial-family responses without an enabled trial profile; retain anonymous coverage across provider profile changes without granting readiness.

## 2.46.2

- **Morning briefings:** choose an optional recipient room tracker instead of any household motion; require an actual fresh room-to-room phone or tag transition and matching activity in the entered room. Recheck the single intended speaker and eligibility before speaking, without rerouting to another room. Manual and separately scheduled briefings retain their existing behaviour.

## 2.46.1

- **3D exterior rendering:** prevent interior cutaway outlines from showing through closed walls at small scales and oblique angles; keep existing exterior outlines, garden details, cameras and material finishes.

- **3D angled partitions:** split an empty, unmapped rectangular room into two triangular rooms along either diagonal, with measured wall geometry, correct separate finishes, undo/redo and saved layouts. Unlinked decorative furniture can be added, measured, resized, rotated and repainted inside the triangle; the entire footprint must clear its walls. Other geometry and fitting edits remain locked until removal; stairs, mapped devices and openings in angled rooms are not supported yet. Existing rectangular layouts are unchanged.

## 2.46.0

- **3D catalogue:** new household equipment, linked package indicators, decorative plant heights and adjustable garden/roof solar panel tilt.
- **3D garden and dashboard:** continuous sloping terrain, technical equipment view, brighter exterior, safe details and floor-specific dashboard cards.
- **Room status and energy:** opt individual lights out of room-status indicators; show measured wind and power without guessing, per-appliance power thresholds, grid export and individual battery charge/discharge.

## 2.45.5

- **Local voice and briefings:** answer verified bin questions and completely empty scoped calendar briefings deterministically, preserving incomplete-evidence fallbacks.
- **AI routing:** invalidate prepared-speech trial evidence only for the affected provider when its configured identity changes, so stale evidence cannot select a replacement.
- **Camera review:** select the newest exact recorded review and reject mismatched or unavailable history, preserving existing permissions.
- **3D garden editor:** survey the terrain once per draw for every outdoor staircase rather than rebuilding the same survey for each flight; retain the original tread and rail geometry.

## 2.45.4

- **Local background decisions:** recheck an exact previously delivered single appliance completion at batch dispatch, so a queued repeat within the configured repeat window does not make another paid or local AI request. Preserve held, mixed, ambiguous and explicit automation notices.
- **Camera history privacy:** enforce the existing signed-in or opted-in speaker rule across provider-assisted camera history, recorded snapshots, incidents and clips; recheck permissions after asynchronous reads. Keep current live camera questions available and discard stale external history receipts.
- **Voice read-back:** repeat the actual guarded question without another provider round or extending consent, preserve the authoritative spoken answer rather than an unspoken completion draft, and keep expired or revoked confirmations closed.
- **Setup Doctor:** verify the explicitly selected AI Task is loaded, readable and supports Generate Data, rather than reporting health from a stale state alone.
- **3D garden:** translate furniture belonging to the actual visible level, and move joined levels with their parent without capturing unrelated objects in an empty recess.

## 2.45.3

- **Local AI:** compare a bounded subset of complete memory-tagging records against the exact matching ordinary result without shortening primary batches or adding paid requests; keep partial diagnostic evidence separate from serving readiness.
- **Local voice:** answer complementary open/shut and locked/unlocked questions directly from exact authorised readings.
- **Guest mode:** discard stale offers and invalidate questions interrupted by a guest-mode change, including delayed answer classification.
- **Reflexes:** bind registered learned requests to the actual device and room, and require fresh proof for replacement or moved devices.
- **Camera history:** bound provider-assisted records to the requested interval; report no returned detections rather than asserting absence or guessing when a track finished.
- **3D editor:** associate a dragged garden camera with the visible raised or lower section, preserving other geometry, furniture and colours.

## 2.45.2

- **Voice follow-ups:** bind replies to the current question, withdraw superseded, declined and cancelled offers, and preserve genuine confirmations on the same satellite.
- **Local health summary:** render exact recorded health-only changes deterministically when complete evidence supports them, without an extra AI task.
- **Fault attribution:** use the actual offline entity source; decline mixed or ambiguous integration restarts and recheck recovery before repair.
- **Security and Timeline:** only attach camera detection links when exact source and time evidence agree, including read-only voice incidents; withdraw links when coverage is revoked.
- **3D house:** stale camera frames downgrade to area evidence, and room motion highlights the room rather than inventing a person’s position.

## 2.45.1

- **Voice cost:** omit irrelevant device snapshots and routine tooling only for already approved self-contained compact chat; preserve complex tool capability and standing rules.
- **Memory:** use the authorised recall corpus for rarity and usage credit, preventing inaccessible records from suppressing a relevant shared fact.
- **Announcements:** require a uniquely named appliance’s completion evidence, not another appliance’s finished state; compact the existing instructions and rehearse three local announcement cases.
- **Camera evidence:** bind cached live answers to current registry, Frigate source and privacy; validate exact driveway geometry, source, privacy and typed observation before spending or recording.
- **3D garden placement:** allow measured items across physically continuous same-height sections of one garden, without crossing actual steps, drops, notches or obstacles.

## 2.45.0

- **Memory upkeep:** remove independently proven identical household records locally, keep uncertain model suggestions in the established review flow without rewriting or deleting unique records, and limit background tagging and deduplication to shared live records. Revalidate full metadata and scope before applying proposals.
- **Recorded camera questions:** reuse a verified ended event only when the requested rolling window contains the entire event, withdraw evidence when its source or visibility changes, and reject conflicting time, camera or drawn-spot scope before model work.

- **Conversation:** refresh the exact previous current reading locally for natural follow-ups, without using expired or another speaker’s context. Reflexes rejects verified actions on the wrong device kind or explicitly named area.
- **Local AI:** retain at most one eligible exact-source comparison while another shadow job runs; revalidate privacy, source, voice and load before dispatch, with no additional cloud request.
- **3D garden:** reduce irregular multi-height garden preparation work without changing cell, geometry, material or lighting outputs.

## 2.44.9

- **Local AI:** rehearse existing story and digest work with source-grounded examples; reject unsupported candidate digests before counting a replacement, preserve existing calibration and fixture evidence.
- **Voice:** do not repeat a failed provider request when it reports quota exhaustion or a longer cooldown; retain the normal recovery path for transient errors.
- **Memory and camera evidence:** revalidate private scope, source and permission after awaits, prevent stale memory credit or cross-owner deletion, keep newer verified Reflexes evidence, and enforce exact retained camera origin and visible zones.
- **3D editor:** find existing rooms, furniture, stairs, openings and devices across floors, select and centre the result without changing the saved layout.

## 2.44.8

- **History reliability:** keep exact named time windows in the ledger fallback, exclude boundary and later events, and never extrapolate historical usage from a current device state. Resolve explicit room temperature subjects without an unnecessary agent retry; preserve exact room and floor matches, privacy and exposure checks.

## 2.44.7

- **3D interior:** customise walls independently, with two-tone and decorative borders, textured stripe and gaming patterns; colour indoor furniture and appliance bodies, stair finishes and granite floors. Keep existing plans, geometry, device links and exterior styling intact unless specifically edited.

## 2.44.6

- **3D exterior:** hide redundant slab outlines behind the closed shell and remove coincident wall-edge strokes while keeping real stepped ledges. Use continuous wall shading and material coordinates across floors; preserve open floor outlines.
- **3D room controls:** keep the announcement form mounted through a live redraw while Send is pressed, and keep one request in flight. Idle speakers open details instead of attempting to play an empty queue.

## 2.44.5

- **Local room and floor lighting:** count an explicitly shared Switch as X light once using its own reported state and registered source link; exclude unshared screens and aggregate wrappers. Missing or conflicting evidence remains unverified.

## 2.44.4

- **Current state answers:** event-driven online contacts and lights retain their current reported state while unchanged; authorised opening-contact checks retain guest, entity and history privacy boundaries and name known open windows. Exclude unshared lights from the voice inventory.
- **3D room announcements:** use the selected Home Assistant area and permitted voice destinations, never a different room; report acceptance separately from audible playback, hold or failure.

- **Unprompted advice:** condition animal-weather guidance on configured, readable animal facts rather than prompting every model to invent a hutch. Preserve the existing air warning cooldown across a restart for the same source, threshold and severity, without suppressing worsening evidence.

- **3D exterior:** close the dark gap between storeys with matching wall material, including stepped-back upper floors. Preserve the saved layout, roof, colours and intentional expanded-floor view.

## 2.44.3

- **Granite briefing accuracy:** concise typed synthetic examples, grounded calendar/reminder clauses prepared locally and paired day/time evidence checks for events spanning midnight. Keep strict evidence and no synthetic production promotion.
- **Local briefings:** render short, fully grounded English calendar/reminder-only briefings without a provider; preserve mixed content, custom preferences, uncertainty and normal model routing for other cases.
- **Guarded local light control:** straightforward explicitly named single-light on/off commands use existing Control verification, source-bound Undo and permission safeguards without an unnecessary model request. Preserve ask-first, unclear, mixed, timed or broad requests on the ordinary route.

## 2.44.2

- **3D exterior:** choose colours for exposed exterior wall sides, front and back roof slopes, irregular or raised garden sections and selected outdoor furniture. Preserve original geometry, lighting and sensitive material details; existing plans retain their original appearance. Reset to common materials and undo changes before saving.
- **Catalogue:** searchable, categorised Things and Furniture lists, dimensions, translated labels and convenient navigation for touch and desktop.
- **Ten new items:** side table, aquarium, standing mirror, workbench, tool chest, raised planter, rabbit run, dog kennel, sandpit and garden fountain, with precise placement on supported garden levels and indoor rooms.

## 2.44.1

- **Repair evidence:** require two same-fault, same-configuration and same-source sustained recoveries before trust can rise; invalidate evidence on recurrence or a changed configuration. Existing confirmation and protected-device safeguards remain.
- **Opening forecasts:** score pre-event forecasts against later verified contact transitions: hits, misses, false alarms, correctly quiet windows and unverified results. Distinguish this from retrospective household familiarity.
- **Mind:** show prospective forecast evidence and pending windows without claiming certainty, identifying people or issuing additional alerts.

## 2.44.0

- **Local AI:** share admission for explicit and backup requests using the same known runner, preserve actual failures and watchdog handling, and do not retry in the cloud solely because of contention.
- **Background trials:** retain aggregate evidence for rare jobs and add an administrator-only local fixture lab that never promotes synthetic results into live authority.
- **Games:** scope active game context to known voice devices, allow explicit cross-device continuation and reject stale game tools. Preserve shared behaviour for unknown and legacy sources.

## 2.43.9

- **Reflexes:** identify why candidates fail and count already-local commands separately; accept a verified native read-only state check before a single exact off action. Remains learning-only.
- **Root-cause investigations:** clarify ambiguous names, retrieve nearby preceding permitted evidence and distinguish recorded links from time correlation and unknown causes.
- **Learning evidence:** compare matching independently graded household self-test questions across versions, explicitly showing gaps and regressions without claiming a causal improvement.
- **Shadow remark diagnostics:** count reviewed opportunities, insufficient observations, ineligible changes and invalid provider outcomes separately; do not treat a failed answer as evidence that nothing was worth saying.
- **Camera forensics:** review an exact retained detection alongside original detector metadata, correction and nearby context; never infer identity or suppress alerts from time proximity.
- **3D calibration:** separate distinct marked points from repeated taps and reserve a check point to assess a proposed angle separately from its fitting points.
- **Local arithmetic:** answer narrowly recognised standalone English arithmetic with exact bounded rational calculations or clearly labelled rounding, without an AI call. Preserve game, ongoing conversation, routine and due-social contexts.
- **Conversation measurements:** count observed main, backup and native agent dispatches and AI Task service attempts, and distinguish observed HA-assembled text from estimated schema sizes. These are not direct API billing or token counters.

## 2.43.8

- **Evidence privacy:** filter sensitive and private target readings before they enter the conversational house picture. Rank only permitted memory candidates.
- **Learning reliability:** assess beliefs from matching recorded changes rather than the latest global sample; unobserved days do not count as contradictions.
- **Live camera evidence and timeline:** retain independent passing observations, exclude corrected false positives from positive person evidence, and retire invalid or stale tracks.
- **Local room and floor questions:** recognise exact upstairs/downstairs spelling variants; classify generic contacts only with unambiguous door or window evidence.
- **Exact camera counts:** report distinct Frigate person-detection event records for an exact rolling time window, with incomplete coverage labelled as a lower bound; no claim of unique people or extra vision request.
- **Memory retrieval:** retrieve exact and narrowly related terms together from the permitted scope instead of waiting for the exact search to fail.
- **Local AI readiness:** record bounded per-family opportunities, deferrals and comparison outcomes, bind provider evidence to its configured model identity, and yield ordinary optional local work to foreground speech and measured resource pressure. Old unbound calibration will need revalidation; no automatic paid calibration or changed serving threshold.
- **Feature health:** count successful background house learning and scenario previews; visitor logs remain a working feature when spoken visitor announcements are turned off.

## 2.43.7

- **Local measurement follow-ups:** carry only the current measurement category into another exact room, or request the opposite temperature/humidity extreme in the same recent conversation. Resolve fresh authorised readings again; do not carry prior values, act on devices or reinterpret an explicit new question.
- **Scoped local device questions:** answer registered room/floor light, door and window checks and counts, including a named follow-up scope. No model or service call. Hidden, unavailable, ambiguous, stale and private readings prevent unqualified whole-scope claims.
- **Historical evidence scope:** reject successful generic history receipts that clearly refer solely to a different known device or an explicitly conflicting full calendar day in an exact named household request. Retain correct early speech, existing uncertainty and no-repeat safeguards; this is not proof of all semantic claims.
- **Lean chat tools:** narrowly recognised standalone jokes, spelling and arithmetic can omit unrelated household tools; retain normal selection for ambiguous, active and household conversations and relevant learned routines. No additional model requests.

## 2.43.6

- **Local humidity comparisons:** compare highest, lowest and differences in named rooms using fresh, authorised relative-humidity reports and percentage points, with truthful missing or tied readings. No additional model request or setting.
- **Conversation correction attribution:** link a correction only to a recent preceding answer from the same verified speaker or authenticated conversation; anonymous or overlapping turns cannot misattribute corrections. No identity is stored in the statistics.
- **Memory accounting:** count relevant final offered memories after filtering, once per actual turn, rather than rewarding previews or withheld candidates.

- **Action follow-through:** correlate actual Assist/native or guarded action receipts with the originating request and exact context rather than a recent listening speaker. A newer unrelated dashboard command supersedes its old watch without inheriting retry or notification ownership.
- **Historical speech:** successful relevant lookup evidence is required before streaming historical claims. Failed and irrelevant lookups use the existing guarded correction/uncertainty path, without replaying actions or delaying ordinary chat and supported history.

## 2.43.5

- **Reflexes:** recognise a single exact native Home Assistant light/fan turn-off wrapper and its verified leaf action under the same context, rather than treating the wrapper as a second action. Mature and save the first uncorrected receipt after the correction window even if there is no second request. Clear, guest and correction cancellation remain enforced; learning-only, no new action authority.
- **Briefing evidence:** check explicit calendar and reminder titles, clock times and days, and reject unsupported all-clear statements when calendar coverage is incomplete. Use the existing factual fallback for clear contradictions; ambiguous or split-language comparisons are not treated as independently proven. The factual check can hold back an inaccurate alternative provider in the background trial.
- **AI routing transparency:** show actual attributed request replacements and extra comparison calls by job in the existing AI status check, with billing uncertainty explicit and no additional model request.

- **Local temperature comparisons:** answer explicit comparisons and differences between two rooms from fresh authorised reports, including ties and missing readings. Do not send a known lack of reliable extrema evidence to a model.
- **Room-aware voice clarification:** recover a misheard light command with a neutral clarification; resolve “in here” only to a single authorised light in the actual satellite area. Never widen a command to the house or retain an unrelated pending choice.
- **Self-test:** use actual guarded Assist routes for current compound state questions, recent camera history and visitor counts. Distinguish missing or revoked evidence from a failure; never grant extra access or perform actions.

## 2.43.4

- **Local conversation:** answer two or three independently recognised current questions together, with one fresh permission check and no service actions or model calls. A failed clause returns the entire original request to the existing agent. Immediate room-temperature follow-ups carry only the question category, within the existing scoped conversation protections.
- **Background AI quality:** while background learning is enabled, verified adverse evidence can hold back inaccurate local digest/briefing routes until later evidence improves. Existing eligibility and cost rules remain mandatory. Per-job counters distinguish real substitutions, shadow trials, fallbacks and deferrals, not actual bills. Turning learning off still clears its statistics.
- **Connection forecasts:** require a strict majority of recorded intervals to support the forecast; evenly split observations abstain. The dashboard shows observed support and checked previous outcomes without implying calibrated probabilities.
- **Automation repair review:** verify real device-state transitions linked to simple approved automation actions by exact run context rather than inferring success from a completed trace. Retain unknown outcomes when evidence is insufficient, and distinguish failed conditions.
- **3D editor:** preview the exact size, centre and rotated footprint of eligible decorative pieces, including unlinked garden sheds and trampolines, before committing one undoable placement. Existing linked devices, stairs and room geometry remain protected.
- **3D room navigation:** keep the Step inside and Back to the house touch targets mounted during live room updates; preserve keyboard navigation, scrolling and existing room controls.

## 2.43.3

- **Drawn camera spots:** request a single structured visual answer first, retaining compatibility with plain-text responses and the same-crop retry and uncertainty safeguards. A real masked driveway image yielded usable structured output after free-text calls returned none. No additional image or wider view.

- **Voice heating scenarios:** optionally replace Sentient’s timed heating programmes and preheat with exact household-configured phrases and selected thermostat temperatures. Several zones can share one phrase. The local route checks device access, existing heating safety holds, temperature limits and ask-first rules; it never changes the HVAC mode or guesses a zone. Disable the mode to restore the retained timed programme. Off by default.

## 2.43.2

- **Reliable memory.** Confirmation removes guess-only expiry. Repeated temporary and dated facts keep their original expiry. Automatic duplicate cleanup does not erase distinct facts about people or places, different privacy levels or conflicting values based on word overlap.
- **Local speech.** Exact unambiguous room and device-alias status queries and immediate public weather follow-ups use authorised Home Assistant evidence without another model request. Stale context, unavailable readings and ambiguity fall back safely.
- **Voice Health evidence.** No-text runs distinguish recorded voice activity, no recorded activity event and unknown historical evidence in House Health and Mind. Existing warning counts, settings and privacy rules remain unchanged.

- **Camera spots.** Use the request's wording and exact drawn area. A missing interpretation can prompt one short retry using the same cropped image. The reply reports when the crop could not be prepared or interpreted. Separate spots on one camera can each be checked once per request.
- **Vehicle questions.** Ask for the vehicle's colour and type if the transcribed owner is ambiguous. Compare visible details with saved descriptions locally and identify any use of an earlier check in the reply. An unclear driveway image is recorded as an unsuccessful check.

## 2.43.1

- The **3D house editor** finds the same nearest empty starting point for new objects while using less time and memory on large plans.
- The **dashboard** uses a scrolling layout on short landscape screens with readable navigation, quick controls and the live orb.
- **Settings** search accepts translated page names and Latin text typed without accents.
- **Security** clips with no thumbnail have visible playback controls. **Timeline** notification links handle shared timestamps and show when their record is unavailable. Returning from replay restores the list and refreshes it when needed.

## 2.43.0

- **Joined-room furniture:** allow precise decorative furniture placement across adjoining sections of the same room and floor when the complete rotated footprint is covered by their exact rectangular union. Reject gaps, notches, other rooms and obstacles. Existing reference measurements, outdoor and device-bound placement, undo and saved layouts remain.
- **Exact electrical current:** read a named authorised current sensor directly when its recent registered report has the correct device class and amperes or milliamperes. Distinguish electrical current from power and energy, preserve ordinary command and broad question routes, and refuse uncertain or private evidence. No additional model or service call.
- **Clips Watched source proof:** retain historical summary text, but offer playback and thumbnails only for an exact linked recording from an unambiguous current Frigate source. Grouped first-detection IDs, replaced sources and conflicting legacy evidence cannot create media links. No new recording request.
- **Scheduled follow-up evidence:** use a separate unverified outcome for missing, unavailable, unknown, restored, assumed or nonfinite readings rather than the configured successful or unsuccessful condition sentence. Genuine comparisons and plain reminders keep their existing behaviour. No retries or new actions.
- **Settled welcome:** require a genuine current arrival throughout the existing settle window before requesting a welcome-home summary. Ignore invalidated arrivals and discard an obsolete in-flight result; a later genuine second arrival gets its own window and a valid group retains one welcome. Manual welcome remains unchanged.
- **Shared AI settings:** keep the existing four provider/cost/latency controls visible when either background routing or hybrid mode is enabled in the current unsaved form; hide only when both are off. Search and save/reopen respect the same dependency without changing values or enabling anything automatically.

## 2.42.0

- **Measured fence panels:** choose the precise length and centre within an existing verified raised-edge span, including supported cardinal and diagonal edges. Preview and revalidate clearance and the original ground span before applying, retain normal full-span placement and avoid changing other objects. Decorative only, not a physical safety assessment.
- **Exact named humidity readings:** use the recent authorised report for an explicitly named humidity sensor with the correct device class and percentage unit. Do not substitute the area's preferred sensor, expose a hidden sensor or guess when the source is missing or ambiguous. Ordinary room queries retain their existing selected-source behaviour; no model request.
- **Tablet Screen Card:** use only an authorised current recording thumbnail path returned by the backend. A flag alone cannot create the image URL; failure clears the old display and a delayed response cannot restore revoked evidence. The normal refresh cadence is unchanged.
- **Unusual opening evidence:** report only a genuine observed closed-to-open contact transition, never a closing, restored or assumed reading. Exclude placeholder steps from the learned expectation, retain genuine observations, and distinguish no matching prior record from a claimed physical absence.
- **Interrupted local inference:** when a routed local request times out or is cancelled, use the existing short recovery interval to avoid starting optional local work while the first completion is uncertain. Completed empty or failed responses do not impose recovery; normal provider and offline backup remain unchanged.
- **Setup Doctor's default AI task:** validate Home Assistant's actual preferred data-generating task when no Sentient task is explicitly selected. Distinguish missing, incompatible, unavailable and valid defaults without guessing, configuring providers or making a model request. Existing explicit selection takes priority.

## 2.41.0

- **Six new model objects:** bird bath, bird table, freestanding garden hose reel, children's garden slide, indoor clothes airer and upright piano. Lightweight static shapes use the normal placement, rotation and sizing controls, save and reopen unchanged, and follow the ground level. No device links, sound, animation or physical safety claim.
- **Named appliance completion estimates:** answer exact questions about when a registered appliance will finish using its fresh active report, continuously observed start and at least three comparable verified same-source past runs. Label the estimate, refuse missing, interrupted, paused, stale, overrun, disputed or private evidence, and make no extra model or action request.
- **Security media links:** use only the current backend's returned links for the exact event, camera and time. Nonplayable events stay visible without invented thumbnails or Play buttons; revoking/removing evidence closes only its own selected preview and recording player.
- **Sequence watches:** restored and assumed readings do not count as real binary sensor transitions. Incomplete evidence cannot assert earlier steps or suppress a missing final step; a later genuinely observed edge can still complete the sequence. Existing permissions and notifications are unchanged.
- **No repeated failed local background request:** after a measured local routing failure and successful ordinary cloud recovery, do not retry that same local provider as the learning-only comparison for the same logical job. Separate later eligible comparisons remain enabled; no extra cap or cloud request.
- **Compound self-test evidence:** verify each of the two exact named devices and its reported state, respecting negation and explicit contradictions. Refresh both usable reports at dispatch; ambiguous, stale, unavailable or hidden evidence is unverified rather than a pass. No new model request or authority.

## 2.40.0

- **Measured stair repositioning:** select a real same-garden level transition and preview an existing straight staircase's new centre, width and depth, excluding only that flight from clearance validation. Preserve its identity, style, handrail and every unrelated object; invalidate stale previews and retain undo, redo and saved layout support. The model does not establish physical safety.
- **Current media reports:** answer exact named-player playback and current title questions from fresh authorised Home Assistant evidence without a model request. Distinguish playing, paused, buffering, idle and other states; withhold private, unclear, stale or unsafe metadata, and never fetch audio or expose media identifiers.
- **Tablet recording source:** retain historical text but reject known replaced or ambiguous Frigate sources before issuing a notification-proxy playback link. Recheck after awaiting sightings and before sending deferred displays. Compatible single-source legacy evidence remains subject to conflict checks. No extra media or AI request.
- **Guarded light undo provenance:** require a continuous dispatch-owned sequence of genuine reports, current source registration and exact post-action state before an undo receipt is eligible. A successful service coinciding with another writer's action cannot justify reversing it. Preserve honest readback and all existing permission checks.
- **Independent background trials:** skip a comparison if the normal job already used its own alternative provider; remove previously saved self-comparison evidence for affected smart-task families while preserving real attempts and unrelated trials. Learning-only operation remains.
- **Honest self-grading:** require two settled, matching usable Recorder observations before checking a voice statement or learning a correction. Separate unverified results from correct and confirmed wrong statements, even when the same correction is already recorded. No additional history or AI calls.

## 2.39.0

- **Measured garden stairs:** choose an actual same-garden level transition, centre, width and depth, preview, and revalidate the complete approach and landing before placement. Existing automatic placement and handrail controls remain. This is decorative model geometry, not a physical staircase safety assessment.
- **Exact reported dimmer brightness:** answer unambiguous named-light brightness questions without a model request using the current authorised dimming report. Refuse stale, unavailable, off, assumed, private or ambiguous evidence rather than claiming a measured room illumination. Ordinary commands and unrelated questions retain their routes.
- **Ordinary undo:** a legacy correction is scoped to the exact original observed post-action state and current registry source. An intervening manual change, changed brightness, replacement, or uncertain reading cannot justify restoring an obsolete state. Existing guarded undo and automatic action policy remain independent.
- **Forget recent display lifecycle:** dismiss active Sentient answer cards on connected displays, including manual touch-held playback, and invalidate pending forgotten shows through the existing privacy generation. Independent live camera feeds are unaffected. Offline browsers cannot be guaranteed immediate dismissal.
- **Local notice-trial evidence:** compare both normal and alternative announcement decisions with the exact frozen original topic IDs and the existing narrow deterministic production guards. Matching invented, contradictory or unverified choices do not earn agreement credit or readiness. Ordinary speech, existing learning-only settings and provider requests remain unchanged.
- **Calendar permission regression:** test the actual signed-in calendar and clash tools with partial responses, known events and overlaps, access-filtered calendars and provider-supplied extra data. Existing successful results and protection of private calendars remain.

## 2.38.0

- **Measured linked garden gates:** preview the exact centre and width of an existing linked gate along its actual straight, same-height fence run. Reject crossed corners, blocked spans or discontinuities and keep the gate's identity, sensor and style unchanged. No automatic plan rewrite or physical safety claim.
- **Genuine quiet-contact baselines:** use the actual retained Recorder row before a bounded lookback for exact contact-transition questions, with current Recorder-run and source-registration binding. Distinguish report time from genuine state-change time and reject tied, restored, assumed or otherwise unusable evidence. Do not invent a crossing at the lookup boundary or join across genuine gaps.
- **Drawn camera spot history:** retain the user’s named spot scope even when the provider selects its parent camera. Whole-camera detections, including empty results, cannot verify activity inside the drawn region. Explicit whole-camera questions and live crop-only checks remain distinct.
- **Continuous watch evidence:** unavailable, unknown, removed, restored and assumed states invalidate a pending duration watch and an uncertain action condition. A fresh genuine report starts a new full hold window; a reporting gap alone cannot re-arm an already-fired repeat. Existing genuine completions and owner-approved action settings remain.
- **Exact recent historical clip reuse:** a bounded volatile receipt for an identical generic clip question is eligible only after the original H.264 recording bytes, retained event/source, time, zones, settings, language, privacy and healthy named provider match. Preview, altered, unrelated, expired and backup results are not interchangeable. Reuse does not create an extra model request or duplicate logical job.
- **Calendar coverage:** retain successfully returned events and known clashes, but explicitly distinguish incomplete or unavailable selected-readable calendars from a genuinely empty complete result. Malformed/missing responses cannot produce an all-clear; unrequested/private calendar details are not disclosed. No extra calendar service or model call.

## 2.37.1

- **Security command centre:** compact live perimeter and alarm summary with accessible status tiles, clear unknown readings and shortcuts to the existing evidence cards. The existing camera list, live views, incident review and layout remain.
- **Timeline:** searchable retained history, prominent category counts, day headers, readable event cards and touch-friendly replay controls. Search is local to the already authorised records and does not dispatch AI or query additional history. Filters and privacy controls remain intact.

## 2.37.0

- **Decorative fence height:** select a custom height between 0.2 and 3 metres for the existing wooden, picket, metal railing and stone wall models. Old plans retain exact defaults; the new height scales the local model above its actual ground level without moving the footprint, gates or adjacent items. This is decorative rendering, not a physical safety or route assessment.
- **Camera alert source continuity:** revalidate the exact recording, camera and source after a recorded look returns. A changed or ambiguous event cannot suppress the original sensor alert or carry old AI analysis onto a replacement event. Existing urgent, armed, household and quiet-hour safeguards remain; no new capture or AI call.
- **Persistent authority settings:** require the Settings page for switches that grant new persistent execution rights, outside access or private sharing. Authorised signed-in administrators can still read their status by voice, and existing values, ordinary device actions, convenience settings and local AI trials remain unchanged.
- **Foresight scheduling:** a durable date-only attempted marker is committed before the scheduled evening AI request, so restarting or correcting the clock within the same minute cannot repeat the paid request. Manual requests remain separate; no new catch-up, schedule or provider call.
- **Local offline evidence:** recognise a fallback answer backed directly by the retained visitor-log read or an exact verified same-source appliance finish receipt, without inventing a tool receipt or treating an uncertain, private, unverified or unsupported response as proven. Apply the existing native private-room and guest limits to fallback replies so private visitor contents are withheld; permission-filtered status remains available. Other failed-tool and action checks remain independent.

## 2.36.0

- **Precise garden corners:** preview measured offsets for the selected corner of an existing garden outline, with validation before applying. Protect existing levels, mapped openings and fittings; reject invalid crossing or blocked shapes rather than moving other objects.
- **Settings confirmation:** persistent voice-setting changes require an active signed-in administrator and a separate explicit confirmation bound to the originating request, current settings and conversation. Revalidate at save time and only record successful completion when it is verified; ordinary device control is unchanged.
- **WebRTC still retention:** expire successful shared frames after their existing ten-second reuse window and failed visits after their existing back-off. Forget recent and successful unload invalidate cached/in-flight generations, prevent old waiters receiving forgotten captures, and preserve same-camera single flight.
- **Multi-zone doorstep checks:** cancel a pending parcel look when any configured occupancy zone reopens or becomes uncertain. Every configured zone must be explicitly clear at dispatch and the evidence must remain the same for acceptance. Existing settle time, bell path, ordinary cooldown and separate later visits remain.
- **Reliability history:** rejudge old evidence failures only when an intact recorded question no longer requires historical evidence under current classification. A failed or ambiguous tool name cannot clear its own evidence failure on restart.
- **Announcement skip-source evidence:** retain observed openings only for active configured skip bindings, prune removed or changed bindings, and invalidate marks on unavailable, unknown, restored or assumed reports. Expired evidence cannot suppress an announcement; the existing genuine gate, doorstep grace and independent doorbell press behaviour remain.

## 2.35.0

- **House model catalogue:** eight additional static decorative objects: ornamental garden tree, parasol, storage box, compost bin, wheelbarrow, trellis arch, litter tray and dressing table. Existing scenes and device mappings remain unchanged; each can be rotated, resized and placed on measured garden levels without new animation or control.
- **Counts grounded to the requested day:** explicit today/yesterday event-count claims match the named device and exact full retained history window. Correct totals remain supported only by matching complete periods; uncertain or conflicting windows do not validate the wrong day. Existing ordinary conversation and correct-corpus behaviour remain.
- **Appliance run evidence:** pause and paused are not verified completions. Missing, disconnected, restored and stale reports cannot establish current operation or a new stuck warning; genuine finishes and explicit errors retain their existing lifecycle.
- **Setup Doctor MQTT-only Frigate evidence:** recognise a genuine recently observed configured-camera feed through an enabled same-source MQTT subscription without requiring a Home Assistant Frigate entry. A retained or stale offline message alone still cannot assert a pipeline outage; newer positive evidence contradicts older failure and disabled/ignored integrations remain excluded.
- **Avoid repeat AI cost for identical written digests:** a short-lived in-memory receipt can reuse the exact retained response only after normal routing selects the same provider and effective request, evidence, settings, requester and privacy state remain unchanged. Changed evidence, failure, backup, expiry or a forgotten result prevents reuse. No duplicated dispatch, trial, budget charge or Timeline row on a valid repeat.
- **Water warning priorities:** use the true median of the recorded nights, prioritise fresh complete sustained or away-period flow over older patterns, and reject old hours as fresh burst or away evidence. Recent sustained windows select the newest qualifying consecutive complete readings, never an earlier stale run. Existing alerts remain observational and no meter or device is controlled.

## 2.34.0

- **Measured room resizing:** preview a signed movement of one chosen edge of an existing joined rectangular section. Preserve stationary openings and fittings in world coordinates, reject detached sections, moved-wall fittings and overlapping mapped room or garden space; revalidate before applying, with ordinary undo, save and reopen.
- **Local AI daily-digest learning:** compare the ordinary written digest with the alternative model against exactly the same bounded timeline input, only when the existing learning trial is enabled. A source change invalidates the candidate; restricted evidence checks and human review remain separate from semantic accuracy. No extra primary dispatch or candidate serving.
- **Exact Timeline replay:** identify the selected retained record by its visible evidence and occurrence; retain and highlight that record even when many rows share a timestamp. Stale or ambiguous evidence abstains; existing incident and private receipt paths remain distinct.
- **Evidence-based battery readings and automation learning:** distinguish assumed/unverified battery readings and keep hidden or private sources out of voice answers; a missing week of automation history is not evidence that a change helped. A verified same-source re-enable can establish reversal without new polling or authority.
- **Local date boundaries:** "since yesterday" now starts at the correct local midnight on both spring and autumn clock-change days.

## 2.33.0

- **Measured joined room sections:** choose a wall side and exact offset, width and outward depth, preview the proposed rectangular section before adding, and revalidate its footprint, real openings, other same-floor hosts, stairs, rotated items and mapped garden ground at confirmation. Existing automatic placement remains; keep room identity, fittings, sensor links, undo and reopen, without new geometry schema or automatic edits.
- **Local door and lock facts:** distinguish authorised fresh reported open/shut state from a genuine lock/bolt report. Do not infer a bolt from a contact or vice versa; ambiguous, private, unexposed, restored, assumed, unknown and moving reports cannot prove state. Event-driven old values may be described as last reported, not verified current. Preserve ordinary other-device routing and true lock/contact semantics. No device action or AI request for known uncertain data.
- **Remote camera history:** bind each remote history response to the exact Frigate entry/upstream camera/source resolved at dispatch; recheck on completion before using positive or empty results. Changed or missing source yields unavailable rather than attaching older evidence to a replacement. Same-source history stays unchanged, with internal provenance only and no extra network or paid request.

## 2.32.0

- **Joined room opening clearance:** when adding a room section, reject any candidate that consumes an existing same-floor door/window opening on a real wall, including neighbouring hosts. Choose the next clear location or hide the operation when none fits. Preserve original layout, linked entities, manual split/join and undo/save/reopen; do not move openings or rewrite existing plans.
- **Related-word memory learning:** compare genuine ordinary nightly tagging in the existing optional local AI learn-only trial. Bound exact frozen memory identifiers and text, require one result per known identifier with no invented/duplicate rows and up to eight distinct single words. Format/ID checks are not semantic proof; candidate cannot edit memory or replace the production result. Apply primary tags only to still-current live and permitted source rows, never an edited, deleted, private or already-tagged memory; no paid retry or new setting.
- **Motion-light adaptation evidence:** credit the existing quiet-time adaptation only from comparable observed same-rule/settings suppression opportunities across separate days, with recorded matching reversals assessed independently. Empty, missing, private, truncated or changed evidence is unverified, never a learned success. Preserve historical trust information and require newly verified evidence before re-earning automatic motion adaptation; owner controls, approvals and existing rules are preserved. Observed opportunities do not prove comfort, intent, causation or unobserved behavior. No new polling, AI request, alert or automatic forced action.

## 2.31.0

- **Diagonal garden fences:** preview and place decorative fences along exact 45-degree raised edges as well as existing cardinal ledges. Use the existing rotation/footprint, projected gate and staircase clearance and bounded candidate lengths; reject unsupported arbitrary angles. Drawing, touch selection and visual replay obstacle checks match the actual drawn fence. No physical safety or route claim, new schema or automatic placement.
- **Appliance voice status:** distinguish current fresh monitored activity, uncertain/pending/paused evidence and a confirmed recorded finish. Require the same registered watched source, recent authorised report, units and scope; unexposed, stale, replaced, private or ambiguous sources and lost readings cannot prove that a run is still happening or has finished. Explicit last-finish question may use a separately verified previous run. Existing monitoring and announcements unchanged; no extra AI or action.
- **Visual evidence confirmation:** issue a bounded short-lived in-memory opaque proof for each search result and bind it to its exact camera/query/event/time/source and authorised scope. Require matching proof before reading metadata for playback confirmation, recheck current access and binding, and clear stale results with a search-again message. No credentials or source URL in proof, no silent retry or additional AI request; accepted confirmation does not verify actual client playback or the video's contents.

- **Validation throughput:** move one measured long browser test from shard two to shard one in the existing six-way mode. Preserve the modulo index for all neighbours, keep every test assigned exactly once (including failures) and retain all release gates. Prior hosted timings model a shorter critical path; actual post-change timing is not yet measured. No runtime effect.

## 2.30.0

- **Overnight reflection:** allow one bounded same-local-day catch-up after a restart, at most 30 minutes after the configured time and within its configured quiet window, only when reflection is explicitly enabled. Persist a date-only scheduled-attempt marker atomically before dispatch, fail closed if storage or current eligibility is uncertain, and preserve exact-time and manual paths. Voice, privacy, guest and resource protections remain; no new announcement or duplicate scheduled AI request.
- **Verified integration repair:** snapshot the actual current fault targets at an approved reload, and judge only fresh same-source observations after it starts. Unknown, assumed, restored, missing, changed or stale evidence cannot prove recovery; where it could change the majority, record unverified without changing success/failure counters. Preserve historical totals, but require the existing threshold of newly verified per-integration recoveries (with all current other gates) before future automatic reloads. No forced repair or increased permission.
- **Simpler Voice Settings:** show backup-only speech engine/voice, instant command kinds and slow-response diagnostics only while their respective existing feature is enabled. Primary speech engines, every optional feature switch, saved values, defaults and search remain available. Presentation only; no runtime forcing.
- **3D decorative catalogue:** add barbecue, rotary washing line, sun lounger, water butt, cat tree and office chair using lightweight static geometry and normal editor placement, rotation, resize and saved layouts. Existing garden levels support the items at their proper height; no device, plumbing or control linkage.

## 2.29.0

- **Decorative raised-edge fences:** choose an existing wood, picket, metal rail or stone fence, preview a clear cardinal ledge span and place ordinary furniture on the selected upper garden level. Validate same-level support, footprint, mapped gates, stair gaps and obstacles. No automatic placement, new rendering/schema or physical guardrail safety claim.
- **Plain-text briefing learning:** ordinary single-language scheduled briefings can enter the existing optional local AI learn-only comparison using the original primary prompt and no added structure. Check bounded non-empty format only; this is not factual evidence or a production answer. Existing bilingual structured comparisons, resource/privacy/foreground safeguards and no-result watchdog remain. No extra primary cloud dispatch.
- **Grouped camera review evidence:** do not attach the arbitrary first constituent detection's exact identity, thumbnail, clip or live image to a grouped or unknown review. Keep its summary and initial alert; review deduplication remains separate. Do not relabel a single waiting door visit from grouped evidence. Suppress retained ambiguous incident links only when exact retained source, time, event and summary match without an explicitly bound competitor; do not rewrite history or claim physical proof. Genuine exact event links and independent evidence remain.

## 2.28.0

- **Measured inset garden levels and patios:** preview and place an independently raised, lowered or same-height rectangular area with its own ground finish inside a chosen garden level. Validate the entire footprint and required inset margin against concave outlines, other levels, buildings and stairs. Use existing garden section schema, saved layout, corner editor, staircase options and rendering; no new automatic ground or device changes.
- **Current room temperatures:** use the same recent authorised ambient-sensor resolver as other local room conditions. Respect explicit selection, source and area bindings, aliases and display units; refuse private, stale, restored, assumed, unavailable or ambiguous sources rather than silently selecting another sensor or passing unverified details to AI. Existing unknown-room routing and optional setting remain.
- **House Health live load:** refresh current registered System Monitor processor and memory readings separately from the full five-minute health check, coalescing state changes and retaining previously assessed neglect. Preserve real high-load deductions; stale readings are explicitly unmeasured, and a last high value remains labelled stale until a fresh reading. Distinct score-only event avoids triggering repair/alert/watchdog side effects. No new polling or setting.

## 2.27.0

- **Visitor evidence:** bind delayed descriptions and household relabels to one original retained visitor record, not the newest nearby timestamp. Ambiguous legacy matches abstain and independent passing observations remain intact.
- **Live Timeline:** reload the bounded authoritative history when an existing record changes, using a separate invalidation signal rather than sending a new event to alert or learning consumers. Preserve filters, scroll and ordinary active replay; on privacy forget clear stale records and replay before fetching. Group held records by their latest recorded occurrence and show the first record separately.
- **AI cache provenance:** bind exact cache keys and persisted source markers to the actual selected provider; reject older source-unverified results rather than presenting backup answers as primary. Matching eligible repeats reuse the correct provider's answer, with no additional dispatch or false savings count for a cache hit. A recovered primary can make a legitimate new request.
- **Garden measurements:** preserve explicit camera, light, gate and other fitting positions while resizing garden edges numerically, dragging or extending adjoining boundaries. Capture a drag once, preserving unchanged coordinates and restoring the original position when a temporarily shortened edge returns. Existing clamp policy applies only where needed.

- **Repair learning:** a repaired device is marked held only when its actual bound registry source, continuously recorded usable history and recent matching endpoint support the no-drop observation. Missing, partial, stale, changed or legacy-unbound evidence becomes an explicitly unverified neutral result at the existing deadline, never a learned success or failure. Confirmed recurrences keep their existing failure path. No extra polling, model call or repair execution.

## 2.26.0

- **Paired automation rehearsal:** compare the original editor-managed automation and its proposed revision against one fixed, bounded retained-history sample. Confirm the original fingerprint, current permissions and exact sources before and after sampling; keep hypothetical trigger moments, blocked conditions, unknown evidence and retained outcomes separate. Do not execute either rule or claim a historical revision, device success or certified improvement. Existing confirmation and undo remain.
- **Actual heating activity:** answer exact current heating-activity questions locally from a fresh authorised thermostat HVAC-action report, distinguishing active heating from enabled, idle, cooling or off modes. Missing, inconsistent, private or stale reports remain unknown; a sensor report is not proof of physical heat. Ordinary mode and target answers remain.
- **Granite trial accounting:** count optional background comparisons when the AI service is actually dispatched, not while queued. Recheck current day, budget, selection, privacy, foreground and resource eligibility before dispatch; cancelled undispatched work neither consumes allowance nor imposes a recovery delay. Dispatched attempts and recovery retain their existing meaning. No promotion, extra AI call or new setting.
- **Join 3D room sections:** safely rejoin fully aligned same-room rectangular sections while preserving existing furniture, openings, sensor links and visible/hidden fittings in world coordinates. Reject nonrectangular, conflicting or blocked joins. Retain main room identity, undo, save and reopen, without migration or automatic changes.

## 2.25.0

- **Reflexes learning evidence:** show administrator-only bounded anonymous aggregate reasons why actual AI-path Assist learning checks qualify or do not. Separate verified receipts, pending correction window and learned shortcuts; never retain text, identities, entities, rooms or timestamps in the counters. Existing privacy/guest/disable/clear gates apply and no trial is promoted or served. No extra model or service call.
- **Last recorded motion:** answer an exact named motion sensor or unambiguous room question from a bounded adjacent Recorder off-to-on state transition, within the current binding/Recorder run and up to seven days. Unknown/unavailable crossings, capped histories, private/ambiguous/unexposed or revoked evidence remain unverified. Sensor changes are not proof of physical motion, identity, occupancy or absence. No model or device action.
- **Hidden 3D fittings:** retain hidden primary and secondary camera/light placements when changing a garden outline, using the existing world-coordinate capture and clamp semantics. Preserve hidden flags, camera lenses, associations, undo and reveal behaviour; no new schema or rendering work.

## 2.24.0

- **Battery depletion estimates:** bind retained percentages to current registry source and replacement cycle, preserving confirmed same-source renames and rebounds. Do not transfer an old slope to a proven different device or after an explicit valid replacement date. Older unbound history is labelled approximate until sufficient verified samples exist. Actual charge and current low-battery alerts remain.
- **Precise decorative placement:** position a manually placed static decorative item by measured centre offsets inside a selected indoor room section or outdoor level. Validate the rotated footprint, concave outline, visible level and clear-space constraints. Invalid edits preserve the original item, existing device-linked objects and all previous controls.
- **Compact conversation context:** use lossless compact JSON for existing session context, preserving every decoded field/value, Unicode text and control-character escaping, safety instructions, tool access and last-activity prompt refresh. This reduces representation characters on the same evidence, not a guarantee of billed token savings.

## 2.23.0

- **Appliance forecast reliability:** only continuously observed usable starts and completions can train duration and wear estimates. Verified history is tied to the actual registry source and preserved across a proven same-source rename/restart; a replacement device cannot inherit the wrong ETA or error history. Older unbound samples remain visibly approximate while new evidence is gathered. Existing finish acknowledgement and last activity remain, with interrupted duration unverified.
- **Camera review invalidation:** revoke eligible saved Frigate proof when an update, end or AI review message for the same source-qualified camera/review removes or replaces its detection. Initial alert delivery remains unchanged; invalidated or ambiguous cached evidence follows the existing clip-review fallback.
- **Foreground conversation priority:** track actual non-synthetic Assist conversations, including typed/mobile/browser clients that lack an active physical satellite. Managed optional local background trials or fault drafts yield immediately; primary speech and existing physical-satellite checks remain intact. No new provider call, fixed duration cap or settings.
- **AI usage meter:** count every actual backup AI Task service attempt, including attempts after failed primary dispatch and backup-first routing, without double-counting logical jobs. Unknown or failed provider estimates remain unknown; measured requests are not a guarantee of billing or savings.

## 2.22.0

- **Local automation diagnosis:** an exact signed-in administrator request can check the automation's current enabled setting, latest recorded trigger and retained terminal trace evidence in a requested time window. Missing, duplicate, private, unavailable or changed evidence stays unverified. Current configuration is not proof of its historical revision, and a trace is not proof of a device action. No new AI call, action payload, automation write or permission from voice recognition.
- **Current room air readings:** answer exact named-room CO2 and fine-particle concentration questions directly from recent, authorised, uniquely selected classified sensors. Preserve explicit configured selection and units; abstain for unknown, stale, ambiguous or estimated eCO2 evidence, and distinguish sensor-reported CO2 from verified direct measurement. No inferred air-quality rating or health advice, cloud request or action.
- **3D decorative catalogue:** added shoe racks, coat stands, laundry baskets, kitchen bins, metal rail fences, hedges, greenhouses and picnic tables. Existing editor resize, rotation and placement controls, saved layout geometry and camera mappings are preserved. Static decoration only, not device control, structural walls or routing evidence.

## 2.21.0

- **Automation review receipts:** after an already confirmed edit, compare retained short trace metadata for the exact automation ID before and after the change. Check the current editor fingerprint, distinguish observed trigger events from retained terminal trace outcomes, and make unavailable, changed or incomplete evidence explicit. A completed trace is not proof of a successful device action or of the exact configuration revision used by that run; existing approval and undo are preserved.
- **Measured appliance power:** answer exact current power questions locally from one authorised, fresh, unambiguous real power reading. Preserve units and reject unknown, stale, restored or ambiguous readings. No guessed aggregate, energy-total conversion, AI request or device action.
- **Garden height transitions:** preview and place stairs at clear boundaries between selected high and low garden sections. Reject gaps, obstructions, third levels and overlapping steps, preserving existing manual/curved step controls and handrails. Added static trampoline and garden swing decorations.
- **Background camera review:** if a completed exact Frigate review already supplies a compatible matching single-person event summary, the existing background post-alert enrichment can use that explicitly labelled saved review instead of another media AI request. Both existing opt-in controls must allow it, scope/source/privacy and bounded time must agree, and ambiguous, threatening, identity-bearing or second-look cases use the original review. Initial alert is unchanged. A Frigate summary is not a claim that Sentient watched every video frame or a guarantee of safety.

## 2.20.0

- **3D door and window placement:** move an opening along a real solid wall section by distance, rather than a nominal rectangular edge. Reject placement in a joined-room opening, widths that do not fit and overlapping openings on either adjoining room. Existing saved layouts, sensor associations and garden/shed geometry stay unchanged unless explicitly edited. A wider door style grows within the greatest real clearance and minimally shifts its own centre when needed; a blocked conversion leaves the original opening intact.
- **Exact saved camera evidence:** an exact neutral question about a finished short clip can use a verified compatible, complete retained clip analysis instead of a duplicate media request. Only an unambiguous matching source, scope, model/provider, language and privacy context qualify; genuine custom questions, partial or HEVC-preview evidence, synthetic/backup results and cache misses follow the existing path. Measured reuse is not a claim about billing.
- **Connection recurrence:** learn from confirmed device outages and verified recoveries during the existing House Health check. After enough continuously observed recovery intervals, show a possible new outage report within 24 hours, with measured outcomes. Missing, stale, restored, restarted or private coverage cannot prove a clear outcome. Uses the existing Offline Cases control; no new polling, alerts, AI calls or actions.
- **Offline voice readiness:** Setup Doctor explains the actual configured preferred and assigned satellite pipelines, speech recognition and synthesis, conversation provider and configured fallback. Separate a model failure from a complete internet outage and distinguish supported local candidates, unknown or remote providers and unavailable routes. Informational only, excluded from Doctor problem counts; no provider request, network probe, pipeline change or claim of tested audible offline operation.
- **Thermostat compatibility:** read the reported single setpoint in heat-cool mode only when the climate entity advertises scalar target-temperature support without range support and neither range bound is supplied. Do not substitute a scalar for an incomplete or conflicting advertised range. This fixes the live controller compatibility found after installing 2.19.0.

## 2.19.0

- **Local heating facts:** exact current thermostat target questions use the uniquely named or configured thermostat's recent authorised reading, including valid target ranges and off mode. Ambiguous, stale, private or unavailable readings are not guessed; this does not infer current room temperature or actual heating activity. No cloud request or device action.
- **Granite readiness:** the existing learning-only memory-tidy comparison also checks both proposals against the same original memory evidence. Only known identifiers, protected-memory rules, bounded removals and unchanged duplicate evidence can pass the conservative guard. A semantic rewrite remains unproved; no trial response can change memory or be promoted automatically.
- **3D garden:** place raised or lowered sections precisely by side, percentage of the selected outline and exact height. Disconnected cuts are rejected without changing the existing plan. Select overlapping levels independently. Added decorative stone walls, raised flower planters and wheelie bins; not device controls or structural wall/routing evidence.
- **Investigation evidence:** open the exact retained unconfirmed-request record behind an administrative device investigation from its private task receipt, with a highlighted anchor in the existing nearby Timeline view. Return to the receipt directly. The link is omitted when the source is missing, ambiguous, expired or no longer permitted; the record is not proof that it caused an outage. No model call or device action.

## 2.18.0

- **Capability and dependency inspection:** the existing Setup Doctor can inspect an exact entity, its registered device, area and integration, Assist exposure and related configuration references. Explicitly configured sensors that cannot be read are identified without silently choosing a different sensor. Literal references are distinguished from possible registry matches; dynamic or indirect references remain unknown. Private entities, state values and configuration secrets are not disclosed by the inspection. Nothing is changed.
- **Repair lab:** private fault write-ups compare independently graded, retained household self-tests before and after a suggested repair, plus matching observed fault recurrences. Missing evidence is not proof that a fault was fixed, and no repair is executed.
- **Local AI readiness:** real learning-only background comparisons show independent local evidence-check results by job family, retained review verdicts and the gaps preventing promotion. Guards for stories and fault drafts reuse existing validation, without extra AI requests. No comparison is promoted automatically or served as a production answer.
- **Battery replacement planning:** use fresh daily battery readings to forecast a possible crossing of the configured low-battery threshold within seven days. Measure outcomes, including incorrect and missed forecasts and unverified cases. Informational only; no new polling, AI requests or alerts. Uses the existing battery-forecast setting.
- **Indoor 3D rooms:** split rectangular room sections vertically or horizontally into joined sections, keeping the room identity, finishes, openings and fittings in place. Resize sections to shape alcoves and recesses without creating phantom partition walls. Existing saved layouts are preserved. Arbitrary diagonal boundaries are not introduced.

## 2.17.0

- **3D garden editor:** draw outlines with up to 24 corners and select or remove individual corners directly, with undo and redo. Reject crossings, retraced edges and zero-area shapes without losing the preceding edit; choose a valid alternate level cut for a concave garden rather than bridging a gap. Existing valid layouts remain unchanged, and old damaged outlines stay visible for repair. Indoor polygon walls are not introduced by this change.
- **Local room conditions:** answer exact named-room relative humidity and temperature-plus-humidity questions in English directly from the configured or single unambiguous permitted sensor. Keep private, stale, unavailable and conflicting readings unknown. Partial readings are reported as partial, without an AI call or device action. Uses the existing Household Facts option.
- **Appliance forecast coverage:** keep measured completion errors separate from outcomes within or outside the predicted range and from incomplete or unverified observations. Preserve enough evidence to account for interruptions and restarts instead of only counting successful predictions. No additional polling or device actions.
- **Measured AI routing:** the existing AI meter shows actual primary-provider replacements, extra trial dispatches, fallbacks and fault-draft attempts separately over seven days. Configured zero-price estimates are not proof of actual billing. The alternative text and prepared-speech routes check existing camera health evidence before starting, and keep the usual provider when there is insufficient headroom. No additional AI requests or automatic promotion of learning-only results.
- **Camera evidence:** bind retained exact results to their registered Frigate source, camera, event and media scope. Keep snapshot analysis separate from clip summaries so an answer about an image cannot silently reuse a different video or another server's result. Ambiguous or mismatched retained evidence is not reused; ordinary safe fallbacks remain.

- **Translations:** diagnostic, replay and evidence interface labels now use the page catalogue independently of optional household-text translation. Existing translations are reused in all languages.

## 2.16.0

- **Simpler Settings:** related settings are grouped into named, collapsed sections, and options whose controlling feature is off are not shown until relevant. Across seven of the busiest menus, initial visible controls fall from 89–92 to 33 in the regression household. All existing optional settings remain available, existing values are retained, and search can locate dependent controls even behind several disabled parents without enabling them. Existing reliability-only settings that are already always on remain built in.
- **Indoor temperatures:** whole-house warmest and coldest room comparisons now exclude the areas configured as outdoors. Explicitly named outdoor temperature questions and comparisons still work.
- **Automation dependency previews:** the existing approval preview shows added and removed entity references and other editor automations that share them, with registry-derived device, area and group candidates. Templates, indirect references and unsupported scopes are identified as gaps. A shared reference is not proof of a clash. Nothing is changed by the preview.
- **Historical device investigations:** queue a private background investigation of the preceding 1–12 hours for an exact exposed device you can read. It compares Recorder availability, attributed ledger changes and unconfirmed requests from the Timeline, with the fixed historical window retained across restart. Nearby events are not presented as causes; missing records are not interpreted as inactivity. Uses the existing background investigations option and no AI calls or device actions.
- **Local AI comparison review:** in the existing AI routing trial panel, an administrator may explicitly request review of the next eligible real comparison. The evidence prompt and two outputs are bounded, displayed only to that administrator, held in memory for at most an hour, and removed after review, expiry or privacy changes. Only aggregate accept/reject/unsure verdicts per provider profile and job type are retained for 14 days. Reviewing does not make additional AI calls or cause trial answers to be served.
- **Saved baseline forecasts:** check explicitly saved unchanged-schedule temperature forecasts during the existing nightly house-model learning cycle (or on request), including rooms with up to four original bound sensors. Missing, changed, ambiguous or private observation evidence stays unverified. The outcome shows observed sensor coverage; a hypothetical scenario is not scored as a real action. No extra polling or device changes.

## 2.15.0

- **Security and Timeline:** administrators can review the retained evidence for an incident, or an individual timeline record, alongside activity 15 minutes either side. Recorded incident evidence is separate from coincident activity, with observed, inferred and unknown states and an indication when records are omitted. Missing records do not establish that nothing happened. This read-only view makes no AI calls and is unavailable in Guest mode.
- **3D house:** turn a rectangular garden into an editable outline directly, add corners up to the existing 16-point limit, add joined rectangular parts to indoor rooms, and place furniture inside irregular gardens more easily. New wooden and picket fences, garden bench, rabbit hutch, cot and footstool. The new items are decorative, not evidence or devices.
- **Local answers:** exact current battery-level and low-battery questions use the existing local Instant answers path. The warmest and coldest rooms and their temperature difference can be read from usable, permitted sensors without AI. Ambiguous, unavailable or private readings are not guessed.
- **Automation rehearsal:** use recorded historical anchors rather than today's state, retain unknown conditions and incomplete outcomes, and refuse unrecorded or unsupported triggers. Learned automation suggestions need adequate recorded support. No devices are changed by rehearsal.
- **Appliance predictions:** completion estimates account for elapsed time and do not show a finish time already in the past. Start-of-run forecast errors are measured against continuously observed completions and shown on the existing appliance card.
- **Local AI fault drafts:** optional, off by default, under AI looks. Use the explicitly confirmed zero-estimate local AI Task alternative for read-only fault write-up suggestions. Drafts are labelled, structurally and syntactically checked, and never executed. The background slot, voice and Frigate resource safeguards, privacy checks and ten-minute no-result watchdog remain; an invalid local draft can fall back to the existing provider in a valid context.
- **Frigate:** if the event lookup cannot find its exact saved review summary, try the finished review ID within the same lookup deadline before asking AI to describe it again. Camera, times, severity and detection scope must agree; necessary second looks and ordinary fallback still apply. Diagnostics count actual recovered summaries, not billed savings.

## 2.14.2

- **Heating that reports late:** some thermostats take longer than three seconds to report a new temperature. Sentient used to say “it hasn't changed yet”, then make a second announcement once it had. It now says “I've asked the heating for 21 degrees. I'll tell you if it doesn't change.” and only speaks again if it didn't work. After a thermostat has reported late once, Sentient stops waiting for it before replying, until it reports quickly again. This is kept in memory only.
- **Comparing rooms:** asking which room is warmest, which is coldest and by how much could end in “I can't confirm the exact temperature.”, although the answer was right. The figure check didn't recognise Home Assistant's live readings as temperatures, so it couldn't work out the difference. It still holds back a difference that's wrong.
- **Times said in words:** the figure check now also reads times such as “between eight and nine this evening”, “at eight this evening” and “at four thirteen”. It used to let these through unchecked.
- **Fewer AI calls:** the voice AI is told not to call the session tool just to write down a question Sentient has already noted. That call made simple questions slower.

## 2.14.1

- With Instant answers enabled, a complete question about person detections on one named camera over an exact rolling number of hours now checks the recorded evidence locally, rather than depending on an AI tool receipt. Existing privacy, guest, exposure, camera scope and uncertain-evidence safeguards remain. Spoken number words also bind the expected period in the AI receipt checks.
- A present-tense greeting such as “How are we today?” is no longer marked as an unsupported historical answer. Other historical questions still require evidence.

## 2.14.0

- **An alert when somebody hangs about** by the car, the bike or the house, at any hour. Off until you switch it on: Settings › Camera security › **Alert if somebody hangs about**, with the number of minutes under it (2 by default).
- Frigate splits one visit into many short events, so Sentient adds up the whole visit across the cameras on the same side of the house. Breaks of up to a minute still count as the same visit. You get one alert for a visit, on the timeline and your phone, with the picture if you have **Describe who it is** on.
- It stays quiet when a door into the house was open or had just opened, when somebody from the house has just come home, or when Frigate knows the face. A gate opening doesn't count, because anybody can open one. For ten minutes after the household has been out there, whoever is about on that side is taken to be them, unless everyone has gone out.
- Only your zones count, never the ones you've hidden, and something Frigate calls a person but that never moves is ignored.
- It needs Frigate with its MQTT events. It uses no AI to decide, and stores nothing: visits are held in memory and go when you switch it off, in Guest mode and with **Forget recent**.

## 2.13.1

- **3D house:** The story of the day also draws the way when somebody goes out by the gate in the daytime. It used to do that only for people coming in, and showed a figure at each camera instead. It needs the 3D layout and a sensor on the gate, and the gate has to open as they go, so people passing in the street aren't mistaken for somebody going out.
- A trip out starts at the door they left by even when they shut it before a camera saw them.

## 2.13.0

- **Pose detection has been removed.** This takes out the pose overlay, the automatic body checks and their trial, the pose speed test, every pose setting and the Sentient Pose Worker app. v2.12.4 is the last version with it.
- Updating deletes the saved body check results and the pose settings, including the provider's token. Back up Home Assistant first if you want to keep them.
- If you installed the **Sentient Pose Worker** app, uninstall it, then remove this repository from the app store. Nothing uses it any more.
- The Security search no longer offers **Person**, which was only there for the overlay.
- **Clip** on a security visit still plays every person event in it from start to end, one after another, with nothing shown twice. It now plays Frigate's own clips in the browser's normal player.
- Clips and pictures still open in the player with a close button, and the phone's Back button still closes it.

## 2.12.4

- **3D house:** While a story draws the way somebody went, the cameras they passed no longer show a second figure standing in the middle of their view.

## 2.12.3

- Fixes the pose overlay on visits longer than 16 seconds that the body check trial looked at before 2.12.0. The overlay stayed blank on those, with no message. It now looks at the recording again.

## 2.12.2

- **The pose overlay covers long recordings.** It refused anything over 16 seconds, so it said no to somebody hanging around for minutes. A longer recording is now cut into pieces that play one after another as one clip, with one time bar for all of it. Each piece waits for its skeleton if you have the overlay on, and the next one is checked while you watch. The limits that protect Frigate are the same.
- **Clip** on a security visit plays every person event in it. Frigate often splits a longer visit into several. Nothing is shown twice, and the moments between them are left out.
- Every person clip opened from the Sentient page offers **Show pose overlay**, not only those found by the search.
- The body check player shows the whole of a long visit instead of only the parts that were checked.

## 2.12.1

- Learn-only local background AI uses available resources rather than a fixed 12-comparisons-per-day limit or a one-minute cooldown. Set an optional daily comparison limit in Settings (zero means no fixed limit). Only one comparison runs at a time; existing privacy, voice, Frigate headroom and AI budget safeguards still apply. A recovery pause follows only interrupted or failed requests.
- All eligible comparisons, including briefings, can finish without a short per-job deadline. Home Assistant AI Task exposes no progress heartbeat, so a ten-minute no-result watchdog keeps a stuck request from occupying the trial slot indefinitely. No foreground latency targets, usual-provider answers or offline fallback settings are changed. Comparisons remain learn-only.

## 2.12.0

Update the Pose Worker app to 0.4.1 with this one. With an older app the checks still work, but without the new pictures, and a refusal by the app isn't waited out.

- **Skeletons on the body check trial.** The latest checks show the body drawn on the clearest frame of the clip. Tap a picture to play the clip with the skeleton, and mark the check right or wrong beside it. A long visit plays in the parts that were checked.
- Clips and pictures on the Sentient page open in a player with a **Close** button. The phone's Back button and Escape close it too, and full screen keeps the skeleton.
- A clip the trial has already checked reuses that check's skeleton, so it shows at once. For the latest 30 checks Sentient now keeps one small picture and the landmarks. Only administrators can see them, and they go with **Forget recent**, a new trial, or switching body checks off.
- Between samples close together the skeleton moves with the body. It used to flash for a single frame.
- **3D house: live figures outside.** A figure stands where a Frigate camera sees somebody's feet, and never goes past the last real position. Feet out of the picture light the camera's area instead, and "Last seen here" stays for a minute. No names, nothing stored, hidden in Guest mode and hidden zones. It has its own switch in Settings, on when the House view is.
- **Edit house layout** handles cameras with two lenses in one picture, and **Line it up by standing outside** suggests a better angle from spots you mark.

Fixed:

- The pose overlay said Frigate was busy whenever any camera dropped a frame. It now waits and carries on by itself, and a camera that keeps losing its connection no longer holds up checks on the others.
- Body checks called somebody upright "crouching or sitting" when their legs ran off the bottom of the picture. That is now unclear.
- **3D house:** In the story of your day and "Why?", the path of somebody coming in stopped in the garden if the door they used was already open, because only a door that opened after the last camera saw them counted. A door already standing open now counts when two or more cameras show which way they went and they didn't turn back. It works the same for somebody going out. The path also goes up the middle of straight steps instead of along their edge.
- Reliability no longer counts answers from Sentient's own records as given without looking. Old entries clear within 7 days.
- Camera history looks up the period you say, and a look-up that doesn't fit the question uses the ordinary one instead of failing.
- The features list counts heating, auto-off and open-window heating when they do their job, not only when somebody speaks to them, so they no longer show as quiet while they're working.
- Reliability no longer logs "said it was done, but nothing was done" when an automation, rule, setting, plan or house goal really was changed. A read-back or a refusal still counts as nothing done.
- When Sentient asks to hear a half-heard sentence again, that isn't logged as a question it couldn't answer, so it isn't asked again or tried as a new skill overnight.

## 2.11.4

- **Learn-only background AI trial** is an opt-in comparison of completed structured text jobs (announcements, tomorrow, reflections, briefing, story, memory tidy and fault write-ups) against the selected zero-estimate alternative. At most 12 a day, one at a time, with a bounded input, no extra primary calls, no use of candidate replies, interruption on active voice and passive Frigate headroom checks when Frigate is installed. Shows aggregate valid formats, decision agreements and latency in the AI routing status. Routine comparisons are bounded to 30 seconds; overnight reflection and memory tidy may take up to 120 seconds and fault write-ups up to 180 seconds, with continuing passive resource checks and interruption for voice. Format and decision agreement are not prose accuracy; verify the alternative is local before enabling. Disabling clears the statistics; bounded aggregate samples persist for up to 14 days.

## 2.11.3

- Before falling back to its own AI clip watch for a missing Frigate summary, Sentient checks the finished review on the local Frigate server. If the exact review already has its summary, it uses that instead. Missing, mismatched or unavailable metadata still follows the existing cover path; security warnings, camera settings and voice are unchanged.
- Automatic background AI routing keeps the usual provider during an active Assist satellite voice turn or while another routed alternative job is running. The voice agent, explicitly chosen providers and offline fallback are unchanged.

## 2.11.2

- **3D house:** Keep the whole sun, moon and clouds above the highest part of the model, including split-level layouts. They scale to the space available on a smaller screen, without changing the house layout or device controls.

## 2.11.1

- Optional low-thinking prompt control for a compatible local alternative AI Task. Choose the same entity as the routing alternative and enter the documented control in Settings → Doorbell & AI looks → AI looks. Clear either field to disable. For Granite 4.2, enable thinking on its dedicated AI Task and use `{reasoning effort: low}`. Other models can use their own documented prompt controls; native API-only reasoning levels are not exposed by Home Assistant AI Task. Voice, explicitly selected providers, structured results, pictures and backup requests are unchanged.
- Recalibrate after changing the model or reasoning control. Samples of a different control, or other explicit uses of the local entity, cannot establish its suitability for automatic routing. Failed local jobs retry the usual provider without the local prompt control.

## 2.11.0

- **Automatic body checks**, in Camera security, looks at each finished person clip from the cameras you choose, using the local pose provider. Security shows whether it found a body, how the person was standing or crouching, and whether they were moving. It is off by default, and it never alerts you or changes an alert.
- It runs as a week's trial with a score by day and by night. You mark checks right or wrong. After the week it stops, and a repair in Home Assistant asks you to choose.
- Visits longer than 16 seconds are checked in up to six parts spread across the visit.
- **Samples per second** goes up to 10, for the checks and for the pose overlay, so quick movements are less likely to be missed. Above 1, every camera must report at least 4.5 processed FPS, where 2 used to need 5.
- **Pose speed test**, in the Camera security settings, checks one of your recordings at rising rates while watching Frigate, and suggests the highest rate this machine can keep up with. You choose whether to use it.
- Longer visits and more than 1 sample a second need Pose Worker app 0.3.0. Update both together.

Fixed:

- The setup doctor said Frigate was offline in a house without Frigate, and the warning never went away (#542). An MQTT broker can keep an old "offline" message for Frigate, so the two Frigate warnings now appear only where the Frigate integration is set up.
- Each problem in the setup doctor has a **Check again** button. The words "CHECK" and "FIX" looked like buttons but did nothing.
- The pose overlay was refused on a camera in **Cameras allowed despite hidden zones** unless a security setting also named that camera. Being on the list is now enough.
- 3D house: a camera clip no longer shows its still picture round the edges.

## 2.10.1

- AI Task routing retains bounded, recent calibration and text-job outcomes across restarts, and clears them when the provider pair changes or routing is disabled.
- Short welcome messages, daily digests and plain-text briefings can use a calibrated cheaper provider; long requests, structured jobs and camera analysis keep their existing provider. Failed or empty alternative replies retry the primary without incorrectly reporting a primary outage. Calibration probes are isolated and check the expected reply.

## 2.10.0

The 3D house gets blinds, and the requests from discussion #538.

- **Blinds, curtains and shutters.** Add one to any window or glass door in **Edit house layout**, or take it off: roller, Venetian, vertical and Roman blinds, curtains and outside shutters, in any colour. It stands on the house as the real one does and moves when that moves. Tap it to open, stop or close it, and to set how far when its motor can stop partway. A blind that is down keeps the sun out of the room on the model too. It finds its own cover in Home Assistant, or you choose one. New switch: **Blinds, curtains and garage doors** in Settings, on by default.
- **New doors.** French doors, sliding glass doors, and garage doors that open and close with the real one. A garage door asks for a second tap before it opens.
- **19 pieces for indoors:** dishwasher, oven, cooker hood, food processor, wine cooler, fireplace, pellet stove, water heater, air conditioner, dehumidifier, vacuum cleaner, games console, home cinema, control panel, server rack, home battery, water softener, smoke or CO alarm, and leak sensor. Each one shows when it's working. A tap never lights an oven, a stove or a fire.
- **For the garden:** pergola, vegetable patch, solar panels, robot mower, garden light, car, motorbike and bicycle; asphalt; steps that curve or run diagonally; and handrails. The roof can have solar panels at the front, the back or both.
- **Clouds stay above the house** instead of going behind it.
- **The path somebody took follows the real way.** Under "Why?" and in the story of your day it goes in through the gate, round sheds and whatever else stands in the garden, and up or down by the steps. When a door opens just after the last camera saw them, the path ends at that door.

Fixed:

- The story of your day said Sentient had opened a door or a gate ("I spoke to the phones and opened the front door") when somebody had opened it by hand. It now says the door opened, and a line that claims otherwise is dropped for the recorded words.
- Scrolling the page with a finger on the house switched lights and changed their brightness. Now only a tap switches a light, and only a finger that rests first and then slides sideways dims it.
- The sun was at the wrong height when the garden is on a lower floor than the rest of the house.
- "Why?" said "The camera saw a person" even when the picture showed nobody. It now says the camera reported one.

## 2.9.1

- **Cameras allowed despite hidden zones**, in Camera security, lets an administrator use the pose overlay on chosen cameras that it otherwise refuses. A camera is refused when it has a hidden zone, or a zone with the same name as another camera's hidden one, because the overlay shows the whole picture. The list is empty by default, and the zones stay hidden everywhere else.
- Pose Worker app 0.2.0: **Download MediaPipe's model files** fetches both files from Google when you turn it on. The Documentation tab has a full Windows guide for making the YOLO26 file.
- Pose Worker app 0.1.1: recordings from cameras that don't state a pixel shape are checked. They were refused as unsupported.

## 2.9.0

- Optional local pose evidence in Security for administrator-selected Frigate person recordings. An independently managed provider supplies sampled landmarks, confidence and coverage. The overlay follows the original recording’s presentation timestamps and is off by default.
- Pose replay checks camera access, guest mode, private zones and Frigate headroom. Evidence expires from the open player and is kept out of alerts, voice replies and stored recordings.
- An optional CPU worker can run as a Supervisor app on the same amd64 Home Assistant OS machine. The replay overlay supports portrait recordings within the existing pixel budget and verifies the clip hash on ordinary LAN HTTP.
- The worker app has two engines, MediaPipe and YOLO26. You supply the model files. Nothing from Ultralytics is included or downloaded.
- Events of up to 16 seconds are checked even when Frigate's clip starts a few seconds early. The player says when a recording is too long or Frigate is too busy, and the worker app's log says why a check stopped.

## 2.8.2

Three small fixes to how the 3D house looks, seen on a real wall tablet:

- "Why?" gives the reason for a camera alert in plain words. It said "said (Frigate reported person)"; it now says "The camera saw a person."
- The "Why?" panel is no longer see-through, so the words behind it don't show through the reason.
- The buttons under More are no longer cut off at the top: their glow and their counts show in full.

## 2.8.1

Fixes three faults that came in with 2.4.3, 2.5.0 and Voice Recognition 0.5.1:

- **Right totals are said again.** "The kitchen light came on 11 times and the hallway light 32 times, so 43 times in total" was replaced with "I can't confirm the exact number", and so were most sentences comparing two devices. Totals are now worked out from what was looked up, and each count is held to the device it's said of. Swapped counts and wrong totals are still caught.
- **A short "yes" to "Is that you?" counts again.** Voice Recognition 0.5.1 stopped sharing the name of a voice carried over to a "yes", so the answer was never accepted. It is now, but only for the person who was asked about.
- **"Why was the bedroom cold?" mentions heating controlled from another room.** It's given as the likeliest reason only when it's the heating chosen in Settings or it's in that room.

Fixed as well:

- A wall tablet kept its old page after an update until somebody reloaded it. It now loads itself again once nobody is using it.

## 2.8.0

The 3D house. Everything here is set in Settings → Edit house layout, and a layout that doesn't use it looks as it did.

- **A garden in its real shape.** Tap a garden and drag its corners. Pull a small dot between two corners to add another; a corner put in line with the ones beside it goes away. Fences, gates, sheds, cameras and what a camera covers follow the shape.
- **Higher and lower ground.** "Add a part, higher or lower" makes a patio, a lower lawn or a raised bed, up to three metres above or below the floor of the house. A low wall holds up the higher side, and whatever stands there stands at that height.
- **Steps.** Put them where two heights meet. They go up to the higher side by themselves.
- **What the ground is made of.** Grass, paving slabs, block paving, decking, gravel, soil or your own photo, in any colour.
- **Colours on the outside.** Painted, brick, stone or boarded walls, a roof colour and a colour for the outside doors, seen while the house is shut. The glowing outlines stay.
- **Stairs that turn.** Two flights side by side are now one staircase with a half landing: downstairs shows the flight up to the landing, upstairs the flight that comes up from it. They used to look as if they crossed. If the wrong one goes first, tap it and change "This flight goes".
- **The sun, the moon and the clouds.** They stand round the shut house where they really are, the moon in its real shape, with as much cloud as the weather says. They go with the weather switch in Settings.

Fixed in the 3D house:

- The nearest way out treats a turning staircase as one, so its line no longer starts in the middle of the stairs.
- The story of your day, and "Why?", no longer stop with "Unknown error" when an alert in it only went to the phones.
- In the story, the house turns to the door it is about. With a gate that stays quiet after the back door opens, it used to turn to the back door.
- "Why?" in the middle of a story shows the clip once instead of twice.

## 2.7.2

Fixed in "answers on the nearest screen", found on a real wall tablet:

- A tablet stopped showing answers after every Home Assistant restart until its page was reloaded. The page was back before Sentient was, got refused once and never asked again. It now keeps asking until Sentient answers.
- "Who was at the gate yesterday?" showed nothing for a camera without written clip notes. It now says when the camera saw a person and shows those recordings, from the camera's own record. Left-out cameras and hidden zones stay out, and people marked as a mistake or a cat aren't counted.
- "Show me how cold the bedroom got last night" now draws the chart instead of going to the AI.
- Two uses of Home Assistant's device list that stop working in 2027 are replaced.

## 2.7.1

- Voice identity questions are answered from the current recognition result, including natural phrases about the sound of a voice. An unknown, ambiguous or carried-over result cannot name a previous speaker. Short follow-up hints are not used to identify or attribute personal facts.

## 2.7.0

- **Teach a routine by doing it.** Say "watch this", then dim the lights, put the TV on and shut the door. Say "that's it" and Sentient reads back what it saw, asks what to call it, and saves it as a voice routine after your yes. "Leave out the hallway light" takes something out first. **Watch me** on the Voice routines page does the same with buttons, and the two share one lesson.
  - It counts what people did by voice, in the app, on a dashboard or at the wall switch. What Sentient or an automation did meanwhile is left out. Each device is set to how it was left.
  - Locks, alarms, gates and garage doors are never part of one, nor is anything on the never-touch or ask-first lists or not shared with the voice. It says what it left out and why. This is checked again on every run.
  - A door or window you shut, or a lock you locked, becomes a reminder: the routine tells you if it's still open.
  - It works from any speaker, because the routine only runs when somebody asks for it. Automations, which run by themselves, still need a signed-in administrator. Guests can't teach one.
  - It stops watching after ten minutes, and a restart ends a lesson. It can't replay the music that was on, and it doesn't copy the pauses between steps.
  - No AI in English; other languages go through the AI. Settings → Mind: "Learn a routine by watching", on by default. Off: a lesson in progress is dropped, and routines already saved stay.

## 2.6.0

The 3D house:

- **The story of your day.** Come home and "While you were out" waits at the top of the house, one tap away; it is also under More, with today, last night and yesterday. The house turns to where each thing happened, as it was then, with the camera's clip beside it, the way somebody walked from one camera to the next, and Sentient telling it aloud on that screen only. At night or while it was told to hush, the sound starts off. It uses at most one AI call each time, only when you play it, and any figure that isn't in the record is left out. Settings: "The story of your day".
- **"Why?" on alerts.** On an alert, an open door or gate under Watch, a line it said, a step of a replayed visit, or a held lamp: what Sentient saw, what it did, and why it spoke or kept quiet. If no reason was written down, it says so. Settings: "Why?" on alerts.
- **Its cameras know the layout.** From where each camera stands and faces, Sentient works out which doors, gates and ground it covers. The front door opening no longer explains somebody in the back garden, a journey between two cameras is only joined up where there was a way through, and an alert shows the camera that really looks at that door. Settings: "Cameras use the layout".

Fixed in the 3D house:

- It stayed blurred after a slow spell, such as a tablet waking from its screensaver. It gets its sharpness back once the screen is quick again.
- A link straight to the house (or to one page of the dashboard) opened the dashboard's first page instead.
- A group such as "all plugs" was shown beside the plugs in it.

## 2.5.0

**Show me, don't just tell me.** When an answer has something to see, the nearest wall tablet shows it while Sentient says it. There's no extra AI call.

- **Who came.** "Who came to the door today?" plays each visit's clip as it's described, in order. "Who was at the gate last night?" does the same for any camera whose clips Sentient watches. If a tablet can't play a clip, it gets Frigate's moving preview, then the still picture.
- **Why it was cold.** "Why was it cold last night?" draws the room's temperature with its open windows, the heating and the air outside. Sentient works the answer out from Home Assistant's history. It only names a likely reason when a window was open, or the heating was off, while the room cooled. Otherwise it says that it can't see one. "Why was the kitchen so hot yesterday?" works too.
- **Charts beside answers.** "How long was the heating on yesterday?", "how cold did the bedroom get last night?" and "more than yesterday?" come with a chart, and so do the AI's own lookups. Single times and counts are only drawn when you ask with "show me".
- **Which screen.** A tablet you speak to, then one in the same room, then one on the same floor. A tablet somebody else has just touched is left alone. A phone or computer only shows it when you start with "show me". Touch a clip or chart to go through it yourself.
- **What stays private.** Nothing is shown to guests, in private rooms, or to a user who may not see that camera or sensor. A live door alert closes it straight away. Nothing is stored.
- Works over any dashboard, on tablets with Kiosk Satellite, Fully Kiosk or browser_mod. Questions in English for now. Settings → Tablet screen: "Show answers on the nearest screen", on by default.

- Charts are withheld when the underlying state history is incomplete. Heating in another room is not used to explain a room temperature change.

## 2.4.3

- Daytime camera filtering requires every known alarm panel to report disarmed. Armed home, disarming, missing and unreadable panels cannot hold a boundary alert back.
- Check explicit history counts against each named device, not a shared pool of numbers. Combined counts require distinct devices with the same complete recorded window and count type.
- Never call unreadable lights off; report which lights could not be read.

## 2.4.2

- **"Put that change back" reaches the right tool.** These are the words Sentient suggests after changing an automation, but they weren't recognised.
- **It can't say an automation was put back, saved or removed when nothing was changed.** On a real house it did, twice. That claim is now checked like the others: the AI is asked once more, and if nothing was done, Sentient says so.

## 2.4.1

The 3D house:

- **Noise at the doorbell isn't somebody ringing.** A doorbell camera has a dozen sensors with "doorbell" in the name. The house now turns and says "somebody rang the bell" only for the bell itself, not for the noise, tamper or person sensors beside it.
- **A tree or diffuser whose light is in no room** is drawn properly. Before, it could leave a white patch across the room.
- **The six view buttons** no longer run into each other on a wide tablet.
- **Wording.** One light or window that can't be read is named ("Bathroom light unknown" in place of "Lights · 1 unknown"), and a name that starts a line starts with a capital.
- A device whose own icon is only a question mark gets a picture from its name.

The rest of Sentient:

- **Saying what it did.** When Sentient starts finding out why a device drops off, or an automation was changed or put back, it says so instead of "I couldn't confirm that an action was completed".
- **Changing an automation by asking works with Google's AI.** It was always refused before. Every read-back now ends with a question, so a speaker keeps listening for your yes.
- **"Are all the lights off?"** counts lights in rooms marked private too, and a door or window that can't be read is named instead of being called shut. What happened in a private room earlier still isn't told.
- Two ways of reading the device list that Home Assistant is retiring in 2027 are no longer used.

## 2.4.0

- **Counts, times and "how long" from the records.** "How many times did the back door open today?", "how long was the heating on yesterday?", "when was the kettle last on?", "how cold did the bedroom get last night?" and "more than yesterday?" are answered from Home Assistant's history with no AI call, and so is a follow-up such as "and the day before?". Follow-ups last two minutes, for the same person on the same speaker. Anything it can't be sure of goes to the AI, which has the same figures through one tool. A gap in the records makes it "at least". English for now. Settings → Voice: "Counts and times from the records".
- **Figures are checked before they're spoken.** Counts, times, temperatures, the heating's setting and "all the lights are off" in an AI reply are compared with what was looked up, also when the reply starts early. A wrong figure is looked up once more, read-only, and put right, or that one sentence is left out. No second AI. Settings → Voice: "Check figures before speaking".
- **Automation changes by voice can be put back.** Before your yes you hear which other automation it clashes with or repeats, and how an edit would have gone lately. "Put that change back" restores it exactly, or takes a new one away. A week later the timeline says how often it ran and whether anyone kept switching things back. Settings → Extra skills: "Look after automation changes".
- **"Find out why the porch sensor keeps going offline."** Sentient sets each drop-out beside what else happened: others on the same hub, a plug switched off, a low battery, a weak signal, the time of day, Home Assistant restarting. It says once what it found, with the evidence, or after a week that it doesn't know. Restarting an integration waits for an administrator's yes, and the week after a repair is watched to see whether it held. It carries on through restarts. Settings → Mind: "Find out why devices drop off".

## 2.3.0

The 3D house:

- **A light can be in more than one room.** One light over an open kitchen and dining room only ever lit the kitchen. In the layout editor, tap a light under Things and tick every room it lights, or pick a room and tick its lights. It glows in each of them, has its own place in each, and tapping, sliding or opening any of those rooms works it. It's still one light in the counts and in "Lights off".
- **Lights with no room.** A light that isn't in any Home Assistant area, or whose area isn't on the plan, can be put in the house: Things → "Put a light in the house".
- **Lining up a camera.** Tap a camera in the layout editor and its latest picture lies on the plan, the way Watch lays it on the ground, and follows as you change the numbers. Which way it looks can now be typed too, and turning it by its dot is no longer held to steps of five degrees.
- **Things you can add and tap.** Kettle, coffee machine, microwave, toaster, air purifier, air diffuser, fan, portable heater, floor and table lamps, speakers, a robot vacuum and a Christmas tree join the furniture. Put them in a room in the layout editor, pick the device each works with, and tap it on the house. A heater needs a second tap.
- **Floors and walls.** Each room can have a pattern, a colour or a photo of its own on the floor and on the walls. A photo is kept in Home Assistant's own image store.
- **Leaving and bedtime.** More → Leaving, or Bedtime, lists what is still on or open and lights it up. Tap one to sort it out, or turn them all off. Tick what may stay on in the layout editor.
- **Trouble spots and jobs.** Low batteries, devices that don't answer, sensors that haven't changed for days, and maintenance that is due, each where it is.
- **Pointing.** The house turns to the room or device Sentient is talking about, and to the door or gate when somebody is there, with its camera.
- **Weather and season.** Rain, snow, wind and night around the house, rain coming in at an open window, heat getting out of an open one, and small touches for the time of year.
- **Music.** The house shows which speakers are playing. Drag the music to another room to move it, where the two speakers can hand it over.
- **Moods, scenes and lamp colours.** Four moods for each room and its scenes. Hold a lamp for brightness and colour.
- **Close-ups and your own views.** Double-tap a room to step inside. Views you keep are saved to your Home Assistant user.
- **Try a routine first.** More → Try a routine shows what a routine, a scene or a script would change before you run it. Nothing is switched until you say so.
- **The day in a minute** plays the last day back.
- **Safety view.** When a smoke, gas or water sensor goes off, the house opens there and shows the nearest way out. It only knows the doors you have drawn, and it doesn't replace an alarm.
- **Pinned notes and talking to a room.** Pin a note to a room, which Sentient remembers too, or type something for a speaker in that room to say.
- **Idle and guests.** Left alone, the house turns slowly. While Guest mode is on it only shows what you let guests use.
- All of these have their own switch in Settings → System → This page, on with the House view.

The rest of Sentient:

- **Everyday requests without the AI.** Simple commands are understood the way people say them: "Can we turn the kettle on, please? I'd love a brew." Switching something on is done straight away when one of your own offers does exactly that, and "turn the heating up" or "down" works for the one heating thermostat, to the temperature an offer uses or by a degree. "Ask first" labels, the never-touch list, what's shared with voice and guarded control still apply. Today's and tomorrow's weather, "will it rain?" and "what did you say?" are answered from the house too, and "Yeah, no." is a no.
- **Air boxes that make up their carbon dioxide.** Many report their fumes (VOC) reading plus 400 as carbon dioxide. Sentient now spots that, speaks of fumes and quotes no number. Very bad air gets stronger words, once.
- **Rain.** Nothing is said once it's already raining, about something open for less than ten minutes, or about a gate you haven't chosen. Going in and out of the same door is one warning.
- **Remarks** no longer claim "I have kept the purifier running" for something Sentient didn't do.
- **Boundary alerts by day.** Only the picture from the camera's own recorded event can hold an alert back. In 2.1.1 a picture taken a little later, after the person had gone, could too. With no recorded event the alert now goes at once.
- **Doorstep pictures.** No look for a parcel when the front door was opened around the visit, unless a parcel is known to be waiting.
- **Timeline.** One line for one person coming or going, instead of one each for the door, the gate and the doorbell.
- **Film lines.** A statement that doesn't sound meant for the house gets one short answer with no question, and the speaker stops listening. It's part of "Ask again when a speaker half hears".

## 2.2.0

The 3D house comes to life. Each part has its own switch in Settings → System → This page, on with the House view:

- **Furniture that works.** A TV lights up while it's on, the washing machine turns while it runs, and a radiator, a cooker, an electric blanket, a desk and a fountain show it too. Tap one to switch it, where Home Assistant can. The house finds each piece's device by its name and room; choose it yourself, or "None", under Furniture in the layout editor. A TV that Home Assistant can only turn off can be given something that turns it on, such as a plug or a script.
- **Replay a visit.** Watch lists the last day's door and gate visits. Pick one and the house plays it: the camera that saw someone, the gate swinging open, the door, each at its moment. It comes from Home Assistant's own history, so nothing new is stored.
- **Camera pictures on the ground.** Watch, and an open garden, lay each camera's latest picture over the ground it covers. It's worked out from the camera's height, direction and width; "How far down it looks" in the layout editor lines it up.
- **Power.** Rooms glow by the power their devices are using, with the cost an hour at your energy price. The day strip shows earlier hours from Home Assistant's statistics. Readings that count the whole house are left out, and what isn't in a room is shown on its own.
- **Sunlight.** The sun shines through the windows at its true angle for the time of day and where the house is, past the walls and the furniture, and less when it's cloudy. The house shades its own gardens. Say which way the front faces under Rooms in the layout editor first: a compass on the plan shows where the sun is now, to check it by.
- Doors, windows and gates swing open and shut instead of jumping.

## 2.1.1

- **Heating that doesn't answer.** After a thermostat is asked for a temperature, Sentient checks that it reported back. If nothing has come back it asks Home Assistant for a fresh reading, then says it can't see the real setting rather than that the request failed. If the thermostat did answer with another number, it says which. Either way a boost still goes back at its time; before, an unconfirmed boost lost its return.
- **"Turn everything off"** no longer reaches Sentient's own switches, or the settings switches of other devices. Naming one still works.
- **Purifier.** Sentient no longer suggests a purifier that's already running, and offers one only where there is one.
- **Repeats.** Rain with a window open, and poor air in a room, are mentioned once, whichever part of Sentient gets there first.
- **Boundary alerts by day.** With someone home and awake and the alarm off, and with descriptions of who's there switched on, the camera's picture is checked before the alert goes out, for up to 25 seconds. If nobody is visible the sighting is kept in the timeline without an alert. At night, with nobody home, with the alarm on, or if the picture can't be checked, the alert goes out at once as before.
- **Late news.** "Finished" for a quick appliance, such as a kettle, is dropped after 15 minutes if nobody could be told, instead of two hours.
- **House health** no longer reports a media player that is only switched off as a lost device.
- **Timeline.** It keeps up to 2,000 entries instead of 400, with everyday light changes limited to 400 of them, and the page shows the last three days in full.
- One visit is no longer logged several times when a person sensor flickers. Turning off a group, or going round the house at bedtime, no longer counts as a complaint about each light.

## 2.1.0

The 3D house:

- **Open windows swing open.** An open window was only drawn open when its contact sensor had been picked in the layout editor, so most layouts showed it shut while the house said it was open. A door or window with no sensor picked now takes the one in its own room: the room's window sensor, or the one whose name fits best. Two that would do equally well are left for you to pick. The editor shows what was found, and "None" keeps a window without one. An open window is now drawn with its sash standing out from the wall.
- **Choose what the house shows.** In the layout editor, under Things, every light, device and camera has a tick. Untick one and it's taken out of the model, its lists and its counts, and tapping a room no longer switches it. Nothing changes in Home Assistant or on the dashboard, and it comes back where it stood.
- **Gates.** Type is now Door, Window or Gate, in a wall, a fence or on a shed. A gate has posts, bars and a brace, and swings open with its sensor. A door in a fence can be a plain door too.
- **Furniture with detail.** All 27 pieces are redrawn: cushions and arms on sofas, pillows and a folded quilt on beds, ladders and rails on bunks, taps, hob rings, handles, books on shelves, a trampoline with its mat. The model takes no longer to prepare than before.

## 2.0.6

- **Idle appliances.** An oven reporting "Ready To Start" or "No Program" was taken as running, sometimes for days, and its "finished" was never said. Those now count as idle. Thanks to @wattcraft-star (#518).
- The same goes for the idle, ended and delayed-start states of Home Connect, Miele and SmartThings appliances, such as `inactive`, `no_program`, `program_ended`, `waiting_to_start` and `stop`, written with spaces or underscores. A Miele appliance that is `not_connected` is treated like one that's unavailable.
- A pause partway through is still part of the same run.

## 2.0.5

- **Camera spots by voice and in the Ask box.** A plain question about what's at a spot now, such as "Is there a car on the driveway?", "Is anyone at the side gate?" or "Is the drive empty?", is answered by looking through that spot's camera. Before, it could go looking for a sensor and say there wasn't one. In English these are recognised without the conversation agent, so they cost one AI call for the picture. In other languages, and for longer questions, the agent is now told that the spot is a camera view and always has the camera to hand.
- The Ask box on the Sentient page does this whichever agent it uses. As with "Ask the camera", it's for administrators.
- **Cameras not exposed to Assist.** When that's the only thing stopping a look by voice, Sentient says so and where to change it, instead of a made-up reason.
- Questions about the past, devices and lights at the spot, and whose car it is are answered as before. Reported in #515.

## 2.0.4

- **Cameras with live video only**, such as newer Google Nest models, now work with Camera spots, camera questions, watches, checks, the drive and the doorbell. Home Assistant answers a request for their picture with a blank stand-in image, so Sentient takes one frame from the live video instead and leaves the stream. That takes a few seconds, and on a battery camera it wakes the camera as opening its live view does. A frame is shared for ten seconds, and after a failure Sentient waits twenty seconds, to stay within Google's limits.
- The blank stand-in is never sent to the AI or taken as an unchanged scene. If no frame can be had, Sentient says it couldn't look.
- Home Assistant downloads the free `aiortc` library the first time such a camera is looked at. It needs the `av` package 14 or later, which current Home Assistant versions include. Other cameras work exactly as before. Reported in #515.

## 2.0.3

- **Front door arrivals.** Someone who reaches the doorstep and opens the door more than six seconds later is no longer written down as going out, and is announced. Inside six seconds the camera and the door sensor can't tell arriving from leaving, so those are now worded "came or went".
- **Frigate summaries** always include the threat level, empty when there isn't one, so automations reading it no longer fail.
- **Ignored devices.** Putting a device on House health's ignore list no longer reads as "back online".
- **Asleep or awake.** Once the house is up, a quiet spell that morning must last an hour before it counts as asleep again.
- **Rain warning** names only the openings it hasn't mentioned yet.
- **Voice.** "Stop listening." ends the conversation even with other talk caught after it, and a follow-up that can't be made out twice ends it too, instead of keeping the microphone open. Home Assistant's own "Error: satellite_abort" is no longer kept as a reply. Answers that came from a web search or a briefing are no longer marked as unchecked.
- **Overnight thoughts** never claim a device turned itself on or off.
- **Translations.** A sentence is translated whole or left for the AI translation, never half and half. On/off results, offers, the rain warning and the new door wording are in all 30 languages, with more ways to say yes, no and "that's all". Three French camera labels are no longer in English.

## 2.0.2

- **No more wrong names from a face.** A camera note names someone by face only when Frigate's own recognition, on your computer, named them too. Before, the AI's own comparison with a face photo was enough, and with one photo to choose from it could put that name to a stranger. A name from how someone usually looks still works, but it no longer clears a warning, and neither does a recognised face when somebody else is in the alert. With People profiles on, a face linked to a profile can be named without its photo going to the AI.
- **Cover for a missing Frigate summary** (Settings → Cameras → Event clips, "Step in when Frigate's summary never comes", off by default). If an alert has no summary two and a half minutes after it ends, for example because Frigate's AI was over a limit, Sentient watches the clip itself. One AI call each, within the daily clip limit. Turning it off stops this at once and keeps the notes already written. It needs MQTT, and an alert that ends just before Home Assistant restarts isn't covered.

## 2.0.1

- **Less work during Home Assistant startup.** Discover appliances when their membership changes and check speaker sensors against their own devices. Appliance detection and learning continue when announcements are off. Addresses #511.

## 2.0.0

- **The Living House.** The preceding releases add optional household investigations, private voice replay, calibrated AI Task routing, household scenarios, background investigations, anonymous room evidence and local Frigate state and event evidence.
- **Local household questions** (Settings → Voice → Advanced, off by default). Signed-in English and French Assist can count confirmed contact changes, compare today's counts with yesterday's and compare two rooms' temperatures. It can answer a short follow-up about the same contact in the same conversation. The replies use existing evidence, with gaps and observation times, and make no model requests or device changes.

## 1.100.8

- **Find retained Frigate object events.** Search one authorised camera in Security by supported object type and recent time window. Confirm the exact retained recording before opening its existing clip in the browser.

## 1.100.7

- **Review existing Frigate visual states.** The Security tab can show a configured door, bin or object state with its age, optional confidence and day/night review totals. Sentient reads the exported classifier state and checks any named crop mapping without requesting an image.

## 1.100.6

- **Anonymous room activity in the 3D house.** Select existing indoor motion or occupancy sensors. A room can show source age and confidence while you view it, and stays unknown without positive evidence.

## 1.100.5

- **Background investigations in Tasks.** Queue a bounded device availability or electricity check using the existing household records. The inbox shows its checkpoint and deadline. A cancelled check can be resumed before its deadline. Results stay in the inbox.

## 1.100.4

- **Compare house scenarios on Mind.** Simulate a heating delay, extra heat loss from an open window, heating off or two appliance runs. Compare learned room estimates and available power measurements, see possible conflicts with heating goals, and optionally check a baseline prediction against later Recorder evidence.

## 1.100.3

- **Compare AI Tasks on prepared speech.** An optional shadow comparison measures the existing French and Finnish phrase pack job. A separate switch can use a verified faster alternative with a lower configured estimate. The Mind page keeps calls, latency, reference checks and known cost coverage.

## 1.100.2

- **Local voice replay.** Mind can compare spoken-answer checks with made-up examples chosen from fault categories. An administrator can mark a fault or false alarm without sending a transcript to a model or changing a prompt. Turn it on in Settings → Voice.

## 1.100.1

- **Optional household investigations.** Ask signed-in English Assist about a cold room, unusually high electricity use today or the number of verified openings and closings of a named contact. Under Settings → Voice, enable Unified household evidence lookup and Household investigations. The lookups use existing local records and flag gaps.

## 1.100.0

- **A profile for each person** (Settings → Voice → People profiles, off by default). What somebody says about themselves is saved as theirs by a lasting id, so renaming them or their saved voice never loses it. Profiles are made on the new People page (Mind tab) with the person there and agreeing.
- **Sentient works out how sure it is for every request.** *Sure*: a strong voice match backed up by their phone in the room or a clear lead over other voices, a login only they use, or a yes to "Is that you?". *Probably*: any other match. *Not sure*: everyone else, Alexa, private rooms and guest mode. Personal memories need sure, everyday likes need probably, and the rest get household facts only. No extra AI calls.
- **Four gaps closed while it's on.** A memory that named the speaker was saved as the household's. A typed or Alexa request could be given anyone's memories. Anyone could have anyone's memory forgotten. A renamed voice lost its memories.
- **Private notes** are never spoken, never given to an AI, left out of Sentient's own backups and shown only to their owner, signed in as themselves. They stay private with profiles off.
- **The People page** shows what's kept for each person, where it came from and when it was last used. Correct it, move it, change how private it is or delete it. Deleting a person takes their profile, memories and preferences, and offers their saved voice and Frigate face photos. It says when one of those couldn't be deleted.
- **Children and guests.** A child is never told apart by voice or face, and nothing is learned about them automatically. Nothing is saved for a guest.
- **A face photo goes to the AI with a clip only when that person's profile allows it**, while profiles are on.
- **Being recognised never unlocks anything**, changes the alarm or skips a confirmation. Switching profiles off brings back how memories worked before. Profiles and memories are kept; the week of voice scores is cleared.
- Linking a saved voice, and scores to be sure by, need Sentient Voice Recognition 0.5.0. A vehicle can't be linked yet.

## 1.99.3

- **The voice log hears the first thing you say again.** Home Assistant 2026.12 announces a new conversation with its first message already in it. Sentient only listened for messages added afterwards, so it logged follow-ups and missed the question that started each conversation. Live on 23 December the log held 3 turns for a week with 196 speaker runs, and the nightly answer check had nothing to check. The remembered conversations and faults written up overnight were short of the same questions. Sentient now takes the first message from the announcement as well (`conversations.py`). Older versions of Home Assistant work as before, and nothing is counted twice. What was missed before the update can't be added back.
- **Checked against Home Assistant 2026.12.** Sentient's automatic checks now run a real conversation through 2026.12.3's own chat log, so a change like this shows up before a release (`scripts/check_chat_log.py`).

## 1.99.2

- **A restart no longer hides a gate announcement.** An announcement can be skipped when a door opened just before it (someone going out). Home Assistant starts each state's "last changed" again when it restarts, or when a sensor drops out and comes back, so a door that had been open for ages looked as if it had just opened. Live on 23 December the gate opened 63 seconds after a restart and wasn't announced, though the back door had been open for 17 minutes. Only an opening Sentient saw now counts (`announce.py`). If it didn't see one, the announcement is made. The doorstep sightings of a doorbell announcement follow the same rule.

## 1.99.1

- **Reloading Sentient stops old background jobs.** A save, overnight learning, background thinking or history update could carry on after a reload and reopen the old instance’s database.
- **Gaps in the record are clearer.** The 3D house marks missing readings, keeps live camera stills out of the past and lets you look back through Warmth. A new layout keeps a garden on the ground even when it shares an upstairs floor with a balcony. The memory map clears old details when its contents change.
- **Settings history no longer keeps passwords.** Sentient removes them from older history when it opens it. Undo skips those fields. Fault reports sent to AI Task leave out household scripts, transcripts and tool details.
- **A change needs evidence.** Heating goals and morning alarms distinguish asking for a change from seeing it happen. Heating limits are estimates, and incomplete days are left out of comparisons. A cancelled alarm or a tablet put on Hold while it waits no longer goes ahead with the queued action.
- **Voice answers take more care.** A correction leaves manual changes alone. A different duration or a negative request no longer suggests the same learned skill. Answers about the past flag gaps, camera counts do not supply made-up visit times and failed tools count as failures even when part of the reply looks successful.

## 1.99.0

- **A wall tablet left on a door alert by a restart puts itself right.** A house's alert opens a camera page on the tablets, waits, and opens their usual page again. A restart ends that wait, so the tablets stayed on the alert page, often black, until somebody reset them. When Home Assistant is back, Sentient now sends each of them to its own default dashboard (`alert_screens.py`).
- **It only moves a tablet that the restart cut short.** The alert has to have reserved the tablet with `sentient.reserve_tablet_camera`, and Sentient has to have seen the page it opened. A tablet on another page or in Hold mode is left alone, an alert with time left stays up until it's over, and a new alert is never closed early. Nothing is moved when only Sentient is reloaded, as the house's own script is still running.
- **"Clear a stuck alert screen after a restart"** in Settings → Tablet screen (on by default) turns this off and deletes the notes it keeps while an alert is up. It works with Kiosk Satellite tablets, whether or not camera pop-ups are on.

## 1.98.2

- **Backup hearing and speaking starts as soon as it's set up.** Choosing the engines in Settings → Voice backup didn't add Sentient's Hearing and Speaking until Home Assistant was next restarted, so there was nothing to pick in an Assist pipeline. Until that restart, reloading Sentient failed as well. They now appear when the settings are saved, and go when the main engine is cleared.
- **The backup can have its own voice.** It could only speak in the usual voice of whatever engine was chosen. "Backup voice", in the same place, lists the voices that engine has. If the chosen one is ever missing, the backup uses its usual voice rather than say nothing.

## 1.98.1

- **An update can't leave old parts of a page behind.** Only a page's first file had a new address after an update. A browser that had saved the others before 1.94.1 could go on using them for a month, so a phone ran the new Mind page with the old memory map and showed it blank. The sidebar page and the Sentient Dashboard now open from an address that changes with every update, and everything they load comes from there too. Nobody needs to clear a cache.

## 1.98.0

- **Open pages load themselves again after an update.** A page or wall tablet that was left open went on running the old version until somebody reloaded it. When Home Assistant is back after a restart, an open page now asks whether Sentient's page files have changed, and loads itself again if they have. A restart without an update, or an update that changes no page, reloads nothing.
- **A page opened from an old saved copy puts itself right.** Home Assistant's saved copies in a browser or the app could show the old page once more, and only the next time the new one. Such a page now loads itself again too, with Sentient's old copies cleared first.
- **It never gets in the way.** It waits until nobody has touched the page for two minutes (ten with a pop-up open) and no voice speaker is in a conversation. It holds back while a layout, tile or group editor is open, while a setting is changed but not saved, while something is typed but not sent, and while a dashboard is being edited. Home Assistant's own settings pages are left alone. It reloads once for each update.
- **"Refresh open pages after an update"** in Settings (on by default) turns this off. Nothing is stored in Home Assistant for it.
- The first update that brings this still needs each open page reloading by hand, because those pages are running the version before it.

## 1.97.3

- **The self-test marks more right answers as right.** "I'm afraid I can't pop out to take the bins out myself, but I can set a reminder" was taken for an offer to take them out. Saying it will do it later is still wrong.
- **The self-test's own questions no longer count as using a memory.** Each night they made the same memories look recently used, and could take a question that was waiting to be asked.

## 1.97.2

- **A restart no longer looks like movement in every room.** Home Assistant starts each sensor's "last changed" again when it restarts, so the 3D house said "Moving" in rooms where nothing had stirred, and the House page said "just now". The 3D house now goes by the last day's history, and the House page by movement Sentient saw end. When neither knows, a room says nothing.
- **A door that was open before a restart keeps its real time** in the 3D house, instead of starting again from a minute.
- **A camera's view stays clear of the pictures and buttons.** Under Watch, a camera that looks out past the end of a garden drew its view down over them. It now fades out above.

## 1.97.1

- **The map of memories fills its card.** It kept a place for each of six kinds of memory, so a house with none of a kind had an empty corner with a line running into it. Now only the kinds that hold something get a slice, wider the more they hold, and a branch runs from the middle through each kind to every one of its memories.
- **Memories are spread evenly** over their slice instead of bunching up, and none sits under a label or the number in the middle.

## 1.97.0

- **An offer you always say yes to can stop asking.** After five yeses in a row, on three days or more, Sentient asks once whether to do it from now on without asking. Only a yes changes anything; after a no it isn't brought up again for 30 days. From then on it says what it's doing ("I'll put the kettle on") and does it, at the same times and with the same conditions as before.
- **Switch it straight back and it asks again.** Within two minutes, by voice, from Home Assistant or, for a light, at its own switch. A kettle clicking off by itself doesn't count.
- **What can't be automatic:** locks, alarms, garage doors, gates, scripts and anything else it can't see into. "Ask first" labels, trust levels, the never-touch list and quiet hours all still apply, and changing what an offer does starts the count again.
- **"Stop asking once you always say yes"** in Settings (on by default) turns this off. Each offer also has its own "Don't ask" switch.
- **A light switched off at the wall counts as putting it back.** Until now only a named person or a voice request did, so a motion light switched off by hand every evening was never noticed. It takes three evenings at about the same time before a change is suggested, and a light that always goes off after the same time is taken to be on its own timer.
- **The tally of good and bad reactions is fairer.** A yes to an offer now counts as good, and a switch or tablet screen changing itself back no longer counts as bad. The tally starts again with this version.

## 1.96.0

- **Camera notes say what kind of caller it was.** With Frigate's own summaries as the source, every note was filed as "visitor" or "suspicious". Deliveries, passers-by, animals and vehicles are now told apart by Frigate's words and what it detected, with no AI call. The words are understood in English; other languages rely on the second look below.
- **"Look again when a note doesn't say who it was"** (off by default, Settings → Cameras). One AI look at the clip when the words don't settle it, within the camera clips' daily allowance and at most once in two minutes for each camera. With "Say which household member it was" on, someone from the house is named in the camera notes and on the phone, never aloud, and isn't called suspicious. A stranger Frigate warned about stays a warning, and its highest warning is written down at once without a look. If the look fails, Frigate's note stays as it was.
- **The "At the door" alert says what was seen.** When the camera's summary arrives, or a parcel turns out to have been left, the alert on the phone is updated in place without another sound, and so is the timeline. "Add what was seen to the door alert" turns the phone part off.
- **Two callers close together are both described.** Frigate's summary of a second caller within five minutes was dropped, which left that visit as "someone at the door".

## 1.95.0

- **Your phone's morning alarm can switch things on.** Choose what happens when it rings, such as the kettle coming on, under Settings → Quiet & rooms → "Do something when the alarm rings" (off by default, and it needs "Mornings follow phone alarms"). It follows the alarm on the phone: move it or switch it off there and Sentient does the same.
- **Once a morning, and only for someone at home.** It counts alarms from 3 am to midday. A snooze or a second alarm does nothing more, even after a restart. If Home Assistant tracks the phone the alarm is on, that phone has to be at home.
- **It says if it couldn't.** The timeline notes when it was done, when the phone was out, and when something you chose was offline, failed or is on the never-touch list. Switching the setting off keeps your choice.

## 1.94.1

- **Updates reach every screen straight away.** After an update, a wall tablet could go on running parts of the old Sentient pages: the files a page loads had no instruction on how long to keep them, so the browser decided for itself. A browser now keeps its copy but always asks whether the file has changed before using it.
- **The furnished 3D house is smooth on wall tablets.** The way the open house left its gardens out stopped a tablet's graphics chip skipping what is hidden: 19 frames a second on one wall tablet, and 60 without it.
- **Cameras show on the 3D house straight away.** Watch adds what each one covers. A garden with a camera says so beside its name.
- **An early goodnight ends when people are still up.** One said in the afternoon or early evening kept the house "asleep" until the next morning, with whatever bedtime switches off left off. Now movement in three rooms, or in two with a light switched on by hand, ends it: from 15 minutes after the goodnight until an hour before the usual bedtime, or 9 pm while that isn't known, and never in quiet hours. This isn't a morning, so there is no morning card or briefing, and it isn't learned as a bedtime. Only getting-up actions that switch back on something that was on before bedtime are run.
- **A goodnight said again later the same evening** counts as the bedtime. A house still marked asleep at midday is put right in the same way when people are about.
- **Sensors and lights that come back after a restart** no longer count as movement.
- **A restart no longer looks like someone coming home.** Home Assistant sets each person's state again when it starts, so the voice was told they had just arrived. The real time is now kept across restarts. If someone moved while Home Assistant was off, no time is given.
- **Problems you've cleared stay cleared after a restart.** They were forgotten in the first minutes, before everything had loaded, and sent to the phone again. Clearing one is no longer noted as "is fine again".
- **The self-test marks more right answers as right:** "all doors, windows and gates are shut", "nothing is open" and "the camera saw nothing". An answer that leaves something out ("all shut except the gate") is still wrong.
- **"About itself" keeps up with House health.** Its line was kept for five minutes, and just after a restart it was worked out before the faults were known, so it could say "everything online" beside three failed self-test questions. A change in the faults now makes it look again.
- **A card cut short keeps the bottom edge of its last row.** In "Where the voice went wrong" the last entry lost its border and padding.

## 1.94.0

- **Furnish the 3D house yourself.** Edit house layout has a Furniture tab: drag, turn, resize, add or remove every piece, bunk beds included. A room is yours once you change something in it.
- **Things go in any room on the same floor.** A light or plug from the kitchen can now stand in the dining room next to it.
- **Cameras on the house.** Under Things, put a camera where it is fixed, turn it, and set its height and how far and how wide it sees. Under Watch, the house shows the ground each one covers, stopped by walls, and tapping one opens its live picture. Only cameras you put in place are shown. "Cameras in the House view" in Settings hides them and keeps their places.
- **Garden gates and shed doors.** Under Doors, add a gate to a fence or a door to a shed and pick its sensor.
- **Gardens stay out of the way.** The open house shows its rooms only; tap a garden's name to open it. A garden is drawn at its real length, up to 30 m, and there can be one at the front too.
- **"All lights" groups and speaker or tablet settings** are left out of a room's row of lights.

## 1.93.6

- **The 3D house is smooth on slower tablets.** On a tablet whose page is scaled down, it was drawn with about twice as many pixels as the screen has: 17 frames a second on one wall tablet. It now watches its own speed and draws fewer pixels when that helps, never softer than 0.85 of a pixel for each point on the page. If fewer pixels bring nothing, it goes back to full sharpness.
- **The orb beside the house** is drawn at the size it's shown there, and gets its own sharpness back on the dashboard.

## 1.93.5

- **The garden is outside again in the 3D house.** If Home Assistant has the garden on a floor of its own, the first layout drew that floor as a storey, so the house looked pulled apart with a lawn in the middle. The garden, any area picked under Outdoor areas in Settings and anything else on a floor that is only a name for the outdoors now sit on the ground: a front door or drive area before the house, the rest behind it. A roof garden stays on the roof.
- **A layout already saved that way is put right** when it's shown and in the editor, if its areas are picked under Outdoor areas. Otherwise, "Back to the first layout" in the editor does it.
- **A room called "Cameras" no longer gets a bed.** The name was taken for the Italian for bedroom.

## 1.93.4

- **Nothing on the Sentient page is sliced in half.** A card too long for its column is now cut after its last whole row, on Overview, House, Mind and Security. Before, "How I'm learning" could stop halfway through its dials.
- **The learning dials come first**, with the trend line under them, and stay in view on shorter screens.
- **About itself is short again.** Failed self-test questions were pasted in whole, with the names of the tools used. It now says how many were answered wrongly; each one is under "Household questions".

## 1.93.3

- **The Attention panel says what's wrong.** On the Sentient Dashboard, a low battery, an offline device, a sensor that has gone quiet and other House health problems without a sentence of their own showed "[object Object]". They now show the battery level, since when, or what happened. The Sentient tile's pop-up gives the same details instead of only a name.
- **A low battery is listed once** in that panel, not twice.
- **House health on the Sentient page.** A device chosen in Settings that has gone missing, a self-test failure and a speaker that stops hearing words were shown as a battery marked "LOW". Each now says what it is.

## 1.93.2

- **Memories reach the voice.** A memory was only given to the voice when two of its own words were in the request, so half the pinned ones in one home had never been used. Pinned memories now go with every request, as saving one has always promised. The rest are found by one telling word ("where are the rabbits?") or by the related words worked out overnight ("the kids"). A room, a sort of device or a time of day isn't enough by itself, so a plain light command still brings none.
- **Facts with a date, and what was learned overnight, are included.** A dated one is given with its day, and a guess is marked as a guess. Announcements and calendar events are still never given as known facts. A pinned note about a day that has passed is given only when it's asked about.
- **Corrections count for cameras and the calendar.** They were left out of both, including "check the camera first". Other stored facts are still kept out of a look at a camera, so an old note can't pass for what's there now.
- **Fewer unrelated corrections.** "Turn on the kitchen light" no longer brings every correction that mentions a light, nor one about a speaker named after the room.
- **Guests** don't hear pinned memories brought up unless they ask about them.
- **Looking at the voice's context changes nothing.** The preview counted as a use of each memory and could use up a question waiting to be asked.

## 1.93.1

- **A lost heating command is sent again.** "Turn the heating back down to normal" was understood as 18°, but the command never reached the thermostat and nothing tried again. If a thermostat hasn't taken the temperature you asked for after 20 seconds, Sentient now sends it once more. It doesn't if anyone, a schedule or an automation has touched that thermostat since, if it is off, or if it is offline. If the second try fails too, it says it sent it twice.
- **No more "Done" before the heating has changed.** Home Assistant's own temperature tool doesn't say which request it is working for, so the check that stops a false "Done" missed it. It is now caught, and the reply says the heating hasn't changed yet.
- **"Ask first" and your corrections now cover that tool too.** A heater set to ask first, or ruled out by a correction, is put back when that tool turns it up unasked.

## 1.93.0

- **The house view on your own dashboard.** The Sentient Dashboard card can now show only the 3D house, so a dashboard you made yourself can have it too. The layout, and whether it's on, still come from Sentient's settings, so there's one of each to look after.
  - Card options: `view: house` shows only the house, and `back: /your-dashboard/page` is where its Dashboard button goes (without it, the page before).
  - With House view switched off, the card says so and loads none of it.

## 1.92.2

- **A new look for the Sentient page.** The Overview opens with the same living orb the Sentient Dashboard uses, inside a ring that shows today hour by hour. The clock, what Sentient is doing, who is where and the modes sit around it. The orb draws only while it is on screen and holds still when the device asks for reduced motion.
- **Memories as a map.** Mind draws each memory as a star, grouped by kind. A bigger star is used more, a brighter one was used more recently, and lines join memories about the same person, room or thing. Tapping one opens it. Only administrators see the map, and it is hidden while guests are in.
- **Far less scrolling.** On a tablet or computer, Overview, House, Mind and Security now fit the screen. Each column gives its room to what needs attention first; a card that doesn't fit keeps its title and count, or shows its first lines, and opens in full with one tap. On a phone the pages are much shorter, and a tap opens a card where it is. The side panels on the Sentient Dashboard show everything in one line each instead of scrolling.
- **Features moved.** The long list on Mind is now one row under “Memory & privacy” that opens its own page. It turns amber when something has a problem.
- **Learning you can see.** The learning figures are now rings with a trend line under them.
- **Settings.** The front page shows at a glance which pages have something switched on, and how many optional features are in use.
- **The Sentient Dashboard.** A larger clock and date, the views centred, the status at the right, and a Lights panel where one tap switches a light and a hold opens its controls. The animation in the centre is unchanged.

## 1.92.1

- **A skill it has learned now runs when you ask for it.** After a new skill was agreed to, asking for it could still get "I'm still learning how to do that". The request had the words "10 minutes" in it, so the voice was given its timers but neither the list of routines nor the tool that runs them. Your routines are now always offered to the voice, and learned skills are marked as ready.
- **A slow change isn't swapped for a timer.** "Fade the lamp to off over ten minutes" was set to switch off in ten minutes. A fade, or anything asked for slowly or over some minutes, now brings in the skills.
- **It won't learn the same thing twice.** Asked to learn something it already knows, it's told the skill's name so it can run that instead.
- **New slow fades are made of small steps.** They work on more bulbs, can be stopped part way and leave a light alone once someone switches it off. Skills already learned stay as they are.

## 1.92.0

- **House view: your home as a 3D model, one tap from the Sentient Dashboard** (Settings → System → This page → House view, off by default). It sits beside the dashboard and doesn't replace it: "House" on the dashboard and "Dashboard" in the house switch between them, and each screen opens on the one it last showed. The house is in one piece until it's tapped, then opens into its floors on either side of the same orb.
  - **Light**: rooms glow with their real lights, colour and brightness. Tap a room to light it, slide across it to dim, tap a device to switch it.
  - **Warmth**: each room's temperature, the coolest one, and the heating to set.
  - **Watch**: open doors and windows, where something last moved, and the cameras.
  - **Mind**: what Sentient remembers, in the room it's about. Hidden in guest mode.
  - The strip along the bottom goes back through the last day from Home Assistant's own records. After now it shows only what is really set, such as an alarm or sunset. Looking back never operates anything.
  - Type a question or tap the orb to talk; both use Assist as the dashboard does.
- **Draw your own layout** (Edit house layout, beside the other dashboard layouts in Settings; administrators only). The first layout comes from your floors and areas. Drag rooms and their edges, let one stick out further than another, join parts into an L shape, add floors, doors, windows, stairs and garden things, and copy a layout as text. Nothing changes until Save.
- Turning it off removes the button and loads none of it; the layout you drew is kept. No AI is used to draw it, and nothing is fetched from the internet.
- Tried in a test browser from phone to wall-tablet sizes. Not yet timed on a real tablet.

## 1.91.1

- **A thermostat left on is no longer said to have been running.** "What's been used the most this week?" could end with the heating "running continuously for the whole week", when it had only been switched on. Thermostats and water heaters no longer count towards what was on longest, and a question about one says how long it was switched on, not how long it was heating.

## 1.91.0

- **Life at home, remembered for years** (Settings → Mind → Remember life at home for years, off by default). Home Assistant keeps states for about ten days and the house ledger for ninety, so longer questions had no answer. One line a day is now kept for each device: how long it was on, how long during the night, how often it came on and how much of the day was really recorded. It starts with the ninety days already in the ledger and keeps five years.
  - "When did we last have the heating on all night?" gives the night, how many times since the record starts, and the ones before. For a thermostat, on means asking for heat; pauses of under two hours in the night count as still on.
  - "When was it last below zero outside?" and "how much did we use the dryer each month?" also use Home Assistant's own long-term statistics.
  - "What was different the week the bill jumped?" finds the week electricity use rose most, or takes the dates given, and compares it with up to four like it before: energy and cost, time on, time at home, temperatures.
- **Honest about gaps.** Time nobody recorded counts as not known, never as off. Every answer can say when its record starts, and two things that happened together aren't called cause and effect. A bill can't be seen, and anything not measured (often gas) is said to be missing.
- Private in guest mode and private rooms, and only devices the voice may read. "Forget the last hours" removes the days it touches; clearing the house ledger removes it all. No AI is used to keep or compare anything.
- Turning it off stops the keeping and hides the voice tool. What was kept stays.

## 1.90.0

- **Goals Sentient works at itself** (Settings → Mind → Work at goals by itself, off by default; needs Learn how the house behaves). Until now a goal only followed a sensor. Two kinds now act, once the plan has been read back and agreed:
  - "Keep us warm, but under £4 a day": holds the main heating at the temperature during the hours people are up. Every five minutes it works out what the rest of the day needs and turns down in half degrees, early enough to stay within the limit, never below the night temperature. It says so once a day. The limit can also be hours of heating, for a home where the cost isn't known.
  - "Get the house ready for guests at 7": starts the heating when this house needs it to, does the other steps at the time, says what is and isn't ready, then hands the heating back.
- **It checks itself.** The thermostat's setting is read back and asked for up to three times; after that it stops for an hour and says so on the timeline. "How are our goals going?" gives hours of heating, cost, days within the limit and the coldest it got.
- **People come first.** A change by hand or by voice is left alone for as long as the heating schedule would leave it. The schedule waits while a goal has the heating and gets it back afterwards. Open windows and holiday mode still win.
- Only the main heating, and devices the voice may use. Never locks, alarms, scripts, or anything on the never-touch list or marked "ask first". No AI is used to run a goal.
- Turning it off ends every goal, removes it and hands the heating back.

## 1.89.0

- **Corrections hold.** Some had to be given again and again, because a correction was only shown to the AI when the request shared two longer words with it: "put the heating on" never brought up "the heating means the boiler, not the heater". It's now found by the words you quoted, the device it's about, or a word few corrections use, and a room's name alone no longer drags in every note about that room.
- **And they're kept to** (Settings → Mind → Hold it to your corrections, on by default). When a correction says which device not to use and the AI switches it on or turns it up anyway, it's put straight back, the AI gets one more go with the correction in front of it, and the correction counts how often that was needed. Never for a device you named, an overnight guess, or a correction with a condition in it.
- Corrections given more than once are marked, come first, and are offered in the memory check-up to be made into one.
- **Learns how people like it** (Settings → Mind → Learn how you like it, on by default). The brightness and temperature someone picks themselves and keeps for five minutes is learned by time of day; after four on three or more days it's what the AI goes by when nobody gives a level. Each new choice is checked against what it would have said, and a light where that's mostly wrong is left out. Turning it off deletes what was learned.
- **Writes up what it can't fix** (Settings → Mind → Write up what it can't fix, on by default). A fault that keeps happening is taken once a night: a plain question is asked again first, and let go if it's answered properly now. Otherwise the evidence and the code it happened in go to the AI, which suggests a cause, a change and a test. It's on the Mind page for administrators to copy or dismiss; nothing is changed or sent anywhere. A suggested change to a file that doesn't exist, or code that isn't valid, says so.
- Memories given to the AI are counted as used again; since it was given only what matches, nothing had been.

## 1.88.0

- **Sentient builds its own skills** (Settings → Mind → Learn new skills when asked, on by default). Ask for something it can't do yet and it works out the steps, checks them, tries them without touching anything and puts them on the Mind page with what they would do and say. An administrator's yes keeps the skill, as one of the house's routines, so it can be asked for by name, edited or deleted like any other.
  - A skill may only use named devices shared with the voice. Locks, alarms, valves, garage doors, gates, scripts, commands, never-touch and ask-first devices are refused, templates can only read those same devices, and waits add up to an hour at most. All of this is checked again before every run.
  - The trial run really reads (calendar, lists, forecast, statistics) but only writes down what it would change. A problem goes back to the AI, three tries at most, six skills a day.
  - Longer skills carry on by themselves after the reply, and can be stopped by name.
  - Each run is counted. Twice wrong in a row and a mended version is worked out and offered.
  - Once a night, one request it couldn't answer that week is looked at to see if a skill would cover it.
- **Each type of job earns its freedom** (Settings → What the house does by itself → Earn its freedom, on by default). One bad call, such as someone putting a light straight back, drops that type of job a step at once: doing it, saying so first, asking. A run of good ones earns it back, never past the level set in Settings. Quiet times for Sentient's own motion lights start as suggestions, then may be asked aloud, then done and owned up to. Changes to automations always wait for an administrator, and locks, alarms, garage doors and gates stay out of reach. Off: the levels work as before and what was earned is kept.

## 1.87.0

- **A model of the house, learned from its own history** (Settings → Mind → Learn how the house behaves, off by default). Once a night it reads up to four weeks from Home Assistant's recorder, on this machine and without any AI, and works out:
  - how fast each room warms with the main heating on and loses heat to the outside. The last days are kept out of the sums and used to check them: a room counts as learned only when forecasts three hours ahead beat "it stays as it is" by at least a tenth. Until then the page and the voice say it can't be forecast yet;
  - what each device on the Energy dashboard uses in a day and while it runs, and what that costs;
  - what is normal for each measured reading, so a day well outside it can be pointed out on the Mind page.
- **"What if I turn the heating off now?", "how long to get to 21?", "what would the heater cost overnight?"** A new tool, `sentient_what_if`, runs the learned rooms forward twice, as things are set and with the change, using the hourly forecast. It switches nothing. The answer gives each room, how far out forecasts have been, and the cost.
- **Costs are never made up.** With no meter for the main heating, set its power in Settings → Heating (Main heating power) next to the price per kWh for an estimate. Without both, the answer says the cost isn't known.
- Turning it off stops the reading and hides the card and the tool. What was learned is kept.

## 1.86.0

- **Voice keeps working when the internet doesn't.** Only three exact error phrases used to count as "the AI was never reached", so a lost connection ended in "I couldn't confirm the whole request". A request that never left the house now goes straight to Home Assistant's own agent, as long as nothing was already done. When an AI that needs the internet fails or stays silent, Sentient makes one short connection to two public DNS servers (1.1.1.1 and 8.8.8.8, nothing about the house is sent). If neither answers, requests stop waiting for the AI until a connection works again, and anything only the AI can answer is told "The internet is down, so I can only do things at home". The timeline has a line when it goes and when it's back, and the doctor says which voice parts still need the internet: speech-to-text and text-to-speech in the cloud need the backup below. New setting **Keep working without the internet** (Settings → Voice backup), on by default (`outage.py`).
- **Backup hearing and speaking.** Assist has no backup for cloud speech. Sentient can now add its own speech-to-text and text-to-speech for an Assist pipeline, each with a main engine and a backup: audio and text go straight through to the main one, and if it fails or stays silent for six seconds after the last word, the same audio or text goes to the backup (such as Speech-to-Phrase or Whisper, and Piper). An engine that needs the internet is skipped while the internet is down. Audio is held in memory for that one request only. New settings under Settings → Voice backup, off by default; switched off, the two only pass things on to the main engines, so a pipeline using them keeps working (`home_speech.py`, `stt.py`, `tts.py`).
- **The backup agent's work is checked too.** What it does now goes through the same confirmation and put-back checks as the main agent's.
- **Tablet touches show someone's there.** A wall tablet's "Last interaction" sensor counts as a sign of someone in its room for a few minutes. New setting **Tablet touches show someone's there**, on by default. Kept in memory only (`presence.py`).
- **Who's where follows people.** Someone last heard in a room can be followed by the movement since, for up to 30 minutes and only when just one other room could be it; it is always called a guess. "Tell Alex tea's ready" can be spoken in the room Alex is in (`whereabouts.py`, `llm_api.py`).
- **Carry on from another room.** "Turn it off again" in another room within five minutes continues the last conversation when it's clear which. Never between two recognised people, never to or from a private room, and a yes or a confirmation never carries over. New setting **Carry on from another room**, on by default (`roaming.py`).
- **Read the room.** Answers are shorter when something is playing or several requests come quickly, and the voice knows if its last question went unanswered. Plain rules, no extra AI call. New setting **Read the room**, on by default (`manner.py`).
- **Softer replies at night.** In quiet hours or when the house is asleep, the speaker being talked to drops to the night volume for the answer, then goes back, also after a restart. It needs a night volume, and a volume chosen by voice is left alone. New setting **Softer replies at night**, on by default.

## 1.83.0

- **Questions about use are answered from the home's history.** "What's the most used device in this house?" was answered "I don't track usage counts" on a house with some 445,000 recorded changes. `sentient_history` takes a `summary`: most used, how often and how long, day by day, or this period against the one before. Counts leave out changes to and from unavailable, and only cover devices the assistant may see.
- **History filters no longer lose rows.** The row limit was applied before the "changed to" and permission filters, so a busy device could answer "nothing recorded" wrongly.
- **Thinks in the background** (Settings → Mind, on by default). When the house is asleep or still, at most every six hours and without any AI, it looks for:
  - switch-backs: a light a person puts back off within two minutes of a motion rule or automation turning it on, on three or more days at about the same time. It suggests leaving the light alone during those hours, and checks a week later whether that helped;
  - habits worth an automation, drafted only when Home Assistant's own automations are allowed;
  - early warnings: a device dropping off the network more than it used to, a sensor gone quiet, a sensor chattering. These appear in House health.
- **New automations are rehearsed.** Time, sun and state triggers and conditions are run against the past four weeks, so the read-back says how often the automation would have run and how often what it does had already happened. When that can't be worked out it says why.
- **Repairs its own problems** (Settings → Mind: off, ask first, or fix it if that has worked before; ask first by default). It reloads an integration that failed or lost several devices at once, and points automations and scripts at a device's new name. An edited automation is checked, reloaded and put back if it doesn't load. Locks, alarms, sirens and valves are only ever reported. It gives up after two failed reloads and says so.
- **One list of ideas.** Suggestions from both appear with the existing ones on the Mind page (YES / NO), and by voice with "any ideas?". Saying yes by voice needs an administrator and a separate confirmation; changes can be put back. "No" is remembered for 30 days.
- Turning either setting off clears its waiting ideas. Changes already agreed, how to undo them and what worked before are kept.

## 1.82.0

- **The Sentient Dashboard on a phone.** An upright phone used to get the tablet picture shrunk to fit, with text about 6 pixels tall and large empty bands. Below 600 pixels wide it now has its own page that scrolls: the orb and its timer rings, the tiles in two columns at their normal size, then each panel at full width. The views stay at the top and the quick controls at the bottom, pop-ups fill the screen, and closing one returns to the same place. Tablets and wall screens keep the layout they had.
- **Settings could undo a newer change.** Saving sent every field on the page, as it was when the page opened. A page left open on a tablet would put back anything changed since by voice or on another screen. Only the fields you changed are sent now, settings are read again each time you open them, and a failed load is tried again instead of needing a refresh.
- **Settings is easier to use.** SAVE and UNDO CHANGES stay in reach on a long page and light up only when there is something to save. Leaving with unsaved changes asks first. Search finds words in any order, shows whether a setting is on, and opens its page at that setting. A value that can't be saved is named and shown. Recent changes sit below the groups and read as "old → new".
- **The page no longer redraws cards that haven't changed.** Every sensor change and every 30 seconds each card was rewritten, which closed whatever was unfolded and lost the keyboard's place.
- **Easier to read and reach.** No text on the Sentient page is smaller than 10 pixels, the faint text is brighter, phone tabs are labelled along the bottom, Ask is no longer missing on narrow screens, every control works from a keyboard, and the Overview counts open the card they count.
- **Dashboard faults.** Camera names were pale text on white; the caption under the orb ran into the tiles beside it; several thermostats read "2 THERMOST…" and now show the range, such as 18.4–20.1°; "1 health issues"; the weather chart's first time was cut off; the lines between orb and tiles were blurred on an upright tablet. A panel with more below it now shows a glow along its bottom edge.

## 1.81.0

- **"Volume 3" means 30%.** It had gone to the AI, which either turned the speaker down to 3% or said "Done" without doing anything. A whole number from 1 to 10 now means tenths; "volume 50 percent", "turn it up", "a bit louder" and "quieter" work too. It is done on the speaker being spoken to, with no AI call, and the reply says what the speaker itself reported. It only acts on a speaker the voice is allowed to control, never one labelled "never touch" or "ask first", and leaves music playing nearby to the AI. English only. New choice under Settings → Voice → the instant commands (`voice_volume.py`).
- **Sentient checks its answer before speaking.** When a reply says something was done and no tool did anything, or answers a question about something that happened without looking it up, the AI gets one more try and is told what was missing. That is one extra AI call, only for those replies, and never when something may already have been done or the reply is already being spoken. The result is checked again as before. New setting **Check its answers before speaking**, on by default; with it off the older safeguards stay (`self_check.py`).
- **"Ask first" is now enforced, not only asked for.** The AI had set a heater labelled "Sentient: ask first" although nobody named it. If the AI switches on or turns up a labelled device that nobody asked for, it is put straight back and Sentient says so. Devices changed by your own scripts, scenes and automations are left alone.
- **"Shall I turn on the heater?" can be answered yes.** The voice was told to ask before touching a labelled device, but its question was then taken out of the reply and a plain "yes" refused. The question is now said for labelled devices and the yes answers it.
- **A long, noisy "yes" still counts.** Up to 32 words, as long as nothing in the middle is another request or a number.
- **Rain and open windows: one warning per opening.** A restart had made it warn again about the same window. What was warned about is now kept over restarts, for 12 hours or until the window is shut and opened again.
- **The heating's time limit survives a blip.** A thermostat that dropped to "off" for a few seconds lost its return to the earlier temperature. It now has to stay off for two minutes, or be off when the return is due.
- **Camera checks describe the view.** "Check the back gate, what do you see?" was answered only with "nobody there". The view is now described first.
- **Offline reports in one line.** When three or more devices of one integration drop out or come back together, the timeline has one line for it. An integration entry named after an account's email address is no longer shown by that address.
- **Fewer false voice faults.** Jobs done inside a nested conversation are counted for the reply they belong to, and general questions, forecasts and questions about Sentient itself are no longer marked as needing evidence.

## 1.80.9

- **Adjust tablet snapshot pop-up duration.** Settings → Tablet screen now lets you choose 5–120 seconds, defaulting to 15. This changes Sentient snapshot cards only; live camera view timers and reservation holds are unchanged.

## 1.80.8

- **Give live camera views priority over screenshot pop-ups.** A tablet camera automation can reserve its chosen Kiosk Satellite displays before opening a live view. New Sentient snapshots stay out of the way for the hold; only still-active Sentient camera cards are dismissed by ID, leaving unrelated notifications and other tablets alone.

## 1.80.7

- **"Yes" to the heating offer set the wrong heater and said it was done.** Live on 21 Dec at 12:18 the house asked in the kitchen "It's 18 degrees in here, and the heating's on at 18. Shall I turn it up to 20?". The answer was heard as "Yes, please. I tried to like people I. Yes, please." Three separate things went wrong, and all three are fixed:
  - **The yes wasn't recognised.** A reply of more than eight words is never read as a plain answer, so it went to the AI instead of running the offer (which sets the main heating, `climate.heating_2`, to 20). The AI picked the living room heater, which was switched off, and set that to 20. A reply that opens and closes with a plain yes, with nothing between that says no, "but", "tomorrow", "actually", "leave it" and so on, is now a yes even when the middle was misheard (`answers.py`);
  - **"The heating" means the main heating.** When Settings → Heating names a main heating and the house has other thermostats, the voice is now told that "the heating" is always the main heating, that any other heater is only used when the person names it, and that it can be offered as an extra but never swapped in (`llm_api.py`);
  - **A thermostat that is switched off is said to be off straight away.** The setpoint took, so the 3-second check counted it as done and the reply stayed "I've turned the heating up to 20 for you." Follow-through only said the truth 28 seconds later. The reply now says "The living room heater is set to 20 degrees, but it's switched off, so it won't heat until it's turned on." at once, and follow-through doesn't repeat it (`verify.py`, `conversation.py`). It is also in the house's language.

## 1.80.6

- **Reflexes can now learn.** The learn-only Reflexes from 1.76.2 had learned nothing on the live house by 21 Dec (Mind page: 0 learned, 0 would match). It only watched a request it could already read itself as "switch off this light or fan", but those requests are exactly the ones Sentient already does on the spot without the AI, so the AI never saw them and there was nothing to learn. The tests ran with on-the-spot commands switched off, which hid it. Now (`reflexes.py`):
  - any short spoken request that isn't a question is watched (up to 14 words, not "in ten minutes"; "Could you switch the lamp off?" counts as a request), and what is learned is what the AI actually did: switching off exactly one light or fan, with nothing else changed. "Kill the light at my desk" is learned for that room once the lamp really goes off and nothing is corrected;
  - the AI may look things up first (live state, finding the device, the time, the session) and it still counts; any other tool, a second device, a different action, or a light or fan turned on rather than off is never learned;
  - a learned reflex that would have picked a different device from the one the AI really switched off is dropped and starts again, and "agreed" now means the same device, not just a successful turn;
  - what's learned (room, device, a fingerprint of the words, never the words) is kept in Home Assistant's storage over restarts and updates, and forgotten after a week unused. Switching Reflexes off, guest mode and clearing private data forget it straight away.
- Reflexes still never act by themselves: this release only makes the Mind page's "would have matched" and "agreed" counts real, so the next step (serving a learned reflex instead of calling the AI) can be judged on the house's own numbers.
- **Telling Sentient a maintenance job is done resets it.** Live on 21 Dec the morning check said the kettle was due a descale. "OK, uh, descaled the cattle today. Mark that off." (kettle misheard) ticked "descale kettle" off the to-do list, but the maintenance job of the same name stayed due, so it would have gone on being mentioned every few days and in the briefing. The maintenance tool hadn't even been offered: it only came with "descaled … kettle", and the speech-to-text heard "cattle". Now:
  - any form of "descale", and "mark / tick / cross that off", bring in the maintenance tool alongside the lists tool (`focus.py`);
  - ticking a to-do item off by voice whose name is exactly a maintenance job's also starts that job's count again, and the tool says so (`maintenance_done`). Only an exact name: "filter" ticked off a list never resets "Purifier filter" (`llm_api.py`);
  - a maintenance job marked done by voice counts as something done, so the reply's own checks keep its "Done" instead of taking it out as an unbacked claim;
  - the voice reliability log counts what the lists and maintenance tools really did (their `done`): the same turn had been logged as "Said it was done, but nothing was done" (`reliability.py`).

## 1.80.5

- **Camera history when the AI reaches for the other camera.** 1.80.4 installed, the live question "Has anyone been seen on the front door camera in the last two hours?" was answered properly in 5 of 7 runs. The conversation debug log showed every failing run the same way: the AI read the doorbell (`front_door_doorbell`), whose alias is "front door camera", while the answer is checked against the camera whose own name is "Front door camera". The doorbell's record could never pass that check, so the reply became "I couldn't verify". When the person's words fit both cameras and the AI picks the one the answer won't be checked against, `sentient_camera_activity` now reads the camera the answer is checked against and says so in its note (`security_voice.py`). Only a camera the person's words also fit is moved: a lookup of another camera altogether (the gate) stays as asked, a question that names the doorbell reads the doorbell, and outside a checked history turn the AI's own choice stands. Access, privacy and ignored-camera checks run on the camera that is actually read.

## 1.80.4

- **Camera history when the AI shortens the camera's name.** On 1.80.3 the live question "Has anyone been seen on the front door camera in the last two hours?" was answered properly two times in four. The conversation debug log of a failing run showed the AI asking `sentient_camera_activity` for camera "front door", which fits both the front door camera and the doorbell (`camera_unresolved`). It then got a prose-only answer from Frigate's `frigate_query`, and the unresolved call turned the whole reply into "I couldn't verify". Two changes (`security_voice.py`):
  - when the AI's camera name fits several cameras but the person's own words named exactly one of them outright ("the front door camera"), that camera is read. A question that names neither stays ambiguous, as before;
  - a call whose camera couldn't be pinned down (unresolved, or outside the cameras history can read) no longer overrules a later, checked lookup of the camera the person asked about. A refusal for privacy or access still overrules everything, prose from another tool is still not a receipt, and a lookup of a different camera than the one asked about still doesn't answer it.

## 1.80.3

- **Camera history by the camera's own ID.** 1.80.2 installed, the same question still ended in "I couldn't verify". The voice's tool calls (Home Assistant's conversation debug log) showed why: the AI asked `sentient_camera_activity` for camera `frontdoor`, the camera's own ID without `camera.`, which 1.80.2 didn't count as naming a camera outright. Frigate's own `frigate_query` then answered correctly, but only in prose, so the refusal still stood. A camera's own ID, with or without `camera.`, and its Frigate camera name now count as naming it, the same as "… camera" and the full entity ID (`_history_camera_source`, shared with the local history answers). A word that only partly matches a camera ("porch" for "front porch camera") still doesn't, and ignored cameras and switched-off event records are still refused.

## 1.80.2

- **Camera history answers for a camera asked about by its own name.** Live on 21 Dec, "Has anyone been seen on the front door camera in the last two hours?" always ended in "I couldn't verify the camera's detection history for that period." "Front door camera" is one camera's own name (the overview camera) and an alias on another (the doorbell). Sentient rightly took the camera with that name, but the history tool only read cameras with Sentient's own event sensors, so it refused a camera Frigate records perfectly well. The tool (`security_voice.py`) now follows the same rule the quick local history answers have used since 1.62.9: a Frigate camera named outright ("… camera" or its entity ID) is read from Frigate's event history, read-only. It isn't added to monitoring, alerts or clips. A camera in "Cameras to ignore", a bare word that doesn't name a camera, or a house with camera event records switched off are still refused. The answer names the camera it checked ("The Front door camera saw no people in the last 2 hours"), and a question that named a different camera still isn't answered from this one.

## 1.80.1

Also brings in 1.77.3, 1.77.4, 1.77.5 and 1.78.1, which were merged but never released on their own.

- **Frigate visit summaries.** A description is only attached when one pending visit matches. If two visits match the same recording, neither is relabelled or used to trigger a parcel follow-up.
- **Voice language.** The built-in system-status caveat, unverified clip message and fallback follow-up question use the selected reply language, without translating the AI answer or making another model call.

- **Reload safety.** Check pending storage writes before tearing down the runtime and do not stop Task Inbox or clear active runtime state when Home Assistant refuses to unload the platforms.

- **Tablet screen.** Active alerts keep their place and camera above ordinary notices, even when the wording matches or the list is full. Alert and notice expiry is unchanged.

## 1.80.0

- **Mornings follow the phones' alarms (new, off until you switch it on).** Sentient worked out mornings from habit alone: the heating's warm-by time was the learned getting-up time (or the one set in Settings), and "Nobody's up yet" was noted 90 minutes after it, so a late alarm or a lie-in read as late. The Home Assistant app on a phone already reports its next alarm. Now (`mornings.py`), with Settings → Quiet & rooms → **Mornings follow phone alarms** on:
  - a phone alarm between 03:00 and midday is that morning's getting-up time. With "Warm up before people are up" on, the heating is warm by the alarm instead of the usual time;
  - "Nobody's up yet" isn't noted until 90 minutes after the alarm, and says so ("…and the alarm was set for 07:00"). A morning the phones had no alarm for is a lie-in and isn't noted at all;
  - a phone moves its sensor on to the next alarm as soon as one rings, so each morning alarm is kept for its day; one switched off before it rang is dropped. An afternoon alarm is left alone;
  - "Alarm sensors" chooses which phones count (empty: every next-alarm sensor). Nothing is polled, no AI is used and nothing leaves the house.
- **The Sentient Dashboard's status pane** shows the next morning alarm from the evening before ("Morning alarm · Tue 07:00 · warm by then", the last part only when the heating follows it). The House sensor carries it as `next_alarm` and `warm_by_alarm` while this is on.

## 1.79.0

- **Air coach (new, off until you switch it on).** Sentient could see every air sensor in the house, but nothing said when a room's air went stale. Now (`air.py`), with Settings → Heating → **Air coach** on:
  - the house's own carbon dioxide and PM2.5 sensors are read as they report (no polling, no AI). Leave "Air sensors" empty to use every one that is in a room;
  - when a reading has been at or over its limit for ten minutes (carbon dioxide 1,200 ppm and PM2.5 35 µg/m³ by default, both in Settings), someone is in that room (the same room tracking as speech), no window or door there is open, the house isn't asleep and it isn't quiet hours, Sentient says once: "The living room is getting stuffy: carbon dioxide is at 1450. Ten minutes with a window open would freshen it.";
  - once per stuffy spell: nothing more until the reading has come back down well under the limit (the room has been aired), and never twice in three hours for the same room. It never opens anything or switches a purifier on by itself. "Why did you say that?" has the answer;
  - Services → `sentient.check_now` with **Air check** lists each sensor's reading, its limit and, when it is high, why nothing was said.
- **The Sentient Dashboard's Thermal page** shows each room's carbon dioxide (or fine dust when a room has no carbon dioxide sensor) on its room tile, next to the temperature, amber when it is over the limit. Tile heights are unchanged. It appears only while the air coach is on.
- The spoken sentences are in the house catalogue, so they are said in the house's language, and "Air coach" shows on the Mind page's feature list.

## 1.78.0

- **Feature health on the Mind page.** Sentient has about 35 optional features, and the only way to tell whether one was doing anything was the "How it's used" page, which counted a month of use but not AI jobs, and said nothing about trouble. Now (`usage.py`, `ai.py`) each feature gets a badge from what Sentient already counts:
  - **working:** used by voice or it said something within the quiet limit, or it asked the AI this week (a doorbell look counts for "Visitors at the door", a camera question for "Looking through cameras");
  - **quiet:** switched on, but nothing has used it for 7 days (Settings → Mind → Self-checks & privacy → "Call a feature quiet after", 2 to 60 days). It's a hint that a feature may not be needed, or that nothing is feeding it. Nothing is switched off by itself;
  - **new:** counting began too recently to say;
  - **a problem:** its AI isn't answering, or its own AI allowance (camera looks, clip watching, tidy checks, noticing) is used up for today;
  - **off.**
- Mind → How it's doing → **Features**: the ones that need a look first, each with a Settings button, then the working ones as chips with this week's count, Sentient's own AI jobs this week (voice answers, the self-test, overnight thinking), and the switched-off ones folded away.
- **The Sentient Dashboard's Core Vitals has a Features ring:** features working out of those switched on, amber when one has a problem. The Mind sensor carries only these totals; each feature's row is fetched by the Mind page.
- The AI meter now keeps a week of its jobs by kind (it kept only daily totals), so this needs no extra AI calls and nothing new leaves the house.

## 1.77.2

- **Settings history.** Undo leaves fields changed again since the selected entry alone, even if their value later returned to the same value. Recent changes is shown only to administrators and distinguishes a failed load from an empty history.

## 1.77.1

- **Voice evidence and follow-ups.** A request to see a past visitor checks recorded evidence instead of treating a live camera card as the recording. Sentient does not claim the recording was displayed without proof. System-status replies don't give an unchecked all-clear, and an explicit request for a question receives one.

## 1.77.0

- **Every Settings change kept, with one-tap undo.** Settings could be changed from four places (the Settings page, by voice since 1.70, the set-up wizard and a restored backup), but nothing recorded what changed or what it was before, so a wrong change meant remembering the old value. Now (`settings_history.py`):
  - each saved change records the time, where it came from (Settings page and which group, by voice, the wizard, a restored backup, or changed elsewhere), who made it when Home Assistant knows, and each setting's value before and after. The last 50 changes are kept; very long values (such as notes) are shortened;
  - Settings → "Recent changes" on the front page lists them newest first, with switches shown as ✓ or ✕, and an **Undo** button that puts back the values from before that change, through the same save as the Settings page (so the settings that are always on stay on). A setting that has been changed again since is left as it is now and named; an undo is itself recorded, so it can be undone;
  - a change whose settings have all been changed again since is shown as "kept" instead of offering Undo;
  - only admins can see the list or undo. Nothing leaves the house.

## 1.76.4

- **Voice:** when the one configured house thermostat already allows heating, an unambiguous request to turn the house heating on reports that it is already enabled. No service is called, and the reply does not claim the house is actively heating. Off, unknown and ambiguous targets still use the normal route.

## 1.76.3

- **Timed device commands** now recognise clock times such as 21:00 and 9pm. Guarded control refuses to run them immediately. The scheduling tool checks for an exact device match, explains how to switch power without a thermostat mode and still requires a separate confirmation.
- **Voice reliability** no longer treats reading back a proposed schedule or listing alarms as proof that a schedule was saved. Existing records and retry counts are unchanged.

## 1.76.2

- **Reflexes, learn only.** On an ordinary English voice turn that falls through to the AI and asks to switch off one clearly named light or fan, Sentient can compare an exact request in the same room with the verified result. It requires a matching service call and a device state change from that call, checks Assist exposure and permissions, ignores guests and private rooms, and never sends any action. Timed requests, ask-first devices, ambiguous targets, switching on, generic switches and security devices do not qualify.
- Mind shows how many shortcuts it learned, would have matched and agreed with the observed result. Only the current run is kept on the host. The switch in Voice → Conversations is on by default; turning it off or restarting clears these observations.

## 1.76.1

- **The voice prompt starts the same way every turn.** An AI service may reuse a repeated opening, which can reduce time and cost, but Sentient's prompt had the clock ("Local time: …") about 5,600 characters in, followed by fixed guidance, so almost nothing could be reused from one turn to the next. Now (`llm_api._prompt`):
  - lines that change from turn to turn (the clock, the outside weather, whether the background AI is answering, a game in play, goal progress, the room, who's speaking and who's where, what was just said, memories and corrections picked for this request, health problems, visitors, watches) go after the fixed guidance; each part keeps its own order, so a heading stays with its list;
  - Settings → Advanced → "Fixed instructions first, so the AI can reuse them" (on by default) can be switched off to go back to the old order;
  - with voice timing diagnostics enabled, Mind → How conversations go shows how much of the prompt opening matched on comparable turns. This is not a provider cache-hit or speed measurement.
- **Everyday knowledge without a web search.** Live on 19 Dec at 15:21 "Tell me how rabbits keep warm in the winter" went to a web search first: 1.8 s for the search and 0.7 s for a second AI pass, for something the AI already knew. The search guidance (`search.prompt_line`, `sentient_search`) now keeps searches for anything current, local or likely to have changed, and has everyday knowledge it's sure of answered straight away.

## 1.76.0

- **More commands done on the spot, with no AI call.** Since 1.68 a plain on or off for one named light, fan or switch has been done by Sentient itself. The next most common plain commands still went to the AI and waited for it. Now (`local_commands.py`) these are done straight away too, with the same checks as guarded control (exposed to Assist, not on the never-touch list, allowed for this person, not labelled "ask first"), sent once and confirmed by the device's own report:
  - a brightness for one named light: "set the kitchen light to 40%", "dim the lamp to 20 percent". The reply says "Kitchen light is at 40%." only when the light reports that level; otherwise it says it asked and the light hasn't changed yet. A light that can't dim, and any colour, still goes to the AI;
  - a temperature for one named thermostat: "set the heating to 20", "turn the heating up to 21 degrees". A rise of more than 2 degrees, or anything over 22 °C, still goes the normal way, where guarded control asks first. So does a thermostat that is off, a number that can't be a room temperature, and a time ("tomorrow");
  - on or off for up to five named devices at once: "turn off the kitchen light and the landing light", "turn on the hall, the landing and the porch light". If any one of them is unclear (an unknown name, a room, a switch being turned on, the same device twice), the whole request goes to the AI as before.
- **Settings → Conversations → "Instant commands can also":** brightness, heating and several devices at once, all on by default. Plain on or off for one device stays with "Simple commands without the AI".

## 1.75.0

- **Every speaker run timed from start to finish.** Sentient's voice timings only covered its own turn, but what you wait for is longer: the speaker finishing hearing you, speech-to-text, the answer, then text-to-speech. And a run that heard nothing never reached Sentient at all: on 18 Dec three of seven speaker runs ended with no words after 1.5 to 3.8 seconds of speech, and nothing knew. Now (`voice_runs.py`):
  - when a speaker goes back to idle, Sentient reads the runs Home Assistant keeps for its voice debug view and keeps only how long each step took, how many words were heard (a count, never the words), whether it was answered on the spot and how it ended. No audio, no words, and nothing is read on a timer;
  - the measure that matters is from when you stop talking to when the reply can start playing (for a streamed reply, when the voice starts);
  - Mind → "Speaker runs": runs in the last day, how soon the reply starts (typical and 90%), how many were answered on the spot, heard no words or were slower than the limit, the slowest step, each speaker, and a seven-day chart;
  - the Sentient Dashboard's Voice Nodes show each speaker's usual reply time and runs that heard nothing, amber when it's slow or keeps missing;
  - House health: a speaker that heard no words in at least 3 of its last 6 runs ("check its microphone, or the wake word may be going off by itself"), or whose replies usually start later than the limit, with the slowest step named.
- **Settings → Conversations:** "Time every speaker run" (on by default; off clears what was kept) and "Slow reply limit" (4 seconds by default). Nothing is kept in guest mode.
- The Mind page's "half-heard, asked again" count from 1.74 is now translated.

## 1.74.0

- **Asked again when a speaker only half heard.** Live on 19 Dec at 14:13 a speaker turned something into "I'm all I'm thinking about is I." The AI answered it like a remark ("That sounds like a bit of a quiet moment for reflection…"), asked a question back, and the speaker kept listening. A sentence that stops on "the", "and", "my" or "I", or is only "um", wasn't said like that: the speaker missed the end or caught the television. Now (`mishear.py`, `conversation.py`):
  - such a request gets "Sorry, I didn't catch that." straight away, with no AI call, and the microphone closes, so the person just asks again;
  - it's deliberately narrow: only requests from a speaker (typed text is never misheard), never an answer to something the house or the voice just asked, never a question that ends on "I" ("Who am I?", "Shall I?"), and never a capital "A" after other words ("play Lady A");
  - English only, as the word lists are English;
  - Settings → Conversations → "Ask again when a speaker half hears" (on by default) turns it off;
  - Mind → How conversations go shows how many requests were half heard and asked again. Only that count is kept.

## 1.73.1

- **"Nobody's up yet" stops once someone is up.** When nobody is up an hour and a half after the usual time, Sentient notes it once that day (`innerlife.check_day`). That note stayed in the voice's "unusual for today" list all day, still worded as if it were true now. Live on 19 Dec the voice was still told "Nobody's up yet" at 14:00, though the house had been awake since 07:46. The evening share also counted it as something learned: on 12 Dec at 17:05 the house said "Something I've learned: Nobody's up yet, and someone usually is by 06:04." Now (`innerlife.day_note`, `moment.py`):
  - once someone is up, the voice gets it in the past tense ("This morning nobody was up yet at 07:34, when someone usually is by 06:04");
  - a late morning is never shared in the evening as something learned;
  - the "unusual for today" line no longer ends a note with two full stops.

## 1.73.0

- **A lighter Mind sensor.** Measured on a real house on 19 Dec: the Mind sensor carried 21 KB of attributes and was rewritten every minute, even when nothing had changed. So every tablet got an update each minute, every dashboard card that redraws on the sensor redrew, the recorder kept a row, and the learning measures (which go through every kept camera event and review) were worked out each time, though no page or card read them. Now (`sensor.py`, `websocket.py`):
  - the sensor keeps what cards and dashboards read: the AI and self-check status, thoughts, lessons, questions, appliances, voice timings, the self-test score, the reliability totals and whether the cognitive core has earned its decisions;
  - each self-test question and the trend, each flagged voice turn, the cognitive core's scores, speaker deliveries and the learning and review measures moved to the Mind page, which fetches them (`sentient/mind/details`). The learning measures are now for administrators only, and are worked out at most once a minute, only while the page asks; everything else shows as before;
  - the once-a-minute refresh still picks up anything that changed without telling the sensor, but when nothing has, Home Assistant sends nothing. A voice turn still updates it straight away;
  - the Mind page refreshes its details at most once a minute while open, instead of whenever the sensor changed.
- In a test house with a full self-test and reliability log, the sensor is under 8 KB (it was allowed up to 16 KB).

## 1.72.0

- **Slimmer voice turns, for quicker replies.** Measured on a real house on 18–19 Dec: the voice's median AI answer took 1.7 seconds, and most of what the model read each turn wasn't the instructions but the tools' descriptions (about 53,000 characters for every tool, against about 8,000 of instructions). A request that matched no topic got every tool. Now (`focus.py`, `llm_api.py`):
  - a plain device command that reaches the AI ("set the kitchen light to 40%") gets only what a command can need: which one, its status, put it back, a timed version, remember, correct (9 tools instead of 23). In a test house with most features on, that turn reads 54% less;
  - chat ("tell me a joke", "thanks", "what time is it?", "how do you spell…") gets the always-on tools (23 instead of every one), 59% less;
  - a request that matches no topic still gets every tool except the specialists (books, recipes, parties, plans, rules, scenes, holiday mode, manuals, goals, meters, quiet, settings and so on), 26% less. Each specialist comes in as soon as its own words are said, as before;
  - the prompt only explains tools the turn was given (calendar, announcements, watches, lists, spots, routines, Telegram, follow-ups and so on), so every turn reads a little less. Rules that always apply stay: house rules, banned words, "you have no body", the time and the weather;
  - a bare "yes" with nothing remembered before it, an investigation across several topics, and anything not through the voice agent still get every tool. A story game in play keeps its tools whatever is said.
- **The speed is measured.** Each voice turn now records how many tools it was given and how long their descriptions were, alongside the prompt size. Mind → How conversations go shows how many words the voice reads a turn and how many of them describe tools. The voice prompt preview (`sentient/voice/prompt`) takes the words of a request and shows the tools that request would get and their size.

## 1.71.0

- **Door visits described from Frigate's summary.** On 18 Dec, 15 of the day's 33 AI calls were Sentient looking at people walking up to the front door, while Frigate's own AI summarised the same moments. Now, when clip watch reads Frigate's summaries for the door camera (Settings → Cameras: clip watch on, *Who writes the summary* = Frigate, the door camera chosen, at any time of day, and Frigate's messages arriving over MQTT):
  - someone reaching the door camera's zone without ringing is logged and announced (if visitor announcements are on) straight away, plainly, with no AI look of Sentient's own (`visitors.py`, `frigate_describes`);
  - when Frigate's summary of that moment arrives (it began up to 3 minutes before, or up to 5 minutes after, they reached the door, and within 15 minutes), the visit takes its description. A summary that mentions a delivery or courier makes it a delivery, one that mentions a parcel, package or box marks a parcel and starts the usual parcel check, and one Frigate rated as a possible threat stays "unknown" rather than a visitor (`summary_arrived`, called from `clipwatch._record`);
  - a ring that comes first still gets Sentient's own look, as before. So does every walk-up when the door camera isn't covered by Frigate's summaries, or MQTT isn't connected.
  - A visit whose summary never arrives keeps the plain "someone at the door".

## 1.70.0

- **Sentient's settings by voice** (`sentient_settings`, `voice_settings.py`; Settings → Voice → Conversations → *Change Sentient's settings by voice*, on by default).
  - Ask whether one of Sentient's own switches is on ("is curiosity on?"), or have it turned on or off ("turn off the camera pop-ups"). Settings are found by the words of their name on the Settings page.
  - A change is always read back first ("Turn off Camera pop-ups on tablets? It's on now.") and is only made after a yes within two minutes. The tool refuses a confirmed change that wasn't read back.
  - It's saved exactly as the Settings page saves it, followers included, a second after the reply so the settings reload doesn't cut the answer short. The change goes on the timeline.
  - Safety, security and privacy settings stay on the Settings page: critical alerts, camera security, the night watch, unlocking and scripts by voice, guarded control, sharing and memory APIs, history from speakers, who can see the page, web search, email, faces, backups and the update checker. So do the always-on and following settings, and this switch itself.
  - Guests and signed-in people who aren't administrators can ask what's on, but can't change anything.
  - The tool is only offered when the request is about settings or a feature (focused tools), so other turns don't carry it.

## 1.69.0

- **Camera pop-ups on tablets** (Settings → Tablet screen → *Camera pop-ups on tablets*, `tablet_popups`, off by default; `popups.py`). The camera summaries from Sentient Vision only reached the timeline, the AI VISION page and the voice. Nothing showed on the tablets when someone was at the gate or the door. With this on, Kiosk Satellite tablets show a card over whatever they're showing:
  - **The doorbell rings:** straight away, "Someone's at the door." with a fresh picture from the door camera. It shows before any AI look or announcement. Only a real press counts: an event entity, or a doorbell binary sensor that isn't occupancy, motion or presence and isn't a doorstep zone. One card per press.
  - **A summary arrives** for a clip-watch camera (Frigate's or Sentient's own): the camera and time, the summary, and Frigate's thumbnail of what it saw. A summary Frigate rated as a possible threat, or one Sentient marked suspicious, shows as a warning. Anything older than 10 minutes (a "check now" on an old review) doesn't pop up.
  - Tablets are found by themselves, from the `esphome.<tablet>_notification` action Kiosk Satellite adds. Cards are silent (the doorbell and speakers already make the sound) and stay up for a minute or until tapped. One tablet being offline doesn't stop the others.
  - The summary also goes up on Sentient's own screen card when that's switched on.
  - No AI calls and nothing stored. Switching it off stops the cards.

## 1.68.0

- **Simple commands without the AI** (Settings → Voice → Conversations, `local_commands`, on by default). On 18 Dec the voice's median answer took 1.7 seconds and only 3% of answers were instant, because even "turn off the kitchen light" went to the AI. A command that names one device exactly (its name or a Home Assistant alias) and asks for on or off is now done by Sentient itself (`local_commands.py`), with no AI call:
  - lights and fans on or off, and switches off;
  - the same checks guarded control uses: exposed to Assist, not on the never-touch list, allowed for this person, not labelled "ask first", and nothing that always needs confirming (a switch being turned on, for example);
  - the command is sent once with the person's own context, so follow-through and "who changed it" treat it like any other voice command;
  - the reply comes from what the device reports: "Kitchen light is off.", "Landing light was already on.", or the 1.67.0 honest line when it hasn't confirmed yet (follow-through then says only if it catches up).
  - Anything less plain still goes to the AI exactly as before: a room, several devices, a brightness, colour or time, a name two devices share, a device that's unavailable, climate and covers. With guarded control and voice undo both on, lights stay on the guarded route so its "undo that" keeps working. Otherwise "no, the other one" can switch a local command back, as it can after the AI's own call.
  - Switching it off sends every command to the AI again. Nothing extra is stored.

## 1.67.1

- **The nightly self-test marks fairly.** Two of its recent failures were its own marking, not Sentient's answers.
  - "About seventeen and a half degrees" for a thermostat at 17.9 was read as 17, so it failed. "And a half" and "point four" are now read as numbers (`selftest.numbers`).
  - "When was the Back door last closed?" was answered correctly with `sentient_history`. `sentient_evidence` had refused because the self-test isn't a signed-in person, and that refusal was counted as a tool error. A refusal because of who asked (sign-in, or history kept private on that speaker) now has its own reason, `not_allowed` (`reliability.POLICY_REASONS`), and no longer fails a right answer. A real tool failure still does.
- **Checking cameras reads Frigate's summaries.** With Frigate's summaries chosen as the source, Settings → check now → clip watching did Sentient's own AI look instead, and only on the first chosen camera. It now reads Frigate's summary of each chosen camera's latest review and makes no AI call. A review Frigate hasn't summarised yet shows "no Frigate summary".
- **One question per device a fortnight.** Curiosity's repeat check compared only the wording, so questions about the living room heater coming on by itself (04:15 one day, "about five to three" another, "switched itself on" against "turned on manually") were asked again and again. A question that names a device Sentient has asked about in the last 14 days is now dropped, however it's worded. The longest name wins, so "Living room heater" doesn't also count as the "Living room" speaker.

## 1.67.0

- **Done means done** (`verify.py`). Live on 18 Dec, "Turn the heating up" set 21 degrees, the thermostat stayed at 19, and the voice still said "Done, I've set the heating to twenty-one degrees". Every device call the voice makes is now watched for up to three seconds after it's sent (event-driven, so a device that reports straight away adds no wait). If the device hasn't got there when the reply is ready, the sentence claiming it was done comes out and the voice says plainly what it asked and that the device hasn't confirmed it yet, or that the device looks offline. The same rules as follow-through decide what counts: a setpoint on a switched-off thermostat counts as done, and a door or lock that's still opening, closing or locking isn't a failure. Speakers and vacuums are left out, because "idle" after turning on is normal for them.
  - Follow-through still looks again at 20 and 90 seconds, but now says only what's new. If the device catches up, it says "The heating has caught up and done it now." If it never does, the House health entry is the only notice and nothing is said twice.
  - The correction shows on the Mind page as put right. It isn't counted as a mistake, because nobody heard the wrong version.
  - No AI call and no switch: it's a reliability fix.
- **A "yes" to Sentient's own question is an answer.** Curiosity and notice questions start a new conversation on the speaker, so the voice session had never heard them and refused a plain "Yes." with "There is no prepared action to confirm" (live 18 Dec 10:45). Sentient now remembers the question it asked on each speaker for 90 seconds and takes a yes as the answer to it. A yes to an offer ("Shall I…?") still needs a prepared action, as before. A question that isn't an offer no longer tells the AI to "do it with your tools" on a yes.
- **One phone notification, not two.** An unconfirmed voice request was sent as "House health" and again as the urgent announcement. The House health copy is now skipped when the urgent announcement already goes to the phones.
- A stock sign-off after a real answer ("Let me know if you need anything else sorted.", "I hope that helps!") is taken off the reply.

## 1.66.0

- **Works without the cloud: Backup AI** (Settings → Doorbell & AI looks → *Backup AI*, `backup_ai_task`). This is an optional second AI Task, usually a local Ollama model, for background jobs: the briefing, camera looks, summaries and the overnight think.
  - When the usual AI Task fails, the same job is tried once on the backup.
  - While the usual one is failing (three failures in a row), the backup goes first, so jobs don't wait on a provider that's down. The usual one is tried again every five minutes and takes back over as soon as it answers.
  - The backup's own failures don't count against the usual AI.
  - Both calls are noted under *What leaves the house*.
  - The Sentient page says "Usual AI down · backup answering" instead of "plain words" while the backup is covering.
  - Empty, the default, means no backup and no change.
  - The set-up wizard suggests an Ollama AI Task as the backup when the usual one is a different provider.
- Voices already had a backup conversation agent (Home Assistant's own by default, or a local one such as Ollama). Ollama conversation agents are already accepted for guarded voice control (#420).

## 1.65.0

- **Truth check before speaking** (`truth.py`). The voice's replies and the morning briefing are written by the AI from facts that can be hours old. Live on 14 Dec, the briefing said the purifier "remains active" when it had been off since the night before. Each plain statement about one exposed device is now checked against Home Assistant before it's said, and put right if the house says otherwise ("The purifier is off."). A lone "Yes."/"No." in front of a corrected statement goes too, and the chat log and conversation record keep what was actually said.
  - It only checks things it can't get wrong: English text, one device per sentence, present tense, no questions, "if", "was", "earlier" or negations.
  - It leaves a device alone if it changed in the last 30 seconds, is unknown or unavailable, or is mid-change.
  - It doesn't touch a reply that has already started streaming to a speaker.
  - It makes no AI call and has no switch, because it's a reliability fix.
  - Corrections show on the Mind page's "Where the voice went wrong" as put right first. They don't count against the clean-answer rate, because nobody heard them.
- The self-grading parser (`grading.claims`) has a `live` mode that also reads "remains", "stays", "active" and "running".

## 1.64.0

- **Sentient Vision, step one: a Camera summaries sensor.** It shows the newest summary per camera (`latest`) and the last ten (`recent`) from clip watching. The summaries come from Frigate's own GenAI review summaries, with no AI call here, or from Sentient's own look. Dashboards and digests can read one Sentient sensor instead of helpers filled by a separate camera-AI automation. It is unavailable while Watch event clips is off. It never shows who it probably was, shows nothing in guest mode, and empties at once when recent activity is forgotten.
- Frigate's `potential_threat_level` (0–2) is kept with each summary it writes.
- New guide: `docs/SENTIENT_VISION.md`. It covers turning on Frigate summaries, a dashboard card, a daily digest, and moving off an outside camera-AI automation.

## 1.63.0

- **Faster setup:** adding Sentient asks only for a name. It used to be followed by one form of over 400 settings; every setting still starts at the same default, and the set-up wizard on the Sentient page fills in the rest from the house. The wizard has a new **Use everything suggested** button that fills every step in one go (never over anything already chosen), then goes straight to the speaker test.
- **51 fewer switches in Settings.** 40 more settings are now always on (57 in all). Each one is local (no AI call of its own, or it saves one), never speaks or switches anything by itself, keeps nothing outside the house and only makes answers more accurate or honest: instant answers, capability awareness, focused tools, put it right, the ask-first label, the moment and room memory in the voice context, the house ledger and expectations, time-aware memory, habits proving themselves before they're offered, self-grading, the Mind page cards, House health's score, the record of what left the house, local camera event evidence and page-by-page manuals among them (`const.ALWAYS_ON`). Guest mode and private rooms still limit what they share. A house that had one off gets it switched on at the next start, and an attempt to switch one off (an old backup, an automation) is put back.
- **Related settings follow their main switch** (`const.FOLLOWS`): Conversation sessions now covers follow-ups on the same subject, carrying on in another room, recent subjects, stopping a running request and sign-offs; Rules, Music, Ready for tonight, Ask through Alexa, Voice recognition, the overnight reflection and Suggest routines each carry their one follow-on option. Choices about privacy or what is said aloud (unified evidence, history from voice speakers, know people, who's where, the current house context, language strictness, security reasoning, varied and streamed replies) keep their own switches.
- With the moment always on, the voice context's "what just happened" covers the last 45 minutes of real events; what Sentient itself said is no longer repeated there (the timeline tool still has it).
- Home Assistant's exposure settings not being loaded yet no longer breaks the voice context during start-up.

## 1.62.10

- **Setup Doctor:** a selected AI Task with an unknown last-activity timestamp is not necessarily unavailable; show a check instead of a confirmed failure and advise testing it directly in Home Assistant. Missing or genuinely unavailable entities still fail the check (#420).

## 1.62.9

- **Camera history:** exact exposed Frigate camera names can use bounded day history without needing a separate alert sensor. Today and yesterday use local calendar boundaries; replies can explain their source. Request event metadata without thumbnails and omit hidden-only/false-positive records.
- **Drawn areas:** direct driveway and rabbit questions request a fresh scoped crop. Drive counts do not see saved owner details; an interior or inferred ownership is not a usable driveway observation. Rabbit history checks rabbit-labelled events only, not unrelated people or vehicles, and never infers welfare or absence.
- **Camera names:** an explicit configured doorbell role or full camera name can be resolved without guessing among shared aliases.

## 1.62.8

- **Front door history:** a whole-day place question can use the explicitly configured, readable doorstep person sensors as positive evidence without choosing a video feed by alias. Empty, hidden or unavailable evidence is not absence.
- **Camera names:** an exact full camera name takes priority over an alias on another feed; shared aliases without an exact primary name remain ambiguous.

## 1.62.7

- **Camera history:** natural questions about who was at a named camera yesterday now use local midnight-to-midnight history, not a rolling window or another feed. If Frigate has no matching event, a configured Frigate person sensor for that camera can confirm a positive detection from Recorder; missing evidence is never treated as an empty day.

## 1.62.6

- **Assist** keeps device commands working when another entity has a non-text name. With heating history enabled, more cold-room questions ask for a supported time window before offering an explanation.
- **Live camera checks** reject results from a different named camera, unavailable cameras and historical evidence for a current check. A saved spot alone can select its camera. Drawn areas retain non-Latin names and survive an immediate reload. Camera status replies follow the speech language.
- **Doorbell** announcements and parcel checks still work if a camera task returns a malformed description. A delivery without a ring now gets a translated parcel notice when the caption is missing or in the wrong language.
- **Dashboard:** Core’s AI status and pending-check count follow the dashboard language (#413).

## 1.62.5

- **Dashboard translations:** Core house-state and reliability labels, and Mind's Thoughts and limited self-check labels, now follow the dashboard language (#413).
- **Doorbell and lessons:** Doorbell alerts use a caption in the configured speech language when available, or the localised doorbell alert if not. New correction lessons are requested in the written house language without changing quoted aliases or rewriting saved lessons (#413).

## 1.62.4

- **Camera looks:** "Check on the rabbits" got "I can't see them from this camera right now" back from the AI, the reply the look's own instructions ask for, but Sentient threw it away and said "A cropped snapshot was prepared, but it didn't give a usable answer." Since 1.61.0 every not-in-view answer was lost this way. The look now asks for one sentence naming what was asked about, and Sentient keeps it. Answers about the feed, the picture or "anything" are still treated as no answer.

## 1.62.3

- **Mac dashboard:** detect text that does not grow with fullscreen zoom and keep it in proportion without changing the dashboard layout (#411).

## 1.62.2

- **Thermal dashboard:** current thermostat readings stay separate from setpoints and outdoor temperatures. Add indoor thermometers in Sentient → Settings → This page → Room temperature sensors for Thermal. Without a selection, the average uses only current thermostat readings. Existing explicit Lovelace room sensor selections still work.

## 1.62.1

Fixes from the 15 December live check of 1.62.0.

- **Heating follow-through:** setting a temperature while the thermostat is switched off is checked against the setpoint, not the on/off state. When the setpoint took, Sentient says the heating is set but switched off, instead of "I couldn't confirm the heating was set to 21 … it may not have received the command".
- **Visitor log:** a question about the visitor log itself ("according to the visitor log…", "has anyone been logged?") is answered from the log again when it's empty. 1.61.0 sent every empty-log question to the AI, which failed the nightly self-test. The visitors tool now also says how many visits were logged today.
- **Morning briefing:** learned habits the house doesn't carry out are marked as habits, and the briefing is told to say "usually", never "scheduled" ("the living room light is scheduled to go off at about 9:20").

## 1.62.0

- **Compare mornings:** the optional local room-heating history can compare today and yesterday on the same local-clock window. It reports retained readings and what they cannot prove.
- **Watch a sequence:** an optional ordered binary-sensor watch can notify when an observed prefix is not followed by its final event in time. It does not treat an unavailable sensor as proof or change security alerts.
- **Preview announcement routing:** replay a named, non-urgent announcement's retained room routing in a local time window without changing the rule or claiming playback.
- **Investigate morning heating:** the admin Task Inbox can collect three future mornings of room and thermostat history, with coverage limits and no heater changes.
- **Repair suggestions:** Setup Doctor distinguishes observed background AI failures, reported Frigate outages and a missing camera event feed. It suggests the next check without running a repair, calling AI or reporting raw provider errors.

## 1.61.0

Fixes for everything that failed in the 14 December live test of 1.60.4.

- **Honest confirmations:** music says it's playing only once the speaker reports it (otherwise "asked, not started yet"), and "stop" says when nothing was playing. "Yes please" to Sentient's own offer to ring your phone now rings it, instead of refusing while the voice said it had. "Undo that" with guarded control off goes to the normal undo instead of speaking an internal error, and a plain "switch back what you changed" no longer saves a junk correction lesson.
- **Battery and name lookups:** a non-text entity name from Home Assistant no longer crashes "which batteries are low?", rewind, door history, local commands or voice actions.
- **Camera answers:** "What was the person wearing?" is answered from the recorded event. Camera history reads naturally ("The Drive camera saw a person and a car since 6 am. The latest was at 10:42 am."), says the window it checked, and answers "who" honestly (a detection shows someone was there, not who). Live looks talk about the camera's view, not "this image". "When did … last" looks back a week, and a gate question checks the gate's own history too. An empty visitor log no longer answers "nobody has been to the door" when the cameras haven't been checked.
- **Times:** schedule read-backs say "3 pm" rather than "15:00", and the voice is told never to round a recorded time ("eight past eight" for 08:04).
- **Schedules, watches, reminders and lists:** a device named with no settings is scheduled as switching it on (live: one schedule took five tool calls). A new watch says when its condition is already true. A repeating reminder says that it repeats. The watch list reads "I'll tell you when the back door closes", and lists say Added / Removed / Back on the list / Renamed instead of "Updated".
- **Heating:** an offer asked in a room with its own temperature sensor uses that room's reading (not the hallway thermostat's), and isn't made if that room is already warm enough; readings are said to one decimal place. The heating tool now lists every real change in the next 24 hours, including the drop to the night temperature, and skips boundaries where nothing changes.
- **Morning briefing:** overnight thoughts about a device that has changed since are left out, and the rest are framed as overnight, never "still" or "now".
- **Memory:** one-off memories are dated the day they happened ("yesterday", "last night", and the 04:30 reflection looking back at the day before). The check-up no longer flags a one-off "switched on by hand" against "no fixed schedule", and does compare a person's own note with the house's ("comes on at ten" against "no fixed schedule"). Curiosity doesn't ask a reworded copy of a question it has already asked.
- **Speaker test:** offline speakers are skipped (no 30-second wait and no house-health alert to the phone), and names are read plainly ("livingroom speaker", not "livingroom speaker Assist satellite").
- **Wording:** "Why did you say that?" for an appliance gives "an appliance looked to have finished", motion lights log "taken over by someone" rather than "by hand" for a voice change, incident questions use the week the house keeps, and "where is …" can use a memory that ties someone to a car on the drive, as a likely sign.
## 1.60.5

- **Battery questions:** skip non-text entity and device names without losing valid aliases or readable levels. Separate batteries and existing permissions are preserved.

## 1.60.4

- **Camera questions:** live checks and camera history no longer fail when Home Assistant supplies a non-text camera name. Existing aliases, access checks and cropped snapshots are unchanged.

## 1.60.3

- **Camera history:** a supported English question asking whether a named camera detected a person yesterday can use local records directly. The search uses local midnight to midnight, checks access again before speaking, and reports what the records returned, not whether a person was definitely absent. A rolling lookup cannot stand in for yesterday or last night.

## 1.60.2

- **Camera voice checks:** English requests such as “Can you check the back gate now?” for an exactly named camera or drawn spot go through the existing fresh-image check. Drawn spots still use only the crop, with the same privacy and exposure checks.

## 1.60.1

- **Live camera checks:** keep a clear “not visible in this snapshot” answer instead of rejecting it as an access failure. Unusable images still give an unverified result; checks of drawn areas never fall back to a full frame.
- **Camera history:** collect the evidence from the current turn, including short follow-ups. Use recorded results for the spoken answer, distinguish an empty record from unavailable evidence, and keep replies private in guest mode and private rooms. Keep fresh camera checks separate.
- **Speaker history:** the opt-in now checks an enabled, registered Assist satellite and requires device and satellite identifiers to agree when both are supplied. Registry membership identifies the speaker, not the person, and grants no control permissions.
- **Voice and self-tests:** a response such as “Set it to 21” retains the chosen heating device while a temperature question is pending. Camera checks recognise explicit zero and reject contradictory answers; room checks recognise natural contractions.
- **Noticing:** already-on offers now resolve the device mentioned in the offer itself, not a different device mentioned elsewhere in the remark.

## 1.60.0

- **History answers from voice speakers (new setting, off by default):** *Settings → Voice → Conversations → History answers from voice speakers.* Since 1.59.3 door, camera, room-heating and unified-evidence history needed a signed-in Home Assistant account, which a voice satellite never has, so speakers answered "Please sign in to Home Assistant". Switching this on lets a request that arrived through a registered speaker (device or satellite) stand in for the account. A speaker says where a request came from, not who asked, so anyone who can talk to it can ask. Guest mode, private rooms (including the speaker's own area), unmatched voices, the existing per-feature switches and entity exposure checks all still apply, and a request with neither an account nor a speaker (a script, Alexa, a chat bot) stays refused. The configured-entry investigation stays administrator-only. Switching it off restores the 1.59.3 behaviour immediately; nothing is stored.
- **Noticing offers:** Sentient no longer offers to switch on a fan, purifier, heater or light that is already on. The noticing prompt now lists the switchable devices in the rooms involved with their current state, and a remark that offers to turn on a device already on in that room (or one it names) is held and recorded as such instead of spoken. Live 11 Dec the kitchen air purifier was offered twice while it had been running for hours.

## 1.59.7

- **Room tracker self-test:** grade against the selected configured tracker’s recorded room at question start and valid room changes while the question runs, not the room when the day's questions were built. A missing, removed or unknown report does not erase an earlier valid room. With no usable room evidence, mark the result **Not verified** (neither a pass nor a confirmed wrong answer); real wrong answers with evidence, tool errors and unexpected actions still fail. The existing Mind and health counts distinguish unverified results from failures.
- **Voice session notes:** accept an explicit null in the optional goal, topic, question or missing-detail field as empty text. Other non-text values are still invalid and the advertised tool schema remains text. The ordinary device permissions, action checks and confirmation flow are unchanged.

## 1.59.6

- **Guarded voice clarification:** if any of two to five supplied device choices cannot be checked for existence, Assist exposure or read access, Sentient preserves the failed-tool diagnostic and asks a neutral device-name question instead of suggesting a subset. It stops listening, blocks further guarded action proposals on that turn and keeps no selectable targets or pending action. A short reply such as “yes”, a number or a name does not resume the command; an explicit fresh request uses normal resolution and confirmation. Valid device and temperature clarifications are unchanged. Unrestricted, non-guarded provider tools are not given new authority or a new fallback.

## 1.59.5

- **Camera self-test grading:** a matching, definite camera-history reply after a credible lookup attempt, but without validated camera/time/person evidence, is now marked **Not verified** rather than a confirmed error or a pass. Wrong-scope or contradictory receipts, failed retrievals, incorrect answers and unsupported actions still fail as appropriate. A valid scoped empty history is distinct from an empty or malformed tool result. Mind and the dashboard show the unverified count separately; it stays in the denominator of the score and out of the confirmed-failure health and weekly summaries. Older results retain their original grade because their transient receipts were not saved. No new camera, AI or image-storage work is done.

## 1.59.4

- Polish typed Assist light commands (issue #394): when an unambiguous multi-word light name differs by one letter, a failed provider reply can report the state Home Assistant actually recorded. This needs exactly one successful native power intent, matching dispatch to one light and a fresh linked state change, with signed-in access and privacy rechecked. It is not confirmation of the entire request or of physical light output. Unmatched, missing or mixed evidence remains unconfirmed; the command is not repeated, and existing exact-name, guarded-control and quiet-confirmation behaviour is unchanged.

## 1.59.3

- **History access:** exact door, scoped door/camera and room-heating history, and the unified evidence tool, require an active signed-in Home Assistant account and the existing opt-in. A speaker's registration identifies its location, not the requesting user, so signed-out speech receives a clear sign-in reply without reading history. Guest mode, unmatched-voice caution, private rooms (including the satellite area), and existing entity permissions and exposure checks still apply. The configured-entry check remains administrator-only. The improved handling of waiting questions and incomplete heating questions is unchanged.

## 1.59.1

- **History answers now work from voice speakers.** The 1.52–1.59 history lookups (last door opening and today's count, what happened at one door or camera, and "Why was the living room cold this morning?") refused every spoken request with "only available in signed-in Assist outside guest mode and private rooms", because a voice speaker has no Home Assistant user. A request that comes through one of the house's speakers is now answered; a request with neither a user nor a speaker (a script, Alexa or a chat bot) is still refused, and says "I can only look that up from a household speaker or a signed-in Assist session". Exposure, permissions, guest mode, private rooms and unmatched-voice caution are checked exactly as before, and a guest or private room is told so rather than asked to sign in. The configured-entry check stays administrator-only.
- A history question is no longer answered "Start a fresh conversation" just because Sentient had asked "What would you like to ask?". Only a turn that is genuinely under way, an action waiting for yes or no, a clarification or a resumed task now holds a lookup back, with "Finish the current request first, then ask again." A different speaker or someone else's conversation still gets "Start a fresh conversation, then ask again."
- With **Room heating history** on, "Why was it cold this morning?", "Why is it so cold?" and "Why was the living room cold last night?" (no named room, or a time the lookup does not read) are answered locally with what can be asked, instead of being passed to the voice model with no tool, which guessed a schedule from memory on 11 Dec. Questions about anything else being cold still go to the voice as before. No extra model calls.

## 1.59.0

- With **Unified household evidence lookup** enabled, a signed-in English Assist question such as “What happened with the back door in the last hour?” distinguishes a quiet retained Recorder window from missing evidence. It can explain a late Recorder run, missing starting state, unusable contact states or a last report it cannot reconcile. It does not infer complete coverage or change how openings are counted. Camera history, the separate instant door count and all access controls are unchanged. No additional reads, model calls or history are added.

## 1.58.0

- Optional **Room heating history in Assist**, off by default in Settings → Heating: signed-in English Assist can answer, for example, “Why was the living room cold this morning?” or “Why was the bedroom cold yesterday morning?” The room must resolve to one Home Assistant area and one configured Heating zones thermostat. Choose the room temperature sensor in Home Assistant's area settings; it is optional and must be exposed and readable, as must the thermostat. Sentient reads bounded Recorder samples from local midnight to noon (or now, if earlier), using recorded Celsius/Fahrenheit units for the room sensor. It distinguishes reported heating action from heat mode, idle/off action and setpoints; since HA normally doesn't persist the thermostat temperature unit, only within-report setpoint comparisons are made, not absolute numeric targets. Missing, sparse, contradictory and unverified records can't prove why a room was cold or how long heat ran. Contacts, historical schedules and energy comparisons are not part of this lookup. It uses no model or control calls and stores no additional history; turning it off stops these lookups.

## 1.57.0

- Optional **Group related noticing remarks** in Settings → Noticing & learning divides the existing short batch by registered device (or individual entity). Sentient can combine related observations into one proactive remark or offer and chooses at most one subject in the existing AI decision. Missing or invalid choices for multiple subjects stay quiet, with no additional call. Feedback, speech reasons, repeat filtering and Brain's remark tracking use the chosen subject rather than all candidates once the existing delivery receipt qualifies; an accepted dispatch does not establish that anyone heard it. Automation notices and existing quiet rules, hourly allowances and AI budgets are unchanged. Very large grouped batches are declined rather than partly considered. Turning the option off restores the existing batch behaviour; existing bounded history and repeat filtering expire as before, and grouping adds no persistent store.

## 1.56.0

- **Very chatty** in Settings → Voice lets the household opt into up to 12 proactive noticing remarks per rolling hour. Off, Quiet, Normal and Chatty retain their existing allowances. Quiet hours, Hush, repeat filtering, room and guest restrictions, and separate AI budgets still apply. Requested replies and urgent alerts use their existing delivery rules.

## 1.55.0

- Opt-in **Review route timing (testing)** in Settings → Safety & security uses the configured entry contact and inside camera from Voice settings plus one other contact. Administrators can check Mind for a single, completed observation set in the last ten minutes, with Recorder history for both contacts, camera availability, and the camera's Frigate person-count sensor and detection switch. Incomplete, competing or inconsistent records cannot teach a route. Confirm or reject the exact observations; forward and reverse examples have separate counts and timings, with undo and clear. Reviews are kept for up to seven days, at most 30 per direction, and are cleared when the route is disabled or reconfigured. The feature is local and never establishes identity or passage or changes alerts, classifications or device actions.

## 1.54.0

- With **Unified household evidence lookup** on and one entry contact and inside camera chosen in Settings → Voice, signed-in administrators can ask English Assist whether the retained records fit an entry. The reply gives the contact report and camera detection separately, and says when timing is ambiguous or contact history is incomplete. It considers detections already under way at the start of the window while only reporting starts within the requested period. It uses existing Recorder, ledger and Frigate records without collecting images or changing security actions.

## 1.53.0

- With **Unified household evidence lookup** enabled, signed-in English Assist can answer “What happened with the back door in the last hour?” or “What happened on the Garden camera yesterday?” from retained records. Door replies report Recorder transitions and say when the ledger corroborates them or the Timeline added a note for that contact. Camera replies use retained detector metadata. Both distinguish record gaps from verified observations and require one exact, exposed device.

## 1.52.0

- With **Instant answers** enabled, signed-in English Assist can read the time of the latest verified opening and today's recorded opening count for one named Home Assistant door contact. It checks existing Recorder history in the current Recorder run, says when evidence is missing or incomplete, and respects voice exposure, entity permissions, guest mode and private rooms. No new history is stored by the lookup.

## 1.51.0

- Added **Task inbox** in Settings → Heating, off by default. The House tab can keep a private receipt when an administrator asks to compare recorded heating energy use. Receipts show pending, finished, failed or cancelled, and can be dismissed after the check. A check uses raw Recorder history. It needs five usable before-and-after day pairs 14 days apart, so Home Assistant’s standard 10-day Recorder retention is too short. The inbox explains the prerequisite before starting and distinguishes short retention, an unfinished comparison window, and missing or unreadable meter history. Receipts are kept for up to seven days, with at most 40 in the installation. Turning the option off clears receipts, and an interrupted check can be started again by hand.

## 1.50.0

- The Sentient Dashboard's pop-ups now follow the layout of a full command centre. **Security** has a radar of windows and doors, a large alarm state, an arm/disarm keypad button and perimeter rows that say how long ago each opening changed, plus motion sensors. **Climate** shows the live and set temperatures with a thermal bar for every room. **Lights** and **Devices** are switch tiles: tap to switch, press and hold for more, and an "All off" button that only switches off what is on. **Outside** has the readings, rain radar and forecast buttons and the bin collections, and **Sentient** shows how it is, AI jobs over the last week and House health. The Perimeter pane matches in four columns. The Vision pop-up keeps its preloaded live pictures and gains a Grid button.
- Pop-ups scroll by touch. They are no longer redrawn while a finger is on them, and catch up with the house a moment after it lifts. A tap outside a pop-up closes it. Tiles only ever switch what the dashboard shows, and only with a light, switch, fan, humidifier, climate, cover, media player or input switch service.
- New labels are translated into all 30 languages.

## 1.49.0

- Added **Rule outcomes** in Settings → Mind. With the option enabled, Mind shows evidence per enabled rule with one explicit light or switch on/off command. Home Assistant reports linked to the exact rule dispatch are counted separately from reports linked to another action, unconfirmed or unavailable states, action errors and already satisfied targets. The view keeps up to 100 local checks for at most 14 days. Turning the option off stops checks and hides the view. Previously retained checks expire as usual, and Clear what it learned or Forget recent can remove them.

## 1.48.0

- Camera replies now use the camera check's own result. They say when the image could not be checked, when the check produced no usable observation and when the answer comes from the cache. Assist keeps the existing crop and checks access again before replying.
- Added **Find recorded clips with Assist** in Settings → Event clips. When enabled, ask in English from signed-in Assist, for example “Find the recorded clip from the garden camera yesterday”. With a single Frigate source and an exact exposed camera, Sentient looks up existing clip records and gives the time of an unambiguous match. Playback stays in the existing player. Turning the option off leaves stored records as they were.

## 1.47.0

- Added **Local light and door requests** in Settings → Voice. With guarded Assist enabled, say “Turn off the reading lamp and tell me if the back door is open”. Sentient checks both targets, uses the normal light confirmation and delivery checks, and answers from the door sensor’s Home Assistant report without calling the AI. It says when the light result is unverified or the last door report is too old. Off by default, English only. The light must be a single registered Hue or ZHA light with a hardware identity, and both entities must be exposed to Assist.

## 1.46.0

- With one doorstep sensor configured, the bell, sensor and camera checks share one visit. A new arrival or a lost sensor reading cancels old pending checks. A delivery can still be checked after the doorstep clears. An unusable camera result leaves the last parcel observation as it was. The bell announcement has its own immediate path.

## 1.45.0

- In Settings → Announcements, opt a supported non-urgent announcement into room exclusions. On a guarded Assist pipeline, say “Don't announce the gate in the hallway” and confirm the read-back. “Restore the gate announcement in the hallway” asks to remove the saved rule. Mind shows active rules and the Timeline shows routing decisions.
- “Preview the gate without the hallway” checks the speaker selections retained for up to a fortnight when speaker delivery history is on, without triggering the announcement. Switching room exclusions off suspends the rule and stops recording those selections. Saved exclusions are kept. Critical alerts and Home Assistant alarms use their usual routes.

## 1.44.5

- Find **Voice for other speakers** next to the speaker selectors. If a media player such as HEOS needs a voice, the delivery result and Setup Doctor point to that setting. Sentient does not silently switch voice providers (#377).

## 1.44.4

Fixes found on the Mind page of a live house on 9 December.

- **Household questions:** an answer that gave the time as "at quarter past twelve" or "at half past three" was marked wrong, because the word before "quarter" or "half" was read as part of the minutes. The overnight "When was the back door last closed?" question failed this way although the answer was right.
- **How I'm learning:** a tablet screen that dropped off the network after Sentient changed it, then came back on, was counted as someone putting Sentient's change straight back. On the live house all 68 "put straight back" were this, so "Reactions" read 0% and the evening "something I've learned" said the upstairs screen kept being changed back. Changes to or from unavailable, and an automation or script restoring things, no longer count. The reaction tally starts again once on update; nothing else learned is cleared.
- **Expected … of today's changes:** the score now counts only what the household did: lights, switches, the heating, doors and windows, people coming and going. It leaves out Home Assistant's automations, Sentient's own changes, settings and diagnostics, motion sensors and speakers, devices that change more than about 20 times a day by themselves (a screensaver, a speaker's LED ring), and the second tap of a quick burst. On the live house it judged about 17,000 changes a day and read 99% every day for three weeks, so it could never show Sentient learning. Everything is still learned from for surprise and gating, which are unchanged. The day scores and trend start again on update. "Surprises today" follows the same rule.
- **Memory check-up:** it now shows memories that disagree about a set time ("comes on by itself at ten o'clock" against "has no fixed schedule"), and the same fact in other words ("parks on the drive" / "usually parked on the drive"). Before, these sat side by side unseen, and the voice asked about the heater habit again. Nothing is changed automatically; a person chooses on the Mind page.

## 1.44.3

- The dashboard can recover its central animation after repeated WebGL context losses. It also clears finished timer records and avoids rewriting the clock and timer label when the text stays the same.

## 1.44.1

- The House health bell hides that device's problems, including warnings from its other entities. A Settings form opened before the bell was pressed keeps the exclusion. Remove the listed entity in Settings → House health to resume reporting (#366).
- The dashboard translates the empty messages in Mind. With written house language enabled, new Recent Visits captions follow the house language while previously saved descriptions stay as recorded (#369).

## 1.43.3

- With quiet confirmations enabled, an unambiguous next- or previous-track request on an Assist speaker goes directly to Home Assistant instead of waiting for the AI. Sentient sends it once, stays silent when the service accepts it, and speaks if the result is uncertain. Groups and unresolved targets use the existing route (#360).

## 1.43.2

- If the voice agent loses its reply after Home Assistant accepts a next- or previous-track request for one player, Sentient says the command was sent and whether it could verify playback. With quiet confirmations enabled, eligible Assist speakers stay silent after a verified skip or when Home Assistant confirms that it sent exactly one skip. Failed or ambiguous commands still speak (#360).

## 1.43.1

- Fixed, found live on 1.42.2: with "Only the tools that fit the request" on, agreeing to an offer with more words than a bare "yes" ("Yes, check for me please.") lost the tools the previous question needed. "Check" matched only the general house topic, so the camera history tool was no longer offered, the AI called it anyway from the conversation so far, and Home Assistant refused the call ("tool not found"). The voice then said it couldn't check. A reply that starts by agreeing ("yes", "yeah", "OK", "sure", "go on", "please do", "do it") now keeps the previous turn's tools, and passes them on to the turn after. A new, fully named request still gets only its own tools. This is one cause of the "A tool failed" count on the Mind page.

## 1.43.0

- The existing Timeline distinguishes a fresh driveway crop, an earlier cached answer and a crop failure. Speaker evidence distinguishes a delivery service accepting a request from confirmed playback. Ask “How do you know?” immediately after an eligible request to explain the same evidence without another camera look or AI call.
- New, off by default: **Keep current Frigate labels**. The existing Security page can show confirmed labels for current tracks on readable, exposed Frigate cameras to an administrator on request. Each track ends independently; stale or disconnected tracks are not treated as still present. No images or label history are stored by this feature, and raw labels are not sent to the AI.

## 1.42.2

- Confirmed next- and previous-track requests no longer interrupt music with a warning about an unconfirmed action (#360).
- Reduced excess spacing at large window sizes in Mac Companion in Core Activity, Core Attention and Mind Self-awareness (#340).
- Fixed, found testing 1.42.1 live: reloading Sentient made House health report (and send to the phone) "Sentinel With backup … has been unavailable for a while" 0.2 seconds after Sentient's own voice agent was taken down for the reload. An entity Home Assistant has restored as unavailable is no longer called dead while its integration is setting up, unloading or reloading; one whose integration is loaded, or has failed to set up, still is.
- Fixed: "When did the kettle finish?" went to the AI, which said "ten past six" when the kettle had finished at 18:40. "When did/has the … finish/stop/end" is now answered straight from Sentient's appliance record, like "has the kettle finished?".
- The read-back before a voice schedule is saved is said as a person would: "At 07:00 tomorrow, I'll set the heating to 19 degrees and announce it." rather than "'Heating to 19 degrees': at 07:00 on 2026-12-08, set temperature the Heating (temperature: 19.0), and say it out loud." Dates are today, tomorrow or "on Wednesday 9 December"; temperatures, brightness and modes are said in words.

## 1.42.1

- Fixed, found live on 1.42.0: with "Only the tools that fit the request" on, some of Sentient's own voice tools were never offered to the AI because no topic listed them. "Anyone upstairs?" got a guess from the AI with no caveat, and "is the hallway warming up?" got a non-answer. Music by asking, holiday mode, "ready for tonight" and scenes (listed under a misspelt name) had the same gap. Each now has a topic, and a test fails if any future Sentient tool can't be reached.
- Fixed, found live: "Set the heating to 19 tomorrow at 7am" through the Sentient-with-backup agent never asked "Shall I set that up?". The main agent's scheduling tool prepared the read-back inside its own conversation log, which had closed by the time Sentient checked the reply, so the question was dropped and the voice said "I couldn't confirm that an action was completed". The read-back is now also found by the turn's own context, and is never put into a different turn's reply. Nothing is set until the person says yes, as before.
- Ask first for labelled devices now says plainly in Settings that, without "Enforced voice confirmation" (guarded control), it is only an instruction to the AI, which can still skip the question. Live on 1.42.0 the AI did skip it. Behaviour is unchanged.
- Instant answers say when an appliance finished as a person would ("at 17:13 today", "yesterday", "on Friday"), not "Mon 17:13". The health score names a repair as you'd read it ("vacuum needs you to sign in again"), not by its internal key.

## 1.42.0

- New, off by default: **Health score** (Settings → House health). House health shows a score out of 100, and every point taken off names its cause and what fixes it (open it on the House health card). It counts devices offline for over an hour (a day if the device has a battery) 3 each up to 15, low batteries 1 each up to 5, updates waiting over a week 1 each up to 5, open repairs 2 (error 4, critical 8) up to 16, the last automatic backup over 3 days old 8 (over 7 days 15, none 10), and a disk over 85% full 8 (over 95% 15). Processor use over 80% and memory over 90% right now cost up to 5 each and are shown apart as load, so a busy minute isn't mistaken for neglect. House health's ignore list, problems cleared by hand and repairs ignored in Home Assistant cost nothing; anything it can't measure (no System Monitor or Backup sensor, database size) is listed and costs nothing; and the score rounds down, so 100 means nothing at all. Plain rules, no AI calls, nothing stored.

## 1.41.0

- New, off by default: **Anyone upstairs? by voice** (Settings → Quiet & rooms). The voice can answer "anyone upstairs?", "is anyone downstairs?" or "is the house empty?" by rolling the presence, occupancy and motion sensors in your Home Assistant areas up to their floors and the whole house: which rooms, for how long, or how long since the last movement. Floors and their levels come from Home Assistant; "upstairs" means floors above the lowest level, and floor names and aliases work too. A floor stays occupied for a hold time after its last sensor clears (5 minutes by default, 0 to switch it off), so a sensor flicking off and on doesn't make it look empty; a restart never counts as movement, and a last-movement time taken from a sensor's own last change is given as "at least". Outdoor areas never count as the house, sensors that aren't reporting are named, and it says it can't tell when no sensor on a floor is working. The answer always carries the caveat that motion sensors only see movement. Read-only, with no AI calls of its own and nothing stored; not in guest mode. It doesn't yet feed away or arrival logic.

## 1.40.1

- The Mind page's AI meter now shows **who answered in the last 7 days**: voice turns answered by Sentient's own rules (instant and local answers, no AI), by the main voice agent, or by the backup agent; and background jobs sent to the usual AI or to the stronger AI (the optional "smart" AI Task). Counts only, never what was asked; turns are counted only when the Assist pipeline uses the Sentient-with-backup agent, and the nightly self-test isn't counted. This is a measurement, so it's always on: the numbers are there to decide later whether automatic escalation to a stronger model is worth building. Nothing is escalated automatically, and no model is ever polled on a timer.

## 1.40.0

- New, off by default: **Ask first for labelled devices** (Settings → Voice). Put a Home Assistant label on any device's entity (default label name "Sentient: ask first", changeable) and Sentient always asks before changing it, including switching it off: the voice is told to say what it's about to do and wait for a clear yes, guarded control always asks, and what the house does by itself (routines it has taken over, warming the heating) treats it as "ask" whatever the trust level, so nothing happens if nobody answers. The voice only hears names of labelled entities that are exposed to voice assistants and readable by that person. Off, or with no such label, nothing changes. Nothing is stored; the label lives in Home Assistant.

## 1.39.0

- New, off by default: **Is the room warming? by voice** (Settings → Heating). The voice can answer "is the lounge warming up?" from the thermostat's own readings over the last hour in Home Assistant's history: how much it rose, over how long, how old the newest reading is and whether the thermostat reports heating. It says "slow" or "normal" only when the zone has a measured warm-up rate from at least two learned warm-ups and the room started well below its target, as the rate was learned. Otherwise it says there isn't enough comparable history. It says it can't tell when readings are too few, more than 30 minutes old or too coarse to show a change, or the thermostat isn't reporting, and it never gives a cause. Read-only, with no AI calls of its own and nothing stored. Only thermostats exposed to voice assistants and readable by that person; not in guest mode or for private history.

## 1.38.2

- Follow-through now keeps a record of each voice request to a device, linked by the request's context (the job), the device and the step within that job: confirmed, unconfirmed, superseded (by a newer request, or by a later step of the same request, which is then "not separately verified"), when it got there, and whether it then moved again and who moved it (Sentient, a person, a parent context, unknown). Records hold no request words, satellite or user. A late failure updates one record and adds one Timeline entry, which now carries the device and the request's evidence. `sentient_why` returns the recent records for a device ("How do you know?"), only for devices exposed to Assist and readable by that person, never in guest mode. Successes are kept in memory only (the last 30): a restart, "forget recent" or guest mode clears them. Nothing new is said aloud, and the reliability counts are unchanged. Reliability fix: always on.

## 1.38.1

- Watches that act (and confirmed plans) now report one clause per device and claim only what the evidence shows. "I've turned off the hall light" only when the light's change carries Sentient's own request; "The hall light is now off" when it got there with nothing linking it to the request; "was already reporting off" when it already was (no command is sent); "something else changed it too, so I can't tell which request did it" when a person or an automation also changed it; "switched off, but it's on now" when it changed back within the check; "I sent the request, but couldn't confirm…" when it never reported; "is still on" when it reported something else. When a step fails, the rest are reported as not attempted and nothing is replayed. Reliability fix: always on.

## 1.38.0

- Surprise gating ("Skip remarks about what's usual", default watch) now measures whether skipping would be safe. In watch mode it counts, for each change it would have skipped, whether the AI then stayed quiet or spoke; the Mind tab shows the quiet share beside "skipping the usual would save". The once-only suggestion to switch it on now also needs at least 50 such changes with the AI quiet about 95% or more, not only calls saved.
- When it is switched on, one would-skip change in 20 still goes to the AI as a sample. If more than 10% of a fortnight's samples (at least 10) are ones the AI wanted to speak about, it goes back to watch by itself and says why on the Timeline.
- What an automation passes in with `sentient.notice` (decide on) is never gated.

## 1.37.1

- Startup speech check (new tests in `tests/test_startup_speech.py`) found two ways an urgent message was lost, and both are fixed. An urgent `sentient.say` (a doorbell or gate automation, say) that was part way through when settings were saved was dropped as "cancelled"; it is now tried once more. One that arrived while Sentient was starting or reloading failed with "Sentient is not set up"; it is now kept (the newest five) and said in order once Sentient is ready, unless it is more than five minutes old. Ordinary speech behaves as before, and anything cancelled by "forget recent" stays cancelled. Safety alarms that are still active were already said again after a reload; that is now covered by a test. Reliability fix: always on.

## 1.37.0

- Trust can now step back down. When people put back something the house did by itself (lights, switches or heating at "just do it" or "say then do") within two minutes, three times on at least two different days in a fortnight, the self-check suggests one rung more caution on the Mind page: "say what I'm doing first", or "ask first". Nothing changes without a yes, and either answer starts the count afresh. Automations, scripts and Sentient's own changes don't count, nor do attribute updates; only reversals made at the current level count. Covered by the existing self-check suggestions switch.

## 1.36.1

- When three AI requests in a row fail, Sentient now raises a Home Assistant Repair, "Sentient can't reach its AI", under Settings → Repairs. It carries no provider error text, clears itself on the first successful request and when Sentient unloads, and is never raised by the nightly self-test.
- Remarks stay silent during an outage, as before. The changes noticing couldn't put to the AI meanwhile (the last 20) are now summed up in one Timeline line once the AI answers again: how long it was down, how many changes, and the two most unusual. Nothing is replayed. Guests' changes aren't kept, and "forget recent" clears the list.

## 1.36.0

- Instant answers (Settings, off by default) now also answer four everyday household questions straight from the house, with no AI: which bin goes out tomorrow (from the bin calendar), what's on a to-do list (only lists exposed to voice and readable by that person), whether a watched appliance has finished, and what Sentient is keeping an eye on. Each answers only when it knows: several possible lists or appliances, a list or appliance that doesn't exist, no bin calendar, or an appliance never seen running all go to the AI as before. Questions only, never commands; English phrasing for now; not for guests or private rooms.
- The "Answer common questions without the AI" backup uses the same matchers when the voice agent has failed, so the two can't drift apart.

## 1.35.27

- A watch or reminder with a condition ("at 11, if the back door's still open, turn off the hall light and tell me") no longer treats a sensor that is missing, unknown or unavailable as "not met". It does nothing and does not retry, says once that it couldn't check (through the watch's own priority, speaker and quiet-hours rules), and the Timeline records "Couldn't check" instead of "the condition wasn't met". A repeating watch only notes it on the Timeline.
- Hush switched on while an ordinary message was waiting for its speaker now holds that message, exactly as if Hush had been on when it was asked for. Urgent messages, safety alerts and replies still speak.

## 1.35.26

- A camera check of a drawn spot (the drive, the bins, the hutch, or a spot named in a look or a camera watch) never sends the whole picture to the AI any more. If the snapshot or the crop fails, it is tried once more with the same outline; if a masked picture still can't be made, or Home Assistant has no local media folder, Sentient says it couldn't check and logs why. Before, it fell back to the full frame while still labelling the answer as the spot. A drive check that couldn't be made is reported as not checked, never as empty.
- The whole picture is sent only when no spot was asked for. A spot that has been deleted or moved to another camera is reported as couldn't check, and the outline is taken before a sleepy camera is woken, so changing the spot while it wakes can't turn the check into a whole-frame one.
- A spot drawn as a rectangle is masked like a shape: the context margin around it is black, so no real pixels from outside the rectangle reach the AI.
- Each check writes its own cropped picture, so two overlapping checks of the same spot can no longer read each other's image. Cropped pictures older than ten minutes are tidied from the media folder.
- A cached camera answer is tied to the spot's outline: redrawing a spot means the next question looks again instead of reusing an answer about the old outline.
- The drive check counts a partly visible vehicle only when enough of it is visible inside the outline to recognise it and tell its colour.

## 1.35.25

- Sentient no longer switches a heater on by itself after its temperature is changed. Before, any setpoint change made within 90 seconds of any satellite listening (for example a dashboard edit while someone else spoke to a speaker) switched an off heater on, and a start Sentient had already sent could reach a slow heater after a newer "off". Sentient can't know when a heater has acted on a command it has acknowledged, so the automatic start is gone rather than patched: setting a temperature only sets the temperature, and Sentient sends nothing after it. The voice is told that a temperature-only request must leave an off thermostat off: it only switches one to heat when someone explicitly asks to start heating or confirms that's what they want.
- Scheduling a thermostat temperature by voice ("set the lounge to 21 tomorrow at 7") reaches the confirmation question again instead of failing: the alarm tool's range check used the wrong Home Assistant reference.

## 1.35.24

- Fix the Termico, Meteo, Mente and Visione pages and the side panels in the Mac Companion app when its text fix is on (#340). Letter spacing everywhere on the dashboard now uses design pixels, so headers no longer spread out and card titles fit again. SVG text, such as the thermal dial number, chart labels and the knowledge graph, is no longer enlarged, so the dial reading stays inside its arc. Safari, Dia and other browsers look the same as before.

## 1.35.23

- Keep the corrected Mac Companion dashboard font size, but stop letter spacing increasing with the font compensation. Contain long status labels within their pills and let perimeter sensor names wrap in the affected app (#340).

## 1.35.22

- Voice can read events from earlier today or the whole local day, including from a named calendar already shared with and readable by Assist. Ordinary upcoming queries and Briefing still only read their existing windows.
- A parked car no longer holds the driveway watcher open forever. Frigate occupancy changes request a settled check without overriding motion, the cooldown or the daily AI budget. Vehicle and plate last-camera sensors no longer count as faces, and historical sightings are not proof of who is present now.
- Preserve readable dashboard text in embedded WebKit when it divides text size by the stage zoom (#340). Keep the sharper layout and wire rendering from 1.35.21, and leave unaffected browsers alone.

## 1.35.21

- Translate the remaining reported dashboard labels on the Thermal, Weather, Vision and Mind pages, including the Knowledge Graph and voice quality rings. Alarm state wording still comes directly from Home Assistant.
- The dashboard is no longer blurry in Safari and the Home Assistant Mac app (#340). The stage is scaled with CSS `zoom` instead of `transform: scale()`, so WebKit draws it at the real screen size rather than stretching a 1280x768 picture, and the wire lines are drawn at screen resolution too.

## 1.35.20

- A speaker that never answers (live 5 Dec: the upstairs tablet, screen off overnight) is now given up on after the time the line takes to read plus about twelve seconds, at most the old minute, instead of always waiting a full minute. This stops a dead speaker holding the delivery, its Timeline entry and the hold on that speaker; the other speakers were already served in parallel.
- A tool result that carries an error is now always reported to Home Assistant as a failure. Before, an error that also listed options looked like a success, which is how the voice could say "Done." after a failed alarm or reminder.
- `sentient_remind` accepts `text` as another name for `message` (the voice kept sending `text`, which was refused). The alarm tool's "settings aren't supported together" error now names the device and the settings that device takes.

## 1.35.19

- The Marketplace now installs Sentient from the `sentient.zip` attached to each release (`zip_release` and `filename` in `hacs.json`), so GitHub's download count for that file shows as "Downloaded N times". The files installed are the same as before. The count is for the latest release only and includes updates and reinstalls.

## 1.35.18

- Each release now has `sentient.zip` attached (the integration's files at the root, plus `hacs.json`), so GitHub can count downloads. Installs and updates are unchanged: `hacs.json` does not use the zip yet, so the Marketplace still installs from the repository. The Marketplace's download count needs a later release to switch it on (`zip_release` and `filename` in `hacs.json`) once this release is out.

## 1.35.17

- Announcements skip "someone going out" by when the skip door OPENED, never by whether it stands open. The back door is open most of the day, so the old "or while it's still open" rule is gone (the `skip_while_open` setting is removed). The default window is now 90 seconds (it was 30, too short to walk from the back door to the gate; live 5 Dec the gate came 59 s after the back door opened and was announced), and an unchanged old 30-second window is widened to 90 once.
- A shush now silences announcements, not just ordinary remarks: "stop announcing the gate" / "don't announce the doorbell", for the next announcement only (the default) or for a set number of hours, never indefinitely. A shushed announcement says nothing but still runs its "also do" actions (such as showing the camera), and the Timeline notes it. Alarms and safety alerts still always get through. Before, the voice said it had shushed the gate but the announcement ignored it.

## 1.35.16

- Show Home Assistant's translated alarm states, thermostat mode buttons and weather conditions on the Sentient dashboard (#322). The security panel is no longer labelled like a wake-up alarm, and the room humidity label can be translated separately from its value. Service calls and raw device states are unchanged.

## 1.35.15

- Recognise `zgaś` and `zgas` in Polish light-off requests when Home Assistant has already confirmed the light switched off (#314). Unknown, wrong-target and multi-step outcomes still warn instead of claiming success.
- Translate the generic `Alert: <sensor>!` template for written sensor alerts (#322). Phone and speaker language settings stay independent; delivery and alert priority are unchanged.

## 1.35.14

- Recognise more Polish next/previous song phrases in guarded voice control, including the `następna piosenka` and `poprzednia piosenka` examples from #314. The existing player checks and track-change verification still apply.

## 1.35.13

- Keep written Briefing and announcement text attached to its own delivery if announcements with identical spoken text overlap. This leaves the speaker language and delivery rules unchanged.

## 1.35.12

- Fixed the daily Briefing's Timeline entry and phone notification coming out in English in a house set to another language (#322). The Briefing wrote one text for the speaker and reused it everywhere, and that text followed only the voice settings: with "Say built-in sentences in the house's language" off, or the voice set to English, the AI was asked for British English and the Timeline and phones got the same English.
- Spoken and written words now follow their own settings. The speaker still follows the voice (an English voice, or built-in sentences off, still says it in English); the Timeline and phones follow Home Assistant's language whenever "Sentient's own words in the house's language" is on. When the two differ, the one existing AI call writes both versions; no extra AI calls. If the written version is missing or comes back in English anyway, Sentient's own sentences in the house language are used instead, and the "Nothing needs doing" fallback is translated too.
- When the Briefing can't be spoken (nobody to hear it, a speaker that doesn't answer), the held entry and the phone notification carry the written version as well.

## 1.35.11

- Fixed House health alerts for an offline device showing the reason in English. The status ("is offline", including "and N of its devices") and the reason (an integration retrying, failing to start or update, or several devices dropping together) are now translated separately, in both the backend and the dashboard. An unrecognised reason is kept as written and the status is still translated. No extra AI calls.
- Battery forecasts ("about 3 weeks left") now translate the time left as well as the sentence, in every house language. The same sentence was also read as "to the left" in a few languages and is corrected.

## 1.35.10

- Added an off-by-default setting, "Allow running scripts and automations by voice" (Voice settings, under guarded device control). When on, guarded voice control can start a script or automation you have exposed to Assist, but only when the request names it plainly and on its own (for example "run the bedtime script"), and Sentient replies without a second AI call (#309).
- The reply says Home Assistant started it, and only after the script's or automation's own last-triggered time changes. It never claims the run finished or worked. If the start cannot be confirmed, the usual reply path speaks.
- Safeguards: the entity must be exposed, not on the never-touch or read-only lists, and requested alone; a disabled automation is refused; a script that is already running is not given a local reply; mixed or ambiguous requests keep the usual path. Scripts and automations are started without waiting, so long runs are not cancelled.
- "Skip spoken confirmations for verified device commands" also covers these replies. English and Polish phrases only. Needs guarded voice control; the non-guarded Assist path is unchanged.

## 1.35.9

- Guarded voice control can now reply from Home Assistant's confirmed result, without a second AI call, to a plain request to pause, resume or stop the music (for example "pause the music", "resume playback on the kitchen speaker" or "stop the music"), for one named player or for the only player in a state that suits the request. A pause counts as confirmed only when the player reports it is paused, a resume when it reports it is playing, and a stop when it reports it is idle or off. Anything else, including a mismatched or unconfirmed result, keeps the usual reply path and still speaks.
- Guarded control can now pause, resume or stop an exposed player that says it supports it and is in a state that suits the request (a player that is already paused is not asked to pause).
- "Skip spoken confirmations for verified device commands" now also covers these replies. Warnings, errors, questions and unverified results still speak. English and Polish phrases only.
- Scripts and automations are unchanged: guarded control still cannot run them, so they keep the usual reply path (#309).

## 1.35.8

- Guarded voice control can now reply from Home Assistant's confirmed result, without a second AI call, to a plain request to set one light's brightness (for example "set the desk lamp to 40%") or colour (for example "make the desk lamp red"), and to a plain "next song" or "previous track" for one named player, or for the only player that is playing or paused. A player counts as confirmed only when it reports a different track afterwards; a light only when it reports the requested level or colour. Anything else, including a mismatched or unconfirmed result, keeps the usual reply path and still speaks.
- Guarded control can now skip to the next or previous track on an exposed player that says it supports it, and reports the result as confirmed only when the player's own track details change.
- "Skip spoken confirmations for verified device commands" now also covers these brightness, colour and track replies. Warnings, errors, questions and unverified results still speak. Brightness, colour and track commands need guarded voice control. English and Polish phrases only.

## 1.35.7

- Fixed quoted dashboard Stream messages missing existing translations. New Mind observations show in the written house language even when speech uses another language, using the same overnight reflection call.

## 1.35.6

- Added an off-by-default option in Voice → Conversations to skip spoken confirmation on Assist satellites for verified light on/off or switch-off commands in supported English and Polish phrases. Uncertain results, errors, questions and media replies still speak.

## 1.35.5

- Sentient gives a short localised reply when Home Assistant confirms a single light or switch power change before the voice provider fails. It warns when the whole request could not be confirmed and does not repeat it.

## 1.35.4

- Guarded voice control can reply to a simple command to turn one named light on or off, or one named switch off, as soon as Home Assistant reports the requested state. Sentient uses the AI to interpret the request and saves a second AI call for eligible replies. Turning on a switch still asks for confirmation. Brightness, colour, scripts, automation and commands outside the supported English and Polish phrases use the usual reply path.

## 1.35.3

- Move the current Music Assistant queue into a supported, named fixed sync group that includes the source speaker. The queue keeps its place, and a paused move stays quiet.

## 1.35.1

- Guarded voice control checks whether a light reported the requested change after a service error. The reply says what could be confirmed and leaves out technical error messages.

## 1.34.6

- Guarded voice control can list and set effects advertised by an exposed light. Sentient confirms the change when Home Assistant reports the selected effect.

## 1.34.5

- Sentient reports how many steps it could confirm if an ordered voice command is still incomplete after the one retry.
- Voice confirmations no longer count unrelated Home Assistant state changes as evidence that a command worked.

## 1.34.4

- A list of commands in one sentence ("hallway light on, then red, then green, then off") that the AI stops part-way through is now finished. When fewer device calls succeeded than the request has steps, the AI is asked once to carry on with the rest, instead of saying "Done." after two of four. It is asked at most once, only after something already succeeded, and a question, reminder or timed command is never counted as a list. If the second try fails, the reply says how many steps were done.

## 1.34.3

- A command now gets the same repair as a question when Google refuses the conversation with "content parts are required" (an earlier reply with nothing in it). Sentient mends it and asks once more, only when nothing was spoken or done in that attempt, so an action can't be repeated.

## 1.34.2

- Several voice commands in one sentence ("turn the living room light on, then the hallway light on, then blue, then white, then both off") are now done one at a time in the order said, with colour and brightness steps included. Before, the AI could send them all at once, so the lights only reached the last state and colour steps were skipped.
- Standing camera checks and live camera questions now know the household's saved cars when the question names someone or asks about cars, so "Is Jacob's car in the picture?" no longer answers "I don't know what it looks like". Only the named people's cars are sent. The drive's own look still never sees names.
- When only some drive vehicles match a saved car, the answer now says which vehicle it couldn't match, instead of just "the other owner".
- If the AI's spoken reply fails after Home Assistant has already switched a device (a busy service or token limit), Sentient now names what was done instead of saying it can't confirm the action. It still doesn't retry or send it on.

## 1.34.1

- Home Assistant's Sentient Settings and the Sentient page show and accept temperatures in the selected unit. The night-temperature help shows the range in that unit, and switching units preserves the saved temperatures.
- Camera checks show more detail. A request for the current view takes a fresh image, and a request about an earlier sighting describes the saved image for that event when available.
- Battery answers use replacement details recorded in Home Assistant and skip unreliable life estimates. Named diagnostic questions can use current readings and available Recorder history.
- Speaker health checks discard timing from aborted turns and wait for an idle speaker before an optional restart.

## 1.34.0

- New Temperature unit setting (Settings › Animals): follow Home Assistant (the default), Celsius or Fahrenheit. A Fahrenheit house no longer sees Celsius anywhere in Sentient's own settings.
  - The limits you type are shown and typed in the chosen unit: the animals' too cold and too hot limits, the night and comfort temperatures, and holiday frost protection. They are still stored in Celsius, so nothing already saved changes.
  - A rabbit hutch, kennel or coop sensor that reports in Fahrenheit is now compared correctly (a 60° hutch used to count as "too hot" against a Celsius limit of 27), and what is said about the animals uses the chosen unit.
  - Heating works in your thermostats' own unit: the night and comfort temperatures and holiday frost protection are set in Fahrenheit on a Fahrenheit thermostat, the heating schedule accepts 41–82°F rather than only 5–28, the suggested programme starts at about 66–68°F, and the small tolerances (half a degree and so on) follow the unit.
  - The dashboard's thermal page draws its dial on 50–86°F with one-degree steps, the hub card shows the server temperature in its own unit, and spoken answers with no unit given use Home Assistant's.
  - Readings from thermostats and sensors always show in the unit Home Assistant reports them in.

## 1.33.2

- House health no longer keeps warning about a device you have removed. A device that dropped offline several times and was then taken out of Home Assistant (a camera sent back, a plug replaced) used to stay on the list as "dropped offline N times this week" for up to a week, and could not be ignored because it no longer existed. Sentient now forgets its history as soon as the device is gone.

## 1.33.1

- New settings for Telegram questions: When to use Telegram (Always, or Only when away) and Person to follow. With a person chosen, questions come to Telegram only while that person's phone says they are away from home; at home they are asked out loud as before. With nobody chosen, it waits until everyone chosen under Away lights is out. Combine it with Questions sent to Telegram to keep some kinds, such as offers, in the house whatever happens.

## 1.33.0

- Sentient can now ask its questions on Telegram. Turn on Ask questions on Telegram in Settings, choose the Telegram contact (from Home Assistant's Telegram bot) and which kinds of question go there: curiosity, offers, routines it has noticed, ask-first requests, or everything else.
- Yes / No questions arrive with Yes and No buttons. A tap, or a plain "yes" or "no" typed in that chat, is handled exactly as it would be on a speaker or phone, so it never goes through the AI. Open questions, and any reply that isn't a plain yes or no, go to your voice agent with the question attached.
- Only the chosen chat can answer, and only while a question is open (two hours at most). The question's text passes through Telegram, so the setting is off until you choose it. Also speak them asks out loud as well; whichever is answered first counts. If Telegram can't be reached the question is asked as before.
- Sentient's `sentient_spoke` event still fires for a question sent to Telegram, with `question: true` and `telegram: true`.

## 1.32.12

- The dashboard now looks and works much more like the Sentient command centre. The side panels show the house at a glance: what needs attention, who is around, the weather, the energy and system vitals, and the next collections. Music takes over the stream tile with track, progress and playback buttons.
- New Climate, Weather, Mind and Cameras pages. Climate has a temperature dial with set-point buttons and a room grid. Weather has a sky scene, a 24-hour chart, a 7-day outlook, sunrise and sunset, and an optional rain radar (it only loads after you tap Show rain radar). Mind shows what Sentient is thinking and learning, and Cameras shows people, incidents and visits.
- Tap to talk now runs your own script, button, automation or scene when you choose one in Settings → System → This page; otherwise it falls back to Assist.
- Editing tiles, light groups and device groups moved off the dashboard to Settings → System → This page → Dashboard layout.

## 1.32.11

- Play clip now works on iPhones: the notification links to the HLS playlist Frigate serves for iOS, and Android keeps the MP4 link.
- Dashboard tiles can now be renamed, reordered, hidden or added, including tiles that follow a room or a chosen set of devices. The Kitchen tile can follow a differently named room. Up to nine tiles fit around the orb. Edit them from the new button in the dock, or set `tiles:` in the card YAML.

## 1.32.10

- Clip watching checks that a recording matches the person detection.

## 1.32.9

- The evening look-ahead skips AI work during quiet hours.

## 1.32.8

- House health detects unavailable entry contacts sooner.

## 1.32.7

- Incident stages use evidence from the relevant incident.

## 1.32.6

- Speaker-aware memories stay separate during recall.

## 1.32.5

- The AI meter shows how many requests have unknown costs.

## 1.32.4

- Voice replies send less repeated guidance to the AI.

## 1.32.3

- Current lists and repeating reminders work more reliably.
