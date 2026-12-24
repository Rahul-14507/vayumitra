# VayuMitra — Farm-Scale Water Intelligence

**Product:** Predictive Irrigation and Leak-Aware Scheduling
**Prototype platform:** Arduino UNO Q (4 GB), Qualcomm Linux MPU + STM32 MCU
**Prototype:** One configurable irrigation zone, two soil depths, locally hosted application, validated simulation and physical tabletop rig.
**Indicative prototype hardware cost:** ₹2,500–₹7,000, pending the bill of materials. Production costs depend on the selected configuration.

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

### Production hardware selection

Use the UNO Q to prototype the full range of operating scenarios on one board. Choose production microcontrollers and optional microcomputers for each farm after confirming the farmer’s workflow, available devices, connectivity, local processing, memory and power requirements.

- With no network or phone, evaluate a standalone microcontroller with calibrated local watering rules, a rain hold, metered limits, physical start/stop/reset controls and local fault indications. Setup and recovery must also work without a phone.
- With a basic phone, add a compatible modem where coverage permits. SMS and calls alone need no Linux computer.
- With local wireless access, choose hardware capable of serving the required dashboard even when internet service is unavailable.
- For commercial reporting, predictive modelling or image analysis, size the compute and storage to the workload. An offline farm may also need a microcomputer for these features.

Keep pump protection local in every configuration. Validate the chosen scheduling method on the target hardware. The detailed components, software stack and processor assignments below describe the prototype.

### Single-zone prototype

- One irrigation zone with shallow and deep probes in the same soil profile, not two zones.
- Reuse tomato and Wadule, Maharashtra as existing illustrative crop/location defaults until final pilot parameters are selected.
- Physics-based predictive model; no mandatory ML for scheduling. Daily camera-based crop-stage estimation, visual stress screening and crop monitoring; manual crop-stage entry remains available.
- No cloud dependency for local sensing, state updates, scheduling or pump safety. Full dashboard runs on UNO Q Linux.
- Software/mock workflow first; integrate hardware after the software is functional, followed by physical validation.
- No separate soil temperature probe, wind sensor or tank-level ultrasonic sensor in the current hardware scope. Solar cell is an intensity sensor only, not a power source.

## 3. Prototype hardware and measurement contract

| Component | Role |
|---|---|
| BME280 | Air temperature (°C), relative humidity (%), atmospheric pressure (hPa) |
| Soil moisture sensor ×2 | Shallow and deep moisture in one zone; record probe depth, raw value and calibrated volumetric moisture |
| Raindrop sensor | Detect rain/wetness and trigger the rain gauge |
| Ultrasonic sensor | Measure water-surface distance in the rain collection bottle only |
| Relay channel 1 | Pump power switching |
| Relay channel 2 | Ultrasonic sensor power switching for rain gauge sampling |
| Solar cell | Calibrated relative solar intensity proxy; not powering the device |
| Webcam | Several daily crop snapshots for stage estimation, visual stress screening and monitoring |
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

## 4. Detailed UNO Q prototype architecture

### 4.1 System topology

