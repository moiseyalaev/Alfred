const VIEWS = ['home', 'workshop', 'chat']
const WORKSHOP_TABS = ['automations', 'connections', 'ideas', 'improvements']
const PHONE_TABS = ['chat', 'yaml']

/**
 * Where someone was, from what was stored. Anything unknown becomes the start, because it may
 * come from another version of the app, or from when this person was still an admin.
 */
export function readPlace(stored, isAdmin) {
  let place
  try {
    place = JSON.parse(stored) ?? {}
  } catch {
    place = {}
  }
  const known = (value, values) => values.includes(value) ? value : values[0]
  return {
    view: known(place.view, isAdmin ? VIEWS : VIEWS.filter(v => v !== 'workshop')),
    workshopTab: known(place.workshopTab, WORKSHOP_TABS),
    workshopItem: place.workshopItem ?? null,
    phoneTab: known(place.phoneTab, PHONE_TABS),
    draftId: place.draftId ?? null, // the draft they had already seen
    text: typeof place.text === 'string' ? place.text : '', // written but not sent
  }
}
