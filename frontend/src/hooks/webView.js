// Home Assistant's phone app shows the page in a web view, and adds its name to the browser's
export const isHomeAssistantApp = (userAgent) => /\bHome Assistant\//.test(userAgent)

// "; wv)" is how Android marks a page shown inside any app
export const isWebView = (userAgent) => isHomeAssistantApp(userAgent) || /; wv\)/.test(userAgent)
