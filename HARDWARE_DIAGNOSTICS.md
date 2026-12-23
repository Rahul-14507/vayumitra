# Hardware diagnostics and first connection

The diagnostics page at `/hardware` can be opened from **Hardware diagnostics** on the Farm overview. It refreshes every two seconds. The STM32 sends raw telemetry through Arduino Bridge, independent of the existing mock simulator. The first version of this telemetry protocol keeps the latest validated frame in memory and exposes it through `GET /api/hardware`. Calibration, physical water-balance ingestion, and actuator control are later work. The firmware continues its existing Bridge ping and heartbeat.

## Proposed pin map

These assignments assume the common analogue soil probes, analogue/digital raindrop module, I²C BME280 and OLED, pulse-output flow meter, trigger/echo ultrasonic module, and UART SIM800L. Verify module labels and voltage requirements before connecting; the pin map is intentionally centralized in [sketch/hardware_diagnostics.h](sketch/hardware_diagnostics.h).

| Component | UNO Q connection | Raw diagnostic response |
| --- | --- | --- |
| Shallow moisture | A0 | 12-bit ADC, 0–4095 |
| Deep moisture | A1 | 12-bit ADC, 0–4095 |
| Solar cell | A2 through verified ADC conditioning | 12-bit ADC, 0–4095 |
| Raindrop module | A3 (AO), D4 (DO) | Raw ADC counts and digital input level |
| BME280 | SDA (D20), SCL (D21), I²C address 0x76 or 0x77 | Chip ID checked, temperature/pressure/humidity ADC registers |
| DHT11 (temporary fallback) | D3 (DATA, 3.3 V with pull-up) | Temperature (°C) and humidity (% RH) when BME280 is unavailable |
| 1.3-inch I²C OLED | Shared SDA (D20), SCL (D21), 0x3C or 0x3D | Address acknowledgement |
| Flow sensor | D2, conditioned pulse signal | Falling-edge pulse count per interval and total since MCU boot |
| Ultrasonic rain gauge | D5 TRIG, D6 ECHO through suitable conditioning | Echo duration in microseconds, bounded timeout |
| SIM800L | D0 (RX from modem TX), D1 (TX to modem RX), compatible UART levels | AT command and OK response at 9600 baud |
| Pump relay | D7 reserved | Output disabled; physical feedback unavailable |
| Rain-gauge power relay | D8 reserved | Output disabled; physical feedback unavailable |
| Buzzer | D9 reserved | Output disabled; physical feedback unavailable |
| USB webcam | Linux-side USB host via compatible powered hub | USB V4L2 device name and node visibility |

Connect both I²C modules in parallel to the dedicated SDA and SCL pins on the UNO Q digital header. The Arduino `Wire` instance uses D20 and D21 on this board. [UNO Q user manual](https://docs.arduino.cc/tutorials/uno-q/user-manual).

## Power and wiring

- Switch off supplies before connecting or changing GPIO wiring. Avoid PCB or module-specific assumptions about pin order.
- Keep all analogue signals inside the UNO Q ADC voltage range (0–3.3 V). Condition solar-cell output and any 5 V sensor/module signals using appropriate circuitry. Use compatible 3.3 V I²C pull-ups, module supplies and signal levels. [Arduino UNO Q power specifications](https://docs.arduino.cc/tutorials/uno-q/power-specification), [official pinout](https://docs.arduino.cc/resources/pinouts/ABX00162-full-pinout.pdf).
- Confirm the flow sensor output type and voltage. The diagnostic input uses an internal pull-up and counts falling edges. Use suitable level conversion or pull-up circuitry for the actual sensor. Confirm ultrasonic trigger compatibility and condition ECHO to a safe input level.
- Use an appropriate dedicated SIM800L supply and UART level translation for the exact breakout. A bare SIM800L module uses a 3.4–4.4 V supply and may draw current peaks up to 2 A. [SIM800L hardware design](https://simcom.ee/documents/SIM800L/SIM800L%28MT6261%29_Hardware%20Design_V1.01.pdf).
- Keep the pump/relay loads and buzzer disconnected from power while diagnosing. D7–D9 remain high impedance until the actual control circuit, polarity, off-state bias and protection are verified. For the ultrasonic echo diagnostic, provide the module's verified separate supply instead of the reserved gauge relay. The firmware does not energize the pump or switch gauge power.

## What to look for

1. With the board powered off, connect one confirmed module using the pin map and suitable supply/conditioning.
2. Power up and open the Hardware diagnostics page. The UNO Q should send a new frame approximately every two seconds.
3. BME280 should show a valid chip response and raw 20-bit pressure/temperature and 16-bit humidity readings. There is no field calibration requirement at this stage; factory compensation is needed to turn these register values into °C, hPa and % RH. [BME280 data sheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme280-ds002.pdf).
4. Insert or remove analogue probes and vary their conditions to observe raw counts. ADC readings and a digital input level cannot prove whether a module is electrically present. Flow counts may legitimately stay zero until water flows; an ultrasonic echo may fail if out of range.
5. An OLED ACK indicates a responding I²C device. SIM800L OK indicates a responding modem, independent of network registration. USB webcam diagnostics enumerate USB video nodes visible to Linux; camera image capture is a later test.
6. Repeat with each input module. Check that the fresh-frame age stays low and existing Bridge heartbeat remains connected. Report module-specific wiring and any mismatched readings for later calibration.

## Implementation and contract

- The MCU emits a compact version-1 `hardware_raw` frame every two seconds. It includes sequence, uptime, interval, four ADC channels, rain digital level, flow pulse counts, echo time, BME address/three raw registers, OLED address and a recent AT response flag. BME configuration is retried when the device is absent or readings are invalid. The flow interrupt counts continuously; ultrasonic echo waits are bounded to 25 ms.
- The Python Bridge callback validates the frame's version, length and numeric ranges. The API exposes the freshest complete frame and per-device diagnostics. Frames older than eight seconds are shown as stale; no mock values are substituted.
- The diagnostic view runs independently of SQLite's calibrated/mock model contract. Current physical diagnostics are live-only; the existing simulator and weather/twin pipeline continue operating. Persistent calibrated physical samples, event replay, fault classification, pump/gauge relay control, and calibration belong to later stages.
- The Arduino Bridge notification is best-effort and naturally resumes on a new frame after reconnection. [Arduino Bridge API](https://docs.arduino.cc/software/app-lab/bridge/bridge-api).

## Verification

Deployed to UNO Q `tommy` on 2026-12-22. The firmware compiled and started successfully after correcting the installed core's ultrasonic timeout behavior. Successive MCU frames arrived at 2,000 ms, the Bridge was connected, raw ADC values were available, missing peripheral replies were correctly exposed, the hardware page was served and the mock pipeline kept running. The twelve Python tests and frontend production build passed. Actual sensor modules, OLED pixels, modem registration, USB camera capture and actuator circuits remain to be tested with the physical parts.
