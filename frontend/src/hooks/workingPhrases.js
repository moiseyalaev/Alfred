const THINKING = ['Thinking', 'Pondering', 'Polishing the monocle', 'Straightening the bow tie', 'Still on it']

// What the user reads while a tool is being prepared and run. The backend sends the tool's name.
const BY_TOOL = {
  hand_off: 'Rolling up my sleeves',
  get_help: 'Calling in an expert',
  get_entity_details: 'Checking the device',
  find_entities: 'Looking around the house',
  read_home_map: 'Unrolling the floor plan',
  control_device: 'Seeing to it',
  organize_home: 'Putting things in their place',
  propose_automation: 'Writing the automation',
  propose_script: 'Writing the script',
  propose_scene: 'Setting the scene',
  create_automation: 'Saving the automation',
  create_script: 'Saving the script',
  create_scene: 'Saving the scene',
  list_existing: 'Going through what you have',
  read_existing: 'Reading it closely',
  list_versions: 'Leafing through old versions',
  read_version: 'Leafing through old versions',
  resolve_ids: 'Working out which device that is',
  test_automation: 'Giving it a trial run',
  diagnose: 'Investigating',
  get_activity: 'Retracing what happened',
  get_action_history: 'Checking who asked for what',
  try_template: 'Doing the sums',
  get_history: 'Reading the history',
  propose_solutions: 'Weighing the options',
  check_connections: 'Checking every connection',
  repair_connection: 'Fetching the toolbox',
  open_setup_form: 'Preparing the form',
  read_logs: 'Poring over the logs',
  choose_solution: 'Preparing that solution',
}

/** The phrases to show in turn while Alfred does this: a tool's name, or nothing for thinking. */
export function phrasesFor(working) {
  return Object.hasOwn(BY_TOOL, working ?? '') ? [BY_TOOL[working]] : THINKING
}
