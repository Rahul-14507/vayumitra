# Climate-Resilient Farm Decision Twin: Project Plan

Use [TASK.md](TASK.md) for the current implementation order, milestone status and deployment conventions. The sections below retain the original project research and design details.

**Problem statement:** Agriculture PS-05, Climate-Resilient Farm Decision Twin for Heat, Drought and Heavy Rain
**Hardware:** Arduino UNO Q (4 GB), Linux MPU (Qualcomm QRB2210) + STM32U585 MCU
**Core idea:** an **offline-first** plot-level digital twin that runs on the board in the field, is corrected by real sensor readings, and syncs weather data whenever connectivity is available.

---

## 1. What we are building

A device that sits in a plot and does four things:

1. **Senses** soil moisture, soil temperature, air conditions and rain presence.
2. **Simulates** the plot (soil water balance, heat and water stress) forward over the forecast horizon, with uncertainty.
3. **Compares actions** (irrigate now vs later, mulch, drain, shift field operations) under limited water, labour and budget.
4. **Explains** the ranking: assumptions, confidence, trade-offs, and how stale the weather data is.

It works with no internet. Internet is used only to refresh forecasts and satellite rainfall when available.

### Why this fits the statement

| Statement requirement | How we cover it |
|---|---|
| Plot-level twin from weather, soil, crop stage, water, operations | Water-balance + stress model, one crop, per-plot config |
| Heat, water-stress, waterlogging risk over a horizon | Risk timeline from ensemble forecast |
| Simulate irrigation timing, drainage, mulching, operations | Action simulator on top of the same model |
| Rank under water, labour, budget, forecast uncertainty | Constraint-based ranker (see section 6) |
| Explain assumptions and confidence | Explanation layer + ensemble spread |
| Baseline comparison, error, lead time, sensitivity | Evaluation plan (section 9) |
| Physical sensors optional | Our extra: sensors correct the model |

---

## 2. Scope decisions (to keep it finishable)

- **One crop** (pick one: rice or tomato). Defensible agronomy beats broad coverage.
- **One plot** modelled, but code takes plot config so more can be added.
- **Water-balance model, not a full crop simulator.** Soil water bucket + stress coefficient + simple stage logic.
- **ML only where it earns its place** (bias-correcting forecast, optional). The core is physics-style modelling.
- Everything user-facing runs on the board.

---

## 3. System architecture

```
                 (when online only)
   Google Weather API        Satellite rainfall (observed)
          \                     /
           v                   v
      +-----------------------------+
      |   Sync service (Linux)      |  fetch -> validate -> cache in SQLite
      +-----------------------------+
                    |
+-------------------v------------------------------------+
|  LINUX SIDE (QRB2210, Debian)                          |
|  - SQLite (readings, forecasts, satellite, runs)       |
|  - Twin engine (water balance, stress, ensemble)       |
|  - State correction from sensor data                   |
|  - Action simulator + constraint ranker                |
|  - Explanation + report generator                      |
|  - Web app (API + PWA), served locally                 |
+-------------------^------------------------------------+
                    | Bridge (RPC)
+-------------------v------------------------------------+
|  STM32 SIDE (real-time)                                |
|  - Fixed-rate sensor sampling                          |
|  - Raindrop sensor wet/dry detection                   |
|  - Sanity checks, buffering                            |
|  - Keeps logging even if Linux is down                 |
+-------------------^------------------------------------+
                    |
   Soil moisture, soil temp, BME280, raindrop sensor, (wind, light)

   Farmer's phone (mobile hotspot) <-- HTTP over hotspot --> web app on the board
   The same hotspot also gives the board internet for weather sync
```

### Why both chips (the argument for the judges)

- **STM32:** hard-timed sampling and rain wet/dry detection. Buffered observations continue during Linux reboot, update or load within the implemented retention capacity.
- **Linux:** database, simulation, ensemble runs, web interface, sync.
- Demo this live: stop the Linux app, show the STM32 still logging, restart Linux, show data backfilled.
- Be honest in the pitch: a Raspberry Pi + microcontroller could also do this. Our claim is one board, less wiring, and control/logging that survives the AI side failing.

---

## 4. Hardware

### 4.1 Core
- Arduino UNO Q (4 GB variant)
- Powered USB-C hub (needed for USB devices and power at the same time)
- Weatherproof enclosure, cable glands

