import { useEffect, useState } from 'react';

const fields = [
  ['name', 'Plot name'], ['area_m2', 'Area (m²)', 'number'],
  ['soil_type', 'Soil type'], ['crop', 'Crop', ['Tomato']],
  ['crop_stage', 'Crop stage', ['initial', 'development', 'mid-season', 'late-season']],
  ['root_depth_m', 'Root depth (m)', 'number'],
  ['wilting_point_pct', 'Wilting point (% VWC)', 'number'],
  ['field_capacity_pct', 'Field capacity (% VWC)', 'number'],
  ['saturation_pct', 'Saturation (% VWC)', 'number'],
  ['shallow_layer_fraction', 'Shallow layer fraction of root depth (0–1)', 'number'],
  ['shallow_probe_depth_m', 'Shallow probe depth (m)', 'number'],
  ['deep_probe_depth_m', 'Deep probe depth (m)', 'number'],
  ['irrigation_capacity_l_per_hour', 'Irrigation capacity (L/h)', 'number'],
  ['water_available_l', 'Daily water allowance (L)', 'number'],
];

const calibrationFields = [
  ['shallow_raw_at_wilting', 'Shallow probe raw at wilting point', 'number'],
  ['shallow_raw_at_field_capacity', 'Shallow probe raw at field capacity', 'number'],
  ['deep_raw_at_wilting', 'Deep probe raw at wilting point', 'number'],
  ['deep_raw_at_field_capacity', 'Deep probe raw at field capacity', 'number'],
  ['solar_raw_dark', 'Solar raw in darkness', 'number'],
  ['solar_raw_bright', 'Solar raw at reference brightness', 'number'],
  ['rain_catchment_area_cm2', 'Rain catchment area (cm²)', 'number'],
  ['rain_storage_area_cm2', 'Bottle cross-section (cm²)', 'number'],
  ['rain_empty_distance_cm', 'Empty bottle distance (cm)', 'number'],
  ['rain_min_distance_cm', 'Minimum valid gauge distance (cm)', 'number'],
  ['rain_sample_interval_seconds', 'Gauge measurement interval (300–600 s)', 'number'],
  ['flow_pulses_per_litre', 'Flow meter pulses per litre', 'number'],
];

const soilCalibrationFields = new Set([
  'wilting_point_pct', 'field_capacity_pct', 'saturation_pct',
  'shallow_raw_at_wilting', 'shallow_raw_at_field_capacity', 'deep_raw_at_wilting', 'deep_raw_at_field_capacity',
]);

const sensorLabels = {
  soil_moisture_shallow: 'Soil moisture · shallow',
  soil_moisture_deep: 'Soil moisture · deep',
  air_temperature: 'Air temperature · BME280',
  air_humidity: 'Humidity · BME280',
  air_pressure: 'Pressure · BME280',
  solar_intensity: 'Relative sunlight',
  rain_detected: 'Raindrop sensor',
  rain_gauge_distance: 'Bottle gauge distance',
  rainfall_increment: 'Measured rain increment',
  rain_gauge_relay_on: 'Gauge relay at sample',
  pump_on: 'Mock pump',
  pump_relay_on: 'Pump relay',
  flow_expected: 'Expected flow',
  flow_rate: 'Measured flow',
  flow_interval_volume: 'Water this interval',
  flow_total_volume: 'Meter total · current mock run',
  soil_temperature: 'Soil temperature (legacy)',
  rainfall: 'Rainfall (legacy)',
};

const profiles = { normal: 'Normal', dry: 'Dry soil', hot: 'Heat stress', 'heavy-rain': 'Heavy rain' };

