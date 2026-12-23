import { useEffect, useState } from 'react';

const riskNames = { drought: 'Drought', heat: 'Heat stress', waterlogging: 'Waterlogging' };
const riskOrder = { low: 0, moderate: 1, high: 2 };
const providers = { 'google': 'Google Weather', 'open-meteo': 'Open-Meteo', 'local': 'Local sensor estimate' };
const methods = {
  'provider-et0': 'Provider reference ET',
  'forecast-hargreaves': 'Forecast temperature · Hargreaves',
  'local-hargreaves': 'Local temperature · Hargreaves',
  'local-estimated-penman-monteith': 'Local estimated Penman–Monteith',
  'assumed-4mm-day': 'Illustrative 4 mm/day',
};

function formatNumber(number, digits = 1) {
  return number == null ? '—' : new Intl.NumberFormat('en-IN', { maximumFractionDigits: digits }).format(number);
}

function time(value) {
  return value ? new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(value)) : '—';
}

function RiskBadge({ level }) {
  return <span className={`risk-badge risk-${level}`}>{level}</span>;
}

function RiskTimeline({ timeline }) {
  const groups = [];
  for (let index = 0; index < timeline.length; index += 6) groups.push(timeline.slice(index, index + 6));
  return <div className="risk-timeline" aria-label="Peak risk in six-hour windows">
    {Object.entries(riskNames).map(([key, label]) => <div className="risk-track" key={key}>
      <span>{label}</span><div className="risk-cells" style={{ gridTemplateColumns: `repeat(${groups.length}, minmax(0, 1fr))` }}>
        {groups.map(group => {
          const level = group.reduce((peak, row) => riskOrder[row.risks[key]] > riskOrder[peak] ? row.risks[key] : peak, 'low');
          return <span key={group[0].valid_at} className={`risk-cell risk-${level}`} title={`${label}: ${level} · ${time(group[0].start_at)} – ${time(group.at(-1).valid_at)} IST`} aria-label={`${time(group[0].start_at)}: ${level}`} />;
        })}
      </div>
    </div>)}
    <p className="section-note">Each block represents up to 6 hours. <RiskBadge level="low" /> <RiskBadge level="moderate" /> <RiskBadge level="high" /></p>
  </div>;
}

function ProviderTwin({ run }) {
  const summary = run.summary;
  return <article className="weather-provider twin-provider">
    <div className="section-heading"><h3>{providers[run.provider] ?? run.provider}</h3><span className={`status-badge ${run.weather_state === 'fresh' ? 'positive' : 'warning'}`}>{run.provider === 'local' ? 'Local estimate' : `${run.weather_state} weather`}</span></div>
    {run.status !== 'ready' ? <p>{run.message || 'No usable forecast for this provider.'}</p> : <>
      <p className="section-note">{run.hours} hours · {time(run.start_at)} – {time(run.end_at)} IST · {run.confidence} confidence</p>
      <dl className="metrics weather-metrics">
        <div className="metric"><dt>Net irrigation estimate · next {summary.next_24h_coverage_hours} h</dt><dd>{formatNumber(summary.next_24h_irrigation_need_l, 0)} L</dd><small>{summary.next_24h_irrigation_range_l.map(value => formatNumber(value, 0)).join('–')} L sensitivity range</small></div>
        <div className="metric"><dt>Net irrigation · full forecast</dt><dd>{formatNumber(summary.net_irrigation_need_l, 0)} L</dd><small>{formatNumber(summary.net_irrigation_need_mm, 2)} mm</small></div>
        <div className="metric"><dt>Crop water demand</dt><dd>{formatNumber(summary.crop_water_need_mm)} mm</dd></div>
        <div className="metric"><dt>Potential crop ET for plot</dt><dd>{formatNumber(summary.crop_water_need_l, 0)} L</dd></div>
        <div className="metric"><dt>Forecast rain</dt><dd>{run.provider === 'local' ? 'Unknown' : `${formatNumber(summary.rain_mm)} mm`}</dd></div>
        <div className="metric"><dt>Final soil moisture</dt><dd>{formatNumber(summary.end_moisture_pct)}%</dd><small>{run.timeline.at(-1).moisture_range_pct.map(value => formatNumber(value)).join('–')}% sensitivity range</small></div>
      </dl>
      <p className="section-note" style={{ marginTop: '1rem' }}>{run.et_methods.map(method => methods[method] ?? method).join(' · ')}{run.rain_assumption ? ` · Rain ${run.rain_assumption}` : ''}</p>
      <div className="risk-summary">
        {Object.entries(riskNames).map(([key, label]) => {
          const risk = summary.risks[key];
          return <div key={key} className="risk-summary-row"><div><strong>{label}</strong><small>{risk.risk_hours} risk hours · {risk.high_hours} high</small></div><div><RiskBadge level={risk.peak} />{risk.sensitivity_peak !== risk.peak && <small>Up to {risk.sensitivity_peak} in sensitivity cases</small>}</div></div>;
        })}
      </div>
      <RiskTimeline timeline={run.timeline} />
      <details className="history"><summary>Hourly model predictions ({run.hours})</summary><div className="table-scroll"><table>
        <thead><tr><th>End time (IST)</th><th>Shallow / deep</th><th>Soil moisture</th><th>Rain (mm)</th><th>ETc (mm)</th><th>Net need (L)</th><th>Heat</th><th>Drought</th><th>Waterlogging</th></tr></thead>
        <tbody>{run.timeline.map(row => <tr key={row.valid_at}><td>{time(row.valid_at)}</td><td>{formatNumber(row.shallow_moisture_pct)}% / {formatNumber(row.deep_moisture_pct)}%</td><td>{formatNumber(row.soil_moisture_pct)}% <small>({row.moisture_range_pct.map(value => formatNumber(value)).join('–')}%)</small></td><td>{run.provider === 'local' ? '—' : formatNumber(row.rain_mm, 2)}</td><td>{formatNumber(row.crop_water_need_mm, 2)}</td><td>{formatNumber(row.net_irrigation_need_l, 1)}</td><td><RiskBadge level={row.risks.heat} /></td><td><RiskBadge level={row.risks.drought} /></td><td><RiskBadge level={row.risks.waterlogging} /></td></tr>)}</tbody>
      </table></div></details>
    </>}
  </article>;
}