```mermaid
flowchart TB
  subgraph FIELD["Single-zone field hardware"]
    S["BME280 + two soil probes + solar cell"]
    R["Raindrop + ultrasonic gauge"]
    F["Flow sensor"]
    P["Pump + relay"]
    G["Gauge power relay"]
    M["SIM800L"]
    O["OLED + buzzer"]
    C["Webcam"]
  end
  subgraph MCU["STM32 MCU"]
    ACQ["Timed acquisition"]
    RAIN["Rain session manager"]
    FLOW["Flow pulse counter"]
    CTRL["Pump controller / interlocks"]
    MODEM["UART AT modem manager"]
    LOCAL["Local display / alarms"]
    BUF["Event buffer + Bridge"]
    ACQ --> BUF
    RAIN --> BUF
    FLOW --> BUF
    FLOW --> CTRL
    CTRL <--> BUF
    MODEM <--> BUF
    LOCAL <--> BUF
  end
  S --> ACQ
  R <--> RAIN
  RAIN --> G
  F --> FLOW
  CTRL --> P
  M <--> MODEM
  LOCAL --> O
  subgraph LINUX["UNO Q Linux MPU"]
    RPC["Bridge gateway"]
    DB[("SQLite")]
    Q["Calibration / quality"]
    W["Weather sync"]
    ET["ET service"]
    CV["Daily image / vision"]
    T["Digital twin"]
    SCH["Irrigation scheduler"]
    A["Flow anomaly service"]
    N["Alert router"]
    UI["FastAPI / React"]
    RPC <--> DB
    DB --> Q
    Q --> T
    Q --> ET
    W --> ET
    W --> DB
    ET --> T
    CV --> T
    CV --> DB
    T <--> DB
    T --> SCH
    SCH --> RPC
    SCH --> DB
    RPC --> A
    A --> N
    A --> DB
    N --> RPC
    DB <--> UI
    UI --> RPC
    RPC <--> W
  end
  BUF <-->|"Arduino Bridge RPC"| RPC
  C --> CV
  W <-->|"Wi-Fi or validated GPRS"| WEATHER["Forecast providers"]
  UI <-->|"LAN / board Wi-Fi AP"| PHONE["Dashboard"]
  M <-->|"GSM SMS / voice / keypad"| FARMER["Farmer phone"]
```

The STM32 owns physical outputs and time-critical sensing. Linux owns the predictive model, storage, vision and web application. No internet does **not** mean Linux is unavailable: the full local scheduler continues on Linux. If Linux itself fails, fresh predictive schedules are unavailable, but STM32 safety, acquisition, basic GSM commands/status and local alerts can continue within implemented capabilities.

### 4.2 Module boundaries

| Module | Processor | Inputs | Outputs/responsibilities |
|---|---|---|---|
| Sensor sampler | MCU | BME280, two soil probes, solar cell | Timestamped observations and validity |
| Rain manager | MCU | Raindrop detector, ultrasonic distance | Gauge relay, sampling sessions, distance events |
| Flow counter | MCU | Meter pulse interrupts | Pulse count, rate, delivered volume |
| Pump controller | MCU | Authorized commands and flow interlocks | Relay state, ACK, actual start/stop, fault reason |
| Modem manager | MCU | UART AT responses, message/call requests | Incoming SMS/DTMF, outgoing alerts, registration and GPRS status |
| Local display/alert | MCU | Actual state, cached model summary, faults | OLED status, buzzer |
| Bridge gateway | Both | Typed observations, commands and events | ACK, replay, bounded buffering |
| Storage/quality | Linux | Samples, calibration, events | SQLite history, calibrated inputs, quality flags |
| Weather/connectivity | Linux | Providers, Wi-Fi/AP and modem transport | Valid forecasts, cache and source age |
| ET | Linux | Forecast or local temperature history, Kc | Reference/crop ET, method and uncertainty |
| Digital twin | Linux | Layer moisture, rain, irrigation, ET, crop stage | Root-zone deficit, future state and stress |
| Scheduler | Linux | Twin state, policy and water/pump constraints | Ranked feasible schedules and explanations |
| Anomaly service | Linux | Flow history, pump state, baseline | Suspected fault, evidence and severity |
| Camera/vision | Linux | Several crop images daily | Growth stage, visible stress flags, crop history |
| Reports/alerts | Linux | Schedules, anomalies, water use | Reports, messages and notification requests |
| Web application | Linux | Persisted/latest data, authorized user actions | Dashboard, control, configuration, reporting |

Intended interfaces: BME280 and OLED via I2C (verify addresses), conditioned analog soil/solar readings, raindrop and ultrasonic GPIO (verify signal levels), flow interrupt, relay/buzzer outputs, SIM800L UART, camera via supported Linux camera/USB interface. Exact pins and electrical interfaces are pending verification.

