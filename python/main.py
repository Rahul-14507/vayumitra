import threading
import time

import uvicorn

from api import create_app
from overview import is_soil_dry
from runtime_status import RuntimeStatus
from storage import Storage


def main():
    from arduino.app_utils import App, Bridge

    runtime = RuntimeStatus(mode="uno-q")
    storage = Storage.default()
    sequence = 0
    heartbeat_registered = False
    hardware_registered = False
    last_pump_state = None

    def receive_heartbeat(counter: int, uptime_ms: int):
        runtime.record_heartbeat(counter, uptime_ms)
        print(f"[MCU -> Python] Heartbeat {counter}, uptime={uptime_ms} ms", flush=True)

    def receive_hardware(*values):
        try:
            runtime.hardware.record(*values)
        except ValueError as error:
            print(f"[Hardware] Rejected raw frame: {error}", flush=True)

    def loop():
        nonlocal sequence, heartbeat_registered, hardware_registered, last_pump_state
        sequence += 1

        try:
            if not heartbeat_registered:
                Bridge.provide("bridge_heartbeat", receive_heartbeat)
                heartbeat_registered = True

            if not hardware_registered:
                Bridge.provide("hardware_raw", receive_hardware)
                hardware_registered = True

            reply = Bridge.call("bridge_ping", sequence)
            success = reply == sequence
            runtime.record_ping(sequence, success)
            if success:
                print(f"[Python -> MCU -> Python] Ping {sequence}: OK", flush=True)
            else:
                print(f"[Bridge] Unexpected reply: {reply}, expected {sequence}", flush=True)

            hw = runtime.hardware.snapshot()
            soil_dry = is_soil_dry(storage.get_plot(), hw)
            desired_pump = 1 if soil_dry else 0
            pump_dev = next((d for d in hw.get("devices", []) if d["id"] == "pump"), None)
            hw_pump = 1 if (pump_dev and pump_dev["status"] == "signal") else 0 if (pump_dev and pump_dev["status"] == "standby") else last_pump_state
            if desired_pump != hw_pump:
                result = Bridge.call("set_pump", desired_pump)
                last_pump_state = desired_pump
                print(f"[Pump] Auto command -> {'ON' if desired_pump else 'OFF'} (soil_dry={soil_dry}, mcu_pump={result})", flush=True)
        except Exception as error:
            runtime.record_ping(sequence, False)
            print(f"[Bridge] Ping {sequence} failed: {error}; retrying", flush=True)

        time.sleep(2)

    server = uvicorn.Server(uvicorn.Config(create_app(runtime, storage=storage), host="0.0.0.0", port=8000))
    web_thread = threading.Thread(target=server.run, name="vayumitra-http", daemon=True)
    web_thread.start()

    try:
        deadline = time.monotonic() + 10
        while not server.started and web_thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("Vayumitra HTTP server failed to start")

        print("Vayumitra API listening on port 8000", flush=True)
        App.run(user_loop=loop)
    finally:
        server.should_exit = True
        web_thread.join(timeout=10)


if __name__ == "__main__":
    main()
