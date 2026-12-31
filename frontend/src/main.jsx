import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter/wght.css'
import './index.css'
import { helpMacApp, helpMacKeys } from './hooks/macApp'
import Gate from './Gate.jsx'

helpMacApp()
helpMacKeys()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Gate />
  </StrictMode>,
)

// Only over HTTPS or on localhost; browsers leave it out elsewhere.
// Not inside Home Assistant's page, which can't be installed as this app.
if (import.meta.env.PROD && 'serviceWorker' in navigator && window.self === window.top) {
  navigator.serviceWorker.register('sw.js').catch(err => console.warn('Service worker not installed:', err))
}