### 4.3 Sampling and processing cadence

| Task | Initial interval |
|---|---|
| BME280, each soil moisture depth, solar cell | 1 minute |
| Raindrop detector | Continuous nonblocking polling |
| Ultrasonic gauge | Every 5–10 minutes during rain; initial/final readings where applicable |
| Flow pulses | Continuous interrupt counting; periodic rate windows, including pump-off monitoring |
| Pump safety | Continuous nonblocking MCU loop |
| Twin and schedule | Every 5 minutes or a material event (rain, irrigation, fault, crop-stage update) |
| Weather sync | Every 30–60 minutes when transport available; respect provider limits |
| Webcam | Several images per day at configurable local daylight times, initially three |
| OLED/buzzer | State/event-driven with periodic status refresh |

Configurable intervals; use actual elapsed times and account for gaps.

### 4.4 Bridge/data sequence

```mermaid
sequenceDiagram
  participant M as STM32
  participant L as Linux gateway
  participant D as SQLite
  participant T as Twin / scheduler
  participant U as Dashboard
  M->>L: Sample / rain / flow / state events
  L->>D: Validate and persist
  L-->>M: ACK persisted event sequence
  D->>T: Observations, prior state, valid weather
  T->>D: Corrected state and ranked schedule
  D-->>U: Status, recommendation, explanation
  opt Automatic run due and authorized
    T->>L: Command with limits and expiry
    L->>M: Validated pump command
    M-->>L: Actual start state / ACK
    M->>L: Flow totals and stop/fault event
    L->>D: Persist actual outcome
    D->>T: Assimilate delivered water and recompute
  end
```

Extend Arduino Bridge RPC with typed observation batches, rain/flow events, pump/safety state, commands and acknowledgments, modem status/messages, display summaries and clock synchronization. Each event identifies schema version, zone, sensor, source, quality, units, boot ID, sequence and timestamp or MCU uptime. Each command identifies its actor, mode, unique ID, expiry, limits and acknowledged outcome. Deduplicate replay by boot/sequence, buffer within explicit capacity during interruption, mark overflow/gaps, and keep the existing heartbeat and LED indication. Never silently substitute simulated readings for missing physical readings.

### 4.5 Persistence and API boundaries

Extend existing SQLite schemas with migrations preserving older records. Proposed logical entities (physical schema to be finalized):

| Entity | Contents |
|---|---|
| Zone/configuration | Soil layers, crop/stage/Kc, area, operating profile, mode, pump constraints |
| Calibration/observations | Sensor ID, raw/calibrated units, timestamp, source, quality |
| Rain sessions | Wetness, distance, increments, overflow/reset |
| Forecast / ET | Fetch/valid times, source, method, confidence |
| Twin/scenarios | State, deficit, correction residuals, candidates and stress |
| Schedule / command / run | Proposed time/volume, authorization, ACK, actual start/stop, volume and reason |
| Flow/anomalies | Rate/volume, expected range, evidence, severity, resolution |
| Alerts/communication | Channel, attempts, delivery status, deduplication |
| Crop images / vision | Image reference, capture time, predicted stage/stress/confidence |

Keep daily images in bounded board-local files with SQLite metadata. Dashboard actions pass through FastAPI authorization and the same pump command policy as the scheduler; no direct UI-to-GPIO path. Actual relay state and measured flow, not requested state, define irrigation outcomes.


## 5. Connectivity and farmer experience

| Mode | Weather/ET | Interaction and alerts |
|---|---|---|
| Wi-Fi / connected commercial farm | Live provider forecast and reference ET where available; local measurements correct model | Full dashboard over reachable LAN, local alerts; optional SMS/calls |
| No Wi-Fi, compatible 2G mobile data | Attempt periodic compact weather sync via SIM800L GPRS, if networking/API transport and carrier support are validated; otherwise local/cached estimates | SMS status/control, calls/keypad, local AP dashboard, OLED/buzzer |
| 2G voice/SMS only | Valid cached forecast or local ET and observed rainfall | SMS status/control, calls/keypad, AP dashboard, OLED/buzzer |
| No external network, local phone available | Local computation and valid cache | Planned secured access point and local alerts |
| No network or phone | Standalone local control subject to hardware tests | Physical controls and local status or alarm at the pump |

