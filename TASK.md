# VayuMitra - Development Tracker and Handoff

Read this tracker and [PROJECT_PLAN.md](PROJECT_PLAN.md) at the start of a new session; inspect the repository and git status before making changes. Update this file as milestones are implemented, verified or deployed.

**Product scope:** VayuMitra is an offline-first farm water intelligence system. The digital twin supports single-zone, dual-depth soil monitoring, predictive irrigation, measured rainfall, leak-aware scheduling and connectivity-adaptive communication.

## Hardware selection and prototype scope

The Arduino UNO Q is the shared prototype platform for testing all scenarios. Select production hardware per farm based on required functionality, network availability, farmer access to a phone and processing needs. A standalone microcontroller may suffice without a phone or network. A modem can support basic phones where service exists. A microcomputer may be appropriate for a commercial dashboard, advanced prediction or imaging.

## Current milestone

**Next: Stage 10 — connectivity, SMS/call alerts and local feedback.** Stage 9 flow monitoring, anomaly detection and water accounting are implemented and verified on the UNO Q in simulation. Physical control, visual crop analysis, communications and hardware validation remain pending.

- The current prototype runs on the UNO Q. The Windows Git repository is the source of truth. Develop with simulation first and integrate physical hardware in Stage 12.
- Retain tomato/loam and Wadule, Maharashtra as illustrative defaults pending confirmation; one zone only. Keep both weather providers and existing data/cache semantics.
- BME280 (temp/humidity/pressure), two moisture probes at shallow/deep soil depths, raindrop-triggered ultrasonic bottle rain gauge (5–10 min measurements, relay-switched), solar cell for relative sunlight intensity, webcam, SIM800L, flow sensor, pump, two relay channels, OLED, buzzer, breadboard/wires. No tank-level use of ultrasonic sensor, solar power or wind sensor.
- Support local web dashboard on LAN or UNO Q Wi-Fi AP, STM32-controlled GSM SMS/calls/DTMF and optional GPRS, and completely offline local intelligence/OLED/buzzer. Low-connectivity profile defaults to automatic with latched manual override; commercial profile uses dashboard-selected manual or automatic mode. Safety interlocks always apply. Plan several crop images daily for stage, visual stress and periodic monitoring, initially three configurable daylight capture times.
- Do not automate physical pump operation before verifying fail-safe behavior. Preserve historical data, mock mode and board deployment workflow.

## Reusable completed foundations

| Stage | Existing result | Status |
|---|---|---|
| 0 | App Lab scaffold, Bridge ping and heartbeat, dim double-beating LED heart, ADB deployment | Verified on board |
| 1 | React/Vite frontend, FastAPI/Uvicorn backend, App Lab configuration | Verified |
| 2 | Board-hosted UI/API, phone access over local Wi-Fi | Verified |
| 3 | SQLite, plot settings, seeded mock observations, persisted histories | Verified; extended in Stage 6 |
| 4 | Google Weather and Open-Meteo, cache and source status | Both providers live verified; offline ET fallback still pending |
| 5 | Tomato water-balance twin, Hargreaves ET, risk/sensitivity runs | Verified; extended with layer-aware correction and ET in Stage 7 |

### Existing deployment verification

