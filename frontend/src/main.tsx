import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.tsx'
import './index.css'
import { registerServiceWorker } from './services/push'
import { listenForInstallPrompt } from './services/install'

listenForInstallPrompt()
// The service worker only handles push notifications (public/sw.js); it
// caches nothing. Registered after load so it never competes with the game.
window.addEventListener('load', () => {
  registerServiceWorker()
})

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
