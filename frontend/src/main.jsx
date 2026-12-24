import React from 'react';
import { createRoot } from 'react-dom/client';
import OperationsPage from './App.jsx';
import OverviewPage from './OverviewPage.jsx';
import HardwarePage from './HardwarePage.jsx';
import './styles.css';
import './overview.css';

const pages = { '/operations': OperationsPage, '/hardware': HardwarePage };
const Page = pages[window.location.pathname.replace(/\/$/, '')] ?? OverviewPage;

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Page />
  </React.StrictMode>,
);