function RootState({ model }) {
  const state = model.root_state;
  const climate = model.local_et;
  return <>
    <dl className="metrics sensor-metrics">
      {state.layers.map((layer, index) => <div className="metric" key={layer.sensor_id}>
        <dt>{index === 0 ? 'Shallow' : 'Deep'} layer · {layer.depth_m} m probe</dt>
        <dd>{formatNumber(layer.estimated_moisture_pct)}% VWC</dd>
        <small>{layer.state} · observed {layer.observed_moisture_pct == null ? layer.input_quality : `${formatNumber(layer.observed_moisture_pct)}%`}</small>
      </div>)}
      <div className="metric"><dt>Root-zone refill deficit</dt><dd>{formatNumber(state.root_deficit_mm, 2)} mm</dd><small>{formatNumber(state.root_deficit_mm * model.area_m2, 0)} L to field capacity</small></div>
      <div className="metric"><dt>Current deficit below stress threshold</dt><dd>{formatNumber(state.deficit_to_threshold_mm, 2)} mm</dd></div>
      <div className="metric"><dt>Measured rain since anchor</dt><dd>{formatNumber(state.measured_rain_mm, 2)} mm</dd></div>
      <div className="metric"><dt>Metered irrigation since anchor</dt><dd>{formatNumber(state.metered_irrigation_l, 1)} L</dd></div>
      <div className="metric"><dt>Estimated applied water since anchor</dt><dd>{formatNumber(state.estimated_applied_irrigation_l, 1)} L</dd><small>{formatNumber(state.unverified_excess_irrigation_l, 1)} L unverified excess</small></div>
      <div className="metric"><dt>Local reference ET</dt><dd>{formatNumber(climate.daily_et0_mm, 2)} mm/day</dd><small>{methods[climate.method] ?? climate.method}</small></div>
      <div className="metric"><dt>Root-state confidence</dt><dd>{state.confidence}</dd><small>{climate.temperature_hours} hourly temperature observations</small></div>
    </dl>
    <details className="history"><summary>Sensor input and correction details</summary>
      <p className="section-note">State history starts at {time(state.anchor_at)} IST. Soil observation correction {formatNumber(state.observation_correction_mm, 3)} mm. Large residuals {state.large_residuals} · uncertain flow intervals {state.uncertain_flow_intervals} · invalid/missing gauge readings {state.rain_gauge_invalid + state.rain_gauge_missing}.</p>
      {state.rain_gauge_overdue && <p className="notice">Rain detected but the gauge measurement is overdue. Recent rainfall is uncertain.</p>}
      <dl className="metrics">
        <div className="metric"><dt>Air temperature</dt><dd>{formatNumber(model.atmosphere.air_temperature)} °C</dd></div>
        <div className="metric"><dt>Air humidity</dt><dd>{formatNumber(model.atmosphere.air_humidity)} %</dd></div>
        <div className="metric"><dt>Air pressure</dt><dd>{formatNumber(model.atmosphere.air_pressure)} hPa</dd></div>
        <div className="metric"><dt>Relative sunlight</dt><dd>{formatNumber(model.atmosphere.solar_intensity)} %</dd></div>
        <div className="metric"><dt>Vapour pressure deficit</dt><dd>{formatNumber(model.atmosphere.vapour_pressure_deficit_kpa, 2)} kPa</dd></div>
      </dl>
      {climate.assumptions.map(assumption => <p className="section-note" key={assumption}>{assumption}</p>)}
    </details>
  </>;
}

