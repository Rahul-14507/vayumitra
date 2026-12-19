import time

from arduino.app_utils import App, Bridge

sequence = 0


def receive_heartbeat(counter: int, uptime_ms: int):
    """Receive an independently generated heartbeat from the STM32."""
    print(f"[MCU -> Python] Heartbeat {counter}, uptime={uptime_ms} ms", flush=True)


def loop():
    global sequence
    sequence += 1

    try:
        reply = Bridge.call("bridge_ping", sequence)
        if reply == sequence:
            print(f"[Python -> MCU -> Python] Ping {sequence}: OK", flush=True)
        else:
            print(f"[Bridge] Unexpected reply: {reply}, expected {sequence}", flush=True)
    except Exception as error:
        print(f"[Bridge] Ping {sequence} failed: {error}; retrying", flush=True)

    time.sleep(2)


print("Vayumitra Phase 0: Bridge test", flush=True)
Bridge.provide("bridge_heartbeat", receive_heartbeat)
App.run(user_loop=loop)
