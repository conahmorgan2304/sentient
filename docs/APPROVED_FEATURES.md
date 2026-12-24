# Optional household intelligence work

The stack was reconciled with published 1.100.0 at `918a4e97b6cf12575678240f77e85556111b1313`. This includes the restart announcement fix, the Home Assistant 2026.12 voice log and People profiles with owner-only private notes.

| Order | Feature | Implementation and acceptance |
| --- | --- | --- |
| 1 | Evidence-led investigation | [x] Bounded local plans for cold rooms, unusual electricity use, availability and contact counts. Source coverage, competing explanations and permission checks are exercised through Assist without device actions. #499. |
| 2 | Voice improvement | [x] Optional local cases from reliability and self-test findings. Mind shows reviewed outcomes and unknowns from before-and-after replay. Prompt, code and permission changes require human review. #500. |
| 3 | Hybrid AI routing | [x] Configured Home Assistant AI Task for generic prepared speech in Finnish, French, German and Spanish. Replay compares fixed references before opt-in routing. Each job records attempts, latency and verification. #501. |
| 4 | Predictive digital twin | [x] Read-only thermal and electricity scenarios from existing models and sensor coverage. Mind compares configured schedules against heating goals. #502. |
| 5 | Background investigations | [x] The existing Tasks inbox keeps private results, checkpoints and deadlines. Tests cover permission rechecks, cancellation, resumption, incomplete evidence and once-only completion. #503. |

Stage checks use synthetic HA fixtures and the same checked-in replay days on both revisions. Live HA, physical devices, paid model calls and installation are outside this work.

The review order is [#499](https://github.com/conahmorgan2304/sentient/pull/499) through [#506](https://github.com/conahmorgan2304/sentient/pull/506), then [#510](https://github.com/conahmorgan2304/sentient/pull/510). Versions run from 1.100.1 through 1.100.8, followed by 2.0.0. Each feature is optional and defaults off. Each PR records its Validate runs, and review checks the exact base, head and fixture replay.

## The Living House (2.0)

| Feature | Acceptance |
| --- | --- |
| A. Spatial intelligence | [x] Anonymous room-level fusion from configured sensors and room and floor geometry. Focused room details show source age, coverage, confidence and unknown. #504. |
| B. Local visual states | [x] Configured Frigate classification sensors supply freshness, confidence and unknown. Existing named crops can be saved as references. Day and night thresholds and local corrections are scoped to the exact mapping. #505. |
| C. Searchable visual evidence | [x] Frigate's local description search and detector fallback cover fixed, non-identifying object classes and visible configured zones. Matches carry the retained event ID and timestamp. Confirmed playback rechecks the exact event. The browser reports acceptance and actual playback separately. #506. |
| D. Native local language | [x] Typed English and French Assist sentences for contact totals, date ranges and room temperature comparisons. Follow-ups preserve the original authorised session, target and expiry. Tests cover both opening and closing comparisons, assumed temperatures, ambiguity, negation, guest mode and private rooms. #510. |
| E. Forecasts and outcomes | [x] Extend the simulation with uncertainty, alternatives and logged baseline forecast observations. |

Wi-Fi sensing, firmware changes and hardware work are deferred. Any future dedicated ESP32 test requires separate approval. The existing Waveshare speakers are outside that test.

The scenario stage uses the Mind tab's existing house model card. It compares configured thermostats and learned rooms, with a user-selected heat-loss assumption for an open window. Device comparisons use recorded running-power estimates and report possible meter overlap. Heating goals are checked against predicted thermostat temperatures. A saved baseline can be checked against a retained room reading near its target time. No scenario executes the proposed schedule. The staged change leaves the tablet and 3D camera code untouched.

## Evidence boundaries

- Investigations report which sources were available, incomplete or stale. Missing contact records yield an unknown count. Camera results establish only what retained detectors reported. The original People and private-notes permissions apply independently of these features.
- Voice replay compares frozen, synthetic cases and separates false positives and false negatives. It can show that a change corrected a known test case. Real household improvement and unknown failure rates need independent observation.
- Hybrid routing verifies the generic prepared-speech job against local references. An opted-in candidate gets one AI Task attempt with an empty tool scope. Plain speech remains available if that attempt fails. Provider billing, token counts and comparative performance in a home are unknown. Verified candidate routing for ordinary conversation, tool-enabled jobs and other locales remains open. These jobs use the existing provider routes.
- The thermal simulation records empirical three-hour error and checks configured goals across the modelled overlap. Delay scenarios pause active heating before following the existing schedule at its original times. A baseline observation can measure the difference later. Appliance comparisons use estimated running power and expose potential shared meter coverage.
- The Tasks inbox owns investigation state and completion. Electricity jobs wait for the chosen number of whole Recorder hours. Their receipts show the actual window and preserve it across midnight, restart and one incomplete-data retry. Its receipts contain only bounded conclusions and uncertainty for the initiating authorised account.
- Anonymous room evidence comes from existing configured sensors. Correlated reports from one device are counted once. A previous motion report cannot establish a person count or an empty room.
- A saved Frigate crop mapping is a reference for the reviewer. Sentient has no verification of the classifier's actual input. Retained search reports exact event metadata and upstream coverage. Confirmed tablet playback requires one configured Frigate server.

## Verification boundaries

Run the checked-in household replay fixtures on both exact revisions. The default-off check compares announcement behaviour, silence, AI requests and device actions. The opt-in features are exercised through synthetic Assist turns, the existing websocket APIs and browser fixtures. The mock Frigate and AI Task cases require neither a live model nor a real camera. Physical-tablet playback and camera lifecycle, actual provider charges and performance, NUC and on-device speech accuracy, and measured prediction accuracy in a home remain unverified.