- Current board hostname `Pandu`, USB ADB serial `2325268033`, app ID `user:vayumitra`, board path `/home/arduino/ArduinoApps/vayumitra`. Latest observed Wi-Fi address http://10.124.161.87:8000 (may change). On 2026-12-23, 27 hash-verified files were deployed and live raw pin telemetry, Bridge, dashboard and simulator flow stream passed verification. Previous board `tommy` had serial `3423477701`. Arduino Zephyr 1.1.0, RouterBridge 0.4.4 and LED Matrix 0.1.3 observed on Pandu.
- Stage 3 verified seeded seven-observation samples, data persistence and configuration on board. Old schema includes legacy soil-temperature and rainfall fields; keep history, migrate instead of deleting.
- Stage 4 verified 72-hour live forecasts for Wadule (18.9376, 74.3871) from both providers, separate SQLite caches and Google hourly expiry; provider valid times may differ by 30 minutes in India. API key remains ignored/local, not exposed to frontend.
- Stage 5 passed five automated hand-case, mass-balance, ET units, rainfall alignment and dual-provider comparison tests. Deployed 18 files, schema 3 retained 1,098 sensor samples, two comparable 69-hour model runs and approximately 9.14/9.12 mm crop ET. At that milestone the engine used averaged mock soil observations and forecast-only ET.
- Stage 6 deployed 18 hash-verified files on 2026-12-22. Board API ready, Bridge connected, SQLite schema 4 with 3,372 preserved contract-1 samples and zero foreign-key issues. Contract-2 samples and events persisted; observed mock pump start at sequence 3, flow 8.333333 L/min and interval volume 1.388889 L. Existing tomato twin returned ready.
- Preserve non-blocking STM32 LED double-beating heart (brightness 2/7, ~600 ms) on bridge ping. Hardware appearance confirmation remains open.
- No revised sensors, GSM, OLED/buzzer, rain gauge, flow anomaly detector or pump relay functionality has been hardware-verified.

## Revised implementation roadmap

| Stage | Focus | Status |
|---|---|---|
| 6 | Sensor data contract, migrations and simulator | Complete (board-verified mock workflow) |
| 7 | Dual-depth twin, rainfall and connectivity-adaptive ET | Complete (board-verified mock twin) |
| 8 | Irrigation scenario scheduling and safe controller | Complete (board-verified mock workflow) |
| 9 | Flow measurement, anomaly detection and water accounting | Complete (locally verified mock workflow) |
| 10 | Connectivity, SMS/call alerts and local feedback | Next |
| 11 | Single-zone dashboard, reports and daily crop imaging | Pending |
| 12 | Physical sensor/actuator integration and calibration | Pending hardware |
| 13 | Evaluation, baselines and acceptance testing | Pending |

### Stage 6 — Data contract, storage and simulator

- [x] Inventory existing models, API, simulator, storage and twin tests; identify reusable code and old-only fields.
- [x] Extend versioned schema with shallow/deep probe IDs/depth, BME280 values, relative solar signal, rain wetness, gauge distance/depth increment and quality, flow and cumulative volume, pump/relay state, connectivity and alert events. Preserve historical records and provenance.
- [x] Simulate dry/wet layers, temperature cycles, sunlight, measured rain events, pump runs, expected/abnormal flow and missing/noisy/drifting sensors with reproducible seeds. Simulate gauge sampling and actuator state without physical GPIO.
- [x] Update plot config for one zone, soil layer/root parameters, crop stage, area, water allowance, pump capacity and calibration; preserve existing configuration compatibility.
- [x] Update readings/config endpoints and basic UI labels so mock data and legacy observations remain explicit.
- **Acceptance:** Migration retains existing readings/config; repeatable mock irrigation sensor samples and pump/rain/flow events persist and can be consumed by the model. Existing tests pass or are intentionally updated.
- **Local verification:** Schema 3 → 4 migration tested against seeded legacy settings, samples, weather cache and twin history. Ten unit tests passed, including all five existing twin tests. React production build and FastAPI ASGI smoke checks passed. New samples use contract 2 with nullable quality-marked readings, sample events and immutable run settings. Readings, events, pulse totals and gauge cadence are reproducible for a given run configuration and sequence. Collection timestamps use the actual clock. Stage 7 must consume the layer/rain/delivered-water data and handle missing/suspect measurements. See README for IDs and units.
- **Board verification:** Deployed, database migration and new sample/event collection confirmed on `tommy`. Fault and rainfall scenarios verified by local automated tests.

### Stage 6 follow-up — Raw hardware diagnostics

