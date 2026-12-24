# VayuMitra — Farm-Scale Water Intelligence

VayuMitra helps farmers manage irrigation, measure water use and detect abnormal flow. Too little water can cause wilting and reduce fruit set. Too much can deprive roots of oxygen and wash nutrients below them. The predictive model uses soil moisture at two depths, crop stage, rainfall and weather to compare watering options.

## Choosing a configuration for each farm

The Arduino UNO Q combines a microcontroller and a Linux computer. We use it to prototype all scenarios on one platform. Production hardware depends on the farmer’s operating needs, phone access, network coverage and processing requirements. Select a suitable microcontroller for local sensing and pump protection. Add a microcomputer only where the workload calls for one.

| Farm conditions | Possible deployment |
| --- | --- |
| No phone or network | Standalone microcontroller with local watering rules, physical controls and visible or audible fault alerts |
| Basic phone and cellular coverage | Controller with a compatible modem for SMS or calls |
| Smartphone with local access only | Local wireless interface with a dashboard hosted on suitable hardware |
| Commercial operation | Predictive scheduling, metered delivery reports and optional imaging on hardware sized for these functions |

These configurations are design options. The implementation and deployment instructions below describe the single-zone UNO Q prototype. See [TASK.md](TASK.md) for progress and [PROJECT_PLAN.md](PROJECT_PLAN.md) for the design.

## Current prototype scope and status

We are building a single irrigation zone with shallow and deep soil moisture readings, BME280 temperature/humidity/pressure, a raindrop-triggered ultrasonic bottle rain gauge, relative sunlight measurement from a solar cell, webcam, flow sensor, pump, two relay channels (pump and ultrasonic power), SIM800L, OLED and buzzer.

- Commercial farms: local web dashboard with exclusive manual or automatic control mode, and live weather/ET forecasts where available.
- Farms without Wi-Fi: automatic irrigation by default, manual START/STOP override, STM32-controlled SMS and call/keypad features with compatible 2G coverage, optional GPRS sync.
- Offline prototype with a local phone or computer: local water balance, estimated ET and scheduling. A secured UNO Q access point, OLED and buzzer are planned. A phone-free installation needs controls at the pump. Manual runs continue until STOP or a protective limit.
- The planned webcam workflow captures several crop snapshots daily (initially three configurable daylight times) for crop-stage estimation, visual stress screening and periodic visual monitoring.
- Solar cell is a measurement input, not a power source. Ultrasonic sensor is dedicated to the rain gauge, not water tank level. No anemometer is planned.

**Implemented:** UNO Q deployment, Bridge, React/FastAPI, SQLite, mock readings, weather providers, raw hardware diagnostics, layer-aware tomato twin with local ET and net irrigation demand, predictive scheduling, automatic/manual mock pump control, flow anomaly monitoring and water accounting. **Planned:** crop imaging, GSM/local alerts, physical calibration and pump integration, and baseline evaluation.

## Local development

The frontend uses React and Vite, and the backend uses FastAPI with Uvicorn. Install Python 3.13 or newer and a Node.js version supported by Vite 7 (Node 22.12+ recommended). From the repository root in PowerShell, install the declared dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r python/requirements.txt
npm.cmd --prefix frontend ci
```

Run the local API in one terminal and the Vite development server in another:

```powershell
.\.venv\Scripts\python.exe -m uvicorn --app-dir python api:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
npm.cmd --prefix frontend run dev
```

Open `http://localhost:5173` for the React development UI. Vite proxies `/api` to port 8000. The local API reports its actual runtime status, and Bridge readings are unavailable in local mode.

To test the production layout on the PC, run `npm.cmd --prefix frontend run build`, restart the local API if it was launched before the build, and open `http://127.0.0.1:8000`. FastAPI serves the generated `python/static` files and API on the same origin, allowing the phone to use a single URL (verified on local Wi-Fi). The production frontend has no external runtime dependencies.

