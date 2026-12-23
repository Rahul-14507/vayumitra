import { useCallback, useEffect, useRef, useState } from 'react';
import FieldPanel from './FieldPanel.jsx';
import WeatherPanel from './WeatherPanel.jsx';
import TwinPanel from './TwinPanel.jsx';
import IrrigationPanel from './IrrigationPanel.jsx';
import FlowPanel from './FlowPanel.jsx';

const bridgeLabels = {
  connected: 'Connected',
  waiting: 'Waiting for MCU',
  degraded: 'Connection interrupted',
  unavailable: 'Unavailable locally',
};

function formatTime(value) {
  if (!value) return '—';
  return new Intl.DateTimeFormat(undefined, {
    hour: 'numeric', minute: '2-digit', second: '2-digit',
  }).format(new Date(value));
}

function formatUptime(seconds) {
  if (seconds == null) return '—';
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return `${hours ? `${hours}h ` : ''}${minutes}m ${total % 60}s`;
}

function StatusBadge({ tone, children }) {
  return <span className={`status-badge ${tone}`}><span className="status-dot" />{children}</span>;
}

function Metric({ label, value }) {
  return <div className="metric"><dt>{label}</dt><dd>{value}</dd></div>;
}

export default function App() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const request = useRef(null);

  const refresh = useCallback(async () => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setRefreshing(true);
    const timeout = window.setTimeout(() => controller.abort(), 5000);
    try {
      const response = await fetch('/api/status', { cache: 'no-store', signal: controller.signal });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const snapshot = await response.json();
      if (request.current === controller) {
        setStatus(snapshot);
        setError(null);
      }
    } catch {
      if (request.current === controller) setError('Could not reach the Vayumitra backend.');
    } finally {
      window.clearTimeout(timeout);
      if (request.current === controller) {
        request.current = null;
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    refresh();
    const interval = window.setInterval(refresh, 3000);
    return () => {
      window.clearInterval(interval);
      const active = request.current;
      request.current = null;
      active?.abort();
    };
  }, [refresh]);

  const bridge = status?.bridge;
  const online = Boolean(status && !error);
  const bridgeTone = bridge?.state === 'connected' && online ? 'positive' : 'neutral';

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark" aria-hidden="true">V</span><span>Vayumitra</span></div>
        <StatusBadge tone={online ? 'positive' : error ? 'warning' : 'neutral'}>
          {online ? 'Backend online' : error ? 'Backend offline' : 'Connecting'}
        </StatusBadge>
      </header>

      <main className="content">
        <div className="page-heading">
          <div>
            <h1>Farm overview</h1>
            <p>Check the health of your Vayumitra field system.</p>
          </div>
          <button className="refresh-button" onClick={refresh} disabled={refreshing}>
            {refreshing ? 'Refreshing…' : 'Refresh status'}
          </button>
        </div>

        {error && <div className="notice" role="alert">{error} {status && 'Showing the last received status.'}</div>}

        <section className="summary" aria-label="Application status">
          <article className="summary-card">
            <p className="card-label">Runtime</p>
            <h2>{status?.mode === 'uno-q' ? 'Arduino UNO Q' : status ? 'Local development' : 'Connecting…'}</h2>
            <p>{status ? 'Python API' : 'Waiting for the server'}</p>
          </article>
          <article className="summary-card">
            <p className="card-label">MPU / MCU Bridge</p>
            <h2><StatusBadge tone={bridgeTone}>{bridge ? bridgeLabels[bridge.state] : 'Waiting'}</StatusBadge></h2>
            <p>{status?.mode === 'local' ? 'Hardware check available on the UNO Q' : 'Round-trip ping and MCU heartbeat'}</p>
          </article>
          <article className="summary-card">
            <p className="card-label">Backend uptime</p>
            <h2>{formatUptime(status?.uptime_seconds)}</h2>
            <p>Last checked {formatTime(status?.observed_at)}</p>
          </article>
        </section>

        <section className="detail-card" aria-labelledby="hardware-heading">
          <div className="section-heading">
            <h2 id="hardware-heading">Hardware connection</h2>
            <a className="refresh-button hardware-link" href="/hardware">Hardware diagnostics</a>
          </div>
          <dl className="metrics">
            <Metric label="Last ping" value={bridge?.ping ? `#${bridge.ping.sequence}${bridge.ping.success ? ' · OK' : ' · Failed'}` : '—'} />
            <Metric label="Ping received" value={formatTime(bridge?.ping?.received_at)} />
            <Metric label="MCU heartbeat" value={bridge?.heartbeat ? `#${bridge.heartbeat.counter}` : '—'} />
            <Metric label="MCU uptime" value={formatUptime(bridge?.heartbeat ? bridge.heartbeat.uptime_ms / 1000 : null)} />
          </dl>
        </section>

        <WeatherPanel />
        <TwinPanel />
        <IrrigationPanel />
        <FlowPanel />
        <FieldPanel />
      </main>
    </div>
  );
}
