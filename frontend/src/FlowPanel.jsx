import { useEffect, useState } from 'react';

const number = (value, digits = 2) => value == null ? '—' : new Intl.NumberFormat('en-IN', { maximumFractionDigits: digits }).format(value);
const label = value => (value ?? '—').replaceAll('-', ' ');
const time = value => value ? new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', second: '2-digit',
}).format(new Date(value)) + ' IST' : '—';
const litres = value => value == null ? 'Unknown' : number(value) + ' L';

function Metric({ name, value, children }) {
  return <div className="metric"><dt>{name}</dt><dd>{value}{children && <small>{children}</small>}</dd></div>;
}

function FlowHistory({ windows }) {
  const series = [...windows.slice(0, 30)].reverse();
  const maxRate = Math.max(1, ...series.flatMap(row => [row.observed_l_min || 0, row.expected_l_min || 0]));
  return <>
    <div className="flow-chart" role="img" aria-label="Recent measured flow rates with expected levels">
      {series.map(row => <div key={row.sample_id} className="flow-chart-column" title={`${time(row.observed_at)} · observed ${number(row.observed_l_min)} L/min · expected ${number(row.expected_l_min)} L/min`}>
        <div className={`flow-bar ${row.confirmed_condition ? 'flow-bar-warning' : ''} ${row.observed_l_min == null ? 'flow-bar-missing' : ''}`}
          style={{ height: row.observed_l_min == null ? '100%' : `${row.observed_l_min / maxRate * 100}%` }} />
        <span className="flow-expected" style={{ bottom: `${row.expected_l_min / maxRate * 100}%` }} />
      </div>)}
    </div>
    <p className="section-note">Last {series.length} windows · measured bars and expected markers · amber indicates a confirmed anomaly</p>
    <details className="history"><summary>Recent flow windows</summary><div className="table-scroll"><table>
      <thead><tr><th>Observed</th><th>Pump</th><th>Raw pulses</th><th>Expected L/min</th><th>Measured L/min</th><th>Metered litres</th><th>Decision</th></tr></thead>
      <tbody>{windows.map(row => <tr key={row.sample_id}>
        <td>{time(row.observed_at)}</td><td>{row.pump_on ? 'On' : 'Off'}</td><td>{number(row.pulses, 0)}</td>
        <td>{number(row.expected_l_min)}</td><td>{number(row.observed_l_min)}</td><td>{litres(row.metered_l)}</td>
        <td>{label(row.confirmed_condition ?? row.decision)}</td></tr>)}</tbody>
    </table></div></details>
  </>;
}

function Incidents({ incidents }) {
  if (!incidents.length) return <p className="section-note">No recorded flow anomalies.</p>;
  return <div className="flow-incidents">
    {incidents.slice(0, 10).map(item => <article className="flow-incident" key={item.id}>
      <div className="section-heading"><strong>{label(item.kind)}</strong>
        <span className={`status-badge ${item.closed_at ? 'neutral' : 'warning'}`}>{item.closed_at ? 'Closed' : item.severity}</span></div>
      <p>{item.description}</p>
      <dl className="metrics flow-incident-metrics">
        <Metric name="Expected flow" value={number(item.evidence.expected_l_min) + ' L/min'} />
        <Metric name="Measured flow" value={item.evidence.observed_l_min == null ? 'Unavailable' : number(item.evidence.observed_l_min) + ' L/min'} />
        <Metric name="Observed windows" value={item.occurrences} />
        <Metric name="Action" value={label(item.action)} />
      </dl>
      <p className="section-note">First qualifying reading {time(item.onset_at)} · confirmed {time(item.opened_at)} · last seen {time(item.last_seen_at)}{item.closed_at ? ` · ${label(item.resolution)}` : ''}</p>
    </article>)}
  </div>;
}

