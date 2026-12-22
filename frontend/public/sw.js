// Shows a plain message instead of a browser error when the app's computer can't be reached.
// Nothing is cached, so opening the app always loads the version the server has now.

const TIMEOUT_MS = 10000 // a sleeping computer never answers

const OFFLINE_PAGE = `<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#111318">
<title>HA Automation Assistant</title>
<style>
  body { margin: 0; min-height: 100dvh; display: grid; place-items: center; background: #111318;
         color: #e1e3e8; font: 16px/1.5 system-ui, sans-serif; }
  main { max-width: 340px; padding: 24px; }
  h1 { font-size: 20px; margin: 0 0 12px; }
  ul { color: #a5a9b8; padding-left: 20px; margin: 12px 0 24px; }
  li { margin-bottom: 6px; }
  button { width: 100%; min-height: 48px; border: 0; border-radius: 12px; background: #18bcf2;
           color: #111318; font: inherit; font-weight: 600; }
</style>
</head>
<body>
<main>
  <h1>Can't reach the assistant</h1>
  <p>It runs on your computer at home. Check that:</p>
  <ul>
    <li>the computer is on and awake, and the app is running on it</li>
    <li>this device is on your home network, or Tailscale is connected if you use it</li>
  </ul>
  <button>Try again</button>
</main>
<script>
  const retry = () => location.reload()
  document.querySelector('button').addEventListener('click', retry)
  addEventListener('online', retry)
  // Coming back from the Tailscale app, for example
  document.addEventListener('visibilitychange', () => { if (!document.hidden) retry() })
</script>
</body>
</html>`

const offline = () =>
  new Response(OFFLINE_PAGE, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } })

async function openPage(request) {
  try {
    const response = await fetch(request, { cache: 'no-cache', signal: AbortSignal.timeout(TIMEOUT_MS) })
    // An HTTPS proxy such as Tailscale Serve answers with these when the app isn't running
    return [502, 503, 504].includes(response.status) ? offline() : response
  } catch {
    return offline()
  }
}

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()))
self.addEventListener('fetch', event => {
  if (event.request.mode === 'navigate') event.respondWith(openPage(event.request))
})