### 4.2 Sensors

| Sensor | Purpose | Notes |
|---|---|---|
| Capacitive soil moisture, 2 depths | Ground truth for the water balance | Not the resistive type (corrodes). Needs per-soil calibration. |
| DS18B20 (waterproof) soil temperature | Root-zone temperature, heat stress | 1-Wire, cheap |
| BME280 | Air temp, humidity, pressure | Falling pressure gives an offline storm cue |
| Raindrop sensor | Rain presence and onset | Wet/dry indication; rainfall depth comes from weather forecasts or external observations. |
| Anemometer (optional) | Wind, evapotranspiration | Add if time allows |
| Light sensor (optional) | Rough proxy for solar radiation | Only a proxy |

Before wiring: check the UNO Q's logic levels (3.3 V) and ADC resolution/reference, and confirm the Qwiic/I2C options for the BME280.

### 4.3 Power
- Field power is likely solar + battery via the VIN input (7-24 V) or USB-C 5 V.
- **Measure real draw** (Linux + Wi-Fi + sensors) before sizing the panel and battery. Do not assume.
- Lower-power options to test: Wi-Fi off between syncs, reduced CPU frequency.

---

## 5. Data sources

| Source | Used for | Notes |
|---|---|---|
| **Google Maps Platform Weather API** | Forecast: hourly up to 240 h, daily up to 10 days; current conditions; 24 h hourly history | Call from our own server code, keep the key off the client. Hourly results are paged (24 h per page by default), so set `pageSize` and follow `nextPageToken`. A no-cost demo key exists for prototyping with daily quota limits. |
| **Open-Meteo** | Hourly forecast, including reference evapotranspiration and solar radiation | Used alongside Google for comparison, with independent SQLite caching. |
| **Satellite rainfall** (candidate: NASA GPM IMERG) | Observed rainfall since last sync, to correct the soil water balance | Observation, not forecast. Confirm latency, resolution, access (likely needs a NASA Earthdata login) and India coverage before committing. IMD products are an alternative to check. |
| **Local sensors** | Ground truth | Highest trust for the plot itself |
| **Public soil / crop parameters** | Field capacity, wilting point, Kc by stage, stress thresholds | Use published FAO-56 style values, cite them in the report |

Google Maps Weather and Open-Meteo are both integrated as independent forecast providers for comparison. The primary provider will be selected after evaluation.

Reality check on "real time": nothing is live in the field. Every external value is stored with a **fetched-at timestamp**, and the UI always shows data age.

---

## 6. The twin

### 6.1 State
Per plot: root-zone soil water (mm), crop stage, soil temperature, accumulated stress, plus config (soil type, root depth, crop, area, irrigation capacity).

### 6.2 Daily/hourly model
- **Reference evapotranspiration** uses the shared FAO-56 Hargreaves method for both providers in Stage 5, enabling direct forecast comparison. Penman-Monteith can be evaluated when the necessary inputs are available for both.
- **Crop ET** = reference ET x crop coefficient (by stage).
- **Water balance:** soil water(t+1) = soil water(t) + rain + irrigation - crop ET - runoff - drainage.
- **Water stress coefficient** from available water vs threshold.
- **Heat stress** from temperature thresholds by stage (for example flowering sensitivity).
- **Waterlogging risk** screens storage between field capacity and saturation, with an assumed drainage rate. Field calibration and persistence thresholds can be refined during sensor evaluation.

### 6.3 Uncertainty
- Initial Stage 5 sensitivity cases perturb rainfall, ET and temperature, with wider ranges as forecast age increases. They return an hourly risk timeline and bounds. Calibrated probabilistic ensembles remain a later evaluation task.

### 6.4 Sensor correction (the key feature)
- Each time soil moisture is measured, compare with the model state and **nudge** the state toward the measurement (start with a simple gain-based update; upgrade to an ensemble Kalman-style update if time allows).
- Log the innovation (measurement minus model) as a quality metric.
- External rainfall observations, if available, can support replay over an offline gap. The raindrop sensor indicates rain occurrence; forecasts supply quantitative rainfall in the initial model.

### 6.5 Action simulator
Actions to compare, each run through the same model and ensemble:
- No action (baseline)
- Irrigate now / delay / split
- Drainage priority (when waterlogging risk)
- Mulching (reduces evaporation, parameterised)
- Shift field operations (spraying, harvest, weeding) away from risk windows

