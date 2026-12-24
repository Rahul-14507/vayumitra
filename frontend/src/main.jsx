import usePageSwipe from './usePageSwipe.js';
import NavigationDock, { tabIndexFor } from './NavigationDock.jsx';
import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import OperationsPage from './App.jsx';
import OverviewPage from './OverviewPage.jsx';
import HardwarePage from './HardwarePage.jsx';
import './styles.css';
import './overview.css';

const pages = { '/operations': OperationsPage, '/hardware': HardwarePage };
const currentPath = () => window.location.pathname.replace(/\/$/, '') || '/';

function Dashboard() {
  const [route, setRoute] = useState(() => ({ path: currentPath() }));
  const { path, outgoing, direction, progress = 0 } = route;
  const { track, preview, dock } = usePageSwipe(path, Boolean(outgoing), setRoute);
  const neighbor = outgoing ?? preview;

  function switchPage(next) {
    const offset = window.scrollY;
    const animate = window.matchMedia('(prefers-reduced-motion: no-preference)').matches;
    setRoute(previous => {
      if (next === previous.path) return previous;
      if (!animate) return { path: next };
      return {
        path: next,
        outgoing: { path: previous.path, offset },
        direction: Math.sign(tabIndexFor(next) - tabIndexFor(previous.path)),
      };
    });
  }

  useEffect(() => {
    const restore = () => switchPage(currentPath());
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, []);

  function navigate(event) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const next = event.currentTarget.pathname;
    if (next !== path || window.location.hash) {
      window.history.pushState(null, '', next);
      switchPage(next);
    }
    window.scrollTo(0, 0);
  }

  return <div style={{ '--progress': progress }}>
    <NavigationDock ref={dock} current={path} onNavigate={navigate} />
    <div ref={track} className="page-track" style={{
      '--direction': direction ?? preview?.direction,
    }}>
      {[neighbor?.path, path].map(key => {
        if (!key) return null;
        const Page = pages[key] ?? OverviewPage;
        const leaving = key !== path;
        const motion = outgoing ? (leaving ? 'page-out' : 'page-in')
          : preview ? (leaving ? 'page-preview' : 'page-drag') : undefined;
        return <div key={key} inert={leaving}
          className={motion}
          style={leaving && outgoing ? { top: -outgoing.offset } : undefined}
          onAnimationEnd={event => {
            if (leaving && event.target === event.currentTarget) setRoute({ path });
          }}>
          <Page />
        </div>;
      })}
    </div>
  </div>;
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Dashboard />
  </React.StrictMode>,
);
