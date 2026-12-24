"""Smartphone camera integration via Arduino IoT Remote (WebSocketCamera)."""
import io
import secrets
import string
import threading
import time
import uuid
from datetime import datetime, timezone

try:
    from arduino.app_peripherals.camera import WebSocketCamera
except ImportError:  # Local PC / test environment without Arduino App Lab SDK
    WebSocketCamera = None


def generate_secret() -> str:
    return "".join(secrets.choice(string.digits) for _ in range(6))


def _encode_jpeg(frame) -> bytes | None:
    if frame is None:
        return None
    if isinstance(frame, (bytes, bytearray)):
        return bytes(frame)
    # PIL Image
    if hasattr(frame, "save"):
        buf = io.BytesIO()
        frame.save(buf, format="JPEG", quality=80)
        return buf.getvalue()
    # numpy ndarray (RGB/BGR)
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.fromarray(frame).save(buf, format="JPEG", quality=80)
        return buf.getvalue()
    except Exception:
        return None


class MobileCameraManager:
    def __init__(self, resolution=(480, 640), snapshot_interval_seconds: int = 120):
        self.lock = threading.Lock()
        self.secret = generate_secret()
        self.resolution = resolution
        self.status = "waiting" if WebSocketCamera is not None else "unavailable"
        self.info = None
        self.captures = []
        self._images: dict[str, bytes] = {}
        self.snapshot_interval_seconds = max(10, int(snapshot_interval_seconds))
        self.last_auto_capture = 0.0
        self.camera = None

        if WebSocketCamera is not None:
            self.camera = WebSocketCamera(secret=self.secret, encrypt=True, resolution=self.resolution)
            self.camera.on_status_changed(self._on_status_changed)
            if hasattr(self.camera, "start"):
                self.camera.start()
            threading.Thread(target=self._auto_capture_loop, name="mobile-camera-snapshots", daemon=True).start()

    def _on_status_changed(self, status, info=None):
        with self.lock:
            self.status = str(status) if status is not None else "unknown"
            self.info = info

    def _is_connected(self) -> bool:
        cam = self.camera
        live_status = getattr(cam, "status", self.status) if cam else self.status
        s = str(live_status).lower()
        return "connected" in s or "streaming" in s

    def capture_jpeg(self) -> bytes | None:
        cam = self.camera
        if cam is None or not self._is_connected():
            return None
        try:
            if hasattr(cam, "capture"):
                frame = cam.capture()
            elif hasattr(cam, "read"):
                frame = cam.read()
            else:
                frame = None
            return _encode_jpeg(frame)
        except Exception:
            return None

    def _auto_capture_loop(self):
        while True:
            time.sleep(5)
            with self.lock:
                interval = self.snapshot_interval_seconds
                last = self.last_auto_capture
            if self._is_connected() and (time.monotonic() - last) >= interval:
                self.capture_snapshot(note="Auto crop growth snapshot")

    def set_interval(self, seconds: int) -> int:
        clamped = max(10, min(3600, int(seconds)))
        with self.lock:
            self.snapshot_interval_seconds = clamped
        return clamped

    def get_snapshot_image(self, snapshot_id: str) -> bytes | None:
        with self.lock:
            return self._images.get(snapshot_id)

    def capture_snapshot(self, note: str = "Crop growth check"):
        jpeg = self.capture_jpeg()
        snap_id = uuid.uuid4().hex[:12]
        with self.lock:
            self.last_auto_capture = time.monotonic()
            if jpeg is not None:
                self._images[snap_id] = jpeg
            entry = {
                "id": snap_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": self.status,
                "note": note,
                "image_url": f"/api/camera/snapshots/{snap_id}.jpg" if jpeg is not None else None,
            }
            self.captures.insert(0, entry)
            # Keep last 24 snapshots in memory
            for old in self.captures[24:]:
                self._images.pop(old["id"], None)
            self.captures = self.captures[:24]
            return entry

    def snapshot(self):
        with self.lock:
            cam = self.camera
            protocol = getattr(cam, "protocol", "wss") if cam else "wss"
            ip = getattr(cam, "ip", "") if cam else ""
            port = getattr(cam, "port", None) if cam else None
            client_name = getattr(cam, "name", "remote_camera_0") if cam else "remote_camera_0"
            live_status = getattr(cam, "status", self.status) if cam else self.status
            qr_url = (
                f"https://cloud.arduino.cc/installmobileapp?otp={self.secret}&protocol={protocol}&ip={ip}&port={port}"
                if ip and port is not None
                else ""
            )
            return {
                "available": cam is not None,
                "status": str(live_status) if live_status is not None else self.status,
                "info": self.info,
                "client_name": client_name,
                "secret": self.secret,
                "protocol": protocol,
                "ip": ip,
                "port": port,
                "qr_url": qr_url,
                "snapshot_interval_seconds": self.snapshot_interval_seconds,
                "captures": list(self.captures),
            }


_instance: MobileCameraManager | None = None


def get_mobile_camera() -> MobileCameraManager:
    global _instance
    if _instance is None:
        _instance = MobileCameraManager()
    return _instance
