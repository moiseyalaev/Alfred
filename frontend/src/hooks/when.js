/** "6:20 PM" for today, "Tue 6:20 PM" for the last days, else with the date. */
export default function when(iso) {
  const date = new Date(iso)
  const time = date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  if (date.toDateString() === new Date().toDateString()) return time
  const isRecent = Date.now() - date < 6 * 24 * 3600 * 1000
  const day = date.toLocaleDateString(undefined, isRecent ? { weekday: 'short' } : { month: 'short', day: 'numeric' })
  return `${day} ${time}`
}
