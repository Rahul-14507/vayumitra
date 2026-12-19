# Vayumitra — Development Tracker and Handoff

This is the current implementation roadmap and handoff for Vayumitra. Read it at the start of a new session, then inspect the repository and `git status` before making changes. Update the tracker whenever a milestone, decision, or deployment status changes. [PROJECT_PLAN.md](PROJECT_PLAN.md) contains the original problem statement, hardware research and detailed modelling approach.

## Goal and constraints

Build an offline-first climate-resilient farm decision twin for Agriculture PS-05 (heat, drought and heavy rain). Vayumitra should model a farm plot, predict risks, simulate possible interventions and explain the best feasible action under water, labour, budget and forecast uncertainty.

- Target hardware is the **Arduino UNO Q (4 GB)**, with a Qualcomm QRB2210 Linux MPU and an STM32U585 MCU.
- The entire React web application, Python backend, SQLite database and simulation engine must operate on the UNO Q. The farmer accesses the dashboard from their phone's browser via the phone's Wi-Fi hotspot.
- Development takes place in the local Git repository at `E:\Projects\vayumitra`. USB ADB deployment updates the board's app copy.
- **Physical sensors are currently unavailable. Implement the complete software workflow using simulated readings first. Integrate real sensors in Stage 9.**
- Keep the MVP focused on one configurable plot and one supported crop with documented agronomic assumptions. Crop and demo region are still to be selected.
- Use the Google Maps Platform Weather API for external forecasts. Keep the API key on the Python side and persist successful responses locally. Open-Meteo is excluded.
- Use a physics-based soil water-balance engine as the foundation. Forecast uncertainty, sensor correction and intervention comparison should build on the same model.
- The system must remain useful with intermittent internet. Show observation time, forecast age, data source and uncertainty to the farmer.

## Current state

**Current milestone — Stage 2, UNO Q deployment (next).** Stage 1 is complete and verified locally. Stage 0 was completed before adoption of the ten-stage roadmap below.

| Item | Status |
| --- | --- |
| Git repository and Arduino App Lab scaffold | Complete |
| Python-to-STM32 Bridge round-trip ping | Verified on hardware |
| Independent STM32-to-Python heartbeat | Verified on hardware |
| LED matrix heartbeat animation | Firmware compiled and deployed; visual appearance to be confirmed by the user |
| Reusable USB ADB deployment | Verified, including file hashes and app restart |
| React frontend and Python HTTP API | Implemented and verified locally; board deployment pending |
| Phone access to the board-hosted web app | Pending |
| SQLite, mock sensors, forecast and twin engine | Pending |
| Physical sensors | Deferred to Stage 9 |

### Existing repository files

| File | Purpose |
| --- | --- |
| `app.yaml` | App Lab manifest; exposes HTTP port 8000. |
| `python/main.py` | Board entry point. Runs Uvicorn and the App Lab Bridge loop together. |
| `python/api.py` | FastAPI routes and production React asset serving. Local entry point `api:app`. |
| `python/runtime_status.py` | Thread-safe runtime, ping and heartbeat status. |
| `python/requirements.txt` | FastAPI and Uvicorn dependencies. |
| `frontend/` | React/Vite development source and npm lockfile. Production build goes into ignored `python/static/`. |
| `sketch/sketch.ino` | STM32 firmware. Exposes `bridge_ping` through `Bridge.provide_safe` and sends a counter plus `millis()` uptime every three seconds through `Bridge.notify`. |
| `sketch/sketch.yaml` | Arduino Zephyr sketch profile. |
| `deploy.ps1` | Local PowerShell deployment command using ADB and the board's `arduino-app-cli`. |
| `README.md` | Setup, deployment and Bridge verification instructions. |
| `PROJECT_PLAN.md` | Background requirements, modelling details, hardware research and evaluation ideas. |

The existing 8×13 LED matrix firmware displays a small/large double-beating heart at brightness level 2 of 7 for approximately 600 ms when the STM32 receives a ping. It uses a time-based animation in the sketch loop so the heartbeat remains responsive. Preserve this working connection indicator as the backend grows.

### Last verified deployment