### 5.1 Network selection and local access

```mermaid
flowchart TD
  A["Local application + sensor pipeline always active"] --> B{"Wi-Fi internet reachable?"}
  B -->|Yes| C["Sync forecasts over Wi-Fi"]
  B -->|No| D{"Compatible 2G data and secure API path?"}
  D -->|Yes| E["Periodic compact forecast fetch over GPRS"]
  D -->|No| F["Valid cache, otherwise local ET / reduced confidence"]
  C --> G["Local twin and scheduler"]
  E --> G
  F --> G
  G --> H["Dashboard on LAN or UNO Q AP"]
  G --> I{"GSM registered?"}
  I -->|Yes| J["SMS / call alerts and authenticated commands"]
  I -->|No| K["OLED / buzzer; queue useful alerts"]
```

The AP is a planned product capability, not evidence of verified board configuration. Farmer joins a secured board Wi-Fi network and opens a stable local address, even with mobile data disabled. Validate AP support, DHCP/address discovery, phone behavior without internet and whether station/AP coexistence is possible; if not, deliberately switch modes without interrupting sensing or irrigation. Wi-Fi internet is preferred for weather; GPRS is conditional, never mandatory.

### 5.2 SIM800L ownership and cellular flow

STM32 controls SIM800L via nonblocking UART AT command state machine, including registration, incoming notifications and retry/backoff. This keeps basic SMS/call communication and safety status independent of the Linux application, not dependent on internet. Linux supplies richer recommendations/reports, composes alert requests and owns forecast validation/caching and API credentials. When Wi-Fi fails, Linux can request a compact GPRS transfer via MCU/modem if secure transport, carrier and modem firmware support it; otherwise use local ET/cache. Validate data path, response size, timeouts, TLS and resource use before committing; do not expose secrets or pretend GPRS is verified.

| Interaction | Intended behavior |
|---|---|
| Outgoing SMS | Recommendation, abnormal-flow alert, daily water summary, command ACK/fault reason |
| Incoming SMS | STATUS and authenticated START/STOP requests under selected control policy |
| Outgoing call | Critical anomaly notification; follow with SMS details where possible |
| Incoming call | Authenticated keypad (DTMF) interaction, status and permitted pump commands; validate exact firmware and prompt/audio support |
| GPRS | Optional periodic weather refresh, not required for local intelligence |