export default function FlowPanel() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const response = await fetch('/api/flow?limit=60', { cache: 'no-store', signal: controller.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const snapshot = await response.json();
        if (!controller.signal.aborted) { setData(snapshot); setError(''); }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5000);
      }
    }
    refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  const latest = data?.latest;
  const incident = data?.incidents.find(item => item.id === data.active_incident_id);
  const today = data?.today;
  return <section className="detail-card" aria-labelledby="flow-heading">
    <div className="section-heading"><h2 id="flow-heading">Flow monitoring &amp; water accounting</h2><span className="status-badge warning">Simulated meter</span></div>
    {error && <p className="notice" role="alert">Flow API unavailable. {error}</p>}
    {data ? <>
      <div className="section-heading">
        <span className={`status-badge ${incident || data.stream_state === 'stale' ? 'warning' : data.stream_state === 'live' ? 'positive' : 'neutral'}`}>
          {incident ? label(incident.kind) : data.stream_state === 'live' ? 'Flow monitoring active' : label(data.stream_state)}
        </span>
        <p className="section-note">Last observation {time(latest?.observed_at)} · {number(data.age_seconds, 0)} s ago</p>
      </div>
      {incident && <p className="notice">{incident.description} {label(incident.action)}.</p>}
      {latest && <>
        <dl className="metrics sensor-metrics">
          <Metric name="Pump during interval" value={latest.pump_on ? 'On' : 'Off'}>{number(latest.commanded_seconds)} seconds</Metric>
          <Metric name="Expected flow" value={number(latest.expected_l_min) + ' L/min'} />
          <Metric name="Observed flow" value={latest.observed_l_min == null ? 'Unavailable' : number(latest.observed_l_min) + ' L/min'}>{label(latest.meter_quality)}</Metric>
          <Metric name="Raw meter pulses" value={number(latest.pulses, 0)}>{number(latest.pulses_per_litre)} pulses/L</Metric>
          <Metric name="Water measured this interval" value={litres(latest.metered_l)} />
          <Metric name="Detector decision" value={label(latest.confirmed_condition ?? latest.decision)}>{latest.startup_grace ? 'Startup grace' : ''}</Metric>
        </dl>
        <FlowHistory windows={data.recent_windows} />
      </>}
      <div className="irrigation-plan">
        <h3>Water accounting · {today.day} IST</h3>
        <dl className="metrics sensor-metrics">
          <Metric name="Total metered" value={litres(today.metered_l)}>{number(today.valid_windows)} valid windows</Metric>
          <Metric name="Pump-on metered" value={litres(today.commanded_l)} />
          <Metric name="Estimated crop application" value={litres(today.estimated_applied_l)} />
          <Metric name="Uncommanded flow" value={litres(today.uncommanded_l)} />
          <Metric name="Suspected high-flow excess" value={litres(today.suspected_excess_l)} />
          <Metric name="Potential loss" value={litres(today.potential_loss_l)} />
          <Metric name="Daily budget used" value={litres(today.budget_used_l)}>{number(today.daily_allowance_l)} L allowance</Metric>
          <Metric name="Unknown meter windows" value={number(today.unknown_windows, 0)}>{number(today.unmetered_pump_seconds)} s commanded with unavailable meter</Metric>
        </dl>
        <p className="section-note irrigation-note">Potential loss includes uncommanded flow and excess above nominal during high flow. Crop application is an estimate, and missing measurements leave the total incomplete.</p>
        {today.pre_monitor_budget_l > 0 && <p className="section-note">{number(today.pre_monitor_budget_l)} L of today's budget was recorded before Stage 9 monitoring.</p>}
        <details className="history"><summary>Daily history and monitored totals</summary>
          <p className="section-note">Since flow monitoring began: {litres(data.lifetime.metered_l)} metered, {litres(data.lifetime.potential_loss_l)} potential loss, {number(data.lifetime.unknown_windows, 0)} unknown windows.</p>
          <div className="table-scroll"><table><thead><tr><th>Day (IST)</th><th>Metered L</th><th>Applied estimate L</th><th>Uncommanded L</th><th>Suspected excess L</th><th>Unknown windows</th></tr></thead>
            <tbody>{data.days.map(day => <tr key={day.day}><td>{day.day}</td><td>{number(day.metered_l)}</td>
              <td>{number(day.estimated_applied_l)}</td><td>{number(day.uncommanded_l)}</td>
              <td>{number(day.suspected_excess_l)}</td><td>{number(day.unknown_windows, 0)}</td></tr>)}</tbody></table></div>
        </details>
        <details className="history"><summary>Planned vs delivered runs</summary>
          <div className="table-scroll"><table><thead><tr><th>Started</th><th>Target L</th><th>Expected L</th><th>Metered L</th><th>Applied estimate L</th><th>Target difference L</th><th>Stop reason</th></tr></thead>
            <tbody>{data.runs.map(run => <tr key={run.id}><td>{time(run.started_at)}<small>{run.coverage === 'legacy-controller-only' ? ' · legacy' : ''}</small></td><td>{number(run.target_l)}</td><td>{number(run.expected_l)}</td>
              <td>{number(run.metered_l)}</td><td>{number(run.estimated_applied_l)}</td><td>{number(run.target_variance_l)}</td>
              <td>{run.stop_reason ? label(run.stop_reason) : 'Running'}</td></tr>)}</tbody></table></div>
        </details>
      </div>
      <div className="irrigation-plan">
        <h3>Flow anomaly history</h3>
        <Incidents incidents={data.incidents} />
        <details className="history"><summary>Simulator validation labels (last {data.evaluation.windows} windows)</summary>
          <p className="section-note">Ground-truth labels are generated by the simulator. Confirmations use calibrated pulse evidence and persistence.</p>
          <div className="table-scroll"><table><thead><tr><th>Injected truth</th><th>Observed condition</th><th>Confirmed condition</th><th>Decision</th><th>Windows</th></tr></thead>
            <tbody>{data.evaluation.outcomes.map((row, index) => <tr key={index}>
              <td>{label(row.truth_label)}</td><td>{label(row.observed_condition)}</td><td>{label(row.confirmed_condition)}</td><td>{label(row.decision)}</td><td>{row.windows}</td>
            </tr>)}</tbody></table></div>
        </details>
      </div>
    </> : <p>Loading flow monitoring…</p>}
  </section>;
}
