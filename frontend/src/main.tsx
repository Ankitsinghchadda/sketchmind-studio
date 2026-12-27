import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { initModernWebPolyfills } from './lib/polyfills';
import './styles/studio.css';
import { App } from './App';

initModernWebPolyfills();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
