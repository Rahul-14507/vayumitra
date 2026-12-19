import { useEffect, useState } from 'react';

const fields = [
  ['name', 'Plot name'], ['area_m2', 'Area (m²)', 'number'],
  ['soil_type', 'Soil type'], ['crop', 'Crop', ['Tomato']],
  ['crop_stage', 'Crop stage', ['initial', 'development', 'mid-season', 'late-season']],
  ['root_depth_m', 'Root depth (m)', 'number'],
  ['wilting_point_pct', 'Wilting point (% VWC)', 'number'],
  ['field_capacity_pct', 'Field capacity (% VWC)', 'number'],
  ['saturation_pct', 'Saturation (% VWC)', 'number'],
  ['irrigation_capacity_l_per_hour', 'Irrigation capacity (L/h)', 'number'],
  ['water_available_l', 'Available water (L)', 'number'],
  ['labour_hours', 'Available labour (h)', 'number'],
  ['budget_inr', 'Budget (₹)', 'number'],
  ['risk_tolerance', 'Risk tolerance', ['low', 'medium', 'high']],
];

const sensorLabels = {
  soil_moisture_shallow: 'Soil moisture · shallow',
  soil_moisture_deep: 'Soil moisture · deep',
  soil_temperature: 'Soil temperature',
  air_temperature: 'Air temperature',
  air_humidity: 'Air humidity',
  air_pressure: 'Air pressure',
  rainfall: 'Legacy simulated rainfall',
  rain_detected: 'Raindrop sensor',
};

const profiles = { normal: 'Normal', dry: 'Dry soil', hot: 'Heat stress', 'heavy-rain': 'Heavy rain' };

function readingText(reading) {
  if (!reading) return '—';
  if (reading.sensor_id === 'rain_detected') return reading.value ? 'Wet' : 'Dry';
  return `${reading.value} ${reading.unit}`;
}

async function api(path, body, signal, method = 'PUT') {
  const response = await fetch(`/api/${path}`, {
    cache: 'no-store', signal,
    ...(body === undefined ? {} : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    const detail = Array.isArray(result.detail) ? result.detail.map(item => item.msg).join('; ') : result.detail;
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return response.json();
}

function PlotEditor({ initial }) {
  const [draft, setDraft] = useState(initial);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setMessage('');
    try {
      const payload = Object.fromEntries(fields.map(([key, , type]) => [key,
        type === 'number' ? (draft[key] === '' || draft[key] == null ? null : Number(draft[key])) : draft[key],
      ]));
      setDraft(await api('plot', payload, undefined, 'PATCH'));
      setMessage('Plot settings saved.');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setSaving(false);
    }
  }

  return <form onSubmit={save} className="field-form">
    <p className="section-note">Illustrative defaults. Enter your plot’s actual values when available.</p>
    <div className="form-grid">
      {fields.map(([key, label, type]) => <label key={key}>{label}
        {Array.isArray(type)
          ? <select value={draft[key]} onChange={event => setDraft({ ...draft, [key]: event.target.value })}>
              {type.map(option => <option key={option} value={option}>{option}</option>)}
            </select>
          : <input type={type || 'text'} step={type === 'number' ? 'any' : undefined}
              required={key !== 'latitude' && key !== 'longitude'} value={draft[key] ?? ''}
              onChange={event => setDraft({ ...draft, [key]: event.target.value })} />}
      </label>)}
    </div>
    <div className="form-actions"><button className="primary-button" disabled={saving}>{saving ? 'Saving…' : 'Save plot'}</button><span role="status">{message}</span></div>
  </form>;
}

function SimulatorEditor({ initial }) {
  const [draft, setDraft] = useState(initial);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setMessage('');
    try {
      const { profile, seed, enabled } = draft;
      setDraft(await api('simulator', { profile, seed: Number(seed), enabled }));
      setMessage('Simulator settings saved.');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setSaving(false);
    }
  }

  return <form onSubmit={save} className="field-form">
    <div className="form-grid simulator-grid">
      <label>Scenario<select value={draft.profile} onChange={event => setDraft({ ...draft, profile: event.target.value })}>
        {Object.entries(profiles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Random seed<input type="number" min="0" max="2147483647" required value={draft.seed} onChange={event => setDraft({ ...draft, seed: event.target.value })} /></label>
      <label className="checkbox-field"><input type="checkbox" checked={draft.enabled} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} />Generate readings every {draft.interval_seconds}s</label>
    </div>
    <div className="form-actions"><button className="primary-button" disabled={saving}>{saving ? 'Saving…' : 'Apply simulator settings'}</button><span role="status">{message}</span></div>
  </form>;
}

export default function FieldPanel() {
  const [plot, setPlot] = useState(null);
  const [simulator, setSimulator] = useState(null);
  const [samples, setSamples] = useState([]);
  const [configError, setConfigError] = useState('');
  const [readingError, setReadingError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const [plotResult, simulatorResult] = await Promise.all([api('plot', undefined, controller.signal), api('simulator', undefined, controller.signal)]);
        if (!controller.signal.aborted) {
          setPlot(plotResult);
          setSimulator(simulatorResult);
          setConfigError('');
        }
      } catch (error) {
        if (!controller.signal.aborted) setConfigError(error.message);
      }
    }
    load();
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const result = await api('readings?limit=24', undefined, controller.signal);
        if (!controller.signal.aborted) {
          setSamples(result.samples);
          setReadingError('');
        }
      } catch (error) {
        if (!controller.signal.aborted) setReadingError(error.message);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5000);
      }
    }
    refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  const latest = samples[0];
  return <>
    <section className="detail-card" aria-labelledby="readings-heading">
      <div className="section-heading"><h2 id="readings-heading">Field readings</h2><span className="status-badge warning">Simulated data</span></div>
      {readingError && <p role="alert" className="notice">{readingError}</p>}
      {latest ? <>
        <p className="section-note">{profiles[latest.profile]} · {new Date(latest.observed_at).toLocaleString()}</p>
        <dl className="metrics sensor-metrics">
          {latest.readings.map(reading => <div className="metric" key={reading.sensor_id}>
            <dt>{sensorLabels[reading.sensor_id] || reading.sensor_id}</dt><dd>{readingText(reading)}</dd>
          </div>)}
        </dl>
        <details className="history"><summary>Recent samples ({samples.length})</summary><div className="table-scroll"><table>
          <thead><tr><th>Observed</th><th>Scenario</th><th>Shallow moisture</th><th>Air temperature</th><th>Rain detection</th></tr></thead>
          <tbody>{samples.map(sample => <tr key={sample.id}><td>{new Date(sample.observed_at).toLocaleString()}</td><td>{profiles[sample.profile]}</td>
            {['soil_moisture_shallow', 'air_temperature', 'rain_detected'].map(sensor => <td key={sensor}>{readingText(sample.readings.find(item => item.sensor_id === sensor))}</td>)}</tr>)}</tbody>
        </table></div></details>
      </> : <p>Waiting for the first sample.</p>}
    </section>
    {configError && <p role="alert" className="notice">{configError}</p>}
    <section className="detail-card"><h2>Simulator</h2>{simulator ? <SimulatorEditor initial={simulator} /> : <p>Loading simulator settings…</p>}</section>
    <section className="detail-card"><h2>Plot configuration</h2>{plot ? <PlotEditor initial={plot} /> : <p>Loading plot settings…</p>}</section>
  </>;
}
