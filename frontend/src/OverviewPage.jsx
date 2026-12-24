import { useState } from 'react';
import { Icon } from './NavigationDock.jsx';
import CropModel from './CropModel.jsx';
import MobileCameraCard from './MobileCameraCard.jsx';
import usePollingSnapshot from './usePollingSnapshot.js';

const providers = { 'open-meteo': 'Open-Meteo', google: 'Google Maps Weather', local: 'Local ET estimate' };
const providerLinks = { 'open-meteo': 'https://open-meteo.com/', google: 'https://developers.google.com/maps/documentation/weather/overview' };
const missing = '—';
const number = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1 });
const date = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short' });
const clock = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit' });
const display = (value, unit = '') => value == null ? missing : `${number.format(value)}${unit}`;
const timestamp = value => value ? `${date.format(new Date(value))}, ${clock.format(new Date(value))} IST` : missing;

function Definition({ label, children }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

function Conditions({ data }) {
  const { soil, plot } = data ?? {};
  const calibrated = Boolean(plot?.soil_calibration_confirmed && soil?.estimate_pct != null);
  const deepLive = !calibrated && soil?.deep_pct != null;
  const live = calibrated || deepLive || soil?.estimate_pct != null;
  const mock = !live && soil?.simulated_age_seconds != null && soil.simulated_age_seconds <= 60;
  const moisture = calibrated ? soil.estimate_pct : deepLive ? soil.deep_pct : soil?.estimate_pct != null ? soil.estimate_pct : mock ? soil.simulated_pct : null;
  const moistureSource = calibrated ? 'Root-zone estimate' : deepLive ? `Deep probe (A1) · raw ${soil.deep_raw}` : soil?.estimate_pct != null ? 'Uncalibrated probes' : mock ? 'Simulation' : 'Awaiting probes';
  const { local, current, provider } = data?.weather ?? {};
  const source = key => local?.[key] != null ? 'On-site sensor' : current?.[key] != null ? providers[provider] : 'No reading';
  const readings = [
    ['drop', 'Soil moisture', display(moisture, '%'), moistureSource],
    ['temp', 'Air temperature', display(local?.temperature_c ?? current?.temperature_c, '°C'), source('temperature_c')],
    ['humidity', 'Humidity', display(local?.humidity_pct ?? current?.humidity_pct, '%'), source('humidity_pct')],
    ['sun', 'Sunlight', display(local?.relative_sunlight_pct, '%'), 'Relative intensity'],
  ];
  return <section className="conditions" aria-label="Current conditions">
    {readings.map(([icon, label, value, source]) => <article className="overview-panel reading" key={icon}>
      <span className={icon}><Icon name={icon} /></span>
      <h2>{label}</h2><strong>{value}</strong><p>{source}</p>
    </article>)}
  </section>;
}

function SoilCard({ data }) {
  const { soil, plot } = data ?? {};
  return <article className="overview-panel">
    <h2>Soil probes</h2>
    <dl className="dashboard-metrics">
      <Definition label="Shallow probe">{display(soil?.layers.shallow, '%')}</Definition>
      <Definition label="Deep probe (A1)">{display(soil?.layers.deep ?? soil?.deep_pct, '%')}{soil?.layers.deep == null && soil?.deep_raw != null ? ` · raw ${soil.deep_raw}` : ''}</Definition>
      <Definition label="Field capacity">{display(plot?.field_capacity_pct, '%')}</Definition>
      <Definition label="Wilting point">{display(plot?.wilting_point_pct, '%')}</Definition>
    </dl>
    {plot && !plot.soil_calibration_confirmed && <p className="dashboard-note">Verify both probes in <a href="/operations#plot-configuration">plot configuration</a> to enable a field-based forecast.</p>}
  </article>;
}

function PumpCard({ data }) {
  const plan = data?.recommendation;
  const observed = Date.parse(data?.observed_at);
  const next = plan?.actions.find(action => Date.parse(action.start_at) + action.duration_seconds * 1000 > observed);
  const due = next && Date.parse(next.start_at) <= observed;
  const field = data?.forecast_source === 'field';
  const relayOn = Boolean(data?.pump?.relay_on);
  const soilDry = Boolean(data?.pump?.soil_dry);
  return <article className={`overview-panel pump-panel${relayOn ? ' pump-running' : ''}`}>
    <div className="dashboard-card-heading"><h2>Irrigation</h2>
      {data && (relayOn || field) && <span className={`mode ${relayOn ? 'pump-on-badge' : ''}`}>{relayOn ? 'Pump ON' : 'Field advisory'}</span>}
    </div>
    <h3>{relayOn ? 'Irrigating now' : next ? due ? 'Water now' : timestamp(next.start_at)
      : plan?.strategy === 'no-action' ? <><Icon name="check" />No watering needed</> : 'Awaiting a plan'}</h3>
    {relayOn && (
      <div className="water-animation" aria-label="Watering animation">
        <div className="water-wave" />
        <div className="water-drops">
          <span className="water-drop" />
          <span className="water-drop" />
          <span className="water-drop" />
        </div>
        <span className="water-label">Watering active · D7 relay ON</span>
      </div>
    )}
    {next && <p>Next watering · {display(next.target_l, ' L')}</p>}
    {data?.plan_reason && <p>{data.plan_reason}</p>}
    <dl className="dashboard-metrics">
      <Definition label="Relay pump (D7)">{relayOn ? 'ON' : 'OFF'}</Definition>
      <Definition label="Soil condition">{data?.hardware_state === 'live' ? (soilDry ? 'Dry' : 'Moist') : 'Waiting for sensor'}</Definition>
      <Definition label="Net need · next 24 h">{display(data?.forecast?.summary.next_24h_irrigation_need_l, ' L')}</Definition>
      <Definition label="Last simulated run">{data?.last_simulated_start ? timestamp(data.last_simulated_start) : 'No runs yet'}</Definition>
    </dl>
    <a className="overview-link" href="/operations#irrigation-heading">Irrigation operations <span aria-hidden="true">→</span></a>
  </article>;
}

const weatherRows = [['temperature_c', 'Air temperature', ' °C'], ['humidity_pct', 'Relative humidity', '%']];

function WeatherCard({ weather }) {
  const api = weather?.current;
  const next = weather?.upcoming;
  return <article className="overview-panel weather-panel">
    <div className="dashboard-card-heading"><h2>Field weather</h2>
      {weather?.provider && <a className="overview-link dashboard-source" href={providerLinks[weather.provider]}>{providers[weather.provider]} · {weather.state}</a>}
    </div>
    <dl className="dashboard-metrics">
      {weatherRows.map(([key,label,unit]) => <Definition key={key} label={label + ' · DHT11 / API'}>
        {display(weather?.local[key], unit)} / {display(api?.[key], unit)}
      </Definition>)}
      <Definition label="Forecast rain">{display(next?.precipitation_mm, ' mm')}</Definition>
      <Definition label="Forecast wind">{display(next?.wind_kmh, ' km/h')}</Definition>
      <Definition label="API pressure">{display(api?.pressure_hpa, ' hPa')}</Definition>
      <Definition label="Forecast reference ET">{display(next?.et0_mm, ' mm')}</Definition>
      <Definition label="Solar sensor · relative">{display(weather?.local.relative_sunlight_pct, '%')}</Definition>
      <Definition label="API solar radiation">{display(api?.solar_w_m2, ' W/m²')}</Definition>
    </dl>
    {weather?.location_set === false && <a href="/operations#weather-heading">Set forecast location</a>}
    {next && <p className="dashboard-note">Next forecast hour · {timestamp(next.valid_at)}</p>}
  </article>;
}

function PlotCard({ plot, coefficient }) {
  return <section className="plot-profile">
    <div className="dashboard-card-heading"><h2>{plot?.name ?? 'Plot profile'}</h2><a className="overview-link dashboard-source" href="/operations#plot-configuration">Edit plot</a></div>
    <dl className="dashboard-metrics plot-metrics">
      <Definition label="Crop">{plot?.crop ?? missing}</Definition>
      <Definition label="Soil">{plot?.soil_type ?? missing}</Definition>
      <Definition label="Growth stage">{plot ? plot.crop_stage[0].toUpperCase() + plot.crop_stage.slice(1).replaceAll('-', ' ') : missing}</Definition>
      <Definition label="Plot area">{display(plot?.area_m2, ' m²')}</Definition>
      <Definition label="Root depth">{display(plot?.root_depth_m, ' m')}</Definition>
      <Definition label="Crop coefficient">{display(coefficient)}</Definition>
      <Definition label="Daily water allowance">{display(plot?.water_available_l, ' L')}</Definition>
      <Definition label="Planned pump capacity">{display(plot?.irrigation_capacity_l_per_hour, ' L/h')}</Definition>
    </dl>
  </section>;
}

function WaterChart({ data }) {
  const hours = data?.forecast?.hours ?? [];
  const summary = data?.forecast?.summary;
  const range = summary?.next_24h_irrigation_range_l;
  const [view, setView] = useState('Demand');
  const [hover, setHover] = useState(null);
  const history = view === 'Usage';
  const demand = view === 'Demand';
  const unit = demand ? ' mm' : ' L';
  const points = history ? (data?.water_history ?? []).slice(0, 7).reverse().map(day => ({
    label: date.format(new Date(day.day + 'T12:00:00+05:30')), value: day.metered_l,
  })) : hours.map(hour => ({
    label: clock.format(new Date(hour.start_at)),
    value: demand ? hour.crop_water_need_mm : hour.net_irrigation_need_l,
  }));
  const max = Math.max(...points.map(point => point.value), demand ? .01 : 1);
  const step = 10 ** Math.floor(Math.log10(max)) / 10;
  const top = Math.ceil(max / (4 * step)) * 4 * step;
  const x = i => history ? (i + .5) / points.length * 100 : i * 100 / Math.max(1, points.length - 1);
  const y = value => 100 - value / top * 100;
  const line = points.map(({ value }, i) => x(i) + ',' + y(value)).join(' ');
  const active = points[hover];
  const precision = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 4 });
  return <section className="overview-panel water-panel" aria-labelledby="water-title">
    <div className="dashboard-card-heading"><h2 id="water-title">{history ? 'Water used' : demand ? 'Crop water demand' : 'Net irrigation need'}</h2>
      <div className="chart-tabs">{['Demand', 'Net need', 'Usage'].map(tab =>
        <button key={tab} aria-pressed={view === tab} onClick={() => { setView(tab); setHover(null); }}>{tab}</button>)}</div>
    </div>
    <p>{history ? 'Daily simulated meter totals' : (data?.forecast_source === 'field' ? 'Field forecast' : 'Simulation') + ' · Next ' + hours.length + ' hours'} · {unit.trim()} · IST</p>
    {points.length ? <div className={history ? "plot history-plot" : "plot demand-plot"} onPointerLeave={() => setHover(null)}>
      {[0, 1, 2, 3, 4].map(i => <div key={i} className="grid-line" style={{bottom: i * 25 + '%'}}><span>{precision.format(i * top / 4)}</span></div>)}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id="fill" x2="0" y2="1">
          <stop stopColor="#13ad81" stopOpacity=".32"/><stop offset="1" stopColor="#13ad81" stopOpacity=".03"/>
        </linearGradient></defs>
        {history ? points.map(({ value }, i) => <rect key={i} x={x(i) - 20 / points.length} y={y(value)} width={40 / points.length} height={100 - y(value)} fill="currentColor"/>) :
          <><polygon points={'0,100 ' + line + ' 100,100'} fill="url(#fill)"/>
            <polyline points={line} fill="none" stroke="currentColor" strokeWidth="3" vectorEffect="non-scaling-stroke"/></>}
      </svg>
      {points.map(({ label, value }, i) => <button key={i} className="point"
        aria-label={label + ' · ' + precision.format(value) + unit}
        style={{left: x(i) + '%', width: 100 / points.length + '%'}}
        onPointerEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}>
        {(history || i % 4 === 0) && <span aria-hidden="true">{label}</span>}
      </button>)}
      {active && <output style={{left: Math.min(85, Math.max(15, x(hover))) + '%'}}>{active.label} · {precision.format(active.value)}{unit}</output>}
    </div> : <p className="empty">No {history ? 'meter history' : 'forecast'} available.</p>}
    {!history && data?.forecast && <p className="chart-summary">
      <span>Demand <b>{display(hours.reduce((sum, row) => sum + row.crop_water_need_mm, 0), ' mm')}</b></span>
      <span>Rain <b>{data.forecast.provider === 'local' ? 'Unknown' : display(hours.reduce((sum, row) => sum + row.rain_mm, 0), ' mm')}</b></span>
      <span>Reference ET <b>{display(hours.reduce((sum, row) => sum + row.et0_mm, 0), ' mm')}</b></span>
    </p>}
    {history && <p className="chart-summary">Total for days shown <b>{display(points.reduce((sum, row) => sum + row.value, 0), ' L')}</b></p>}
    {!history && data?.forecast_note && <p>{data.forecast_note}</p>}
    {view === 'Net need' && data?.forecast && <p>{providers[data.forecast.provider]} · {data.forecast.confidence} confidence
      {range && range[0] !== range[1] && ' · ' + range.map(value => display(value)).join('–') + ' L sensitivity range'}</p>}
  </section>;
}