- [x] Add proposed UNO Q pin map and raw STM32 input drivers for soil, sunlight, wetness, BME280, flow pulses, ultrasonic echo, OLED address detection and SIM800L AT probing.
- [x] Reserve pump/gauge relays and buzzer without driving outputs; enumerate USB webcam nodes on Linux.
- [x] Add versioned raw Bridge notification, frame validation, freshness and hardware diagnostics page. Keep raw telemetry independent of simulated and calibrated model inputs.
- [x] Document proposed wiring, voltage compatibility, diagnostic statuses and first-connection workflow in [HARDWARE_DIAGNOSTICS.md](HARDWARE_DIAGNOSTICS.md).
- [x] Local tests (12 total) and frontend build pass.
- [x] Board firmware, live telemetry and diagnostics page verified on `tommy` on 2026-12-22. Deployed 21 hash-verified files, MCU GPIO readings and raw frames advancing at 2,000 ms, heartbeat connected and mock pipeline running. Disconnected input channels correctly show connection unverified/no response. Corrected the installed core's ultrasonic timeout behavior with a 25 ms microsecond-bounded measurement.
- [ ] Individual peripheral connection tests await physical modules; verify against the proposed map and electrical interfaces before calibration or actuation.

**End-to-end crop twin verification before Stage 7:** The previous tomato model used manually configured growth stage, averaged mock soil moisture, and valid weather forecasts to predict hourly water demand and soil state. A synthetic forecast test confirmed that changing the other simulated sensor values did not change that model and it became unavailable without a valid forecast. The target workflow is several local crop photos and calibrated sensor measurements feeding the twin, followed by a water-demand forecast, bounded irrigation schedule and measured delivered-water feedback.

### Stage 7 — Dual-depth digital twin and ET

- [x] Derive root-zone storage/deficit from calibrated shallow/deep measurements and layer thickness/root depth; implement quality-aware state correction, residuals and missing-probe fallback.
- [x] Use observed gauge rainfall and delivered irrigation for past/current water balance and forecast rain for future, preventing double counting. Convert distance to rainfall using catchment area and calibrated bottle geometry; test reset/overflow/missing data in simulation.
- [x] Add connected reference ET forecast or documented computed ET where supported. Implement local Hargreaves–Samani fallback using BME280 temperature history, latitude and date, with uncertainty for incomplete days; crop ET uses stage-specific Kc.
- [x] Distinguish live, cached, locally estimated and unavailable weather. Respect retention limits; never treat expired forecasts as current. Maintain standalone sensor-only prediction without requiring an internet API.
- [x] Reuse and adapt common time grid, stress model and sensitivity cases; ensure water balance in mm and litre conversion.
- **Acceptance:** Hand cases and mass-balance tests pass; different shallow/deep profiles alter root-zone estimate appropriately; no-network case yields a clearly labelled irrigation demand estimate with reduced confidence.
- **Local verification:** 18 automated tests passed (including the previous 12), frontend build passed, and FastAPI smoke test exercised both reference ET forecasts and offline ET with simulated rainfall and metered irrigation. State replay is bounded to the current run and two-hour history. Local climate uses temperature history and, with sufficient observations, humidity/pressure and estimated radiation/wind; the relative solar profile distributes hourly ET. Net estimated irrigation includes root-water deficits and forecast rain separately from potential ET. Physical calibration, capture-based crop-stage estimation, feasible schedules and relay control remain later milestones.
- **Board verification:** Stage 7 deployed 23 hash-verified files on 2026-12-22. Model version 2 returned ready in 0.99 seconds with live Bridge and hardware diagnostics. The mock run estimated separate shallow/deep moisture of 28.47/31.21% VWC, 150 L metered irrigation within the state history, root-zone refill deficit of 0.638 mm and zero mass-balance residual. Both cached providers yielded comparable 68-hour forecasts, using forecast Hargreaves and provider ET0 respectively. The next-24-hour net irrigation estimate was 0 L for the current moist mock state. Local ET was 3.098 mm/day, marked low confidence with three hourly temperature observations.

### Stage 8 — Predictive irrigation scheduler and safe controller

