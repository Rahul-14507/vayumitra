# VayuMitra — Farm-Scale Water Intelligence

**Product:** Predictive Irrigation and Leak-Aware Scheduling
**Target:** Arduino UNO Q (4 GB), Qualcomm Linux MPU + STM32 MCU
**Prototype:** One configurable irrigation zone, two soil depths, locally hosted application, validated simulation and physical tabletop rig.
**Indicative hardware cost target:** ₹2,500–₹7,000; actual bill of materials to be confirmed.

[TASK.md](TASK.md) is the implementation tracker. [README.md](README.md) documents setup and the current working software. The plan builds on the existing verified deployment, weather integration and digital twin.

## 1. Objective and deliverables

Build an offline-first irrigation decision system that determines **when, where and how much to irrigate**, combining soil-moisture readings, crop stage, weather/ET, rainfall and irrigation system condition. The digital twin is the supporting predictive and simulation engine, not the product's entire purpose.

| Product requirement | VayuMitra approach |
|---|---|
| Sensor fusion, missing/drifting readings | Two-depth moisture, BME280, rainfall and flow observations; quality flags, calibration, fallback and state correction |
| Root-zone water deficit and short-term demand | Layer-aware soil-water balance, crop-stage Kc and ET estimate |
| Optimize timing and allocation under limited water/pump availability | Single-zone scheduling with water budget, calibrated flow, pump constraints and scenario comparison; multi-zone allocation is future scope |
| Detect leaks, blocked emitters and sensor faults | Expected-vs-observed flow, command state and persistence checks; classify suspected anomalies, not guaranteed fault localization |
| Offline-first alerts and explanations | Local OLED/buzzer, GSM SMS/calls where coverage exists, web dashboard on local network |
| Decision-support application | Sensor/mock ingestion, field/zone view, irrigation recommendations/schedule, anomaly alerts and water-use report |
| Evaluation | Fixed moisture threshold and calendar scheduling baselines; water use, stress/yield proxy, schedule accuracy, anomaly precision/recall, missing/noisy data robustness |

## 2. Scope and decisions

- One irrigation zone with shallow and deep probes in the same soil profile, not two zones.
- Reuse tomato and Wadule, Maharashtra as existing illustrative crop/location defaults until final pilot parameters are selected.
- Physics-based predictive model; no mandatory ML for scheduling. Webcam-assisted crop-stage estimation is a candidate feature, with manual crop-stage entry as fallback; final webcam workflow is not yet confirmed.
- No cloud dependency for local sensing, state updates, scheduling or pump safety. Full dashboard runs on UNO Q Linux.
- Software/mock workflow first; integrate hardware after the software is functional, followed by physical validation.
- No separate soil temperature probe, wind sensor or tank-level ultrasonic sensor in the current hardware scope. Solar cell is an intensity sensor only, not a power source.

## 3. Hardware and measurement contract

| Component | Role |
|---|---|
| BME280 | Air temperature (°C), relative humidity (%), atmospheric pressure (hPa) |
| Soil moisture sensor ×2 | Shallow and deep moisture in one zone; record probe depth, raw value and calibrated volumetric moisture |
| Raindrop sensor | Detect rain/wetness and trigger the rain gauge |
| Ultrasonic sensor | Measure water-surface distance in the rain collection bottle only |
| Relay channel 1 | Pump power switching |
| Relay channel 2 | Ultrasonic sensor power switching for rain gauge sampling |
| Solar cell | Calibrated relative solar intensity proxy; not powering the device |
| Webcam | Crop observation; potential crop-stage estimation |
| Arduino UNO Q | STM32 acquisition/control and Linux storage/model/application |
| SIM800L | SMS, voice calls and optional GPRS on compatible 2G network |
| Flow sensor | Flow rate (L/min) and delivered water (L), anomaly input |
| Pump | Irrigate the single zone |
| Buzzer | Local anomaly/status alert |
| 1.3-inch OLED | Local readings, recommendations and alerts |
| Breadboard and jumper wires | Prototype interconnects |

Confirm sensor/module variants, pins, logic levels, ADC input conditioning, I2C addresses, flow pulse capture, UART modem interface and relay ratings before wiring. Use an appropriate regulated supply for each load; SIM800L needs a supply capable of transmit bursts. Do not drive pump, relay coils or solar-cell voltage directly from unprotected MCU pins. Verify relay defaults, flyback protection where applicable, common grounding and pump power isolation. No final wiring or power design is assumed. Provide a suitable external supply; no solar power claim.

### Rain gauge

