import { useEffect, useRef, useState } from 'react';

const locations = [
  ['New Delhi', 28.6139, 77.2090],
  ['Mumbai', 19.0760, 72.8777],
  ['Bengaluru', 12.9716, 77.5946],
  ['Hyderabad', 17.3850, 78.4867],
  ['Chennai', 13.0827, 80.2707],
  ['Pune', 18.5204, 73.8567],
  ['Kolkata', 22.5726, 88.3639],
  ['Jaipur', 26.9124, 75.7873],
  ['Lucknow', 26.8467, 80.9462],
  ['Nagpur', 21.1458, 79.0882],
];

const fields = [
  ['temperature_c', 'Temperature', '°C'], ['feels_like_c', 'Feels like', '°C'],
  ['humidity_pct', 'Humidity', '%'], ['dew_point_c', 'Dew point', '°C'],
  ['precipitation_mm', 'Precipitation', 'mm'], ['precipitation_probability_pct', 'Rain probability', '%'],
  ['wind_kmh', 'Wind', 'km/h'], ['wind_gust_kmh', 'Wind gust', 'km/h'],
  ['wind_direction_deg', 'Wind direction', '°'], ['pressure_hpa', 'Pressure', 'hPa'],
  ['cloud_pct', 'Cloud cover', '%'], ['et0_mm', 'Reference ET₀', 'mm'],
  ['solar_w_m2', 'Solar radiation', 'W/m²'], ['uv_index', 'UV index', ''],
  ['condition', 'Condition', ''], ['weather_code', 'Weather code (WMO)', ''],
];

const labels = {
  fresh: 'Fresh forecast', cached: 'Cached forecast', expired: 'Forecast expired',
  needs_key: 'API key needed', unavailable: 'Unavailable',
};

