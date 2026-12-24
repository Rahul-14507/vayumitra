import NavigationDock from './NavigationDock.jsx';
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
  const [path, setPath] = useState(currentPath);
  const Page = pages[path] ?? OverviewPage;

  useEffect(() => {
    const restore = () => setPath(currentPath());
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, []);

  function navigate(event) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const next = event.currentTarget.pathname;
    if (next !== path || window.location.hash) {
      window.history.pushState(null, '', next);
      setPath(next);
    }
    window.scrollTo(0, 0);
  }

  return <>
    <NavigationDock current={path} onNavigate={navigate} />
    <Page />
  </>;
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Dashboard />
  </React.StrictMode>,
);
