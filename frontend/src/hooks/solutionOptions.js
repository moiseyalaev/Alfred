const listed = (numbers) => `${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`

/**
 * What someone can pick after Claude found a cause: its fixes, and doing several together if it
 * offered that. An option with `opens` is a draft to look at, and `draft` is all of it. The others are sent as the message
 * `says`, which names them only by number: a title is Claude's wording and may repeat words from
 * a log, and Claude would take it for the person's own.
 */
export function solutionOptions(solutions, together) {
  const options = solutions.map((s, i) => ({
    title: s.title,
    description: s.description,
    tradeoff: s.tradeoff,
    ...(s.yaml
      ? {
          opens: i + 1,
          next: 'Opens the change for you to review',
          draft: { id: s.existing_id, kind: s.kind ?? 'automation', yaml: s.yaml },
        }
      : { says: `Let's do option ${i + 1}.`, next: 'Done by hand. Alfred takes you through it' }),
  }))
  if (together) {
    const numbers = listed(together.numbers)
    options.push({
      title: `Do ${numbers} together`,
      description: together.description,
      says: `Let's do options ${numbers} together.`,
      next: 'Alfred prepares it',
    })
  }
  return options
}

/** What someone wrote instead of picking an option. */
export const somethingElse = (text) => `About those options: ${text}`
