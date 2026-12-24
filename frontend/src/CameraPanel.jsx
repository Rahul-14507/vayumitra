import { useEffect, useState } from 'react';

export default function CameraPanel() {
  const [camera, setCamera] = useState(null);
  const [frameTick, setFrameTick] = useState(0);
  const [intervalMinutes, setIntervalMinutes] = useState('2');
  const [savingInterval, setSavingInterval] = useState(false);
  const [capturing, setCapturing] = useState(false);

  const statusLower = String(camera?.status || '').toLowerCase();
  const connected = statusLower.includes('connected') || statusLower.includes('streaming');

  async function refreshCamera() {
    try {
      const res = await fetch('/api/camera', { cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json();
      setCamera(data);
      if (data.snapshot_interval_seconds) {
        setIntervalMinutes(String(Math.round((data.snapshot_interval_seconds / 60) * 10) / 10));
      }
    } catch {
      // Ignore transient polling errors
    }
  }

  useEffect(() => {
    refreshCamera();
    const timer = setInterval(refreshCamera, 3000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!connected) return undefined;
    const timer = setInterval(() => setFrameTick((t) => t + 1), 500);
    return () => clearInterval(timer);
  }, [connected]);

  async function handleIntervalSubmit(event) {
    event.preventDefault();
    const mins = parseFloat(intervalMinutes);
    if (!Number.isFinite(mins) || mins <= 0) return;
    const seconds = Math.max(10, Math.round(mins * 60));
    setSavingInterval(true);
    try {
      const res = await fetch('/api/camera/interval', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ interval_seconds: seconds }),
      });
      if (res.ok) {
        await refreshCamera();
      }
    } finally {
      setSavingInterval(false);
    }
  }

  async function handleCaptureNow() {
    setCapturing(true);
    try {
      await fetch('/api/camera/capture', { method: 'POST' });
      await refreshCamera();
    } finally {
      setCapturing(false);
    }
  }

  return (
    <section className="detail-card" aria-labelledby="camera-heading">
      <div className="section-heading">
        <h2 id="camera-heading">Crop camera &amp; growth snapshots</h2>
        <span className={`status-badge ${connected ? 'positive' : 'neutral'}`}>
          <span className="status-dot" />
          {camera?.status || 'loading'}
        </span>
      </div>

      <div style={{ display: 'grid', gap: '1rem' }}>
        {connected ? (
          <div style={{ display: 'flex', justifyContent: 'center', background: '#111', borderRadius: '8px', overflow: 'hidden', maxHeight: '360px' }}>
            <img
              src={`/api/camera/frame.jpg?t=${frameTick}`}
              alt="Live crop camera preview"
              style={{ maxHeight: '360px', width: 'auto', objectFit: 'contain' }}
            />
          </div>
        ) : (
          <p style={{ margin: 0, opacity: 0.8 }}>
            Phone camera is not connected. Scan the QR code on the <a href="/">Overview</a> page with Arduino IoT Remote to start the live preview.
          </p>
        )}

        <form onSubmit={handleIntervalSubmit} style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', alignItems: 'center' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <span>Auto-snapshot every (min):</span>
            <input
              type="number"
              min="0.2"
              max="60"
              step="0.5"
              value={intervalMinutes}
              onChange={(e) => setIntervalMinutes(e.target.value)}
              style={{ width: '5rem', padding: '0.35rem 0.5rem' }}
            />
          </label>
          <button type="submit" className="refresh-button" disabled={savingInterval}>
            {savingInterval ? 'Saving...' : 'Update interval'}
          </button>
          <button type="button" className="refresh-button" onClick={handleCaptureNow} disabled={capturing || !connected}>
            {capturing ? 'Capturing...' : 'Capture snapshot now'}
          </button>
        </form>

        <div>
          <h3 style={{ margin: '0 0 0.5rem 0', fontSize: '1rem' }}>Snapshots</h3>
          {camera?.captures?.length ? (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: '0.75rem' }}>
              {camera.captures.map((snap) => (
                <figure key={snap.id} style={{ margin: 0, border: '1px solid rgba(0,0,0,0.1)', borderRadius: '6px', overflow: 'hidden', background: '#fff' }}>
                  {snap.image_url ? (
                    <img src={snap.image_url} alt={`Crop snapshot at ${snap.timestamp}`} style={{ width: '100%', height: '120px', objectFit: 'cover', display: 'block' }} />
                  ) : (
                    <div style={{ height: '120px', display: 'grid', placeItems: 'center', fontSize: '0.8rem', opacity: 0.6 }}>No image</div>
                  )}
                  <figcaption style={{ padding: '0.4rem 0.5rem', fontSize: '0.75rem' }}>
                    {new Date(snap.timestamp).toLocaleTimeString()}
                  </figcaption>
                </figure>
              ))}
            </div>
          ) : (
            <p style={{ margin: 0, fontSize: '0.9rem', opacity: 0.75 }}>No snapshots captured yet.</p>
          )}
        </div>
      </div>
    </section>
  );
}
