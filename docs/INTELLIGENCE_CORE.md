# Living Intelligence Core — development direction

This is a development plan, not a statement that every feature has shipped. Start with the existing Home Assistant integration, keep one shared brain, and extend the proven execution paths. The goal is to make an observable improvement in the house: accurate answers faster, useful local reasoning, fewer cloud requests, and reliable decisions that can be explained and corrected.

## Build on what is already working

Sentient already has native instant answers and recorded household facts, case memory, ongoing watches, a cognitive incident coordinator, a story of the day, a 3D house with historical views, learned thermal scenarios, automation rehearsal, self-repair, a reliability log, self-tests and a learn-only background AI comparison. Do not introduce another competing database or assistant. Unify the existing paths and measure them.

## The intelligence loop

1. **Observe:** collect scoped, time-stamped state transitions, availability, camera events, requests, tool outcomes and feedback from the existing recorders. Retain only the data needed under the existing privacy and retention policies.
2. **Understand:** resolve requests to actual entities and capabilities; retrieve only the relevant evidence. Distinguish observed readings, recorded actions, attributed causes, inferred links, and unknowns. Never turn a camera detection into a verified identity or a contact state into proof of a locked door.
3. **Predict:** make a bounded forecast with a time horizon, supporting observations, uncertainty, and a baseline. Compare its forecast with the later real outcome, including misses and false warnings. No forecast is a live measurement.
4. **Rehearse:** test proposed schedules, routines and repairs against recorded history without dispatching services. Missing history stays unknown. Test counterfactual questions separately from incident playback; a simulation is not a record of something that happened.
5. **Act:** only use verified, exposed capabilities through established permissions and confirmations. Review administrative changes, keep a rollback copy, and never grant authority from voice identity or a model's confidence.
6. **Verify:** read back outcomes and monitor their effects before claiming success. If the evidence cannot settle the outcome, say so.
7. **Learn:** a correction, missed forecast or recurring failure should make a future check better. Keep evaluation independent of the candidate output. Promote narrowly scoped changes only when tested; demote or reverse them when evidence worsens.

## Priorities and acceptance gates

| Area | Next meaningful improvement | Measure before adoption |
| --- | --- | --- |
| Local answers | Broaden exact native evidence-based question handling, with explicit ambiguity and privacy checks | Correct answer vs real evidence; no device writes for informational questions; local-answer share; response latency; unchanged unrelated queries |
| Local background AI | Prepare investigations, fault drafts and briefings using the administrator's chosen local AI Task; allow genuinely slow background work with resource safeguards | Valid answers and independently checked facts by job family; rejection/fallback rate; actual cloud calls avoided (not simply trial counts); voice latency and camera headroom |
| Security | Correlated evidence view with incident playback, recorded decisions, source gaps and clear distinctions between nearby events and evidence of the incident | Reconstructed event order, privacy and retained media access, no new missed alerts, no invented attribution |
| Timeline | An accessible timeline of observed actions, evidence, decision and outcome, with bounded historical queries | Correct ordering, retention limits, explicit missing data, fast rendering on wall tablets |
| Digital twin | Irregular outlines, editable garden levels, useful objects and clearer editing controls; later connect room/device dependencies to evidence replay | Old saved layouts round-trip unchanged; touch editing, undo, rendering performance and valid geometry |
| Scenario lab | Wider trustworthy historical rehearsal and forecast comparison; show supported, opposed and unknown outcomes | No extrapolation of present state into the past; no live services; reproduce missed triggers and conflicts |
| Learning and repair | Link recurring reliability problems to evidence, validated repair drafts and regression tests | A fix must change the future result; rejected suggestions never execute; reversible changes; rate of recurring failures |

## Release discipline

Implement in small coherent releases. Use native rules for direct facts and urgent checks. Local AI and cloud AI are both tools, not sources of truth; reuse evidence rather than making a new model call when a record already answers the question. Local background work must yield to speech and camera recording, with provider and latency measurements rather than blanket timing assumptions. A background comparison is not production serving or a saving. Track actual avoided cloud requests and estimated cost separately from billed usage.

