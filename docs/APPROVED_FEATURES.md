# Optional household intelligence work

Base revision: `b12415446f62111a172fdc8fd7b2db9c08aa8daa` (1.99.1).

| Order | Feature | Implementation and acceptance |
| --- | --- | --- |
| 1 | Evidence-led investigation | [x] Local, bounded question plans; source coverage; competing explanations; cold rooms, unusual electricity use, availability and contact counts; authorisation and no-action Assist tests. Draft #499. |
| 2 | Voice improvement | [x] Optional local cases from reliability and self-test findings; reviewed fixed expectations and before/after replay; Mind scores and unknowns; no model-authored changes. Draft #500. |
| 3 | Hybrid AI routing | [x] Configured HA AI Task candidate for generic Finnish, French, German and Spanish prepared speech, reference comparison before opt-in routing, and per-job calls, latency, verification, zero-tool scope and cost coverage. Other job families stay on their existing routes. Draft #501. |
| 4 | Predictive digital twin | [x] Read-only thermal and electricity scenarios from existing models and sensor coverage; schedule and heating-goal preflight on Mind. Tablet regression results tracked separately. Draft #502. |
| 5 | Background investigations | [x] Existing Tasks inbox, persistent checkpoints, deadlines, cancel/resume, fresh permissions and evidence, once-only completion and no autonomous actions. Draft #503. |

Stage checks use synthetic HA fixtures and the same checked-in replay days on both revisions. Live HA, physical devices, paid model calls and installation are outside this work.

Stage 1 was pushed as `codex/evidence-led-investigation` (1.100.0). Focused Python rerun passed 72 tests, the integration page fixture generated successfully and frontend lint passed. The broader browser run and recorded-day comparisons are tracked separately.

## The Living House (2.0)

| Feature | Acceptance |
| --- | --- |
| A. Spatial intelligence | [x] Anonymous room-level fusion from configured sensors and room/floor geometry. Source age, coverage and confidence in focused room details, with unknown when the current evidence is insufficient. Draft #504. |
| B. Local visual states | [x] Ingest configured Frigate classification sensors. Optional mapping to named crops, freshness, confidence, unknown, per-light thresholds and local reviewed corrections. No training or footage upload. Draft #505. |
| C. Searchable visual evidence | [x] Supported local Frigate search and retained detector metadata for fixed, non-identifying object classes. Exact event references and fresh clip checks. Confirmed browser or tablet playback with separate acceptance and playing status. |
| D. Native local language | [ ] Typed deterministic HA intents for comparisons, counts, date ranges, exact entity or room resolution, evidence, bounded follow-ups and multilingual or ambiguous phrasing checks. |
| E. Forecasts and outcomes | [x] Extend the simulation with uncertainty, alternatives and logged baseline forecast observations. |

Wi-Fi sensing, firmware changes and hardware work are deferred. Any future dedicated ESP32 test requires separate approval. The existing Waveshare speakers are outside that test.

The scenario stage uses the Mind tab's existing house model card. It compares configured thermostats and learned rooms, with a user-selected heat-loss assumption for an open window. Device comparisons use recorded running-power estimates and report possible meter overlap. Heating goals are checked against predicted thermostat temperatures. A saved baseline can be checked against a retained room reading near its target time. No scenario executes the proposed schedule. The staged change leaves the tablet and 3D camera code untouched.
