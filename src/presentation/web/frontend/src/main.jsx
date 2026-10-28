import { createRoot } from 'react-dom/client';
import { App } from './app.jsx';

if (location.pathname === '/') history.replaceState(null, '', '/overview');

createRoot(document.getElementById('root')).render(<App />);