Use the existing Sentient panel and 3D design language. Every new optional feature has an enforceable Settings control and documented retention. All evidence displays must respect private rooms, Guest mode, administrator-only data and the original evidence permissions. Do not add extra sensing or identity inference by default. Avoid continuous polling or parallel expensive model requests.

Follow CLAUDE.md: regression tests, browser page checks, translated strings and release notes, recorded scenario replay against the prior version. A candidate that passes development tests still needs measurement on representative Home Assistant installations before its broader deployment is claimed successful.

## Further work after the first validated releases

- **Anticipation:** expand predictions from heating and battery wear to appliance completion and recurring maintenance. Use the actual device's observed activity, record an explicit forecast window, check later readings, and present a suggestion rather than a guaranteed event. Prefer existing watches and the house model.
- **Investigations that survive a conversation:** build on the existing Tasks and evidence tools so a difficult read-only question can be suspended, resumed, and completed with citations to retained house records. The voice should acknowledge an ongoing investigation instead of waiting indefinitely. Never make a fresh AI call for an already verified unchanged answer.
- **Capability and dependency map:** link exposed entities, scripts, integrations, automations and settings to their actual dependencies. Track changes and missing capabilities, and check the affected consumers before proposing a repair. Unknown dynamic references must be identified as unknown.
- **Adaptive local vision usage:** use existing Frigate metadata, exact review summaries, bounded matching and configured zones before any cloud vision request. Measure repeated analyses, safely reusable results, and genuine visual questions the local records cannot answer. Do not reuse evidence from the wrong camera, time, subject or region. Do not treat a lack of detections as proof that nobody or nothing was there.
- **Spatial model:** extend current connected room parts and multi-level garden editing towards fully validated polygon rooms, independently editable boundary paths, height transitions and reusable objects. Preserve room mapping, walls, openings, camera sightlines and all saved layouts before adopting a new geometry representation.

## Progress through the next release

The first two releases established the local facts, evidence review, durable historical device investigations, automation dependency previews and measured baseline-temperature follow-up. The 2.17.0 candidate adds validated garden corner/level editing, native named-room humidity and combined readings, appliance forecast coverage, actual AI-provider replacement accounting and camera-source-bound snapshot/clip evidence. These are incremental improvements to the existing paths, not a second brain.

A count of actual provider replacements is not a measured monetary saving. Appliance outcomes with interrupted or missing evidence are not counted as verified success. Complete arbitrary indoor polygon walls and independent geometry for openings require a coordinated later migration. Continue building a read-only capability map, broader data-backed forecast checks and verified routine/repair rehearsals; use local models only for job families where measured evidence supports their use.

The 2.18.0 candidate adds an on-demand Setup Doctor capability inspection for an exact entity (not a complete dependency graph), read-only repair lab results tied to existing independently graded self-tests, evidence-check readiness reasons for local AI trial job families, seven-day battery forecasting with measured outcomes, and validated indoor room-section splitting. These features extend existing controls, preserve private evidence and avoid additional AI calls or live actions. Local background trials still do not serve their candidate output, and a repair observation does not imply that a change was executed. Battery planning needs fresh daily evidence before a prediction can be made.

The 2.19.0 candidate adds native thermostat target answers, conservative independent checks for learning-only memory-tidy proposals, direct retained-source navigation from private device investigation receipts and precise garden-level placement with additional decorative objects. It does not change the active voice provider, promote local trial responses or execute device changes. Use verified readings only and label missing evidence; keep exact event links private and tied to their original retained records.

The 2.20.0 candidate adds informational offline readiness for actual configured voice routes, measured connection recurrence from confirmed outages/recoveries, narrowly compatible full clip reuse for exact neutral questions and validated real wall-segment opening placement. Offline readiness describes configuration candidates, never verified audible offline operation; forecasts do not imply current faults, and reused evidence is not a measured monetary saving. All use existing controls without additional AI calls or automatic device actions.

The 2.21.0 candidate adds verified short trace metadata around approved automation changes, exact current appliance power answers, precise clear garden-step placement and matching completed Frigate summary reuse for eligible background alert enrichment. No new model requests or change to initial alerts; retained traces and summaries remain limited observations, not proof of device success, complete video coverage or causation.