export default function OverviewPage() {
  const { snapshot, error } = usePollingSnapshot('/api/overview', 2000);
  const data = error ? null : snapshot;
  const status = { live: 'Live telemetry', stale: 'Telemetry stale', waiting: 'Waiting for the UNO Q', local: 'Local preview' };
  return <div className="app-shell">
    <main className="content overview">
      <header className="overview-heading">
        <div><h1>Farm overview</h1><p>{data?.plot.name ?? 'Field conditions'}{data && ` · ${data.plot.crop} · ${data.plot.soil_type} soil`}</p></div>
        <div className="overview-connection" role="status">
          <span className={`status-badge ${data?.hardware_state === 'live' ? 'positive' : error ? 'warning' : 'neutral'}`}>
            <span className="status-dot" />{error ? 'Dashboard unavailable' : status[data?.hardware_state] ?? 'Connecting'}
          </span>
          {data?.hardware_at && <p>Last field reading <time dateTime={data.hardware_at}>{timestamp(data.hardware_at)}</time></p>}
        </div>
      </header>
      {error && <p className="notice" role="alert">Could not refresh the dashboard. Reconnecting automatically.</p>}
      <Conditions data={data} />
      <div className="overview-layout"><WaterChart data={data} /><PumpCard data={data} /></div>
      <div className="secondary">
        <SoilCard data={data} />
        <WeatherCard weather={data?.weather} />
        <aside className="overview-panel" aria-label="Crop and plot profile">
          <PlotCard plot={data?.plot} coefficient={data?.crop_coefficient} />
          <details><summary>Crop preview</summary><CropModel crop={data?.plot.crop} stage={data?.plot.crop_stage} /></details>
        </aside>
        <MobileCameraCard />
      </div>
    </main>
  </div>;
}