export default function TwinPanel() {
  const [model, setModel] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const response = await fetch('/api/twin', {cache: 'no-store', signal: controller.signal});
        if (!response.ok) throw new Error(`Model request failed (${response.status})`);
        const data = await response.json();
        if (!controller.signal.aborted) { setModel(data); setError(''); }
      } catch (failure) { if (!controller.signal.aborted) setError(failure.message); }
      finally { if (!controller.signal.aborted) timer = window.setTimeout(refresh, 15000); }
    }
    refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);
  return <section className="detail-card" aria-labelledby="twin-heading">
    <div className="section-heading"><h2 id="twin-heading">Digital twin · Tomato</h2><span className="status-badge warning">Experimental model</span></div>
    {error && <p className="notice" role="alert">{error} {model && 'Showing the last model result.'}</p>}
    {!model ? <p>Calculating field risks…</p> : <>
      <p className="section-note">Growth stage {model.crop_stage} · Kc {model.crop_coefficient} · seasonal water demand {model.seasonal_water_need_mm.join('–')} mm (FAO estimate).</p>
      {model.message && <p className="notice">{model.message}</p>}
      {model.initial_moisture_pct != null && <>
        <p className="section-note">Estimated root-zone moisture <strong>{model.initial_moisture_pct}%</strong> from {model.initial_source} sensors · {time(model.initial_sample_at)} IST. {model.comparable ? 'Both providers use the same forecast window and starting soil state.' : ''}</p>
        {model.location_assumed && <p className="notice">ET calculation uses the illustrative Wadule location until a plot location is selected.</p>}
        {model.sample_age_seconds > 60 && <p className="notice">Soil moisture observation is stale ({Math.floor(model.sample_age_seconds / 60)} min old).</p>}
        {model.root_state && <RootState model={model} />}
      </>}
      {model.providers.length > 0 && <div className="weather-providers">{model.providers.map(run => <ProviderTwin run={run} key={run.provider} />)}</div>}
      <details className="history"><summary>Model assumptions and sources</summary>
        <p className="section-note">Layered root-zone water balance uses past measured rainfall, metered irrigation and moisture corrections. Future predictions start at the next forecast hour. The net irrigation estimate is an ideal layer water allowance to maintain readily available water while meeting potential crop ET. The risk timeline assumes zero future irrigation. Actual irrigation timing and pump constraints will be handled by the scheduler.</p>
        <p className="section-note">Connected ET uses provider reference ET where available or forecast temperature Hargreaves. Local ET uses measured climate history and clearly labelled missing-data assumptions. Relative sunlight can shape hourly demand when there is sufficient history. Sensitivity cases vary initial moisture, rainfall, ET and temperature.</p>
        <p className="section-note">Drought thresholds use 40% allowable depletion; heat thresholds are 32°C and 35°C. Waterlogging uses the fraction of storage above field capacity and an assumed 8% hourly drainage of excess water. Crop and soil parameters require field calibration.</p>
        <p className="section-note"><a href="https://www.fao.org/4/x0490e/x0490e0b.htm" target="_blank" rel="noreferrer">FAO crop coefficients</a> · <a href="https://www.fao.org/4/x0490e/x0490e0e.htm" target="_blank" rel="noreferrer">FAO soil water stress</a> · <a href="https://www.fao.org/4/X0490e/x0490e07.htm" target="_blank" rel="noreferrer">FAO ET₀</a> · <a href="https://www.ontario.ca/page/extreme-temperature-effects-tomato-and-pepper-crops" target="_blank" rel="noreferrer">Tomato heat stress</a></p>
      </details>
    </>}
  </section>;
}