Incoming message/call -> MCU validates identity, command freshness/authentication and control policy -> for permitted local action, MCU controller validates interlocks and executes or rejects -> send actual-state ACK -> publish event via Bridge for persistence. Linux provides rich status when available; MCU can report current pump/flow/sensor state and cached summary with age during Linux downtime. Use authorized recipient numbers plus suitable command authentication/replay protection, rate limits and audited command IDs; never rely on caller ID alone for START. If secure authentication is unavailable, restrict interaction to status and disable remote actuation. Exact SMS syntax, DTMF menu, PIN and voice prompts remain implementation details. DTMF capability reference: [SIM800 AT command manual](https://cdn-shop.adafruit.com/datasheets/sim800_series_at_command_manual_v1.01.pdf). No cellular service means no SMS/calls, but the AP and local display remain available if their processors are running.


Maintain local time, nonblocking weather sync, valid cache, provider retention rules and server-side secrets.

## 6. ET, dual-depth digital twin and demand

- Reuse independent Google Weather and Open-Meteo forecast caches and the existing tomato water-balance engine. Compare providers on aligned valid times; select a primary after evaluation.
- Connected mode: use valid provider reference ET forecasts (e.g. Open-Meteo ET0) or compute Hargreaves–Samani from forecast temperature. The common time grid apportions preceding-hour rain and provider ET amounts by interval overlap.
- Offline mode: estimate daily ET0 from the rolling local temperature history using Hargreaves–Samani. With at least 18 hourly temperature, humidity and pressure observations, also estimate FAO Penman–Monteith using inland temperature-range radiation and assumed 2 m/s wind. Hargreaves remains the fallback. Incomplete history increases uncertainty; the relative solar profile shapes hourly allocation when sufficient history is available. If no usable temperature history exists, the illustrative fallback is 4 mm/day. Future rainfall is unknown and zero rainfall is assumed for the local 24-hour estimate. Reference and field validation remain pending. [Open-Meteo reference ET](https://open-meteo.com/en/docs).
- Crop ET = ET0 × stage-specific Kc; retain cited FAO parameters (see README). Allow manual crop stage; camera output cannot override without validation.
- Treat shallow and deep moisture as distinct observations; use representative layer thickness/root distribution when deriving root-zone storage. Stage 7's linked soil layers presently share the configured soil properties. Sensor calibration and physical ingestion remain Stage 12.
- Water balance in mm: storage change = effective rain + applied irrigation − actual crop ET − runoff − drainage. Use flow-derived applied irrigation volume and zone area; 1 mm over 1 m² equals 1 L. Avoid double counting rainfall or irrigation. Estimate root-zone deficit, stress and near-term demand.
- Correct state by replaying at most two hours from the oldest usable moisture anchor for the current run, incorporating measured gauge increments and metered pump-on irrigation once. Apply bounded 75% corrections to quality-checked observations, reduced to 25% for unexplained residuals above eight VWC percentage points. A missing layer can use the other probe as initialization or evolve from the preceding model state; no usable moisture anchor leaves demand unavailable. Preserve model assumptions, source ages, uncertainty, predicted vs observed moisture.
- Distinguish potential crop ET from the net irrigation allowance. The latter is an ideal two-layer budget maintaining the readily available water threshold, accounting for rainfall and potential ET. It estimates required net litres for the next 24 hours and full forecast, while the zero-future-irrigation risk forecast shows expected stress without intervention. Actuator timing, efficiency, water limits and pump safety belong to Stage 8.
- Forecast horizon and sensitivity cases should adapt to available inputs; do not present local estimates as live forecasts or sensitivity bounds as calibrated probabilities.

Reference: [FAO-56 meteorological data and missing-input ET methods](https://www.fao.org/4/x0490e/x0490e07.htm), [crop coefficients](https://www.fao.org/4/x0490e/x0490e0b.htm), [soil water stress](https://www.fao.org/4/x0490e/x0490e0e.htm).

## 7. Irrigation scheduling, control and leak awareness

Simulate no irrigation, irrigate now, delay and split irrigation under the same initial state and weather assumptions. Compare stress/deficit, water use, expected rain, drainage and uncertainty. Reject infeasible schedules using configured water allowance, pump capacity, permitted windows, maximum run time and minimum off time. Rank feasible schedules by crop-water protection and water efficiency; report recommended start, duration, target litres/mm, reason, uncertainty and next-best option.

Stage 8 implements a rolling 24-hour mock scheduler with a weighted score for baseline and dry/wet sensitivity cases, root-zone deficit, unmet ET, excess water, drainage/runoff and water used. The daily water allowance resets at midnight IST; validated actions respect operating windows and duration/rest limits. The current mock assumes full delivery to the field. Plans are refreshed every 30 seconds, expire after 90 seconds, and the controller executes the first due action before evaluating fresh measurements for later actions. Ongoing rain holds automatic watering. The simulated field responds to controller-driven flow and generates the same calibrated soil and meter observations consumed by the twin.

Flow monitoring: calibrate pulses per litre; learn/define expected flow per pump state, allow startup transients, flag persistent low/no flow, high flow and unexpected flow with pump off. Potential leak/blockage/pump/sensor faults are ambiguous with one flow meter and no line-pressure sensor; ambient BME280 pressure is not irrigation line pressure. Report suspected anomaly and severity, not exact localization. Track delivered vs planned volume and flag discrepancy. Fault detection depends on meter placement and faults affecting measured flow.

Use a mock pump/controller first. Validate relay fail-off on startup, maximum runtime, no-flow stop, manual emergency stop, stale command handling and restart behavior before real automatic actuation. Use simulated control until interlocks are tested. Water availability is configured/estimated; no tank-level sensor.

### 7.1 Operating profiles and control policy

Control profile is a persistent farm configuration, independent of current network status. Loss of Wi-Fi must not silently change a commercial farm's manual mode into automatic mode.

| Profile | Normal operation | Manual operation |
|---|---|---|
| Low-connectivity farm | Automatic by default; local Linux schedules and STM32 executes | Farmer can explicitly start/stop via authenticated dashboard on board AP, SMS or call keypad when available. A manual start latches control until an explicit manual stop, rather than ending at the model-recommended duration. Safety limits still apply. |
| Commercial farm | Farmer chooses either fully automatic or fully manual via dashboard | In manual mode, recommendations remain advisory; farmer explicitly starts and stops. No scheduler-originated start or stop. Safety limits still apply. In automatic mode, scheduler starts/stops based on approved schedule; emergency stop always available. |

The planned prototype access point requires a compatible device. For a phone-free farm, provide physical controls and local feedback for operation, emergency stop and recovery. These controls require new hardware validation.

Proposed transition rule: manual override suspends automatic starts until the farmer stops; after stop recompute before resuming automatic operation, respecting minimum off time and preventing immediate unintended restart. Commercial mode changes require explicit confirmation and safe reconciliation of any active run. Network loss alone never transfers control ownership. A safety trip may stop a manual run; fault recovery must not silently restart it.

### 7.2 Pump state machine

```mermaid
stateDiagram-v2
  [*] --> Idle: boot / relay OFF
  Idle --> AutoRunning: automatic mode + valid due schedule
  Idle --> ManualRunning: authorized manual START
  AutoRunning --> Idle: target achieved / schedule stop
  AutoRunning --> ManualRunning: explicit low-connectivity override
  AutoRunning --> Idle: authorized STOP
  ManualRunning --> Idle: farmer STOP
  AutoRunning --> FaultLocked: protective trip
  ManualRunning --> FaultLocked: protective trip
  Idle --> FaultLocked: unsafe condition
  FaultLocked --> Idle: fault cleared + authorized reset
```

Manual mode does not mean unrestricted runtime: MCU-enforced maximum safe runtime, no-flow/dry-run protection, electrical/relay safety, severe anomaly stop, and emergency stop override all run modes. MCU rejects duplicate, expired or unauthorized commands and returns actual relay state plus rejection/stop reason. Automatic target is measured delivered litres or bounded runtime; persist whether planned water was achieved. On reset, relay defaults off. After a Linux/Bridge failure, do not start an unvalidated new automatic run; an already accepted bounded run may finish only under MCU safety policy, otherwise safely stop. Validate this failure policy on the rig before unattended operation.

The Stage 8 mock controller implements these software state transitions and persisted acknowledgements, bounded interval pulse accounting, budget/target stops, manual override, maximum runtime, minimum rest, no-flow/high-flow protective stops, policy confirmation and restart fail-off in Linux. Its endpoints control only the simulated field; the physical MCU pump controller and electrical safety validation remain Stage 12, and remote command authentication remains Stage 10.

### 7.3 Predictive decision lifecycle

```mermaid
flowchart TD
  A["Read shallow/deep moisture, BME280, measured rain, delivered water"] --> Q["Calibrate, flag missing/drifting data"]
  Q --> T["Correct root-zone storage / estimate deficit"]
  W["Valid forecast or local ET + crop stage"] --> T
  T --> S["Simulate no irrigation, now, delay, split"]
  S --> C["Filter by water allowance, pump capacity and operating constraints"]
  C --> R["Rank by crop protection, water use and uncertainty"]
  R --> K{"Control mode / override"}
  K -->|"Manual"| U["Show recommendation; wait for farmer command"]
  K -->|"Automatic, due"| P["Send bounded command to MCU"]
  U -->|"Authorized START"| P
  P --> F["Measure actual flow and monitor safety"]
  F --> B["Log delivered water, stop reason / alerts"]
  B --> T
```

The twin simulates irrigation alternatives, **not equipment failures**. A separate flow anomaly service detects suspected faults and sends evidence to scheduler/controller; scheduler can pause or revise plans if irrigation is unavailable. Fault injection is for validation of the anomaly service, not a twin feature.

### 7.4 Flow anomaly response

1. MCU counts pulses and computes rate/volume windows. Check startup grace, pump state and local protection continuously; flag severe no-flow/dry-run promptly.
2. Linux anomaly service compares observed flow to calibrated operating bands and time-series persistence; high/low/no/undemanded flow becomes a suspected anomaly with evidence. No line pressure or exact localization is claimed.
3. Serious anomalies trigger the MCU protective stop (local checks remain active independently). Less severe anomalies notify the farmer and mark schedule reliability; no automatic restart following a protective trip.
4. Store onset, measurements, action, resolution and notification status. OLED/buzzer locally; dashboard and optional SMS/call when reachable.

Stage 9 implements the independent simulator-first flow detector and ledger. The configured pump capacity determines the nominal operating band. Active flow uses the commanded portion of each sample interval, with a 10-second startup grace, a 75–125% advisory range and two-window/20-second persistence. Severe high-flow, no-flow protection, missing meter measurements and persistent unexpected pump-off flow can lock the simulated controller. Repeated confirmations update the incident instead of generating repeat alerts; recovery requires two valid normal windows and any protective stop requires an explicit reset. New automatic starts are held during active incidents.

Measured and estimated applied water are distinct. The ledger counts all metered litres against the daily allowance, reports commanded and uncommanded volumes, and estimates high-flow surplus as unverified water. Only estimated applied irrigation is assimilated into the root-zone water balance, with quality-related uncertainty and soil correction. The simulator's actual field water and injected fault labels are retained separately from the detection evidence, including meter failures. Schema 6 preserves sample-linked calibration, incident onset/confirmation/evidence/resolution, planned-versus-metered run totals, daily usage and monitored cumulative usage. Labels and detector outcomes are available for Stage 13 evaluation.

### 7.5 Rain gauge control sequence

```mermaid
flowchart TD
  A["Poll raindrop sensor"] --> B{"Wet?"}
  B -->|No| A
  B -->|Yes| C["Start / continue rain session"]
  C --> D["Power ultrasonic using relay"]
  D --> E["Wait for stabilization; filter distance readings"]
  E --> F["Power sensor OFF"]
  F --> G["Validate distance and calculate incremental rain from calibrated geometry"]
  G --> H["Transmit increment / quality to Linux"]
  H --> I{"Still wet?"}
  I -->|Yes| J["Wait 5–10 min without blocking other tasks"]
  J --> D
  I -->|No| K["Dry timeout / final valid sample; close session"]
  K --> A
```

Linux persists valid increments and feeds them into the current water balance; negative changes from draining/reset and overflow are flagged, not interpreted as rainfall. The MCU keeps polling and sampling even if Linux is temporarily unavailable, buffering within configured capacity.


## 8. Software and UI

Reuse current FastAPI, SQLite, React/Vite, App Lab and USB ADB deployment. Extend existing models, simulator, storage, weather and twin modules without breaking historical records. Add separable scheduler, flow anomaly detector, pump command/acknowledgment, rainfall processing, connectivity/modem and alert/report services. Proposed API/UI features: single field zone with shallow/deep readings and twin state, ET/rain/deficit sources, irrigation schedule and explanation, actual vs planned litres, pump status, anomalies, data quality and connectivity, water-use history/report. Offline alerts remain useful without the web UI.

### 8.1 Daily camera workflow

Capture several images per day at consistent, configurable daylight times using the Linux-side webcam. Initially use morning, midday and afternoon. Store timestamp, local file reference and capture quality. Run local image analysis for crop-stage classification, visible indicators associated with water stress and periodic visual monitoring; the dashboard displays the latest snapshot and image history. Use crop-stage estimates as a proposed update to Kc only when adequately validated/confident; retain farmer-selected stage as fallback. Visible wilting/discoloration are nonspecific and do not independently trigger pump operation. Fuse validated visual observations with soil moisture and twin estimates. Camera failure/poor image quality must not prevent irrigation scheduling.

### 8.2 Failure and recovery behavior

| Condition | Response |
|---|---|
| Internet unavailable | Continue sensing, estimation, scheduling, local AP/dashboard; use valid cache or local ET |
| 2G unavailable | No cellular alert delivery; local alerts continue and useful notifications queued with expiry |
| Linux/Bridge unavailable | MCU acquisition, local safety, basic GSM status and bounded buffering continue; fresh predictions/dashboard unavailable; no unsafe or stale new automatic start |
| Probe missing/drifting | Flag source, use remaining depth/model with reduced confidence; do not claim precision |
| Rain gauge invalid | Flag rainfall unknown; use valid alternative estimate with provenance if available |
| Flow sensor fault/severe deviation | Protective stop when warranted, fault lock and notification; no automatic restart |
| Camera unavailable | Preserve manual/last validated stage with age; no fabricated image inference |
| Reboot/power loss | Relay fail-off; restore configuration, reconcile acknowledged actual state and history, recompute schedule before enabling automatic starts |


## 9. Validation and acceptance testing

Test loss of internet separately from standalone control. For the latter, disable Linux scheduling and start without a phone or network. Verify setup, sensor acquisition, manual stop, automatic limits, fault indication and reset. Repeat on the selected production microcontroller and record timing, memory use and water delivery. Compare local rules with the predictive model under identical field conditions.

Replay identical initial state/weather/soil assumptions for predictive scheduler, fixed-moisture threshold and calendar-based irrigation (same crop protection constraint and water budget); distinguish measured results from simulation. Report total litres/mm, crop stress time or deficit proxy (not actual yield without data), schedule accuracy against defined reference, predicted moisture MAE/RMSE, anomaly precision/recall with labelled fault events and missing/noisy/drifting sensor robustness. Also test rain-gauge depth error, flow volume error, local-vs-reference ET, stale/missing forecasts, power/network loss, GSM availability, safe pump stop and restart, and storage recovery. Record assumptions and sample counts.

End-to-end acceptance test: verify connected forecasts and recommendations, two-depth readings and rainfall measurements, simulated/physical pump operation, delivered volume and injected flow anomalies, and alert delivery under 2G if available. Disable internet to verify local operation and estimated ET. Record baseline comparisons. Label mock versus hardware and unverified features clearly.

## 10. Implementation and outstanding choices

Follow TASK.md: retain completed deployment, storage, weather and core twin foundations; next adapt the data contract and simulator, then ET/dual-depth model, irrigation scheduler/control, anomaly and communication services, dashboard/reporting, physical integration, evaluation. Confirm final crop/location, actual sensor/relay/modem/pump variants, soil depths/layer parameters, bottle dimensions/catchment, flow meter placement, calibration, secure controller policy, 2G SIM/network, offline clock, camera model and validation, AP/client coexistence, DTMF compatibility and solar-cell calibration. Keep multi-zone automation, satellite rainfall, extra sensors and full agronomic interventions outside the current MVP.
