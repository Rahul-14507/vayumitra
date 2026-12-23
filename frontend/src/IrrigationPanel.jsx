import { useEffect, useState } from 'react';

const labels = {
  'no-action': 'Wait / no irrigation', 'irrigate-now': 'Irrigate now',
  'irrigate-later': 'Irrigate later', 'split-irrigation': 'Split irrigation',
  google: 'Google Weather', 'open-meteo': 'Open-Meteo', local: 'Local sensor estimate',
  idle: 'Idle', 'auto-running': 'Automatic watering', 'manual-running': 'Manual watering',
  'fault-locked': 'Fault locked',
};
const number = value => value == null ? '—' : new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(value);
const text = value => (value || '—').replaceAll('-', ' ');
const clock = value => value ? new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', second: '2-digit',
}).format(new Date(value)) + ' IST' : '—';
const timeInput = value => String(Math.floor(value / 60)).padStart(2, '0') + ':' + String(value % 60).padStart(2, '0');
const minutes = value => Number(value.slice(0, 2)) * 60 + Number(value.slice(3));

async function api(path, body, method = 'POST', signal) {
  const response = await fetch('/api/irrigation' + path, {
    cache: 'no-store', signal, ...(body === undefined ? {} : {
      method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }),
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(Array.isArray(result.detail) ? result.detail.map(item => item.msg).join(', ') : result.detail || 'Request failed');
  }
  return result;
}

function Metric({ label, children }) {
  return <div className="metric"><dt>{label}</dt><dd>{children}</dd></div>;
}

function PolicyEditor({ policy, save, busy }) {
  const [draft, setDraft] = useState(policy);
  const [confirmed, setConfirmed] = useState(false);
  const changingMode = draft.profile !== policy.profile ||
    (draft.profile === 'commercial' && draft.commercial_mode !== policy.commercial_mode);
  const set = (key, value) => { setDraft(previous => ({ ...previous, [key]: value })); setConfirmed(false); };
  return <form className="field-form" onSubmit={event => {
    event.preventDefault();
    save({ policy: draft, confirm_mode_change: confirmed });
  }}>
    <div className="form-grid">
      <label>Farm profile<select value={draft.profile} onChange={event => set('profile', event.target.value)}>
        <option value="low-connectivity">Low-connectivity farm</option><option value="commercial">Commercial farm</option>
      </select></label>
      <label>Operating mode{draft.profile === 'low-connectivity' ? <input value="Automatic with manual override" readOnly /> :
        <select value={draft.commercial_mode} onChange={event => set('commercial_mode', event.target.value)}>
          <option value="manual">Manual</option><option value="automatic">Automatic</option>
        </select>}</label>
      <label>Allowed start (IST)<input type="time" required value={timeInput(draft.window_start_minute)} onChange={event => set('window_start_minute', minutes(event.target.value))} /></label>
      <label>Allowed end (IST)<input type="time" required value={timeInput(draft.window_end_minute)} onChange={event => set('window_end_minute', minutes(event.target.value))} /></label>
      <label>Maximum run (seconds)<input type="number" min="10" max="7200" required value={draft.max_runtime_seconds} onChange={event => set('max_runtime_seconds', Number(event.target.value))} /></label>
      <label>Minimum rest (seconds)<input type="number" min="10" max="3600" required value={draft.min_rest_seconds} onChange={event => set('min_rest_seconds', Number(event.target.value))} /></label>
      <label>No-flow stop (seconds)<input type="number" min="10" max="300" required value={draft.no_flow_timeout_seconds} onChange={event => set('no_flow_timeout_seconds', Number(event.target.value))} /></label>
    </div>
    <p className="section-note irrigation-note">Equal opening and closing times permit operation throughout the day. Water allowance and pump capacity are configured in the plot settings.</p>
    {changingMode && <label className="checkbox-field irrigation-confirm"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> Confirm the profile or mode change; any running mock pump will stop.</label>}
    <button className="primary-button" disabled={busy || (changingMode && !confirmed)}>Save operating policy</button>
  </form>;
}

function Plan({ plan, valid }) {
  const recommendation = plan?.recommended;
  return <div className="irrigation-plan">
    <div className="section-heading">
      <h3>Recommended irrigation</h3>
      <span className={`status-badge ${valid ? 'positive' : 'neutral'}`}>{valid ? 'Current plan' : plan ? 'Previous plan' : 'Awaiting forecast'}</span>
    </div>
    {plan ? <>
      <p className="section-note">{labels[plan.provider] ?? plan.provider ?? 'Forecast unavailable'} · {plan.confidence ?? 'unknown'} confidence · {clock(plan.generated_at)}</p>
      <p className="section-note">{plan.reason}</p>
      {recommendation && <>
        <dl className="metrics">
          <Metric label="Strategy">{labels[recommendation.strategy]}</Metric>
          <Metric label="Planned water">{number(recommendation.water_l)} L</Metric>
          <Metric label="Twin net demand">{number(plan.demand_l)} L{plan.demand_range_l && <small>{plan.demand_range_l.map(number).join('–')} L sensitivity range</small>}</Metric>
          <Metric label="Stress hours (24h max)">{number(recommendation.metrics.stress_hours)} h</Metric>
        </dl>
        {recommendation.actions.length > 0 && <div className="table-scroll"><table>
          <thead><tr><th>Start</th><th>Duration</th><th>Target water</th></tr></thead>
          <tbody>{recommendation.actions.map((action, index) => <tr key={index}><td>{clock(action.start_at)}</td><td>{number(action.duration_seconds / 60)} min</td><td>{number(action.target_l)} L</td></tr>)}</tbody>
        </table></div>}
      </>}
      {plan.alternatives.length > 0 && <details className="history" open><summary>Schedule alternatives</summary>
        <div className="table-scroll"><table>
          <thead><tr><th>Strategy</th><th>Water (L)</th><th>Stress hours</th><th>Deficit (mm·h)</th><th>Excess (mm·h)</th><th>Score ↓</th></tr></thead>
          <tbody>{plan.alternatives.map(option => <tr key={option.strategy} className={option.strategy === recommendation?.strategy ? 'selected-schedule' : ''}>
            <td>{labels[option.strategy]}</td><td>{number(option.water_l)}</td><td>{number(option.metrics.stress_hours)} ({option.stress_range_hours.join('–')})</td>
            <td>{number(option.metrics.deficit_mm_hours)}</td><td>{number(option.metrics.excess_mm_hours)}</td><td>{number(option.score)}</td></tr>)}</tbody>
        </table></div><p className="section-note">Lower score balances crop water stress, excess water and irrigation volume across baseline, dry and wet weather cases.</p>
      </details>}
    </> : <p>Waiting for the first scheduling calculation.</p>}
  </div>;
}

export default function IrrigationPanel() {
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function load() {
      try {
        const result = await api('', undefined, 'GET', controller.signal);
        if (!controller.signal.aborted) { setSnapshot(result); setError(''); }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(load, 3000);
      }
    }
    load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  async function act(task) {
    setBusy(true); setMessage('');
    try {
      const result = await task();
      if (result.accepted !== undefined) {
        setMessage(`${result.accepted ? 'Accepted' : 'Rejected'} · ${text(result.reason)}`);
        setSnapshot(await api('', undefined, 'GET'));
      } else {
        setSnapshot(result);
        setMessage('Updated.');
      }
      setError('');
    } catch (failure) {
      setError(failure.message);
    } finally { setBusy(false); }
  }
  function command(action) {
    const now = new Date(snapshot.observed_at);
    const id = Array.from(crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16)).join('-');
    act(() => api('/commands', { command_id: 'ui-' + id, action,
      issued_at: now.toISOString(), expires_at: new Date(now.getTime() + 60000).toISOString() }));
  }

  const running = snapshot?.active_run;
  const manualAllowed = snapshot && (snapshot.policy.profile === 'low-connectivity' || snapshot.mode === 'manual');
  const canStart = manualAllowed && !snapshot.fault && snapshot.simulator_enabled && snapshot.samples_fresh && snapshot.flow_start_ready !== false && snapshot.remaining_l > 0 && running?.mode !== 'manual';
  return <section className="detail-card" aria-labelledby="irrigation-heading">
    <div className="section-heading"><h2 id="irrigation-heading">Irrigation scheduling &amp; pump</h2><span className="status-badge warning">Simulator only</span></div>
    {error && <p className="notice" role="alert">{error}</p>}
    {snapshot ? <>
      <div className="section-heading">
        <span className={`status-badge ${snapshot.fault ? 'warning' : running ? 'positive' : 'neutral'}`}>{labels[snapshot.phase]}</span>
        <p className="section-note">{snapshot.mode} mode · {text(snapshot.policy.profile)} · {text(snapshot.last_reason)}</p>
      </div>
      <dl className="metrics">
        <Metric label="Today's metered water used">{number(snapshot.used_l)} L</Metric>
        <Metric label="Remaining daily allowance">{number(snapshot.remaining_l)} / {number(snapshot.daily_allowance_l)} L</Metric>
        <Metric label="Current run delivered">{running ? number(running.delivered_l) + ' L' : '—'}</Metric>
        <Metric label="Run elapsed / target">{running ? `${number(running.runtime_seconds)} s / ${running.target_l == null ? 'manual' : number(running.target_l) + ' L'}` : '—'}</Metric>
      </dl>
      {snapshot.fault && <p className="notice">Protective stop · {text(snapshot.fault)}. Clear the cause and reset the fault before starting again.</p>}
      {snapshot.automatic_hold && !snapshot.fault && <p className="section-note irrigation-note">{snapshot.automatic_hold}</p>}
      <div className="form-actions">
        <button className="primary-button" disabled={busy || !canStart} onClick={() => command('start')}>{running?.mode === 'auto' ? 'Override with manual start' : 'Manual start'}</button>
        <button className="refresh-button" disabled={busy || !running} onClick={() => command('stop')}>Stop pump</button>
        <button className="emergency-button" disabled={busy} onClick={() => command('emergency-stop')}>Emergency stop</button>
        {snapshot.fault && <button className="refresh-button" disabled={busy} onClick={() => command('reset-fault')}>Reset fault</button>}
        <button className="refresh-button" disabled={busy} onClick={() => act(() => api('/recalculate', {}))}>Recalculate schedule</button>
        {message && <span role="status">{message}</span>}
      </div>
      <Plan plan={snapshot.plan} valid={snapshot.plan_valid} />
      <details className="history"><summary>Operating policy</summary><PolicyEditor key={JSON.stringify(snapshot.policy)} policy={snapshot.policy} busy={busy} save={body => act(() => api('/policy', body, 'PUT'))} /></details>
      <details className="history"><summary>Recent pump runs ({snapshot.recent_runs.length})</summary>
        {snapshot.recent_runs.length > 0 ? <div className="table-scroll"><table>
          <thead><tr><th>Started</th><th>Mode</th><th>Target</th><th>Delivered</th><th>Duration</th><th>Stop reason</th></tr></thead>
          <tbody>{snapshot.recent_runs.map(run => <tr key={run.id}><td>{clock(run.started_at)}</td><td>{run.initial_mode !== run.mode ? `${run.initial_mode} → ${run.mode}` : run.mode}</td><td>{run.planned_target_l == null ? 'Manual' : number(run.planned_target_l) + ' L'}</td>
            <td>{number(run.delivered_l)} L</td><td>{number(run.runtime_seconds)} s</td><td>{text(run.stop_reason)}</td></tr>)}</tbody>
        </table></div> : <p>No completed pump runs.</p>}
      </details>
      <details className="history"><summary>Command acknowledgements</summary>
        <div className="table-scroll"><table><thead><tr><th>Command</th><th>Status</th><th>Reason</th></tr></thead>
          <tbody>{snapshot.recent_commands.map(item => <tr key={item.command_id}><td>{item.action || 'Automatic start'}</td><td>{item.accepted ? 'Accepted' : 'Rejected'}</td><td>{text(item.reason)}</td></tr>)}</tbody>
        </table></div>
      </details>
    </> : <p>Loading irrigation controller…</p>}
  </section>;
}
