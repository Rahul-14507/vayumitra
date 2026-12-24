"""Live, uncalibrated STM32 and Linux hardware diagnostics."""
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from mobile_camera import get_mobile_camera


class RawFrame(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    sequence: int = Field(ge=0, le=2**32 - 1)
    uptime_ms: int = Field(ge=0, le=2**32 - 1)
    interval_ms: int = Field(gt=0, le=2**32 - 1)
    shallow_adc: int = Field(ge=0, le=4095)
    deep_adc: int = Field(ge=0, le=4095)
    solar_adc: int = Field(ge=0, le=4095)
    rain_adc: int = Field(ge=0, le=4095)
    rain_digital: Literal[0, 1]
    flow_pulses: int = Field(ge=0, le=2**32 - 1)
    flow_total: int = Field(ge=0, le=2**32 - 1)
    echo_us: int = Field(ge=0, le=25000)
    bme_address: Literal[0, 0x76, 0x77]
    bme_temperature: int = Field(ge=-1, le=1048575)
    bme_pressure: int = Field(ge=-1, le=1048575)
    bme_humidity: int = Field(ge=-1, le=65535)
    oled_address: Literal[0, 0x3C, 0x3D]
    modem_reply: Literal[0, 1]
    dht_temperature: int = Field(ge=-1, le=100)
    dht_humidity: int = Field(ge=-1, le=100)
    pump_state: Literal[0, 1] = 0


FRAME_STALE_SECONDS = 8


def webcam_devices():
    """Inspect USB V4L2 device nodes visible to the Linux application."""
    devices = []
    for device in sorted(Path("/sys/class/video4linux").glob("video*")):
        try:
            if "usb" not in str((device / "device").resolve()).lower():
                continue
            name = (device / "name").read_text().strip()
            node = Path("/dev") / device.name
            devices.append({"name": name, "node": str(node), "accessible": os.access(node, os.R_OK)})
        except OSError:
            continue
    return devices


def metric(label, value, unit):
    return {"label": label, "value": value, "unit": unit}


class HardwareDiagnostics:
    def __init__(self, mode):
        self.mode = mode
        self.lock = threading.Lock()
        self.frame = None
        self.received_at = None
        self.received_monotonic = None

    def record(self, *values):
        fields = tuple(RawFrame.model_fields)
        if len(values) not in (len(fields) - 1, len(fields)):
            raise ValueError("Unexpected hardware frame length")
        frame = RawFrame.model_validate(dict(zip(fields, values)))
        with self.lock:
            self.frame = frame
            self.received_at = datetime.now(timezone.utc)
            self.received_monotonic = time.monotonic()

    def snapshot(self):
        with self.lock:
            frame = self.frame
            received_at = self.received_at
            age = None if self.received_monotonic is None else time.monotonic() - self.received_monotonic
        state = "local" if self.mode == "local" else "waiting" if frame is None else "stale" if age > FRAME_STALE_SECONDS else "live"
        devices = []

        def add(device_id, name, pins, status, readings=(), note=None):
            if state != "live" and status not in ("disabled", "linux"):
                status = "stale" if state == "stale" else "waiting"
                readings = ()
            devices.append({"id": device_id, "name": name, "pins": pins, "status": status,
                            "readings": list(readings), "note": note})

        def value(field):
            return getattr(frame, field) if frame else None

        for name, device_id, pin, field in (
            ("Shallow soil moisture", "soil_shallow", "A0", "shallow_adc"),
            ("Deep soil moisture", "soil_deep", "A1", "deep_adc"),
            ("Solar cell", "solar", "A2", "solar_adc"),
        ):
            add(device_id, name, pin, "unverified",
                (metric("ADC", value(field), "counts / 4095"),),
                "Analogue input is readable; connection cannot be inferred from the raw value.")

        add("raindrop", "Raindrop detector", "A3 (AO), D4 (DO)", "unverified",
            (metric("Analogue ADC", value("rain_adc"), "counts / 4095"),
             metric("Digital level", value("rain_digital"), "0 / 1")),
            "Unconnected analogue inputs may float; digital polarity depends on module.")
        add("flow", "Flow sensor", "D2", "signal" if frame and frame.flow_total else "unverified",
            (metric("Pulses in interval", value("flow_pulses"), "pulses"),
             metric("Total since MCU boot", value("flow_total"), "pulses")),
            "Zero pulses can mean idle water or a disconnected sensor.")
        add("ultrasonic", "Ultrasonic rain gauge", "D5 (TRIG), D6 (ECHO)",
            "signal" if frame and frame.echo_us else "no_response",
            (metric("Echo pulse", frame.echo_us if frame and frame.echo_us else None, "µs"),),
            "Power the gauge separately for testing. An echo confirms a signal, rain depth comes later.")

        bme_detected = bool(frame and frame.bme_address)
        bme_ready = bme_detected and frame.bme_temperature >= 0 and frame.bme_pressure >= 0 and frame.bme_humidity >= 0
        bme_metrics = (
            metric("I²C address", hex(frame.bme_address) if bme_detected else None, ""),
            metric("Temperature ADC", frame.bme_temperature if bme_ready else None, "counts"),
            metric("Pressure ADC", frame.bme_pressure if bme_ready else None, "counts"),
            metric("Humidity ADC", frame.bme_humidity if bme_ready else None, "counts"),
        )
        add("bme280", "BME280", "SDA (D20) / SCL (D21)",
            "detected" if bme_ready else "initializing" if bme_detected else "no_response", bme_metrics,
            "Chip ID 0x60 is checked; raw registers require factory compensation before use as weather measurements.")
        dht_ready = bool(frame and not bme_detected and frame.dht_temperature >= 0 and frame.dht_humidity >= 0)
        dht_status = "standby" if bme_detected else "detected" if dht_ready else "no_response"
        dht_note = (
            "BME280 is active; DHT11 fallback is not polled."
            if bme_detected
            else "Temporary DHT11 fallback active while BME280 is unavailable."
            if dht_ready
            else "Temporary DHT11 fallback on D3; no valid checksum frame received."
        )
        add("dht11", "DHT11 (temporary fallback)", "D3", dht_status,
            (metric("Temperature", frame.dht_temperature if dht_ready else None, "°C"),
             metric("Humidity", frame.dht_humidity if dht_ready else None, "% RH")),
            dht_note)
        add("oled", "OLED", "SDA (D20) / SCL (D21)", "signal" if frame and frame.oled_address else "no_response",
            (metric("I²C address", hex(frame.oled_address) if frame and frame.oled_address else None, ""),),
            "Address acknowledgement only; display controller and pixels are not verified.")
        sim_apn = os.getenv("SIM_APN", "www").strip() or "www"
        add("sim800l", "SIM800L modem", "D0 (RX), D1 (TX)",
            "signal" if frame and frame.modem_reply else "no_response",
            (metric("AT response", "OK" if frame and frame.modem_reply else None, ""),
             metric("APN", sim_apn, "")),
            "UART check at 9600 baud; registration and cellular service are tested later.")
        pump_on = bool(frame and frame.pump_state)
        add("pump", "Pump and pump relay", "D7",
            "signal" if pump_on else "standby" if frame else "waiting",
            (metric("Relay D7", "ON" if pump_on else "OFF" if frame else None, ""),),
            "Controlled automatically when soil moisture drops below the dry threshold.")
        add("gauge_relay", "Gauge power relay", "D8", "disabled",
            note="Output disabled during diagnostics; no physical feedback pin is available.")
        add("buzzer", "Buzzer", "D9", "standby" if frame else "waiting",
            note="Beeps for 0.5 s whenever the pump relay turns on or off.")

        cameras = webcam_devices() if self.mode == "uno-q" else []
        mobile = get_mobile_camera().snapshot() if self.mode == "uno-q" else None
        mobile_status = str(mobile.get("status", "")).lower() if mobile else ""
        mobile_connected = bool(mobile and ("connected" in mobile_status or "streaming" in mobile_status))
        if any(camera["accessible"] for camera in cameras):
            camera_status = "detected"
            camera_readings = [metric(camera["name"], camera["node"], "accessible" if camera["accessible"] else "not exposed") for camera in cameras]
            camera_note = "USB video nodes are enumerated; an image capture has not been attempted."
        elif cameras:
            camera_status = "unverified"
            camera_readings = [metric(camera["name"], camera["node"], "not exposed") for camera in cameras]
            camera_note = "USB video nodes are enumerated; an image capture has not been attempted."
        elif mobile_connected:
            camera_status = "detected"
            camera_readings = [metric("Phone camera", f"{mobile['ip']}:{mobile['port']}", "connected")]
            camera_note = "Arduino IoT Remote phone camera connected (temporary fallback for USB webcam)."
        else:
            camera_status = "no_response"
            camera_readings = []
            camera_note = "USB video nodes are enumerated; an image capture has not been attempted."
        devices.append({"id": "webcam", "name": "USB webcam", "pins": "Linux USB host",
                        "status": camera_status if self.mode == "uno-q" else "waiting",
                        "readings": camera_readings,
                        "note": camera_note})
        return {"source": "hardware", "state": state, "received_at": received_at, "age_seconds": round(age, 1) if age is not None else None,
                "sequence": frame.sequence if frame else None, "uptime_ms": frame.uptime_ms if frame else None,
                "interval_ms": frame.interval_ms if frame else None, "devices": devices}