function readingText(reading) {
  if (!reading) return '—';
  if (reading.quality === 'not_sampled') return 'Not sampled';
  if (reading.quality === 'missing') return 'Missing';
  if (reading.quality === 'invalid') return 'Invalid';
  if (reading.value == null) return '—';
  if (reading.sensor_id === 'rain_detected') return reading.value ? 'Wet' : 'Dry';
  if (reading.unit === 'boolean') return reading.value ? 'On' : 'Off';
  return `${reading.value} ${reading.unit}${reading.quality === 'suspect' ? ' (suspect)' : ''}`;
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
      const payload = Object.fromEntries([...fields, ...calibrationFields].map(([key, , type]) => [key,
        type === 'number' ? (draft[key] === '' || draft[key] == null ? null : Number(draft[key])) : draft[key],
      ]));
      payload.soil_calibration_confirmed = draft.soil_calibration_confirmed;
      setDraft(await api('plot', payload, undefined, 'PATCH'));
      setMessage('Plot settings saved.');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setSaving(false);
    }
  }

  function change(key, value) {
    setDraft(previous => ({ ...previous, [key]: value,
      soil_calibration_confirmed: soilCalibrationFields.has(key) ? false : previous.soil_calibration_confirmed }));
  }

  function renderFields(group) {
    return <div className="form-grid">
      {group.map(([key, label, type]) => <label key={key}>{label}
        {Array.isArray(type)
          ? <select value={draft[key]} onChange={event => change(key, event.target.value)}>
              {type.map(option => <option key={option} value={option}>{option}</option>)}
            </select>
          : <input type={type || 'text'} step={type === 'number' ? 'any' : undefined}
              required={key !== 'latitude' && key !== 'longitude'} value={draft[key] ?? ''}
              onChange={event => change(key, event.target.value)} />}
      </label>)}
    </div>;
  }

  return <form onSubmit={save} className="field-form">
    <p className="section-note">One irrigation zone. Soil properties and calibration are illustrative until measured.</p>
    {renderFields(fields)}
    <details className="history" open><summary>Sensor calibration and rain gauge</summary>
      <p className="section-note">Moisture raw readings map to the configured wilting point and field capacity. Gauge geometry assumes a cylindrical bottle.</p>
      {renderFields(calibrationFields)}
      <label className="form-actions"><input type="checkbox" checked={draft.soil_calibration_confirmed ?? false}
        onChange={event => change('soil_calibration_confirmed', event.target.checked)} />
        I verified both installed soil probes against the configured calibration points.</label>
    </details>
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
      const { profile, seed, enabled, flow_fault, flow_meter_fault, sensor_fault, fault_sensor, connectivity } = draft;
      setDraft(await api('simulator', { profile, seed: Number(seed), enabled, flow_fault, flow_meter_fault, sensor_fault, fault_sensor, connectivity }));
      setMessage('Simulator settings saved.');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setSaving(false);
    }
  }

  return <form onSubmit={save} className="field-form">
    <p className="section-note">The irrigation controller drives simulated pump readings. Changing scenario or seed starts a new mock field; changing faults or connectivity keeps the current field state.</p>
    <div className="form-grid simulator-grid">
      <label>Scenario<select value={draft.profile} onChange={event => setDraft({ ...draft, profile: event.target.value })}>
        {Object.entries(profiles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Random seed<input type="number" min="0" max="2147483647" required value={draft.seed} onChange={event => setDraft({ ...draft, seed: event.target.value })} /></label>
      <label>Flow condition<select value={draft.flow_fault} onChange={event => setDraft({ ...draft, flow_fault: event.target.value })}>
        {['none', 'startup-transient', 'low-flow', 'no-flow', 'moderate-high-flow', 'high-flow', 'unexpected-flow'].map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label>Flow meter fault<select value={draft.flow_meter_fault ?? 'none'} onChange={event => setDraft({ ...draft, flow_meter_fault: event.target.value })}>
        {['none', 'missing', 'stuck', 'noisy'].map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label>Sensor fault<select value={draft.sensor_fault} onChange={event => setDraft({ ...draft, sensor_fault: event.target.value })}>
        {['none', 'missing', 'noisy', 'drifting'].map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label>Fault sensor<select value={draft.fault_sensor} onChange={event => setDraft({ ...draft, fault_sensor: event.target.value })}>
        {['soil_moisture_shallow', 'soil_moisture_deep', 'air_temperature', 'air_humidity', 'air_pressure', 'solar_intensity'].map(value => <option key={value} value={value}>{sensorLabels[value]}</option>)}
      </select></label>
      <label>Mock connectivity<select value={draft.connectivity} onChange={event => setDraft({ ...draft, connectivity: event.target.value })}>
        {['wifi', 'mobile-data', 'sms-only', 'offline'].map(value => <option key={value}>{value}</option>)}
      </select></label>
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
      <div className="section-heading"><h2 id="readings-heading">Field readings</h2><span className="status-badge warning">{latest?.source === 'mock' || !latest ? 'Simulated data' : latest.source}</span></div>
      {readingError && <p role="alert" className="notice">{readingError}</p>}
      {latest ? <>
        <p className="section-note">{profiles[latest.profile]} · {new Date(latest.observed_at).toLocaleString()}
          {latest.contract_version === 1 ? ' · Legacy sample' : ` · Run ${latest.run_id} · Mock connectivity: ${latest.connectivity}`}</p>
        <dl className="metrics sensor-metrics">
          {[...latest.readings].sort((a, b) => Object.keys(sensorLabels).indexOf(a.sensor_id) - Object.keys(sensorLabels).indexOf(b.sensor_id)).map(reading => <div className="metric" key={reading.sensor_id}>
            <dt>{sensorLabels[reading.sensor_id] || reading.sensor_id}</dt><dd>{readingText(reading)}</dd>
            {reading.depth_m != null && <dd><small>Depth {reading.depth_m} m</small></dd>}
            {reading.quality_reason && reading.quality !== 'not_sampled' && <dd><small>{reading.quality_reason.replaceAll('_', ' ')}</small></dd>}
          </div>)}
        </dl>
        <details className="history"><summary>Recent samples ({samples.length})</summary><div className="table-scroll"><table>
          <thead><tr><th>Observed</th><th>Source</th><th>Scenario</th><th>Shallow</th><th>Deep</th><th>Rain increment</th><th>Pump</th><th>Flow</th></tr></thead>
          <tbody>{samples.map(sample => <tr key={sample.id}><td>{new Date(sample.observed_at).toLocaleString()}</td><td>{sample.source}{sample.contract_version === 1 ? ' · legacy' : ` · run ${sample.run_id}`}</td><td>{profiles[sample.profile]}</td>
            {['soil_moisture_shallow', 'soil_moisture_deep', 'rainfall_increment', 'pump_on', 'flow_rate'].map(sensor => <td key={sensor}>{readingText(sample.readings.find(item => item.sensor_id === sensor))}</td>)}</tr>)}</tbody>
        </table></div></details>
        <details className="history"><summary>Recent mock events</summary>
          <div className="table-scroll"><table><thead><tr><th>Observed</th><th>Event</th><th>Details</th></tr></thead>
            <tbody>{samples.flatMap(sample => (sample.events || []).map(event => <tr key={event.id}>
              <td>{new Date(sample.observed_at).toLocaleString()}</td><td>{event.event_type.replaceAll('_', ' ')}</td>
              <td>{Object.entries(event.details).map(([key, value]) => `${key.replaceAll('_', ' ')}: ${value ?? '—'}`).join(' · ')}</td>
            </tr>))}</tbody></table></div>
        </details>
      </> : <p>Waiting for the first sample.</p>}
    </section>
    {configError && <p role="alert" className="notice">{configError}</p>}
    <section className="detail-card"><h2>Simulator</h2>{simulator ? <SimulatorEditor initial={simulator} /> : <p>Loading simulator settings…</p>}</section>
    <section className="detail-card" aria-labelledby="plot-configuration"><h2 id="plot-configuration">Plot configuration</h2>{plot ? <PlotEditor initial={plot} /> : <p>Loading plot settings…</p>}</section>
  </>;
}
