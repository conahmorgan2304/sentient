# Optional household intelligence work

Base revision: `b12415446f62111a172fdc8fd7b2db9c08aa8daa` (1.99.1).

| Order | Feature | Implementation and acceptance |
| --- | --- | --- |
| 1 | Evidence-led investigation | [x] Local, bounded question plans; source coverage; competing explanations; cold rooms, unusual electricity use, availability and contact counts; authorisation and no-action Assist tests. Draft #499. |
| 2 | Voice improvement | [x] Optional local cases from reliability and self-test findings; reviewed fixed expectations and before/after replay; Mind scores and unknowns; no model-authored changes. Draft #500. |
| 3 | Hybrid AI routing | [x] Configured HA AI Task candidate for generic Finnish, French, German and Spanish prepared speech, reference comparison before opt-in routing, and per-job calls, latency, verification, zero-tool scope and cost coverage. Other job families stay on their existing routes. |
| 4 | Predictive digital twin | [ ] Read-only thermal and electricity scenarios from existing models and sensor coverage; schedule and goal preflight; existing House or Mind entry point and tablet regression tests. |
| 5 | Background investigations | [ ] Existing Tasks inbox, persistent checkpoints, deadlines, cancel/resume, fresh permissions and evidence, once-only completion and no autonomous actions. |

Stage checks use synthetic HA fixtures and the same checked-in replay days on both revisions. Live HA, physical devices, paid model calls and installation are outside this work.

Stage 1 was pushed as `codex/evidence-led-investigation` (1.100.0). Focused Python rerun passed 72 tests, the integration page fixture generated successfully and frontend lint passed. The broader browser run and recorded-day comparisons are tracked separately.

## The Living House (2.0)

| Feature | Acceptance |
| --- | --- |
| A. Spatial intelligence | [ ] Anonymous room-level fusion from configured sensors and room/floor geometry. Report age, coverage and confidence, including unknown. Optional lens on the existing 3D house, preserving its layout and camera lifecycle. |
| B. Local visual states | [ ] Ingest configured Frigate classification results. Optional mapping to named crops, freshness, confidence, unknown, day/night calibration and reviewed corrections. No local training or footage upload. |
| C. Searchable visual evidence | [ ] Supported local Frigate metadata or search with non-identifying scene and object scope, exact retained event references, coverage and verification. Separate authorised playback request acceptance from proof of playback. |
| D. Native local language | [ ] Typed deterministic HA intents for comparisons, counts, date ranges, exact entity or room resolution, evidence, bounded follow-ups and multilingual or ambiguous phrasing checks. |
| E. Forecasts and outcomes | [ ] Extend the simulation with uncertainty, alternatives and logged observed prediction outcomes. |

Wi-Fi sensing, firmware changes and hardware work are deferred. Any future dedicated ESP32 test requires separate approval. The existing Waveshare speakers are outside that test.