- Board hostname `tommy`, USB ADB serial `3423477701` (verify the device if it changes).
- Board app ID `user:vayumitra` at `/home/arduino/ArduinoApps/vayumitra`.
- Arduino App Lab 0.13.0, Arduino Zephyr 1.1.0, RouterBridge 0.4.4 and LED Matrix 0.1.3 observed during the hardware tests.
- Latest verified runtime showed `Ping 1: OK`, subsequent successful pings, and MCU heartbeats at 3000 ms and 6000 ms of uptime after restart. The heart animation is deployed and the app was reported running.

## Implementation roadmap

| Stage | Focus | Deliverable | Status |
| --- | --- | --- | --- |
| 1 | Project scaffolding | Repository, React frontend, Python backend, App Lab configuration | Complete (local verification) |
| 2 | UNO Q deployment | Frontend and backend running entirely on the board and accessible from the phone | Next |
| 3 | Database and mock sensors | SQLite storage, simulated sensor readings and plot configuration | Pending |
| 4 | Weather integration | Google Weather API, forecast caching, timestamps and offline fallback | Pending |
| 5 | Digital twin engine | Soil water balance, evapotranspiration, heat stress, drought and waterlogging prediction | Pending |
| 6 | Scenario simulation | Compare irrigation, drainage, mulching and other interventions | Pending |
| 7 | Decision ranking | Rank interventions based on water availability, labour, budget and uncertainty | Pending |
| 8 | Dashboard and PWA | Risk visualizations, recommendations, mobile experience, HTTPS and offline caching | Pending |
| 9 | Sensor integration | STM32 firmware, Arduino Bridge, calibration and sensor-based state correction | Pending hardware |
| 10 | Evaluation and testing | Baseline comparison, prediction accuracy, connectivity testing and demo preparation | Pending |

### Stage 1 — Project scaffolding

- [x] Inspect the current App Lab structure and choose a Python HTTP framework and React build tooling compatible with the UNO Q.
- [x] Scaffold the Python API with a health/status endpoint and a locally runnable entry point. Preserve the existing App Lab entry point and Bridge handling.
- [x] Scaffold a React frontend with responsive styling, a minimal app shell and a call to the backend status endpoint.
- [x] Configure production frontend building and board-side serving, preferably from the same origin as the API. Configure the app manifest, Python dependencies and build/deploy paths.
- [x] Document reproducible local development, dependency installation and build commands. Ensure the deployment workflow includes the required frontend build output and excludes host dependencies and secrets.
- **Acceptance:** The React production build succeeds, the Python API starts locally, and the frontend displays the actual API health/status response. The artifacts are ready for Stage 2 deployment.

**Verification:** React 19, Vite 7 and FastAPI/Uvicorn dependencies are installed locally. The production build succeeded, localhost returned HTTP 200 for `/`, `/api/health`, `/api/status` and the generated JavaScript, and the in-app browser displayed live runtime status and refreshed it successfully. Runtime status transitions and the App Lab entry point were checked with a mocked Bridge. The last board deployment was Stage 0; Stage 1 has not been deployed.

### Stage 2 — UNO Q deployment

- [ ] Build the production React assets on the PC and deploy the UI, Python backend and App Lab configuration to the board via ADB.
- [ ] Verify the Python process serves both the UI and API from the board, using an exposed app port and a network-accessible bind address.
- [ ] Connect the UNO Q to the phone's hotspot and verify the phone can open the dashboard at the board's IP address. Record discovery and reconnect steps.
- [ ] Verify the app still works after a restart and that the Bridge heartbeat/LED indicator works alongside the backend.
- **Acceptance:** A phone can load the production UI and call its API with the PC disconnected from the application. Disable mobile data while retaining hotspot connectivity and verify the locally served experience still loads.

### Stage 3 — Database and mock sensors

- [ ] Implement SQLite storage with schema initialization/migration and persistence across app restarts for plots, sensor readings and later twin/forecast/run data.
- [ ] Define one shared reading format for simulated and future physical observations, with UTC observation timestamp, source, sensor identifier, units and quality metadata.
- [ ] Add a controllable simulator for soil moisture at two depths, soil temperature, air temperature, humidity, pressure and rainfall. Generate reproducible dry, hot and heavy-rain periods.
- [ ] Add plot configuration for area, soil parameters, crop/stage, root depth, irrigation capacity and resource constraints. Expose readings and config through the API.
- **Acceptance:** Simulated readings flow into SQLite and appear in the UI as explicitly labelled mock data. Plot settings and history survive an app restart. Model code can consume the same reading format later with physical sensors.

