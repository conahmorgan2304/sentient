# Optional household intelligence work

The stack was reconciled with published 1.100.0 at `918a4e97b6cf12575678240f77e85556111b1313`. This includes the restart announcement fix, the Home Assistant 2026.12 voice log and People profiles with owner-only private notes.

| Order | Feature | Implementation and acceptance |
| --- | --- | --- |
| 1 | Evidence-led investigation | [x] Local, bounded question plans; source coverage; competing explanations; cold rooms, unusual electricity use, availability and contact counts; authorisation and no-action Assist tests. Draft #499. |
| 2 | Voice improvement | [x] Optional local cases from reliability and self-test findings; reviewed fixed expectations and before/after replay; Mind scores and unknowns; no model-authored changes. Draft #500. |
| 3 | Hybrid AI routing | [x] Configured HA AI Task candidate for generic Finnish, French, German and Spanish prepared speech, reference comparison before opt-in routing, and per-job calls, latency, verification, zero-tool scope and cost coverage. Other job families stay on their existing routes. Draft #501. |
| 4 | Predictive digital twin | [x] Read-only thermal and electricity scenarios from existing models and sensor coverage; schedule and heating-goal preflight on Mind. Tablet regression results tracked separately. Draft #502. |
| 5 | Background investigations | [x] Existing Tasks inbox, persistent checkpoints, deadlines, cancel/resume, fresh permissions and evidence, once-only completion and no autonomous actions. Draft #503. |

Stage checks use synthetic HA fixtures and the same checked-in replay days on both revisions. Live HA, physical devices, paid model calls and installation are outside this work.

The review order is [#499](https://github.com/conahmorgan2304/sentient/pull/499) through [#506](https://github.com/conahmorgan2304/sentient/pull/506), then Local household questions. Versions run from 1.100.1 through 1.100.8, followed by 2.0.0. Each feature is optional and defaults off. Check each PR's Validate run, exact base and head, and fixture replay before merging.

## The Living House (2.0)

| Feature | Acceptance |
| --- | --- |
| A. Spatial intelligence | [x] Anonymous room-level fusion from configured sensors and room/floor geometry. Source age, coverage and confidence in focused room details, with unknown when the current evidence is insufficient. Draft #504. |
| B. Local visual states | [x] Ingest configured Frigate classification sensors. Optional reference mapping to named crops, freshness, confidence, unknown, per-light thresholds and local corrections scoped to the exact mapping. No training or footage upload. Draft #505. |
| C. Searchable visual evidence | [x] Frigate's local semantic search and detector fallback for fixed, non-identifying object classes and visible configured zones with case-insensitive scoping. Matches carry an event ID and timestamp. Confirmed playback checks the exact retained event again and reports acceptance separately from a browser playing it. The existing playback path needs an unambiguous Frigate server. Draft #506. |
| D. Native local language | [x] Typed English and French Home Assistant sentence patterns for contact totals, time ranges and room temperature comparisons. Existing Recorder and Assist permissions, exact target matching, and follow-ups limited by the original owner, target and time. Synthetic tests cover both opening and closing comparisons, assumed temperatures, ambiguity, negation, guest mode and private rooms. |
| E. Forecasts and outcomes | [x] Extend the simulation with uncertainty, alternatives and logged baseline forecast observations. |

Wi-Fi sensing, firmware changes and hardware work are deferred. Any future dedicated ESP32 test requires separate approval. The existing Waveshare speakers are outside that test.

The scenario stage uses the Mind tab's existing house model card. It compares configured thermostats and learned rooms, with a user-selected heat-loss assumption for an open window. Device comparisons use recorded running-power estimates and report possible meter overlap. Heating goals are checked against predicted thermostat temperatures. A saved baseline can be checked against a retained room reading near its target time. No scenario executes the proposed schedule. The staged change leaves the tablet and 3D camera code untouched.

## Evidence boundaries

- Investigations report which sources were available, incomplete or stale. Missing contact records yield an unknown count. Camera results establish only what retained detectors reported. The original People and private-notes permissions apply independently of these features.
- Voice replay compares frozen, synthetic cases and separates false positives and false negatives. It can show that a change corrected a known test case. Real household improvement and unknown failure rates need independent observation.
- Hybrid routing verifies the public prepared-speech job against local references. It reports observed attempts and latency, reference matches and an empty tool scope. Provider billing and token counts are unknown. Existing conversation routes and other jobs retain their current provider selection.
- The thermal simulation records empirical three-hour error and checks configured goals across the modelled overlap. Delay scenarios pause active heating before following the existing schedule at its original times. A baseline observation can measure the difference later. Appliance comparisons use estimated running power and expose potential shared meter coverage.
- The Tasks inbox owns investigation state and completion. Electricity jobs wait for the chosen number of whole Recorder hours. Their receipts show the actual window and preserve it across midnight, restart and one incomplete-data retry. Its receipts contain only bounded conclusions and uncertainty for the initiating authorised account.
- Anonymous room evidence comes from existing configured sensors. Correlated reports from one device are counted once. A previous motion report cannot establish a person count or an empty room.

## Verification boundaries

Run the checked-in household replay fixtures on both exact revisions. The default-off check compares announcement behaviour, silence, AI requests and device actions. The opt-in features are exercised through synthetic Assist turns, the existing websocket APIs and browser fixtures. The mock Frigate and AI Task cases require neither a live model nor a real camera. Physical-tablet playback and camera lifecycle, actual provider charges and performance, NUC and on-device speech accuracy, and measured prediction accuracy in a home remain unverified.
