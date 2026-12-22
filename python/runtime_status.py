import threading
import time
from datetime import datetime, timezone
from hardware_diagnostics import HardwareDiagnostics


class RuntimeStatus:
    """Thread-safe status shared by the Bridge loop and HTTP API."""

    def __init__(self, mode: str):
        self.mode = mode
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.ping = None
        self.heartbeat = None
        self.hardware = HardwareDiagnostics(mode)

    def record_ping(self, sequence: int, success: bool):
        with self.lock:
            self.ping = {
                "sequence": sequence,
                "success": success,
                "received_at": datetime.now(timezone.utc),
            }

    def record_heartbeat(self, counter: int, uptime_ms: int):
        with self.lock:
            self.heartbeat = {
                "counter": counter,
                "uptime_ms": uptime_ms,
                "received_at": datetime.now(timezone.utc),
            }

    def snapshot(self):
        with self.lock:
            now = datetime.now(timezone.utc)
            ping = self.ping.copy() if self.ping else None
            heartbeat = self.heartbeat.copy() if self.heartbeat else None

        if self.mode == "local":
            bridge_state = "unavailable"
        elif ping is None or heartbeat is None:
            bridge_state = "waiting" if not ping or ping["success"] else "degraded"
        elif (
            ping["success"]
            and (now - ping["received_at"]).total_seconds() <= 12
            and (now - heartbeat["received_at"]).total_seconds() <= 12
        ):
            bridge_state = "connected"
        else:
            bridge_state = "degraded"

        return {
            "status": "ready",
            "mode": self.mode,
            "uptime_seconds": int(time.monotonic() - self.started),
            "observed_at": now,
            "bridge": {
                "state": bridge_state,
                "ping": ping,
                "heartbeat": heartbeat,
            },
        }