- [x] Simulate no action, irrigate now/later/split using identical starting states, weather and ET.
- [x] Generate feasible schedule respecting crop deficit/stress, available water, pump flow/capacity, allowed time windows, runtime and rest constraints; compare water used and stress.
- [x] Rank feasible schedules and give explainable start time, duration, litres/mm, reason, uncertainty and alternatives. Store inputs, results and version.
- [x] Build mock pump command/acknowledgment/state machine, manual stop, maximum duration, fail-off, stale command rejection and restart behavior; implement persistent farm profiles, commercial exclusive manual/automatic modes and low-connectivity automatic default with latched manual START until farmer STOP (except safety trip). Verify mode transitions, manual override, stop and safe restart; network loss must not change mode.
- **Acceptance:** Scheduler prefers defensible feasible timing/quantity and reacts to water limits and rain; unsafe or expired commands never run in mock control tests.
- **Local verification:** 27 automated tests passed (18 existing plus 9 Stage 8 tests). Frontend build and a live API lifespan smoke test confirmed autonomous mock irrigation without dashboard interaction: a 10 L planned run delivered 10 L, stopped at its target, and the twin recorded 10 L with zero mass-balance residual. SQLite schema 5 persists policy, plans, command acknowledgements, run records and controlled mock field state. Earlier fixed-cycle sample history is preserved; active simulation begins a new controller-driven run on migration. Safety trips and flow faults are simulated. The physical relay firmware remains diagnostics-only.
- **Board verification:** Deployed 25 hash-verified files on 2026-12-22. Schema 5 preserved 4,439 old samples with zero foreign-key issues; controlled samples, automatic background scheduling and live Bridge/diagnostics were verified. The existing moist mock field correctly selected no action. An isolated dry/offline test in the board app container selected split irrigation, delivered 10/10 L on the first due automatic action, stopped at the target and assimilated 10 L with zero mass-balance residual. The test used a temporary database, preserving the active farm configuration.

### Stage 9 — Flow monitoring and anomaly detection

- [x] Convert calibrated flow pulses to L/min and litres, log command state, expected flow and actual flow, reconcile planned/delivered volume and update applied irrigation.
- [x] Implement startup transient handling, persistent high/low/no-flow and unexpected-flow checks. Label suspected leak/blockage/pump/sensor fault with evidence, without claiming exact localization.
- [x] Generate simulated labelled normal and fault events for the separate anomaly service, alert deduplication/recovery and safe mock pump stop for selected serious faults.
- [x] Produce water-use totals, per-run planned vs delivered volume and anomaly history.
- **Acceptance:** Deterministic scenarios show normal flow, detectable anomalies and safe behavior; capture labelled detection outcomes for evaluation.
- **Local verification:** All 38 automated tests passed (27 prior plus 11 Stage 9 cases), frontend production build passed, and an autonomous API lifespan smoke test detected 5 L of pump-off flow, opened one deduplicated incident, recorded recovery and required explicit reset. Schema 6 adds calibrated window, incident, daily and per-run accounting; historic samples and controller history are preserved. High-flow surplus is excluded from the estimated applied irrigation and off-flow is counted against the budget. Physical fault thresholds and calibration remain to be validated during hardware integration.
- **Board verification:** Deployed 27 hash-verified files on 2026-12-22. Schema 6 preserved 4,586 historic samples with zero foreign-key issues. The live flow stream, connected Bridge, hardware diagnostics and twin were verified. An isolated board-container simulation stopped the pump after measuring 16 L during severe high flow, credited 10 L to the crop and identified 6 L of suspected excess; a separate pump-off incident recorded 5 L of uncommanded flow. The resulting budget use was 21 L and potential loss was 11 L. Both incidents were recorded, recovery and explicit reset passed, and twin mass-balance residual was zero. The fault test used a temporary database and preserved the active farm configuration.

### Stage 10 — Connectivity and alert services

