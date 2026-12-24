const pages = [
  ['/', 'Overview'],
  ['/operations', 'Operations'],
  ['/hardware', 'Hardware diagnostics'],
];

export default function SiteHeader({ current }) {
  return <header className="topbar site-header">
    <a className="brand" href="/"><span className="brand-mark" aria-hidden="true">V</span>Vayumitra</a>
    <nav aria-label="Main navigation">
      {pages.map(([href, label]) => <a key={href} href={href} aria-current={current === href ? 'page' : undefined}>{label}</a>)}
    </nav>
  </header>;
}