| Endpoint | Response |
| --- | --- |
| `GET /` | Built React application |
| `GET /api/health` | API readiness and service identifier |
| `GET /api/status` | Runtime mode, server uptime, live Bridge state and last ping/heartbeat if available |
| `GET /hardware`, `GET /api/hardware` | Hardware diagnostics page and live uncalibrated MCU/USB device snapshot |
| `GET /api/plot`, `PUT /api/plot`, `PATCH /api/plot` | Read or update single-zone configuration and calibration |
| `GET /api/simulator`, `PUT /api/simulator` | Read or update mock scenario, seed, faults, connectivity and enabled state |
| `GET /api/simulator/runs/{run_id}` | Immutable plot and simulator settings behind a stored mock run |
| `GET /api/readings?limit=24` | Recent stored sensor samples and associated events, newest first (up to 500 per request) |
| `GET /api/weather` | Selected coordinates, independent provider caches, freshness and forecast hours |
| `PUT /api/weather/location` | Set the plot's Indian latitude and longitude and retrieve forecasts |
| `POST /api/weather/refresh` | Request a refresh of both providers (one-minute minimum per provider) |
| `GET /api/twin` | Tomato root-zone water balance, risk timeline and sensitivity cases for each provider |
| `GET /api/irrigation` | Mock controller state, daily water allowance, latest recommendation, completed runs and command acknowledgements |
| `POST /api/irrigation/recalculate` | Recompute irrigation alternatives from the current twin |
| `PUT /api/irrigation/policy` | Update farm profile, operating mode, permitted window and safety limits |
| `POST /api/irrigation/commands` | Submit a timestamped, uniquely identified mock START, STOP, emergency STOP or fault reset |
| `GET /api/flow?limit=60` | Observed flow windows, active/recovered incidents, daily and monitored totals, per-run reconciliation and simulator validation outcomes |
| `GET /docs` | Interactive API documentation |

## Single-zone configuration and simulated readings

The physical diagnostics foundation is documented in [HARDWARE_DIAGNOSTICS.md](HARDWARE_DIAGNOSTICS.md). Open **Hardware diagnostics** from the farm overview to inspect the proposed pin interfaces and raw readings independently of the simulator.

Stage 3 stores data in SQLite at `data/vayumitra.sqlite3` relative to the application root. The database is created and migrated automatically on startup. On the UNO Q this directory persists in the board's app folder through normal deployments and restarts. The `VAYUMITRA_DB_PATH` environment variable can select a separate local database for testing.

Use the dashboard to edit zone area, soil water parameters, crop stage, irrigation capacity, water allowance, shallow-layer fraction of root depth, separate probe depths and calibration. The default tomato/loam configuration and moisture depths (0.10 m and 0.30 m) are illustrative. The two layers currently share the existing soil parameters. Coordinates remain optional until weather integration is configured. Soil moisture thresholds must be ordered from wilting point through field capacity to saturation. Legacy labour, budget and risk fields remain in stored settings and the API for compatibility.

SQLite schema 4 preserves the prior readings, settings, weather caches and twin runs. New samples use sensor contract version 2; migrated samples retain contract version 1. Each stores its UTC collection timestamp, plot ID, source, scenario, sequence, interval and simulation run ID. Each reading includes sensor ID, nullable value, unit, quality and optional probe depth, raw reading/unit and quality reason. The quality values include `simulated`, `valid`, `suspect`, `invalid`, `missing` and `not_sampled`.

| Observation IDs | Values |
| --- | --- |
| `soil_moisture_shallow`, `soil_moisture_deep` | % VWC, depth (m) and mock raw sensor count |
| `air_temperature`, `air_humidity`, `air_pressure` | BME280 °C, % RH, hPa |
| `solar_intensity` | Relative intensity (%) and mock raw solar signal |
| `rain_detected`, `rain_gauge_relay_on` | Wetness and gauge power at measurement (0/1) |
| `rain_gauge_distance`, `rainfall_increment` | Distance to water (cm) and measured incremental depth (mm); null between measurements or if an increment is invalid |
| `pump_on`, `pump_relay_on` | Simulated pump and relay state (0/1) |
| `flow_expected`, `flow_rate` | Expected and observed L/min averaged over the full sample interval; observed raw value counts pulses in the interval |
| `flow_interval_volume`, `flow_total_volume` | Metered litres in this interval and cumulative litres in this mock run |

Mock observations advance in ten-second intervals. The normal, dry, hot and heavy-rain scenarios initialize distinct moisture profiles, simulate daily temperature/sunlight cycles (starting at simulated 08:00), and update two soil layers from rain, evapotranspiration, drainage and simulated field water. Choose a seed, missing/noisy/drifting sensor, normal/startup-transient/low/no/moderate-high/high/unexpected flow, independent missing/stuck/noisy flow-meter faults, and Wi-Fi/mobile-data/SMS-only/offline connectivity. The connectivity choices exercise model fallback without changing actual network transport.