### Stage 4 — Weather integration

- [ ] Implement server-side Google Weather API queries for the configured plot location, including pagination where required, response validation, retries and sensible refresh intervals.
- [ ] Store forecast issue/fetch time, valid time, source and weather values in SQLite. Keep the last successful cache when a network request fails.
- [ ] Provide forecast history/current conditions as needed by the model, stale-data indicators, a deterministic offline fixture and status endpoints. Keep credentials out of React assets, Git and logs.
- **Acceptance:** Valid weather forecasts are fetched and cached. Network loss or a failed request preserves the previous forecast, and the system exposes its age and source clearly. Work can proceed offline with cached or explicitly labelled fixture data.

### Stage 5 — Digital twin engine

- [ ] Build a reproducible soil water state model in physical units (mm water in the root zone), with field capacity, wilting point and crop stage parameters.
- [ ] Calculate reference and crop evapotranspiration, rain, irrigation, runoff and drainage. Use FAO-56-style documented parameters and an appropriate fallback when weather variables are missing.
- [ ] Derive heat stress, water-deficit/drought risk and waterlogging risk over the forecast horizon, with meaningful crop-stage thresholds.
- [ ] Introduce forecast ensembles and age-dependent uncertainty. Store model runs, input assumptions and risk timelines.
- **Acceptance:** Hand-calculated cases match the implementation within documented tolerance, including drought, irrigation, heavy rain and waterlogging. The model exposes baseline risk and uncertainty from mock/cached inputs.

### Stage 6 — Scenario simulation

- [ ] Define candidate intervention scenarios using the same starting state, weather and model: no action, irrigate now/later/split, drainage, mulching and field-operation scheduling.
- [ ] Parameterize action timing, amount, effectiveness and operational effects. Keep a baseline for every comparison.
- [ ] Compare expected stress, water usage, and risk over time, including ensemble outcomes. Store scenario assumptions and results.
- **Acceptance:** A common baseline can be compared with multiple actions under identical initial conditions. Changing timing or intensity produces predictable, documented differences in simulation outcomes.

### Stage 7 — Decision ranking

- [ ] Apply available water, labour, budget and risk-tolerance constraints to candidate scenarios.
- [ ] Rank feasible options using expected risk/stress reduction, costs and uncertainty. Expose rankings, runner-up and infeasibility reasons.
- [ ] Add transparent template-based explanations and sensitivity analysis for changed constraints or forecast uncertainty.
- **Acceptance:** Recommendations react correctly to reduced water, labour or budget, and their assumptions, confidence and trade-offs are visible. Rankings can be reproduced from stored inputs.

### Stage 8 — Dashboard and PWA

- [ ] Build the full mobile dashboard with plot state, sensor source, data freshness, risk timeline, scenario comparison, ranked recommendations and adjustable constraints.
- [ ] Implement installable PWA features, an app manifest, service worker and deliberate caching semantics for local assets and appropriate read-only data. Clearly label stale cached results.
- [ ] Resolve HTTPS and secure-context requirements on the board's local network. Test certificate trust and service-worker registration on the actual target phone. Maintain a useful browser-based dashboard while resolving local network and certificate setup.
- [ ] Verify responsive layout, accessible controls, loading and empty states, offline/reconnect indicators, and report/export if needed for the demo.
- **Acceptance:** The mobile dashboard is usable on the target phone with stable board access, HTTPS/PWA behaviour verified, and cached views available during a connectivity interruption.

### Stage 9 — Physical sensor integration

- [ ] Confirm sensor hardware, pin assignments, voltage levels and communication protocols before wiring. Expected sensors are capacitive soil moisture probes at two depths, waterproof DS18B20 soil temperature, BME280 and a tipping-bucket rain gauge.
- [ ] Implement STM32 fixed-rate sampling, rain-tip interrupts, plausibility checks, reading sequence IDs and buffering across Linux/Bridge interruptions.
- [ ] Integrate Bridge transfer and replay/acknowledgement into the existing backend reading format. Preserve MCU sampling timestamps and identify physical, simulated and historical data correctly.
- [ ] Calibrate sensors for the actual soil; record calibration parameters and quality flags. Compare observations with model state and implement an initial gain-based soil-water correction, logging residuals.
- **Acceptance:** Physical readings are calibrated, arrive through Bridge, persist in SQLite and correct the twin state. A temporary Linux interruption does not lose buffered readings within the implemented retention capacity. Mock mode remains available for development and evaluation.