### 6.6 Ranker
- Inputs: water available, labour hours, budget, forecast uncertainty, risk tolerance.
- Score = expected stress reduction minus cost/penalties, with constraint checks.
- Show best action, runner-up, what changes the ranking (sensitivity), and a confidence statement.

### 6.7 Explanation layer
Template-driven text first (reliable), for example: "Irrigating tonight beats waiting because heat stress at flowering is likely (68% of runs) and rain is not expected before Friday (forecast fetched 14 h ago)." An LLM is optional and not needed.

---

## 7. Connectivity design

### 7.1 Prototype decision
The UNO Q joins the **farmer's mobile hotspot**. That one link gives the board internet access (for weather and satellite sync) and lets the phone reach the **web application hosted entirely on the board** over plain HTTP. No cloud server, no public address.

```
 Farmer's phone (hotspot ON)
   |  \-- phone browser --> http://<board-ip>:<port>   (dashboard on the board)
   |
   +-- shares mobile data --> UNO Q --> Google Weather API / satellite rainfall
                               (hosts the app, stores everything locally)
```

### 7.2 What the board has
- Wi-Fi 5 dual-band and Bluetooth 5.1, onboard antennas.
- USB-C host/device (USB devices need the powered hub).
- No cellular and no LoRa onboard.

### 7.3 Why host on the board
- Works when the phone has no mobile data, as long as the hotspot is on: the dashboard, twin and cached forecast still work.
- The board sits behind the phone's NAT, so a cloud-hosted app could not call it. It would need polling or a persistent outbound connection, plus a server to run.
- Fewer moving parts to fail during a demo.

### 7.4 Behaviour requirements
1. **Auto-reconnect:** save the hotspot as a known network; rejoin automatically and retry quietly when it is absent.
2. **Never block on the network:** the STM32 keeps sampling, and Linux keeps logging and simulating whether or not the hotspot is present.
3. **Finding the board:** hotspots hand out changing IPs, and `.local` names often fail in Android browsers. Show the IP on the LED matrix, expose it in a small status endpoint, and try a reserved IP if the phone allows it.
4. **Sync:** run only when the hotspot is up and an internet check passes. Fetch forecast (paged), history and satellite rain; validate; store with a fetched-at timestamp. A failed fetch never overwrites good cached data.
5. **Data age:** the UI and ranker always show forecast age; older forecasts widen uncertainty.
6. **Security (prototype level):** HTTP is acceptable on a private hotspot. Require a simple token for any endpoint that changes settings. The Google API key stays on the board, never sent to the browser.
7. **Time:** keep correct time without internet (RTC module, or time pushed from the phone) because every reading and forecast is timestamped.

### 7.5 Things to test early
- Phone hotspot behaviour: auto-off when no device is connected, 2.4 GHz vs 5 GHz default, and **client isolation** (some hotspots block devices from seeing each other).
- Reconnect after hotspot off/on and after board reboot.
- Browser access from the phones you will demo with (Android and iOS).
- Board and phone distance range in a real field.
- Power draw with Wi-Fi active.

### 7.6 Future work (not in the prototype)
- Board-hosted **access point** so no phone hotspot is needed (untested on the UNO Q; also check AP + client at the same time).
- **4G USB dongle** through the powered hub for fixed installations.
- **LoRa or SMS** gateway for short alerts.
- **BLE** for small status messages.

---

## 8. Software modules

| Module | Runs on | Notes |
|---|---|---|
| `sampler` | STM32 | Timers, interrupts, buffering, plausibility checks |
| `bridge` | Both | RPC for readings and commands; resend on reconnect |
| `store` | Linux | SQLite schema: readings, forecasts, satellite, state, runs, config |
| `sync` | Linux | Weather API + satellite fetchers, retry/backoff, cache |
| `twin` | Linux | Water balance, stress, stage logic |
| `ensemble` | Linux | Perturbation + batch runs |
| `assimilate` | Linux | Sensor correction |
| `actions` | Linux | Scenario definitions and runner |
| `ranker` | Linux | Constraints, scoring, sensitivity |
| `explain` | Linux | Text generation from results |
| `api` + `web` | Linux | Local API and PWA (timeline chart, scenario compare, report) |
| `eval` | Laptop/Linux | Backtests and baseline comparison |

