// Home Assistant's apps show the page in a web view, and add their name and system to the browser's:
// "Home Assistant/2026.4.0 (io.robbie.HomeAssistant; build:1; macOS 15.6.1)". Returns 'android', 'mac' or 'ios'.
// The start of the user agent can't tell, because an iPad calls itself a Mac there.
export function homeAssistantApp(userAgent) {
  const app = userAgent.match(/\bHome Assistant\/.*/)?.[0]
  if (!app) return null
  if (/\bmacOS\b/.test(app)) return 'mac'
  return /\b(iOS|iPadOS|visionOS)\b/.test(app) ? 'ios' : 'android'
}

// "; wv)" is how Android marks a page shown inside any app
export const isWebView = (userAgent) => homeAssistantApp(userAgent) !== null || /; wv\)/.test(userAgent)