### Stage 10 — Evaluation and testing

- [ ] Compare against simple weather-threshold alerts and an uncorrected water-balance baseline using replayed historical or field data.
- [ ] Measure soil moisture MAE/RMSE, warning lead time, rainfall forecast error, decision quality and uncertainty/constraint sensitivity.
- [ ] Test hotspot reconnection, app/board restart, offline weather fallback, persistent data, sensor outages and end-to-end integration on the UNO Q.
- [ ] Prepare a reproducible demo showing heat, dry and heavy-rain predictions, constraint changes, offline functionality and sensor corrections. Document limitations and evaluation evidence.
- **Acceptance:** The hardware demo is repeatable, the evaluation metrics and baseline comparisons are documented, and the full farm decision workflow is accessible from a phone.

## Deployment and working conventions

**Develop locally and deploy in meaningful batches. Do not deploy to the UNO Q after every prompt or minor change.** Deploy when an integrated feature, stage milestone or board-specific test is ready, or when the user requests a deployment. Run appropriate local checks first. Track whether a result is local-only, deployed, or verified on the actual board.

From the repository in Windows PowerShell:

```powershell
.\.cache\platform-tools\adb.exe devices
.\deploy.ps1
```

For the currently known board when multiple devices are connected:

```powershell
.\deploy.ps1 -Serial 3423477701
```

The script builds the React production assets, stops Vayumitra, transfers application source and generated static files, verifies SHA-256 hashes, starts the Arduino App and reports its status. It preserves runtime data and caches. Deleted local sources require explicit board cleanup. ADB Platform-Tools is installed in `.cache/platform-tools` and the installation can be recreated following [README.md](README.md).

To inspect the board or read the recent application output:

```powershell
.\.cache\platform-tools\adb.exe shell hostname
.\.cache\platform-tools\adb.exe shell arduino-app-cli app ps
.\.cache\platform-tools\adb.exe shell arduino-app-cli app logs user:vayumitra --tail 20
```

- The board is the deployment target and the local Git repository is the source of truth. Keep application file paths compatible with App Lab.
- Before introducing a build directory, add an appropriate build step and confirm deploy.ps1 sends required artifacts. Keep `node_modules`, local virtual environments, caches, runtime SQLite data and credentials out of deployment source selection and version control.
- Keep the React UI and API operational during mock development. Separate sensor acquisition, storage, weather provider, twin engine, scenarios and ranking so their implementations can evolve independently.
- Use local verification for software changes. Record hardware observations separately from assumptions; a successful compilation is only one part of a full board test.
- Update this tracker when a checklist item is complete, when a pending decision is resolved, or when a stage is verified. Record important uncommitted/local-only work and the last verified deployment to support the next session.

## Open decisions and dependencies

- Crop, plot size and demo location/season (before finalizing Stage 3–5 parameters).
- Phone hotspot IP discovery, certificate/trust strategy, and target phone compatibility (Stages 2 and 8).
- Google Weather API credentials and forecast quota (Stage 4).
- Sensor availability, wiring, soil calibration and offline clock/RTC strategy (Stage 9).
- Satellite rainfall integration is optional and can follow the core Google forecast and local rainfall workflow if time permits.

## Progress log

| Milestone | Outcome |
| --- | --- |
| Stage 0: App Lab setup | Created app scaffold with Python and MCU entry points. |
| Stage 0: Bridge | Deployed and verified round-trip ping and independent MCU heartbeat on `tommy`. |
| Stage 0: ADB | Installed project-local Platform-Tools and verified automated transfer, hash checks, compile, flash and restart. |
| Stage 0: LED status | Deployed the dim double-beating heart and verified pings continue after restart. |
| Roadmap revision | User confirmed sensors are unavailable and provided the ten-stage software-first roadmap. Stage 1 is next. Deployment is batched from now on. |
| Stage 1: Local scaffolding | Implemented and tested React/Vite UI, FastAPI/Uvicorn HTTP backend, Bridge runtime status, App Lab port and production build/deploy configuration. Board deployment and phone verification remain for Stage 2. |
