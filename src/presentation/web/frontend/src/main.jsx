import { createRoot } from 'react-dom/client';
import { useRoute } from './router.js';

if (location.pathname === '/') history.replaceState(null, '', '/overview');

function App() {
  const route = useRoute();
  return <main className="terminal">{route.view}</main>;
}

createRoot(document.getElementById('root')).render(<App />);
