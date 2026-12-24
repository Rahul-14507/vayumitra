import React, { useEffect, useState } from "react";
import QRCode from "qrcode";

export default function MobileCameraCard() {
  const [camera, setCamera] = useState(null);
  const [qrDataUrl, setQrDataUrl] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await fetch("/api/camera", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        if (active) setCamera(data);
      } catch {
        // Ignore transient network errors during polling
      }
    }
    load();
    const timer = setInterval(load, 3000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!camera?.qr_url) {
      setQrDataUrl("");
      return;
    }
    QRCode.toDataURL(camera.qr_url, { width: 168, margin: 1 })
      .then(setQrDataUrl)
      .catch(() => setQrDataUrl(""));
  }, [camera?.qr_url]);

  async function handleCapture() {
    setSaving(true);
    try {
      const res = await fetch("/api/camera/capture", { method: "POST" });
      if (res.ok) {
        const refreshed = await fetch("/api/camera", { cache: "no-store" });
        if (refreshed.ok) setCamera(await refreshed.json());
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="card" style={{ padding: "1rem", display: "grid", gap: "0.75rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
        <div>
          <h3 style={{ margin: 0 }}>Mobile Camera (Crop Growth)</h3>
          <small style={{ opacity: 0.75 }}>Scan with your phone to open Arduino IoT Remote</small>
        </div>
        <span className="badge">{camera?.status || "loading"}</span>
      </div>

      {qrDataUrl ? (
        <div style={{ display: "flex", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
          <img
            src={qrDataUrl}
            alt="Arduino IoT Remote QR code"
            width={168}
            height={168}
            style={{ background: "#fff", padding: "6px", borderRadius: "8px" }}
          />
          <div style={{ display: "grid", gap: "0.4rem" }}>
            <div>
              <strong>Password:</strong> <code>{camera.secret}</code>
            </div>
            <div style={{ fontSize: "0.85rem", opacity: 0.8 }}>
              {camera.ip}:{camera.port} ({camera.protocol})
            </div>
            <button type="button" onClick={handleCapture} disabled={saving}>
              {saving ? "Logging..." : "Log crop growth check"}
            </button>
          </div>
        </div>
      ) : (
        <div style={{ fontSize: "0.9rem", opacity: 0.8 }}>
          {camera?.available === false
            ? "Mobile camera bridge is only active on the UNO Q board."
            : `Waiting for UNO Q camera endpoint... (Password: ${camera?.secret || "—"})`}
        </div>
      )}

      {camera?.captures?.length > 0 && (
        <div style={{ fontSize: "0.85rem", opacity: 0.85 }}>
          <strong>Recent checks:</strong>{" "}
          {camera.captures.slice(0, 3).map((c) => new Date(c.timestamp).toLocaleTimeString()).join(", ")}
        </div>
      )}
    </section>
  );
}