The running application uses controller-driven pump intervals. The earlier fixed-cycle simulator is retained as a deterministic offline test fixture. Heavy rain generates a baseline plus three increments at the configured 5–10 minute gauge interval, followed by a dry interval and simulated drain/reset. The relay state records whether the sample occurred during a measurement; the associated event records power-off afterwards. Gauge calibration uses a cylindrical bottle's storage and catchment areas, detects invalid distance/overflow and avoids counting retained water twice. Flow totals derive from integer pulses and configured pulses per litre. Pump, rain gauge, flow condition ground truth, connectivity, injected sensor faults and simulated alerts are stored alongside samples.

The same configuration, seed, sequence and mock pump interval inputs reproduce the readings. Changing plot, environmental profile or seed starts a new field run with its own configuration snapshot and cumulative meter total. Fault and connectivity changes preserve the field and active manual override; each new sample records its actual simulator configuration. Pausing/resuming or restarting preserves field history and sequence, while active pumps fail off. Simulated elapsed time advances on generated samples. Stage 7 assimilates rain and flow readings into the twin.

## Weather providers and offline forecast cache

Select an Indian city preset or enter the plot's latitude and longitude directly in the Weather forecast section. The interface checks India's broad geographic bounds; confirm that manually entered coordinates are inside India. Saving the location updates the shared plot configuration, then requests a 72-hour forecast from each provider. The dashboard displays the providers side by side, with hourly details in Indian Standard Time. Open-Meteo also supplies reference evapotranspiration and solar radiation when available.

### Google Weather API key

Create or edit the ignored `.env` file in the repository root using `.env.example` as a template:

```dotenv
GOOGLE_WEATHER_API_KEY=
```

Enter your Google Maps Platform key with the Weather API enabled after the equals sign. The backend reads the environment variable or the file when it refreshes; the key stays out of frontend assets, API responses, logs and Git. Deploying with `./deploy.ps1` copies a populated `.env` to the board's persistent `data/.env` with restricted file permissions. An empty local key does not replace an existing board key. To configure the board key without a full app redeployment after filling `.env`:

```powershell
.\.cache\platform-tools\adb.exe shell mkdir -p /home/arduino/ArduinoApps/vayumitra/data
.\.cache\platform-tools\adb.exe push .env /home/arduino/ArduinoApps/vayumitra/data/.env
.\.cache\platform-tools\adb.exe shell chmod 600 /home/arduino/ArduinoApps/vayumitra/data/.env
```

Then press Refresh forecasts in the dashboard. Open-Meteo's public non-commercial endpoint works without a key.

### Cache behavior

SQLite schema version 2 adds a `weather_cache` table and preserves existing samples and plot settings. Each provider and coordinate pair has its own latest successful forecast. The backend checks every minute, refreshes after 30 minutes, and waits five minutes between automatic retry attempts. A failed request retains the previous valid cache. Fetch time and forecast valid hours are UTC; neither provider supplies an exact model issuance timestamp through these endpoints, so `issued_at` is null.