The 2.22.0 candidate extends local exact automation diagnosis and named-room CO2/fine-particle readings, alongside eight lightweight indoor/outdoor decorations. Retained traces and sensor readings are scoped evidence, not proof of historical configuration, device success or air safety. Existing admin/privacy controls are enforced; no extra model requests or actions.

The 2.23.0 candidate fixes source attribution for appliance duration learning, stale Frigate review proof after revised detection membership, foreground protection for real non-satellite conversations and actual backup AI Task dispatch accounting. These are reliability improvements on established paths, not new sensing or AI jobs. Existing acknowledgements, alert delivery and model fallbacks remain; uncertain observations are not counted as verified evidence or billable savings.

The 2.24.0 candidate tightens source and battery replacement-cycle attribution, provides precise validated decorative placement and compacts session context without dropping fields or instructions. No new polling, model calls, device actions or settings. Measured representation size is not billing.

Reflexes were removed in 2.47.3: they only learnt switch-off requests that local commands already handle, and never learnt one in the house.

The 2.25.0 candidate provides anonymous Reflexes eligibility evidence, exact recorded motion sensor queries and corrected hidden-fittings preservation during garden outline edits. Reflexes remains learn-only; a recorded sensor transition is not an occupancy or identity inference. These additions make existing learning and spatial evidence more trustworthy without new model requests or actions.

The 2.26.0 candidate compares original and proposed automation rules against one bounded read-only history sample, answers actual thermostat activity locally, counts only dispatched optional background trials and supports validated joining of aligned rectangular room sections. Existing confirmation, privacy, foreground and resource gates remain. No rehearsal or trial executes a device action or promotes a candidate answer; reported HVAC action is not proof of physical heat.

The 2.27.0 candidate binds delayed visitor evidence to its original retained record, refreshes Timeline corrections without duplicate alert effects, and preserves actual AI provider provenance in exact cached answers. Garden dimension changes preserve physical fitting positions. Repair observation requires same-source retained coverage and a fresh endpoint before learning a success; unverified evidence is neutral. These correct existing evidence and editing paths without new model calls, permissions, live setting changes or automatic device actions.

The 2.28.0 candidate provides measured inset garden levels and separately finished patios, uses the same strict authorised recent ambient source for exact current temperature questions, and refreshes only transient household load from registered monitor reports. The observed high-load thresholds and full health-check/repair behaviour remain. Unavailable/stale readings are explicitly unknown; no extra AI request, new polling or device action.

The 2.29.0 candidate adds validated decorative fence previews along cardinal raised garden ledges, ordinary scalar briefing comparisons in the existing optional local AI learning trial, and separates grouped camera review summaries from exact media evidence. Scalar format checks are not factual proof or production readiness. No new paid primary request, live device action, permission or automatic promotion.

The 2.30.0 candidate records a durable date-only scheduled reflection attempt before dispatch, with a bounded explicitly enabled quiet-window catch-up and unchanged manual path. Automatic integration reload readiness uses newly verified recovery evidence separately from historical counts, while uncertain observations stay neutral. Voice-related controls follow existing parent feature visibility, and six static decorative models extend the catalogue. No new setting, forced action, permission or duplicate scheduled request.

The 2.31.0 candidate extends decorative fence previews to exact diagonal raised edges and aligns visual replay with the drawn footprint. Native appliance responses use recent authorised evidence distinct from recorded completion. Visual camera evidence requires a short-lived source-bound search proof before confirmation, without asserting client playback. No new permission, device action, physical safety claim or AI request.

The 2.32.0 candidate protects real wall openings during new joined-room placement, adds real related-word tagging to optional local learn-only comparisons and rejects obsolete source tags. Quiet-time motion adaptation learns from comparable retained observed opportunities rather than missing history. Historical authority cannot substitute for newly verified evidence; explicit owner settings and existing rules remain. No new permission, forced action, polling or paid primary request.

The 2.33.0 candidate provides exact measured previews for new joined rectangular room sections, separates reported contact and bolt states in local door queries, and binds remote camera history results to the source actually queried. Missing or changed evidence stays unknown rather than creating a false security claim. Existing saved layouts and controls remain, no new permission, polling, AI request or device action.