1. Raindrop sensor detects wetness and starts a sampling session.
2. Relay channel 2 powers the ultrasonic module for each measurement; allow stabilization and collect filtered readings.
3. Measure distance to the water surface from the top of the cut bottle every 5–10 minutes while rain/wetness persists; deactivate the module between measurements. The interval is configurable.
4. Convert distance change to collected volume using the calibrated container geometry, then rainfall depth in mm using the collection opening area. For a straight cylindrical container with same catchment and storage area, depth change equals rainfall depth.
5. Record observed rainfall increments, timestamps and quality; do not count existing water repeatedly. Detect overflow, blind-zone readings, unexpected negative changes and drainage/reset events. Wetness alone is not rainfall quantity; define a dry/stop timeout and capture a final reading if feasible.
6. Feed measured rainfall to the current/past water balance and forecast rainfall to future scenarios without double counting.

Calibration: compare known poured volumes and independent measured depth; test splash, condensation, wet sensor persistence, container shape and gauge reset. If gauge is unavailable, label rainfall estimates/unknowns rather than inventing zero rainfall.

## 4. Architecture

```
 BME280 | shallow/deep probes | solar cell | rain detector
 ultrasonic rain gauge | flow sensor | SIM800L | OLED/buzzer
 pump relay | gauge-power relay
                  |
         STM32 real-time I/O
   sampling, pulse counting, rain sessions,
   buffering, relay fail-safe and local protection
                  |
           Arduino Bridge (RPC)
                  |
         UNO Q Linux / Debian
   SQLite + weather sync + sensor quality
   digital twin / ET / deficit / scheduling
   flow anomaly analysis + alerts + water reports
   FastAPI + React local dashboard
                  |
    Wi-Fi/LAN or phone hotspot (if available)
    GSM via modem (SMS/calls, optional GPRS)
    Webcam via suitable board interface
```

The MCU/Linux division is proposed; confirm modem and display control integration before implementation. Keep relay control and sampling responsive across app/network interruptions. Preserve the verified Bridge heartbeat and LED indication. Store timestamps, unit, source, quality, calibration and sequence IDs. Separate mock and physical data, never silently substitute simulation for a failed real sensor. Use persistent SQLite with migrations preserving existing history.

## 5. Connectivity and farmer experience

| Mode | Weather/ET | Interaction and alerts |
|---|---|---|
| Wi-Fi / connected commercial farm | Live provider forecast and reference ET where available; local measurements correct model | Full dashboard over reachable LAN, local alerts; optional SMS/calls |
| No Wi-Fi, compatible 2G mobile data | Attempt periodic compact weather sync via SIM800L GPRS, if networking/API transport and carrier support are validated; otherwise local/cached estimates | SMS status/alerts and call notification; local display and buzzer |
| 2G voice/SMS only | Valid cached forecast or local ET and observed rainfall | SMS status/alerts, call notification, OLED/buzzer |
| No network at all | Local computation, sensor observations and valid cache only | OLED/buzzer; queue alerts when useful, no remote delivery |

No Wi-Fi does not imply no cellular coverage. SIM800L is 2G-only; test the selected SIM/carrier, voice/SMS, data, authentication and HTTPS compatibility at the actual location. Do not promise calls/SMS with no cellular signal. Calls are initially notification only; spoken content or call-based command handling would need additional design and validation. Prefer basic SMS status/alerts first; any pump-control commands require authentication, anti-replay, local interlocks and explicit approval.

The existing phone-hotspot/LAN dashboard path remains valid for connected users and pilot testing. A board-hosted AP is optional and unverified; without a local link a phone cannot reach the web app. Maintain local clock/timestamps without internet, avoid blocking on sync, preserve valid cache on failures, show connectivity/data age and respect provider retention restrictions. Keep secrets server-side.

## 6. ET, dual-depth digital twin and demand

