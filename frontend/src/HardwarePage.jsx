import NavigationDock from './NavigationDock.jsx';
import usePollingSnapshot from './usePollingSnapshot.js';

const statuses = {
  detected: ['Detected', 'positive'],
  signal: ['Response observed', 'positive'],
  initializing: ['Initializing', 'neutral'],
  unverified: ['Connection unverified', 'neutral'],
  no_response: ['No response', 'warning'],
  standby: ['Standby', 'neutral'],
  disabled: ['Output disabled', 'neutral'],
  waiting: ['Waiting for hardware', 'neutral'],
  stale: ['Stale', 'warning'],
};

const frameStates = {
  live: ['Receiving raw data', 'positive'],
  stale: ['Telemetry stale', 'warning'],
  waiting: ['Waiting for MCU telemetry', 'neutral'],
  local: ['Local development', 'neutral'],
};

function DeviceCard({ device }) {
  const [label, tone] = statuses[device.status] || ['Unknown', 'neutral'];
  return <article className="detail-card hardware-device">
    <div className="section-heading">
      <h2>{device.name}</h2>
      <span className={`status-badge ${tone}`}>{label}</span>
    </div>
    <p className="hardware-pins">{device.pins}</p>
    {device.readings.length > 0 && <dl className="metrics hardware-metrics">
      {device.readings.map(reading => <div className="metric" key={reading.label}>
        <dt>{reading.label}</dt>
        <dd>{reading.value ?? '—'} {reading.value != null && reading.unit && <small>{reading.unit}</small>}</dd>
      </div>)}
    </dl>}
    {device.note && <p className="hardware-note">{device.note}</p>}
  </article>;
}

export default function HardwarePage() {
  const { snapshot, error } = usePollingSnapshot('/api/hardware', 2000);
  const [label, tone] = error ? ['API unreachable', 'warning'] : frameStates[snapshot?.state] || ['Connecting', 'neutral'];
  return <div className="app-shell">
    <NavigationDock current="/hardware" />
    <main className="content">
      <div className="page-heading">
        <div><h1>Hardware diagnostics</h1><p>Live, uncalibrated readings from the UNO Q hardware interfaces.</p></div>
        <span className={`status-badge ${tone}`}>{label}</span>
      </div>
      {error && <p className="notice" role="alert">Could not reach the diagnostics API. Any visible values are from the last successful request.</p>}
      {snapshot?.state === 'local' && <p className="notice">Connect and run VayuMitra on the UNO Q to receive physical measurements.</p>}
      <section className="detail-card">
        <h2>Telemetry</h2>
        <dl className="metrics">
          <div className="metric"><dt>Last frame</dt><dd>{snapshot?.sequence ?? '—'}</dd></div>
          <div className="metric"><dt>Received</dt><dd>{snapshot?.received_at ? new Date(snapshot.received_at).toLocaleTimeString() : '—'}</dd></div>
          <div className="metric"><dt>Sample interval</dt><dd>{snapshot?.interval_ms != null ? `${snapshot.interval_ms} ms` : '—'}</dd></div>
          <div className="metric"><dt>Frame age at last refresh</dt><dd>{snapshot?.age_seconds != null ? `${snapshot.age_seconds} s` : '—'}</dd></div>
        </dl>
        <p className="section-note hardware-note">ADC and digital input readings cannot by themselves establish that a sensor is attached. Relay and pump control are disabled during diagnostics.</p>
      </section>
      <div className="hardware-grid">
        {snapshot?.devices.map(device => <DeviceCard key={device.id} device={device} />)}
      </div>
    </main>
  </div>;
}