Suggested stack: Python (FastAPI or Flask, NumPy, SQLite) on Linux; Arduino/Zephyr C++ on the STM32; a simple PWA front end.

---

## 9. Evaluation (maps to the statement)

1. **Baseline:** weather-threshold alerts and a simple water-balance model without sensor correction.
2. **Prediction error:** soil moisture predicted vs measured (MAE/RMSE), with and without sensor correction.
3. **Rain forecast check:** compare forecast rain occurrence against the raindrop sensor; compare depths with external rainfall observations if available.
4. **Warning lead time:** how many hours before a stress or waterlogging event the twin flags it, vs baseline.
5. **Scenario sensitivity:** vary forecast error, water limit, budget; show how rankings change.
6. **Decision quality:** on replayed historical periods, compare the outcome of following the ranked action vs baseline (in simulated stress-days avoided).
7. **Offline test:** run with the network off for several days and show the degradation is graceful.

If there is not time for a long field logging period, use public historical weather plus soil data for backtests and use the physical rig for the live demo.

---

## 10. Phases

| Phase | Goal | Done when |
|---|---|---|
| 0. Setup | Board running, App Lab working, repo | Hello-world through Bridge (STM32 to Linux) |
| 1. Sensing | Sensors wired and calibrated, STM32 sampling | Clean readings logged to SQLite |
| 2. Core twin | Water balance + stress on synthetic weather | Matches hand calculations |
| 3. Weather data | Google API sync and cache, satellite rain | Forecast stored, paged correctly, data age shown |
| 4. Connectivity | Board joins the phone hotspot, serves the app, syncs weather | Phone opens the board-hosted UI over the hotspot; auto-reconnect works |
| 5. Assimilation + ensemble | Sensor correction, uncertainty | Error drops vs uncorrected model |
| 6. Actions + ranker | Scenarios, constraints, explanation | Ranked report for a test day |
| 7. Evaluation | Backtests and baseline comparison | Metrics table and plots |
| 8. Polish | UI, report export, offline demo | Rehearsed end-to-end demo |

Cut order if time runs short: optional sensors, EnKF upgrade, satellite rain, mulching and operation-shift actions.

---

## 11. Demo script (5 minutes)

1. Device in a pot or tray of soil with sensors, no internet.
2. Phone connects to the board and opens the dashboard.
3. Show the twin state, forecast age, and risk timeline.
4. Pour water on the soil or wet the raindrop sensor; readings update and soil moisture corrects the model.
5. Change constraints (less water, less labour): the ranking and explanation change.
6. Kill the Linux app: STM32 keeps logging. Restart: data backfills.
7. Show the baseline vs twin comparison chart.

---

## 12. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Phone hotspot quirks (auto-off, client isolation, changing IP) | Phone cannot reach the board | Test on demo phones early; show IP on LED matrix; USB tether as backup |
| Board fails to rejoin hotspot | No sync or UI | Saved network + retry loop; keep sampling regardless |
| Cannot get live satellite data reliably | Weaker rainfall-depth validation | Use provider forecasts, raindrop detection and soil moisture; log source status. |
| Forecast API quota/key limits | Sync fails | Cache aggressively; one fetch per sync; backup demo dataset |
| Sensor calibration drift | Bad corrections | Calibrate per soil, log innovations, flag outliers |
| Agronomy parameters wrong | Judges question realism | One crop, cited parameters, state assumptions in the UI |
| Power draw too high for solar | Field story weak | Measure early; duty-cycle Wi-Fi; state limits honestly |
| Scope creep | Unfinished demo | Follow cut order in section 10 |

---

## 13. Open questions to settle before building

1. Which crop, and which region/season for the demo?
2. Hackathon length and team size and skills (hardware, web, modelling)?
3. Connectivity: decided for the prototype (board joins farmer hotspot, app hosted on the board). Remaining: how the phone finds the board IP, and which phones to demo on.
4. Do we need an RTC module, or will time be pushed from the phone?
5. Is a satellite rainfall feed worth the integration time alongside weather forecasts and raindrop detection?
6. Are we allowed to use the UNO Q if the statement implies a generic simulator? (Confirm with organisers if it matters for judging.)