Google hourly values are purged after one hour in accordance with the [Google Maps Platform Weather API terms](https://cloud.google.com/maps-platform/terms/maps-service-terms#22-weather-api). Open-Meteo's last successful forecast remains available offline and is labelled cached when stale, or expired when all forecast hours have passed. The UI shows when data is unavailable for a new location. Both sources are attributed, and either provider can fail independently.

## Digital twin: tomato (Stage 7)

The Stage 5 engine supports tomato. FAO estimates 400–800 mm of seasonal crop water demand, with a representative depletion fraction of 0.40 and crop coefficients 0.60 (initial), 1.15 (mid-season) and 0.70–0.90 (end of season). The stage-only configuration uses midpoint coefficients 0.875 for development and 0.975 for late season (midway to an end coefficient of 0.80); the actual root depth is the configurable plot value. These are indicative assumptions, not field-calibrated cultivar values. [FAO crop needs](https://www.fao.org/4/s2022e/s2022e02.htm), [FAO-56 crop coefficients](https://www.fao.org/4/x0490e/x0490e0b.htm), [FAO-56 soil stress](https://www.fao.org/4/x0490e/x0490e0e.htm).

Stage 7 uses two linked soil layers with distinct storage, moisture, stress and thickness. It replays up to two hours of observations from the current run, applying calibrated measured rain and metered pump-on water once, exchanging shallow drainage with the deep layer, and correcting with quality-checked probe values. Large unexplained residuals receive smaller corrections. Missing or suspect probes use a model estimate if a valid moisture anchor is available. Outputs include root-zone deficit, observation residuals, metered irrigation, measured rain, correction water and mass-balance closure. Physical raw diagnostics still require calibration and integration in Stage 12.

Provider forecasts share an overlapping hourly IST grid and assume the estimated current state holds until the first forecast hour. Temperature is interpolated and preceding-hour rainfall/reference ET amounts are distributed by overlap. Open-Meteo ET0 is consumed where valid; other intervals use forecast temperature Hargreaves. The local estimate uses up to 24 hours of air temperature, humidity, pressure and relative light observations. With at least 18 hourly observations of temperature, humidity and pressure, estimated Penman–Monteith uses the temperature-range radiation estimate and assumed 2 m/s wind. Otherwise Hargreaves or a clearly labelled illustrative fallback is used. Relative sunlight shapes the hourly ET distribution when sufficient history exists, and does not infer absolute radiation. Local predictions use unknown future rainfall with a zero-rain assumption and low confidence.

Potential crop ET is `ET₀ × Kc`. The no-irrigation baseline includes expected rain, stress-limited actual ET, runoff above saturation and assumed hourly drainage of 8% of water above field capacity. A separate ideal layer water budget calculates the net irrigation requirement needed to maintain the readily available water threshold while satisfying potential ET. It is reported in mm and litres for the next 24 forecast hours and the full forecast window. One mm over one square metre equals one litre. Estimated irrigation is a net layer allowance; the scheduler will plan feasible delivery times and losses. [FAO-56 reference ET](https://www.fao.org/4/X0490e/x0490e07.htm), [Open-Meteo forecast ET](https://open-meteo.com/en/docs).

Risk screening uses the FAO depletion fraction, heat thresholds of 32°C and 35°C (particularly relevant to flowering), and heuristic moderate/high waterlogging thresholds at 50%/80% of storage between field capacity and saturation. The highest layer risk is retained. Dry/hot and wet/cool sensitivity cases vary initial moisture, rainfall, ET and temperature; ranges widen for older forecasts and uncertain observations. Calibrated event probabilities require field evaluation. [Tomato heat stress](https://www.ontario.ca/page/extreme-temperature-effects-tomato-and-pepper-crops).

The twin-run cache introduced in SQLite schema version 3 stores the latest generated model result per provider/location, including timestamps, input assumptions, risk summaries and hourly timelines. Google-derived runs expire with their hourly forecast. Run the hand-case checks with `py -m unittest discover -s tests -v`.

## Predictive irrigation and mock pump (Stage 8)

The irrigation panel evaluates no irrigation, immediate, delayed and split irrigation using up to 24 forecast hours, the same starting soil layers and the same baseline/dry/wet weather assumptions for each alternative. It prefers valid Open-Meteo reference ET, then Google, then local ET. Candidate quantities span the twin's estimated demand and sensitivity range, bounded by remaining daily water, nominal pump capacity, operating windows, maximum runtime and minimum off time. Scores penalize root-zone deficit, unmet crop ET, excess water, drainage/runoff and water volume. Each recommendation includes start, duration, target volume, predicted stress and alternatives.

The scheduler computes approximately every 30 seconds independent of dashboard access. Plans expire after 90 seconds. Automatic operation executes the first due feasible action, then recomputes from measured simulated delivery before a subsequent action. Current wetness holds new automatic starts and stops a running automatic pump at the next sampling interval. At least one current usable soil observation is required for automatic starts. Local ET remains available in simulated offline mode.

The farm policy persists independently of connectivity:

- Low-connectivity profile defaults to automatic. A manual START overrides and latches the pump until STOP or a safety limit, retaining the existing run's runtime when overriding automatic watering.
- Commercial profile has exclusive manual or automatic mode. Mode/profile changes require confirmation and stop an active run. The manual mode displays recommendations but never starts a schedule automatically.
- Simulator safety includes expired/duplicate command protection, daily water and metered target limits, the IST operating window, maximum runtime, minimum rest, no-flow and high-flow protection, emergency stop and restart/sampling-interruption fail-off. Fault reset is explicit. The default maximum runtime is 900 seconds, rest 60 seconds and no-flow timeout 30 seconds.

The plot water allowance is treated as a daily budget resetting at midnight IST. A running pump stops at the budget boundary. The mock controller records metered pulse feedback in ten-second sample intervals, including fractional final intervals, and the twin sees the estimated applied water on the next sample. Normal metered flow is assumed to reach the simulated field. High-flow excess and uncommanded flow are handled conservatively by Stage 9. Calibration, hardware feedback, secure remote control and physical relay safety remain later milestones.

SQLite schema 5 preserves historical records and stores operating policy, controller state, versioned schedule inputs/results, idempotent command acknowledgements and completed run outcomes. The migration starts a new controlled simulation run to distinguish older fixed-cycle samples. The physical pump relay, gauge relay and buzzer remain in diagnostics-only mode.

## Flow monitoring and water accounting (Stage 9)

The independent detector consumes one measured pulse window per simulator sample. Litres equal raw pulses divided by the configured pulses-per-litre calibration. The monitor normalizes expected and measured L/min by commanded pump-on seconds, so a partial target-limited interval does not falsely appear to have low flow. During a pump-off interval, rate uses the full sample window.

| Observed condition | Confirmation and response |
| --- | --- |
| Normal | Within the nominal flow band; no incident |
| Startup transient | First 10 commanded seconds of a run; advisory deviations held during grace |
| Low flow | Below 75% of nominal for two windows and 20 seconds after grace; warning |
| High flow | Above 125% of nominal for two windows and 20 seconds; warning. Above 150% triggers a protective stop immediately |
| No flow | Zero pulses during a sufficiently measurable commanded interval; the no-flow timer triggers a protective stop |
| Unexpected flow | Pump off with flow above the larger of two calibrated pulses or 5% of nominal window volume; persistent two-window/20-second detection locks the controller |
| Meter unavailable | Missing/invalid pulse count; immediate protective stop during operation, persistent two-window fault while idle |

The no-flow and severe high-flow safety checks remain active during startup. Unusually small expected pulse counts are flagged as insufficient measurement resolution. A single open incident is updated across repeated confirmations and can escalate; two valid normal windows record recovery. Pump-off recovery after a running fault means flow ceased and the cause requires inspection. Serious faults remain locked until explicit reset, and automatic starts are held while an incident is active. A local alert event is recorded upon opening, escalation and closure. Cellular, OLED and buzzer routing are Stage 10. The detector uses measured pulse evidence; injected truth labels are stored separately for evaluation. One upstream flow meter cannot establish exact leak location or distinguish every equipment and meter fault.

SQLite schema 6 adds flow windows, incident evidence and daily totals. Measurements carry the calibration and commanded pump duration at sample time. The **Flow monitoring & water accounting** panel distinguishes:

- Total metered water, pump-on volume, expected pump volume and uncommanded flow.
- Estimated crop application, suspected high-flow excess, and potential loss (uncommanded flow plus unverified excess).
- Unavailable meter windows and unmetered pump seconds. Missing volume remains unknown.
- Daily IST consumption, monitored cumulative totals and per-run planned versus measured volume and reconciliation. Prior controller records remain available as legacy history, and any existing daily budget consumption is carried forward.

All metered consumption, including off-flow, reduces the daily water allowance. Pump-on high-flow surplus above expected is withheld from the applied-water estimate; moisture observations correct the estimated root state. Actual simulator field water is generated separately so meter faults can be exercised without fabricating measured irrigation. Protective stops and all fault scenarios are simulation-only until physical integration.

To try the workflow, select a dry scenario for a pump run, or select unexpected flow while idle. Observe startup and persistence in the flow panel, then restore normal flow and wait for recovery before explicitly resetting a protective fault. The independent history includes injected labels, observed conditions and confirmed outcomes for later validation.

## Phase 0 — Bridge communication

The board-side runtime continues to check both directions of the onboard Bridge, with no external sensors required.

- `python/main.py` runs on the UNO Q's Linux processor. It sends an integer ping every two seconds and checks the value returned by the MCU.
- `sketch/sketch.ino` runs on the STM32. It echoes pings and independently sends a heartbeat with a counter and MCU uptime every three seconds.
- Each received ping triggers a brief double-beating heart on the built-in LED matrix at brightness level 2 of 7. The animation runs without delaying heartbeat transmission.

In the App Lab Python console, expect repeating messages such as:

```text
Vayumitra Phase 0: Bridge test
[Python -> MCU -> Python] Ping 1: OK
[MCU -> Python] Heartbeat 4, uptime=12000 ms
```

The heartbeat counter may start above 1 because the sketch can start before Python. Phase 0 passes when both messages continue to appear on the physical UNO Q.

**Hardware verification:** Phase 0 passed on the UNO Q named `tommy` using Arduino App Lab 0.13.0 over USB. The Python console showed repeated successful pings and independent MCU heartbeats at 3000, 6000 and 9000 ms of uptime.

## Local development and deployment

This Git repository is the local source of truth. The board runs its own copy of the App in `/home/arduino/ArduinoApps/vayumitra`. Saving a file on the PC does not automatically update that copy.

### Using Arduino App Lab

Connect the UNO Q over USB, select the board, and open the existing Vayumitra app. For a small change, copy the contents of the modified local file into the corresponding App Lab editor, save it, and click **Run**. App Lab writes the source to the board and handles the firmware build and Python launch. The CLI workflow below is better suited to transferring multiple files as the project grows.

### USB deployment from Windows (ADB)

Connect the UNO Q with a USB-C data cable. From this repository in PowerShell, check the connection and deploy your current local files with:

```powershell
.\.cache\platform-tools\adb.exe devices
.\deploy.ps1
```

The deployment script builds the React production assets before stopping the running Vayumitra app, transfers the application files and generated assets, verifies every uploaded file against its local SHA-256 hash, and restarts the app through the board's App CLI. You do not need to commit changes first. Install the frontend dependencies with `npm.cmd --prefix frontend ci` before deploying. The script preserves board runtime data and caches. Deleted local source files are not automatically removed from the board.

If multiple ADB devices are connected, select the UNO Q explicitly using `./deploy.ps1 -Serial <device-serial>`.

ADB is installed locally under `.cache/platform-tools`, which is ignored by Git. To recreate that installation after cloning the repository or clearing the cache, download the official Windows Platform-Tools package and extract it:

```powershell
New-Item -ItemType Directory -Path .cache -Force | Out-Null
curl.exe --fail --location --output .cache\platform-tools-windows.zip https://dl.google.com/android/repository/platform-tools-latest-windows.zip
Expand-Archive -LiteralPath .cache\platform-tools-windows.zip -DestinationPath .cache
```

The script also supports an `adb.exe` already installed on your PATH. To open a board shell or follow the app's Python logs directly:

```powershell
.\.cache\platform-tools\adb.exe shell
.\.cache\platform-tools\adb.exe shell arduino-app-cli app logs user:vayumitra --follow
```

The CLI builds and flashes the C++ sketch onto the STM32 and starts `python/main.py` under Linux. That entry point serves the built React files and the API on port 8000 while running the existing Arduino Bridge loop. Run `./deploy.ps1` when a meaningful change is ready for board testing, in line with the deployment policy in [TASK.md](TASK.md).

### Access the dashboard from a phone

Connect the phone and UNO Q to the same Wi-Fi network, or connect the UNO Q to the phone's hotspot. Find the board's current Wi-Fi IPv4 address over USB:

```powershell
.\.cache\platform-tools\adb.exe shell ip -4 -brief addr show wlan0
```

Open `http://<board-ip>:8000` in the phone's browser. The latest observed address of the current board, Pandu, is `http://10.124.161.87:8000`. Phone access on this network has yet to be tested. If the board changes networks or reconnects, check its address again. The dashboard and API run on the UNO Q, which needs power and a reachable local network connection to serve the phone. The PC can be disconnected. A secured board-hosted Wi-Fi access point is planned for phone access without a router or internet. SMS/call/keypad interactions will use compatible 2G coverage, and OLED/buzzer will provide local feedback in a later stage.

See the official [Android Platform-Tools download](https://developer.android.com/tools/releases/platform-tools), [App CLI guide](https://docs.arduino.cc/software/app-lab/cli/cli) and [Bridge API reference](https://docs.arduino.cc/software/app-lab/bridge/bridge-api).