- [ ] Preserve board-hosted LAN/hotspot dashboard; implement and validate secured UNO Q access point, phone access without internet and AP/station coexistence or deliberate switching. Maintain nonblocking provider sync and source ages.
- [ ] Create connectivity state and offline-first alert queue/status; test Wi-Fi, simulated mobile data, SMS-only and fully offline modes.
- [ ] Define and mock STM32 SIM800L UART/AT driver, outgoing SMS recommendations/alerts/daily summaries, incoming authenticated STATUS/START/STOP, outgoing critical calls, incoming DTMF keypad interactions and optional GPRS weather sync via Linux request/validation; test carrier/transport/DTMF during hardware integration. No remote delivery claims without signal.
- [ ] Model display/buzzer output for local status, irrigation recommendation and critical anomaly, including without internet.
- [ ] Define authentication for settings and any remote control, rate limits, command validation and offline clock strategy. Authenticate pump commands and validate keypad/menu and prompt support; restrict to status if remote-control authentication is not reliable.
- **Acceptance:** Mock communications honor available modes, alerts and model continue offline, status clearly identifies failed/queued delivery; decision engine never waits on network.

### Stage 11 — Dashboard and reporting

- [ ] Revise React UI for one field/zone, shallow and deep moisture, atmospheric sensors, rainfall depth, relative sunlight, crop stage, ET/deficit, twin predictions and confidence.
- [ ] Present recommended irrigation time/duration/litres, alternatives/reasoning, pump state, planned vs delivered volume, anomalies and water-use history/report.
- [ ] Show sources, age, mode, calibration/quality and missing values; indicate mock vs physical. Test responsive phone layout and local access.
- [ ] Implement several local crop snapshots daily (initially three configurable daylight times), image history, validated growth-stage estimation and visual stress screening; retain manual crop stage and label uncertainty. Do not block scheduling on vision; no continuous video stream.
- [ ] Optional PWA caching/installability only if secure context and target phone support are verified; local web browser remains primary.
- **Acceptance:** End-to-end mock irrigate/alert/report workflow accessible locally from phone without internet when LAN link remains.

### Stage 12 — Physical integration

- [ ] Confirm components, voltage levels, interfaces, pin assignments and supplies, two independent relay channels, pump protection, modem burst-current supply and safe solar-cell ADC conditioning before wiring.
- [ ] Wire/calibrate BME280, shallow/deep soil probes, sunlight cell, flow sensor, rain detector, ultrasonic bottle gauge, OLED and buzzer. Validate webcam interface and several-snapshots-per-day scheduling.
- [ ] Implement MCU nonblocking acquisition, pulse counting, wetness-triggered sampling every 5–10 min, gauge relay power sequencing, timestamp/quality/sequence buffering and Bridge acknowledgments/replay; preserve heartbeat.
- [ ] Calibrate both moisture probes per soil and probe depth, flow pulse factor, gauge volume/catchment conversion and solar-cell proxy. Validate rainfall session start/stop, retained water, reset/drain and invalid ranges.
- [ ] Validate pump relay control and fail-off, safe maximum runtime, no-flow protection and emergency stop before enabling automatic irrigation.
- [ ] Test STM32-controlled SIM800L using actual compatible 2G SIM/network for inbound/outbound SMS, calls and DTMF; validate GPRS data/API transport if feasible, otherwise use local ET and SMS/calls only.
- [ ] Verify configured 1-minute sensor cadence, 5-minute/event-driven twin cadence, 30–60-minute weather sync, continuous flow monitoring and daily camera capture. Verify real data persists, corrects twin and feeds scheduler; local OLED/buzzer operation and alert behavior during network and Linux/Bridge interruptions.
- **Acceptance:** Rig can safely sample, measure rain and delivered water, execute approved irrigation and demonstrate anomalies; limitations and actual GSM/PWA/vision verification documented. Mock mode remains available.

### Stage 13 — Evaluation and acceptance testing

