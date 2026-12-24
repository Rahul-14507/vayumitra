const paths = {
  Overview: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  Operations: 'M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zM13 15h4v4h-4z',
  Hardware: 'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  drop: 'M12 2C9 7 5 10 5 14a7 7 0 0 0 14 0c0-4-4-7-7-12ZM9 14q0 3 3 3',
  temp: 'M9 13V5a3 3 0 0 1 6 0v8a5 5 0 1 1-6 0M12 9v8m6-11h2m-2 4h2',
  humidity: 'M12 2C9 7 5 10 5 14a7 7 0 0 0 14 0c0-4-4-7-7-12ZM10 16l4-5m-4 0h.1m3.9 5h.1',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  check: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM7.5 12l3 3 6-6',
};
export function Icon({ name }) {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

const tabs = [['/', 'Overview'], ['/operations', 'Operations'], ['/hardware', 'Hardware']];

export const tabPathAt = index => tabs[index]?.[0];
export const tabIndexFor = path => tabs.findIndex(([href]) => href === path);

export default function NavigationDock({ ref, current, onNavigate }) {
  const index = tabIndexFor(current);
  return <nav ref={ref} className="navigation-dock" aria-label="Main navigation" style={{ '--tab': index }}>
    {tabs.map(([href, label], i) =>
      <a key={href} style={{ '--icon-index': i }} href={href} onClick={onNavigate} aria-label={label} title={label}
        aria-current={current === href ? 'page' : undefined}><Icon name={label} /></a>)}
  </nav>;
}
