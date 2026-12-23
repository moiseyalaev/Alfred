const PLAIN_ID = /^[\w-]+$/

/**
 * How a message to Claude names something from the workshop: by its id, never by its name. A
 * device or a shared automation can have a name that reads like an order, and Claude would take
 * it for the person's own words.
 */
export default function idForChat({ integration, entity_id: entityId, id }) {
  if (integration) return `the ${integration} integration`
  if (entityId) return `my automation ${entityId}`
  return PLAIN_ID.test(id) ? `my automation with the id ${id}` : 'one of my automations'
}