- [ ] Run same replay/initial state for predictive, fixed-moisture-threshold and calendar-based irrigation; document baseline parameters and fair constraints.
- [ ] Report total water used (L/mm), crop stress/deficit or explicitly simulated yield proxy, scheduling accuracy against a defined reference, moisture MAE/RMSE, labelled leak/anomaly precision and recall, robustness to missing/noisy/drifting observations.
- [ ] Validate gauge depth and flow volume accuracy, offline ET against reference, uncertainty sensitivity and forecast/cache behavior; state measured vs simulated results.
- [ ] Test board app restart, power/Bridge/network loss, reconnect and phone access; verify modem availability, safe pump stop, fail-off and storage recovery.
- [ ] Run end-to-end single-zone acceptance tests: live/mock sensors, rain gauge, predictive schedule, pump/flow behavior, anomaly alert, internet loss/local ET and baseline water report.
- **Acceptance:** Reproducible acceptance tests and documented metrics validate the product requirements, with hardware and model limitations recorded.

## Production configuration checks

- [ ] Document the farmer’s devices, network coverage, required controls, reporting needs and available power before selecting hardware.
- [ ] Prototype local setup, start, stop, fault indication and reset with no phone or network. Select physical controls and validate them on the rig.
- [ ] Disable Linux scheduling to test standalone control. Repeat on the candidate microcontroller, checking resource limits, protective stops and recovery.
- [ ] Validate optional modem, dashboard, prediction and imaging functions on configurations that include them. Record which features require a microcomputer.

## Open decisions and dependencies

- Final crop and site/season, zone area, soil/root layer depths and calibration.
- Exact components, safe supplies/relay ratings, rain gauge geometry and drainage approach, flow meter placement, solar-cell calibration and clock strategy.
- GSM carrier/SIM and actual 2G coverage; secure GPRS transport; exact SMS/DTMF authentication, prompts/menu; UNO Q AP support and station coexistence.
- Final irrigation control authentication/interlocks and mode-transition validation; primary forecast provider; daily image model and capture quality validation.
- Multi-zone allocation is future scope, outside the current release scope.

## Deployment and working conventions

**Develop locally and deploy in meaningful batches. Do not deploy to the UNO Q after every prompt or minor change.** Deploy when an integrated feature, stage milestone or board-specific test is ready, or when the user requests a deployment. Run appropriate local checks first. Track whether a result is local-only, deployed, or verified on the actual board.

From the repository in Windows PowerShell:

```powershell
.\.cache\platform-tools\adb.exe devices
.\deploy.ps1
```

For the currently known board when multiple devices are connected:

```powershell
.\deploy.ps1 -Serial 2325268033
```

The script builds the React production assets, stops Vayumitra, transfers application source and generated static files, verifies SHA-256 hashes, starts the Arduino App and reports its status. It preserves runtime data and caches. Deleted local sources require explicit board cleanup. ADB Platform-Tools is installed in `.cache/platform-tools` and the installation can be recreated following [README.md](README.md).

To inspect the board or read the recent application output:

```powershell
.\.cache\platform-tools\adb.exe shell hostname
.\.cache\platform-tools\adb.exe shell arduino-app-cli app ps
.\.cache\platform-tools\adb.exe shell arduino-app-cli app logs user:vayumitra --tail 20
```

- The UNO Q is the prototype deployment target. Keep the local Git repository as the source of truth and preserve App Lab path compatibility.
- Before introducing a build directory, add an appropriate build step and confirm deploy.ps1 sends required artifacts. Keep `node_modules`, local virtual environments, caches, runtime SQLite data and credentials out of deployment source selection and version control.
- Keep the React UI and API operational during mock development. Separate sensor acquisition, storage, weather provider, twin engine, irrigation scheduling, anomaly detection, communications and pump control so their implementations can evolve independently.
- Use local verification for software changes. Record hardware observations separately from assumptions; a successful compilation is only one part of a full board test.
- Update this tracker when a checklist item is complete, when a pending decision is resolved, or when a stage is verified. Record important uncommitted/local-only work and the last verified deployment to support the next session.