function time(value) {
  if (!value) return '—';
  return new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

function valueText(value, unit) {
  if (value == null) return '—';
  const display = typeof value === 'number' ? new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(value) : value;
  return `${display}${unit ? ` ${unit}` : ''}`;
}

async function request(path, method = 'GET', body, signal) {
  const response = await fetch(`/api/weather${path}`, {
    method, cache: 'no-store', signal,
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(typeof result.detail === 'string' ? result.detail : `Weather request failed (${response.status})`);
  }
  return response.json();
}

function ProviderCard({ provider }) {
  const isGoogle = provider.provider === 'google';
  const rows = provider.forecast?.hours ?? [];
  const now = Math.floor(Date.now() / 3600000) * 3600000;
  const upcoming = rows.filter(row => new Date(row.valid_at).getTime() >= now);
  const first = upcoming[0] ?? rows.at(-1);
  const available = fields.filter(([key]) => rows.some(row => row[key] != null));
  return <article className="weather-provider">
    <div className="section-heading"><h3>{isGoogle ? 'Google Weather' : 'Open-Meteo'}</h3><span className={`status-badge ${provider.state === 'fresh' ? 'positive' : 'warning'}`}>{labels[provider.state]}</span></div>
    <p className="section-note">Fetched {time(provider.fetched_at)} IST{provider.age_seconds != null ? ` · ${Math.floor(provider.age_seconds / 60)} min ago` : ''}</p>
    {provider.error && <p className="section-note" role="status">{provider.error}{rows.length ? ' · showing saved data' : ''}</p>}
    {provider.state === 'needs_key' && <p>Set <code>GOOGLE_WEATHER_API_KEY</code> in the project's .env file and deploy it to enable Google forecasts.</p>}
    {provider.state === 'expired' && <p className="notice">All saved forecast hours have passed. These are historical forecast values.</p>}
    {first && <>
      <p className="section-note">{upcoming.length ? 'Next forecast' : 'Last forecast hour'} · {time(first.valid_at)} IST</p>
      <dl className="metrics weather-metrics">
        {available.map(([key, label, unit]) => <div className="metric" key={key}><dt>{label}</dt><dd>{valueText(first[key], unit)}</dd></div>)}
      </dl>
      <details className="history"><summary>Hourly forecast ({rows.length} hours)</summary><div className="table-scroll"><table>
        <thead><tr><th>Valid time (IST)</th>{available.map(([key, label, unit]) => <th key={key}>{label}{unit ? ` (${unit})` : ''}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.valid_at}><td>{time(row.valid_at)}</td>{available.map(([key, , unit]) => <td key={key}>{valueText(row[key], unit)}</td>)}</tr>)}</tbody>
      </table></div></details>
    </>}
    {!rows.length && provider.state !== 'needs_key' && <p>No saved forecast for this location.</p>}
    <p className="weather-attribution">{isGoogle ? <><span translate="no">Google Maps</span> · <a href="https://developers.google.com/maps/documentation/weather/overview" target="_blank" rel="noreferrer">Source: Includes weather data from Google.</a></> : <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Weather data by Open-Meteo.com</a>}</p>
  </article>;
}

export default function WeatherPanel() {
  const [snapshot, setSnapshot] = useState(null);
  const [draft, setDraft] = useState({ latitude: '', longitude: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const activeUpdate = useRef(false);
  const revision = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    let first = true;
    async function poll() {
      const observedRevision = revision.current;
      try {
        if (activeUpdate.current) return;
        const result = await request('', 'GET', undefined, controller.signal);
        if (controller.signal.aborted || observedRevision !== revision.current || activeUpdate.current) return;
        setSnapshot(result);
        setError('');
        if (first && result.location) setDraft(previous => previous.latitude === '' && previous.longitude === '' ? result.location : previous);
        first = false;
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 15000);
      }
    }
    poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  async function update(event, changeLocation) {
    event.preventDefault();
    activeUpdate.current = true;
    revision.current += 1;
    setBusy(true);
    setError('');
    try {
      const result = changeLocation
        ? await request('/location', 'PUT', { latitude: Number(draft.latitude), longitude: Number(draft.longitude) })
        : await request('/refresh', 'POST');
      setSnapshot(result);
      if (changeLocation && result.location) setDraft(result.location);
    } catch (failure) {
      setError(failure.message);
    } finally {
      activeUpdate.current = false;
      setBusy(false);
    }
  }

  const savedCity = snapshot?.location && locations.find(([, latitude, longitude]) =>
    latitude === snapshot.location.latitude && longitude === snapshot.location.longitude);

  return <section className="detail-card" aria-labelledby="weather-heading">
    <div className="section-heading"><h2 id="weather-heading">Weather forecast</h2><span className="section-note">72-hour outlook · IST</span></div>
    <form className="field-form" onSubmit={event => update(event, true)}>
      <div className="form-grid">
        <label>Indian location<select value="" onChange={event => {
          const selected = locations.find(([name]) => name === event.target.value);
          if (selected) setDraft({ latitude: selected[1], longitude: selected[2] });
        }}><option value="">Choose a city or enter coordinates</option>{locations.map(([name]) => <option key={name}>{name}</option>)}</select></label>
        <label>Latitude<input required type="number" min="6" max="38" step="any" value={draft.latitude} onChange={event => setDraft({ ...draft, latitude: event.target.value })} /></label>
        <label>Longitude<input required type="number" min="68" max="98" step="any" value={draft.longitude} onChange={event => setDraft({ ...draft, longitude: event.target.value })} /></label>
      </div>
      <div className="form-actions">
        <button className="primary-button" disabled={busy}>{busy ? 'Updating…' : 'Set location'}</button>
        <button type="button" className="refresh-button" disabled={busy || !snapshot?.location} onClick={event => update(event, false)}>Refresh forecasts</button>
        {snapshot?.location && <span>Saved location: {savedCity ? `${savedCity[0]} · ` : ''}{snapshot.location.latitude.toFixed(5)}, {snapshot.location.longitude.toFixed(5)}</span>}
      </div>
    </form>
    {error && <p role="alert" className="notice">{error}</p>}
    {snapshot?.refreshing && <p className="section-note">Updating weather providers…</p>}
    {snapshot?.location ? <div className="weather-providers">{snapshot.providers.map(provider => <ProviderCard key={provider.provider} provider={provider} />)}</div> : <p className="section-note weather-empty">Choose your plot location to retrieve and compare the two forecasts.</p>}
  </section>;
}
