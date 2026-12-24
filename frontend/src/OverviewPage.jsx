import SiteHeader from './SiteHeader.jsx';
import CropModel from './CropModel.jsx';
import usePollingSnapshot from './usePollingSnapshot.js';

const providers = { 'open-meteo': 'Open-Meteo', google: 'Google Maps Weather', local: 'Local ET estimate' };
const providerLinks = { 'open-meteo': 'https://open-meteo.com/', google: 'https://developers.google.com/maps/documentation/weather/overview' };
const number = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1 });
const date = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short' });
const clock = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit' });
const display = (value, unit = '') => value == null ? '—' : `${number.format(value)}${unit}`;
const timestamp = value => value ? `${date.format(new Date(value))}, ${clock.format(new Date(value))} IST` : '—';

function Definition({ label, children }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

function SoilCard({ data }) {
  const { soil, plot } = data ?? {};
  const live = soil?.estimate_pct != null;
  const mock = !live && soil?.simulated_age_seconds != null && soil.simulated_age_seconds <= 60;
  const moisture = live ? soil.estimate_pct : mock ? soil.simulated_pct : null;
  const state = live ? plot.soil_calibration_confirmed ? 'Field estimate' : 'Illustrative calibration'
    : mock ? 'Simulation' : 'Awaiting probe readings';
  return <article className="overview-card soil-card">
    <div className="dashboard-card-heading"><h2>Root-zone moisture</h2><span className="status-badge neutral">{state}</span></div>
    <p className="dashboard-number">{display(moisture, '%')}</p>
    <p>Volumetric water content · water as a share of soil volume</p>
    {moisture != null && <meter aria-label="Soil water content" min="0" max={plot.saturation_pct} value={moisture} />}
    <dl className="dashboard-metrics">
      <Definition label="Shallow probe">{display(soil?.layers.shallow, '%')}</Definition>
      <Definition label="Deep probe">{display(soil?.layers.deep, '%')}</Definition>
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
  return <article className="overview-card">
    <div className="dashboard-card-heading"><h2>Pump schedule</h2><span className="status-badge neutral">Pump &amp; meter pending</span></div>
    <dl className="dashboard-metrics pump-metrics">
      <Definition label="Last physical start">No recorded run</Definition>
      <Definition label="Last simulated start">{data?.last_simulated_start ? timestamp(data.last_simulated_start) : 'No recorded run'}</Definition>
      <Definition label={field ? 'Next suggested start · advisory' : 'Next suggested start · simulation'}>
        {next ? due ? 'Due now' : timestamp(next.start_at) : plan?.strategy === 'no-action' ? 'Wait' : 'Awaiting a plan'}
      </Definition>
      <Definition label="Suggested water">{display(next?.target_l ?? (plan?.strategy === 'no-action' ? 0 : null), ' L')}</Definition>
    </dl>
    {data?.plan_reason && <p className="dashboard-note">{data.plan_reason}</p>}
    <a className="overview-link" href="/operations#irrigation-heading">Irrigation operations <span aria-hidden="true">→</span></a>
  </article>;
}

const weatherRows = [['temperature_c', 'Air temperature', ' °C'], ['humidity_pct', 'Relative humidity', '%']];

function WeatherCard({ weather }) {
  const api = weather?.current;
  const next = weather?.upcoming;
  return <article className="overview-card">
    <div className="dashboard-card-heading"><h2>Field weather</h2>
      {weather?.provider && <a className="overview-link dashboard-source" href={providerLinks[weather.provider]}>{providers[weather.provider]} · {weather.state}</a>}
    </div>
    <div className="table-scroll"><table className="dashboard-weather-table">
      <caption className="visually-hidden">Local DHT11 observations and weather API estimates</caption>
      <thead><tr><th scope="col">Reading</th><th scope="col">On-site DHT11</th><th scope="col">API this hour</th><th scope="col">Site value</th></tr></thead>
      <tbody>{weatherRows.map(([key, label, unit]) => <tr key={key}>
        <th scope="row">{label}</th><td>{display(weather?.local[key], unit)}</td><td>{display(api?.[key], unit)}</td>
        <td><strong>{display(weather?.local[key] ?? api?.[key], unit)}</strong></td>
      </tr>)}</tbody>
    </table></div>
    <p className="dashboard-note">{weather?.paired ? 'Site values use the DHT11 where available and the API for gaps.'
      : weather?.location_set === false ? <>Set a <a href="/operations#weather-heading">forecast location</a> to connect weather data.</>
      : weather?.provider ? 'Site values prefer the DHT11. The API supplies forecast conditions.' : 'Weather API readings are unavailable.'}</p>
    <dl className="dashboard-metrics">
      <Definition label="Forecast rain">{display(next?.precipitation_mm, ' mm')}</Definition>
      <Definition label="Forecast wind">{display(next?.wind_kmh, ' km/h')}</Definition>
      <Definition label="API pressure">{display(api?.pressure_hpa, ' hPa')}</Definition>
      <Definition label="Forecast reference ET">{display(next?.et0_mm, ' mm')}</Definition>
      <Definition label="Solar sensor · relative">{display(weather?.local.relative_sunlight_pct, '%')}</Definition>
      <Definition label="API solar radiation">{display(api?.solar_w_m2, ' W/m²')}</Definition>
    </dl>
    {next && <p className="dashboard-note">Next forecast hour · {timestamp(next.valid_at)}</p>}
  </article>;
}

function PlotCard({ plot, coefficient }) {
  return <article className="overview-card plot-card">
    <div className="dashboard-card-heading"><h2>{plot?.name ?? 'Plot profile'}</h2><a className="overview-link dashboard-source" href="/operations#plot-configuration">Edit plot</a></div>
    <dl className="dashboard-metrics plot-metrics">
      <Definition label="Crop">{plot?.crop ?? '—'}</Definition>
      <Definition label="Soil">{plot?.soil_type ?? '—'}</Definition>
      <Definition label="Growth stage">{plot?.crop_stage.replaceAll('-', ' ') ?? '—'}</Definition>
      <Definition label="Plot area">{display(plot?.area_m2, ' m²')}</Definition>
      <Definition label="Root depth">{display(plot?.root_depth_m, ' m')}</Definition>
      <Definition label="Crop coefficient">{display(coefficient)}</Definition>
      <Definition label="Daily water allowance">{display(plot?.water_available_l, ' L')}</Definition>
      <Definition label="Planned pump capacity">{display(plot?.irrigation_capacity_l_per_hour, ' L/h')}</Definition>
    </dl>
  </article>;
}

function WaterChart({ data }) {
  const hours = data?.forecast?.hours ?? [];
  const summary = data?.forecast?.summary;
  const forecast = [];
  for (let index = 0; index < hours.length; index += 6) {
    const group = hours.slice(index, index + 6);
    forecast.push({ label: clock.format(new Date(group[0].start_at)),
      detail: `${timestamp(group[0].start_at)} to ${timestamp(group.at(-1).valid_at)}`,
      litres: group.reduce((total, hour) => total + hour.net_irrigation_need_l, 0) });
  }
  const history = (data?.water_history ?? []).slice(0, 4).reverse().map(day => ({
    label: date.format(new Date(`${day.day}T12:00:00+05:30`)), detail: day.day, litres: day.metered_l,
  }));
  const peak = Math.max(1, ...history.map(bar => bar.litres), ...forecast.map(bar => bar.litres));
  const chart = (bars, tone) => <ul className={`water-bars ${tone}`} style={{ '--bars': bars.length }}>
    {bars.map(bar => <li key={bar.detail} title={`${bar.detail} · ${display(bar.litres, ' L')}`}>
      <span className="water-bar-value">{display(bar.litres, ' L')}</span><div className="water-bar-track" aria-hidden="true">
        <span style={{ height: `${bar.litres / peak * 100}%` }} />
      </div><span>{bar.label}</span>
    </li>)}
  </ul>;
  const forecastLabel = data?.forecast_source === 'field' ? 'Field estimate' : 'Simulation';
  return <section className="overview-card water-card" aria-labelledby="water-title">
    <div className="dashboard-card-heading"><h2 id="water-title">Water use &amp; forecast</h2>
      <span className="status-badge neutral">Litres · IST</span></div>
    <div className="water-chart">
      <div><h3>Water used · simulator</h3><p>Daily totals from the simulated meter.</p>
        {history.length ? chart(history, 'water-history') : <p className="water-empty">No simulated meter history yet.</p>}
      </div>
      <div><h3>Net irrigation needed · {forecastLabel}</h3><p>{data?.forecast ? `Groups of up to six hours · ${providers[data.forecast.provider]} · ${data.forecast.confidence} confidence` : 'Awaiting a water-demand estimate.'}</p>
        {forecast.length ? chart(forecast, 'water-forecast') : <p className="water-empty">No forecast available.</p>}
      </div>
    </div>
    {data?.forecast && <dl className="dashboard-metrics water-metrics">
      <Definition label={`Net need · ${hours.length} h`}>{display(summary.next_24h_irrigation_need_l, ' L')}
        <small>{summary.next_24h_irrigation_range_l.map(value => display(value)).join('–')} L sensitivity range</small></Definition>
      <Definition label="Crop demand">{display(hours.reduce((sum, row) => sum + row.crop_water_need_mm, 0), ' mm')}</Definition>
      <Definition label="Forecast rain">{data.forecast.provider === 'local' ? 'Unknown' : display(hours.reduce((sum, row) => sum + row.rain_mm, 0), ' mm')}</Definition>
      <Definition label="Reference ET">{display(hours.reduce((sum, row) => sum + row.et0_mm, 0), ' mm')}</Definition>
    </dl>}
    {data?.forecast_note && <p className="dashboard-note">{data.forecast_note}</p>}
  </section>;
}

export default function OverviewPage() {
  const { snapshot, error } = usePollingSnapshot('/api/overview', 15000);
  const data = error ? null : snapshot;
  const status = { live: 'Live telemetry', stale: 'Telemetry stale', waiting: 'Waiting for the UNO Q', local: 'Local preview' };
  return <div className="app-shell">
    <SiteHeader current="/" />
    <main className="content overview">
      <header className="overview-hero">
        <div><h1>Farm overview</h1><p>{data?.plot.name ?? 'Field conditions'}{data && ` · ${data.plot.crop} · ${data.plot.soil_type} soil`}</p></div>
        <div className="overview-connection" role="status">
          <span className={`status-badge ${data?.hardware_state === 'live' ? 'positive' : error ? 'warning' : 'neutral'}`}>
            <span className="status-dot" />{error ? 'Dashboard unavailable' : status[data?.hardware_state] ?? 'Connecting'}
          </span>
          {data?.hardware_at && <p>Last field reading <time dateTime={data.hardware_at}>{timestamp(data.hardware_at)}</time></p>}
        </div>
      </header>
      {error && <p className="notice" role="alert">Could not refresh the dashboard. Reconnecting automatically.</p>}
      <div className="dashboard-grid">
        <SoilCard data={data} />
        <PumpCard data={data} />
        <article className="overview-card crop-card"><h2>Crop preview</h2><CropModel crop={data?.plot.crop} stage={data?.plot.crop_stage} /></article>
        <WeatherCard weather={data?.weather} />
        <PlotCard plot={data?.plot} coefficient={data?.crop_coefficient} />
      </div>
      <WaterChart data={data} />
    </main>
  </div>;
}