- Reuse independent Google Weather and Open-Meteo forecast caches and the existing tomato water-balance engine. Compare providers on aligned valid times; select a primary after evaluation.
- Connected mode: use valid reference ET forecasts (e.g. Open-Meteo ET0) or compute FAO Penman–Monteith if all required inputs/credible estimates exist. Current implemented comparison uses Hargreaves for both providers; connected ET changes are planned, not complete.
- Offline mode: do **not** drop ET. Estimate daily ET0 with Hargreaves–Samani from observed daily min/max/mean temperature, date and latitude-derived extraterrestrial radiation. If insufficient history, use clearly labelled conservative estimates or last valid data, increasing uncertainty. No wind sensor required. Solar-cell signal remains a relative intensity proxy until calibrated; do not claim measured radiation or full Penman–Monteith accuracy. Validate offline ET against reference data.
- Crop ET = ET0 × stage-specific Kc; retain cited FAO parameters (see README). Allow manual crop stage; camera output cannot override without validation.
- Treat shallow and deep moisture as distinct observations; calibrate each and use representative layer thickness/root distribution when deriving root-zone storage. Current twin averages two probes; update this before claiming layer-aware estimation.
- Water balance in mm: storage change = effective rain + applied irrigation − actual crop ET − runoff − drainage. Use flow-derived applied irrigation volume and zone area; 1 mm over 1 m² equals 1 L. Avoid double counting rainfall or irrigation. Estimate root-zone deficit, stress and near-term demand.
- Correct state using quality-weighted observations, residual checks and bounded corrections; model-only fallback when one/both probes fail, with reduced confidence. Preserve model assumptions, source ages, uncertainty, predicted vs observed moisture.
- Forecast horizon and sensitivity cases should adapt to available inputs; do not present local estimates as live forecasts or sensitivity bounds as calibrated probabilities.

Reference: [FAO-56 meteorological data and missing-input ET methods](https://www.fao.org/4/x0490e/x0490e07.htm), [crop coefficients](https://www.fao.org/4/x0490e/x0490e0b.htm), [soil water stress](https://www.fao.org/4/x0490e/x0490e0e.htm).

## 7. Irrigation scheduling, control and leak awareness

Simulate no irrigation, irrigate now, delay and split irrigation under the same initial state and weather assumptions. Compare stress/deficit, water use, expected rain, drainage and uncertainty. Reject infeasible schedules using configured water allowance, pump capacity, permitted windows, maximum run time and minimum off time. Rank feasible schedules by crop-water protection and water efficiency; report recommended start, duration, target litres/mm, reason, uncertainty and next-best option.

Flow monitoring: calibrate pulses per litre; learn/define expected flow per pump state, allow startup transients, flag persistent low/no flow, high flow and unexpected flow with pump off. Potential leak/blockage/pump/sensor faults are ambiguous with one flow meter and no line-pressure sensor; ambient BME280 pressure is not irrigation line pressure. Report suspected anomaly and severity, not exact localization. Track delivered vs planned volume and flag discrepancy. Fault detection depends on meter placement and faults affecting measured flow.

Use a mock pump/controller first. Validate relay fail-off on startup, maximum runtime, no-flow stop, manual emergency stop, stale command handling and restart behavior before real automatic actuation. Recommend/confirm mode can be demonstrated until interlocks are tested. Water availability is configured/estimated; no tank-level sensor.

## 8. Software and UI

Reuse current FastAPI, SQLite, React/Vite, App Lab and USB ADB deployment. Extend existing models, simulator, storage, weather and twin modules without breaking historical records. Add separable scheduler, flow anomaly detector, pump command/acknowledgment, rainfall processing, connectivity/modem and alert/report services. Proposed API/UI features: single field zone with shallow/deep readings and twin state, ET/rain/deficit sources, irrigation schedule and explanation, actual vs planned litres, pump status, anomalies, data quality and connectivity, water-use history/report. Offline alerts remain useful without the web UI.

## 9. Validation and acceptance testing

Replay identical initial state/weather/soil assumptions for predictive scheduler, fixed-moisture threshold and calendar-based irrigation (same crop protection constraint and water budget); distinguish measured results from simulation. Report total litres/mm, crop stress time or deficit proxy (not actual yield without data), schedule accuracy against defined reference, predicted moisture MAE/RMSE, anomaly precision/recall with labelled fault events and missing/noisy/drifting sensor robustness. Also test rain-gauge depth error, flow volume error, local-vs-reference ET, stale/missing forecasts, power/network loss, GSM availability, safe pump stop and restart, and storage recovery. Record assumptions and sample counts.

End-to-end acceptance test: verify connected forecasts and recommendations, two-depth readings and rainfall measurements, simulated/physical pump operation, delivered volume and injected flow anomalies, and alert delivery under 2G if available. Disable internet to verify local operation and estimated ET. Record baseline comparisons. Label mock versus hardware and unverified features clearly.

## 10. Implementation and outstanding choices

Follow TASK.md: retain completed deployment, storage, weather and core twin foundations; next adapt the data contract and simulator, then ET/dual-depth model, irrigation scheduler/control, anomaly and communication services, dashboard/reporting, physical integration, evaluation. Confirm final crop/location, actual sensor/relay/modem/pump variants, soil depths/layer parameters, bottle dimensions/catchment, flow meter placement, calibration, secure controller policy, 2G SIM/network, offline clock, webcam role and solar-cell calibration. Keep multi-zone automation, satellite rainfall, extra sensors and full agronomic interventions outside the current MVP.
