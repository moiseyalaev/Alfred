# Alfred

Describe a Home Assistant automation in plain English, talk it through with Alfred, an AI agent that knows your actual devices, review and edit the YAML it drafts, and deploy it to your house only after you confirm.

Writing automations by hand means remembering entity IDs, trigger syntax and YAML indentation. This project replaces that with a conversation: "turn the porch light on at sunset and off at 11" becomes a validated automation, written to Home Assistant and editable in its UI afterwards.

## How it works

Three processes cooperate. The browser only ever talks to the FastAPI backend.

```
Browser  (React + Vite)
   │  POST /api/chat      → streamed reply (Server-Sent Events)
   │  POST /api/validate  → YAML and entity checks
   ▼
Backend  (Python, FastAPI)          :8000
   ├─ agent loop with tool use (Anthropic SDK)
   ├─ system prompt built from your live entity list
   ├─ per-session history and the pending automation, saved in SQLite
   └─ the human-confirm gate
   ▼
HA bridge  (Go)                     :8080
   ├─ receives entity state changes over WebSocket into a mutex-guarded cache,
   │  with a full resync on reconnect and a slow REST refresh as a fallback
   ├─ reads area, device and entity registries over WebSocket, with reconnect
   └─ writes automations and triggers a reload
   ▼
Home Assistant                      :8123
```

A request goes like this:

1. You type (or say) what you want.
2. Home Assistant's own voice assistant reads the message first, without carrying anything out. If it is certain about a plain command, such as "turn off the desk lamp", the backend carries it out with the same checks as any other, and no AI is involved.
3. For everything else, the backend builds a system prompt from the bridge's cached entities, grouped by area, and streams the reply of an inexpensive model. That model controls devices, answers questions and works out which device or automation you mean. For building or debugging it hands off to a stronger one, which can call in the strongest for a hard case.
4. The models can call these tools:

   | Tool | Purpose |
   |---|---|
   | `hand_off` | Bring in the stronger model, which finishes the reply |
   | `get_help` | Bring in the strongest model for a problem that the stronger one couldn't solve |
   | `get_entity_details` | Look up the state and attributes of one device |
   | `find_entities` | Search all entities, including sensors, by name, id, area, device, maker or model |
   | `list_existing` / `read_existing` | List your automations, scripts and scenes, and read one's full YAML |
   | `resolve_ids` | Turn the hex ids in device triggers into real entity, device and area names |
   | `get_history` | Summarize a sensor's recorded history, including brief false-vacancy dropouts |
   | `control_device` | Change devices right now, e.g. lights, climate, media, scenes |
   | `organize_home` | Move devices to another room, rename, hide or show them, and change rooms and floors |
   | `list_versions` / `read_version` | List the saved versions of an automation, script or scene, and read one |
   | `test_automation` | Play made-up scenarios against an automation or script in a simulated home |
   | `diagnose` | Explain why an automation did or didn't run, from Home Assistant's traces |
   | `get_activity` | List a device's recent changes and what caused each one |
   | `get_action_history` | List the actions Home Assistant was asked to do, with their data and what asked for them, also when the device didn't react (needs Home Assistant 2026.11 or later) |
   | `try_template` | Show what a template gives on the current states, before it goes into an automation |
   | `check_connections` | List integrations that aren't running, devices that are offline, new devices that were discovered, and open repairs |
   | `read_logs` | Read Home Assistant's warnings and errors, the log of an app (add-on), the Supervisor or the host, or this app's own log, with secrets removed |
   | `repair_connection` | Reconnect or turn on an integration, restart an app or restart Home Assistant, each after you confirm |
   | `open_setup_form` | Show the form that connects something new, signs in again or fixes a repair. You fill it in, not the agent |
   | `propose_solutions` / `choose_solution` | Show the best 2-3 fixes as options that open to show what each changes, with one for doing several together when that makes sense, and open the picked one as a draft |
   | `propose_automation` / `propose_script` / `propose_scene` | Show a named YAML draft in the side panel, new or as an edit of an existing entry |
   | `create_automation` / `create_script` / `create_scene` | Write the confirmed draft to Home Assistant |

   The read tools never change anything.

5. The draft appears in a split pane next to the chat. You can edit the YAML directly; your edits are sent back with every message, so the agent always works from what you see.
6. No automation, script or scene is written until you press Confirm.

## The confirm gate

The model is told not to deploy without confirmation, but the system does not rely on that. `create_automation`, `create_script` and `create_scene` are rejected in `backend/tools.py` unless the request carries `confirmed: true` from the UI, and the ID must match the pending draft. Confirm covers only the draft that was open when you pressed it: if the model replaces the draft during that reply, you have to confirm again. Editing an existing entry also requires the model to name it explicitly and the entry to exist, so a new draft can never overwrite one by accident. A model that tries to skip ahead gets an error back, and your house is unchanged. Confirmation is never saved: a draft restored after a restart still needs you to press Confirm.

Direct control ("turn off the desk lamp") acts at once, except where a mistake could open up the house or do harm: locks, alarms, garage doors and gates, valves, sirens, and any scene, group or script that reaches them or does something the app can't follow, such as starting an automation. Those are held in `backend/devices.py` until you press Confirm or answer with a plain "yes". Then exactly the held action runs, without the model in between. Any other message drops it, and it expires after two minutes. A garage opener that shows up as a plain switch is recognized only by words such as "garage" or "door" in its name.

Moving, renaming and hiding devices happens at once too, because it switches nothing and is easy to take back; entity ids stay the same, so automations keep working. Two things wait for your yes: removing a room, and a new name that would hide what a device is, such as calling the garage opener "Relay".

Saving a scene never turns it on. If a scene draft includes one of those devices, the draft says so, because the question above only comes from this app: a dashboard button, voice assistant or automation that uses the scene runs it without asking.

## Fixing an automation

Say what is going wrong, for example "my room light stays on when I leave". The agent finds the automation involved, reads its last runs (what triggered each one, which condition blocked it and with what value, which action failed), and shows the cause with 2-3 ways to fix it. Pick one with a tap, or with the arrow or number keys and Enter. One that changes an automation opens in the YAML panel, where it still needs Confirm. For one that is done by hand, or several together, the agent takes you through it. If none of them fits, write what you want instead in the last field.

Home Assistant keeps the last 5 runs of each automation by default, so report a problem soon after it happens, or raise [`stored_traces`](https://www.home-assistant.io/docs/automation/yaml/) on a busy automation. Reading runs needs a token from an admin user.

## Finding out why something is offline

Say what stopped working, for example "the greenhouse sensor is offline". The agent checks whether it is one device, everything behind one hub, or an integration that needs a new sign-in, and looks for the reason in the logs of Home Assistant and its apps (add-ons). Logs of apps, the Supervisor and the host need Home Assistant OS.

If a restart can help, it offers one: reconnecting the integration, restarting its app, or restarting Home Assistant. Each waits for Confirm or a plain "yes", and afterwards the agent says whether it worked. It never deletes an integration.

## Connecting something new

Say what you want to connect, for example "add my Hue bridge" or "set up what Home Assistant found". The agent opens Home Assistant's own form as a card in the chat. The same card signs in again when a password changed, changes a device's address where the integration supports that, and fixes repairs. What you fill in goes straight to Home Assistant: Claude never sees it, and it is not saved in the chat or written to a log.

A sign-in on another website, or a form with a map or similar, has to be finished in Home Assistant. The card links to it. New Zigbee devices can join for two minutes after you confirm, with Home Assistant's own Zigbee integration (ZHA). Matter devices are added with the Home Assistant app on a phone.

Logs can hold passwords, keys, email addresses and locations. `backend/redact.py` takes out what it recognizes before anything is sent to Claude. It can't recognize everything, for example a password in the middle of an ordinary sentence. Only admins can ask for logs.

A device can also write a sentence into a log that is meant to make the agent do something. So once the agent has read a log or the list of connections, every device change waits for your Confirm for the rest of that reply, even a lamp. Later replies no longer get the text of the log.

## Features

- A home screen that shows your home as a house: rooms light up with their lamps, and a tap on one gives you its devices (see below)
- Optionally, a map of your real home in its place, with each device where it is, which Alfred can read (see [docs/home-map.md](docs/home-map.md))
- A workshop that shows every automation in plain words, points out broken ones, and lists what is connected and what isn't (see below)
- Control devices by typing or speaking, with the resulting state read back from Home Assistant
- Streaming chat with an agentic tool-use loop
- Stop a reply at any time with the button where Send was. It also ends the request to Claude, so it costs nothing more. A change to your home that has already begun is finished, and Alfred says what ran; he doesn't undo it
- Live device context: entity states plus area and device names
- Side-by-side YAML panel, editable while the conversation continues
- Edits shown as a diff, like on GitHub: what changes compared with Home Assistant, with an Edit view next to it. Only changes in meaning count, not key order, quotes or comments
- Edit existing automations, scripts and scenes: type `/` to pick one, or just ask about it in chat
- Scenes: describe one, or set the room how you like it and ask to save it
- Sensor history analysis, e.g. how often a presence sensor drops out while you're still there
- Validation before deploy: YAML parsing, required fields, and a check that every referenced entity exists
- Chats and unconfirmed drafts survive a page reload or a backend restart
- Version history for automations, scripts and scenes, with one-click restore (see below)
- Voice input and spoken replies through the browser's Web Speech API: your words appear as you speak, and you can edit them before sending
- Optional local speech recognition that knows your room and device names (see [Local speech recognition](#local-speech-recognition))
- Connection status banner when the bridge or the registry is unavailable
- Automations are written as Home Assistant config entries, so they stay editable in the HA UI

## Simulated test runs

Press **Test** on a draft, or ask in chat, to see how an automation behaves before it goes live. The agent writes scenarios such as "steps away from the desk for 3 minutes" and plays them on Home Assistant's own engine with fake devices. Waits are skipped, so an 8 hour evening takes seconds, and each scenario shows what happened when and whether that was expected.

The Docker image includes the engine. On Home Assistant it is an option of the app. With `just run` it needs a one-time install of about 700 MB, which uses [uv](https://docs.astral.sh/uv/) if you have it and Python 3.14 otherwise:

```bash
just install-simulator
```

Your devices are only read, to copy their current states. Every action in the simulation is intercepted, and it runs in a separate process with no access to your Home Assistant token or the network.

What it can't tell you:

- Fake devices are simple. `turn_on`, `turn_off` and `toggle` change an on/off device; any other action is recorded but changes nothing.
- Only the one automation runs, so it won't show automations affecting each other. Scripts and scenes it calls are recorded, not run.
- Device triggers and conditions work when they stand for an on/off state. Others, such as button presses, and automations made from a blueprint are reported as "could not run".
- It uses the Home Assistant version it was installed with, shown with the results, which may differ from yours.

## Version history

Before anything is written to Home Assistant, the version being replaced is saved. If it can't be saved, nothing is written. The app also checks for outside changes every 5 minutes, and again whenever you open an entry's history, so edits made in Home Assistant's own editor are kept too.

Tap Alfred's face and choose Version history to see the versions of each automation, script and scene, what restoring one would change, and to restore it. Restoring adds a new version, so it can be undone the same way, and it can bring back an entry that was deleted. You can also ask in chat, for example "put the desk lamp automation back to how it was yesterday".

## Requirements

- A running Home Assistant instance and a [long-lived access token](https://www.home-assistant.io/docs/authentication/#your-account-profile)
- An Anthropic API key
- Either Docker with Compose, or Go 1.22+, Python 3.12+ (or [`uv`](https://docs.astral.sh/uv/), which downloads it), Node 20.19+ (or 22.12+) and [`just`](https://github.com/casey/just)

## Quick start

```bash
just setup     # creates .env from .env.example
# fill in ANTHROPIC_API_KEY, HA_URL and HA_TOKEN in .env
just install   # Go modules, Python virtualenv, npm packages
just run       # builds everything and serves the app at http://localhost:8000
```

The first time you open the app, it asks you to [create an account](#people-and-profiles).

To update later:

```bash
just update    # moves to the newest release, and updates the optional parts you installed
just run
```

For development with hot reload (frontend on `:5173`, backend on `:8000`, bridge on `:8080`):

```bash
just dev
```

## The home screen

The app opens on a drawing of your house with one room for each area in Home Assistant, furnished to suit its name. It shows what is really on: each lamp in its own color, TVs, fans, washers, blinds and the garage door. Outside it shows the time of day and, if Home Assistant has a weather integration, the weather and the temperature. Tap a room for its switches, dimmers, blinds, locks, thermostat, media players and the scenes you made yourself.

On a phone the devices open below the house, and a row of shortcuts shows everything that is on, your locks and doors, the climate, what to do for now and what just happened. On a computer they stand beside the house. "What just happened" lists the changes of the last 24 hours with the automation, person or device behind each one, and is for admins. Alfred's face at the top left opens the menu: your profile, spending, version history and reading replies aloud.

Rooms go on the floors you set in Home Assistant (Settings, Areas), in at most three stories. Without floors, the app guesses from the names: bedrooms and bathrooms upstairs, living room and kitchen on the ground floor. Devices without an area are in the attic. Settings, sensors and anything hidden in Home Assistant are left out.

The controls follow the same rules as the chat: locks, garage doors and the like ask you to confirm, and members only get what they may use.

"For now" is a short list, with one button for each thing, and is for admins. First comes what looks off: a door still unlocked or a garage still open after 10 PM, a light on much longer than usual, an outdoor light on after sunrise. Then comes what you usually do by hand around this time, once you have done it on at least half of the days and five times or more. It never offers to unlock or open a door. It costs nothing, because it only counts. The second part and "longer than usual" need the history that [Ideas](#ideas-from-your-own-habits) keeps, so they stop when you turn that off.

Scenes that a lamp app such as Hue brings along aren't shown. You can still ask Alfred for them by name.

Admins can switch the drawing to a map of the real home, made from a robot vacuum's map or a floor plan. It shows where each device is, points out devices that are in the wrong room in Home Assistant, and lets Alfred answer questions about places and distances. See [docs/home-map.md](docs/home-map.md).

## Ideas from your own habits

The Ideas tab of the workshop is an experiment. Once a day, Alfred looks at what happened at home and notes what you keep doing by hand, such as switching on the hallway light when the front door opens after dark. He also notes motion sensors that miss people. Then he counts how often each idea would have been right on the days that follow, so you can judge it. The five that would save the most presses come first. "More ideas" holds the rest, also those he is less certain of. What always follows after the same time is set aside, because a machine such as the Hue app probably does it already. He doesn't build or change anything, and Claude isn't used, so it costs nothing.

"Improve existing", next to "New automations" in the same tab, is about the automations you already have. It lists those that someone keeps undoing or finishing by hand, that turn a light off just before it is needed again, that rely on a sensor that misses people or only on phones to tell that the home is empty, and that haven't run for a month. Finding them is free too. "Suggest a change" hands one to Claude in the chat, which costs what a chat costs, and nothing changes until you confirm it. After you change an automation, the counting starts again.

For this he keeps 90 days of changes of lights, switches, doors, motion sensors and who is home, in `changes.db` next to the chats. He keeps when each person was home or away, but not where they were or who switched something. Devices that change all the time are left out, and the Ideas tab says how many. Only admins can see it, it isn't sent anywhere, and "Forget everything" deletes it and stops him. Backups you made earlier still hold a copy, and if you start him again he rereads the 10 days that Home Assistant has.

## The workshop

The second tab, for admins, has two lists:

- **Automations.** Each one as When, Only if and Then in plain words, with its last runs and where they stopped. A number on the tab counts those that can't work, because they use a device that is gone or silent, stopped with an error, or don't load. "Find a fix" hands it to Alfred in the chat, who suggests two or three.
- **Connections.** Every integration, new devices that Home Assistant found, and repairs it suggests. From here you can reconnect, sign in again or set up something new. Reconnecting and restarts ask you to confirm.

The lists come straight from Home Assistant and cost nothing. Only asking Alfred uses Claude. An automation that runs but does the wrong thing isn't marked, because the app can't know what you wanted: tell Alfred in the box below it.

## People and profiles

Everyone signs in with their own username and password, and a device stays signed in until it goes unused for 90 days. Creating the first account needs a code that the app prints where it runs (the terminal, or `docker compose logs automation-builder`), so nobody else on your network can claim the app before you. Chats from before there were accounts go to that first account.

Your profile is in the menu behind Alfred's face. What you write there about yourself, such as which room is yours, is given to Claude with each of your messages. Admins also add and remove people there. There are two roles:

| | Admin | Member |
|---|---|---|
| Control ordinary devices, ask about the home | yes | yes |
| Locks, alarms, sirens, garage doors, gates | after confirming | no |
| Thermostats, heaters, water, plugs that must stay on | yes | no |
| Cameras, where people are, devices marked admin-only | yes | not even shown |
| Automations, scripts and scenes: see, build, fix, restore | yes | no |
| See spending, manage people | yes | no |

The app goes by the kind of device and, for plugs and relays, by English words in the name such as "heater", "fridge" or "router" (`backend/admin_only.py`). It can't know what a plug called "Switch 3" does, so mark such devices under **Admin-only devices** in your profile. A mark covers one entity, and stays on it when you rename it in Home Assistant if the entity has a unique id. Members can't use groups, scenes and scripts that reach an admin-only device either, nor scripts that pick their devices by room, label or template, because the app can't tell what those reach.

Members only ever use the inexpensive model. Each person sees only their own chats.

An admin can link an account to a Home Assistant user, so that "when I get home" means the right person. If the names match, the app suggests the link, but never makes it by itself: anyone can pick a name.

If you forget your password, another admin can set a new one. If there is none, run `just reset-password <username>` on the computer that runs the app, or with Docker `docker compose exec automation-builder python -m backend.users reset-password <username>`.

On Home Assistant (next section) there are no separate accounts: Home Assistant's own login applies, and only its administrators can use the app.

## One app, three ways to run it

The Mac or PC (`just run`), Docker and Home Assistant versions are the same code, and get the same releases. Your profile shows which one you have.

| Shared by all | Where |
|---|---|
| Interface, backend, bridge | `frontend/`, `backend/`, `ha-bridge/` |
| Starting and stopping the app | `launch.py` |
| Optional parts: simulator, local speech | `extras.py` |
| The image, for Docker and Home Assistant | `Dockerfile` |
| Exact library versions | `requirements.txt` files, `package-lock.json`, `go.sum` |
| The version number | `homeassistant-app/config.yaml` |

Only this differs, because Home Assistant works differently: who signs you in (Home Assistant instead of the app's own accounts), and where settings are entered (the **Configuration** tab instead of `.env`). `homeassistant-app/start.py` translates between them. Tests fail when a new setting or optional part doesn't reach Home Assistant.

## Run it on Home Assistant

With Home Assistant OS on a 64-bit ARM device, the app can run there instead of on a computer. It opens from the sidebar, behind Home Assistant's login, and works wherever Home Assistant does. See [homeassistant-app/DOCS.md](homeassistant-app/DOCS.md) for installing it, moving your data and what it may access.

`python -m evals.home_assistant_app` runs it on a virtual home with a stand-in for Home Assistant's sidebar (Linux only).

To release a version, change `version` in `homeassistant-app/config.yaml` and add it to `CHANGELOG.md` there. Merging that to `main` publishes the image and tags the release, which is what `just update` moves a computer to. A fix that is merged without a new version reaches nobody yet, on any of them.

## Run with Docker

```bash
cp .env.example .env
# fill in ANTHROPIC_API_KEY, HA_URL and HA_TOKEN in .env
docker compose up --build
```

The app is then at http://localhost:8000. To update, run `git pull` and the same command again. If you ran it before version 1.3.0, add `--remove-orphans` once: the bridge used to be a container of its own.

In `.env`, set `HA_URL` to Home Assistant's IP address, for example `http://192.168.1.20:8123`. Containers usually can't resolve `homeassistant.local`, and `localhost` would mean the container itself.

## Open it from your phone

Only the computer running the app can open it. There are two ways to let a phone in. Both work with `docker compose up --build` and `just run`.

### With Tailscale (recommended)

[Tailscale](https://tailscale.com/) connects your own devices privately, at home and away, and gives the app an HTTPS address, which voice input needs.

1. Install Tailscale on the computer and the phone, and sign in to the same account on both.
2. On the computer, run `tailscale serve --bg 8000`.
3. On the phone, open the `https://….ts.net` address it prints.

Everyone in your Tailscale network can then open the app and sign in with their account. Don't use Tailscale Funnel, which would put it on the public internet; the app refuses requests that arrive that way.

### Over your Wi-Fi

Every device on your network can then reach the sign-in page. There is no HTTPS, so someone on the same network could read what you send, including your password. Prefer Tailscale.

Set `APP_HOST=0.0.0.0` in `.env` and restart the app. Then:

1. Connect the phone to the same home network as the computer running the app. Guest networks often block access to other devices.
2. Find the computer's IP address: `hostname -I` on Linux, `ipconfig getifaddr en0` on macOS (Wi-Fi), or `ipconfig` on Windows.
3. In the phone's browser, open `http://<that address>:8000`, for example `http://192.168.1.10:8000`. Type the `http://` part, since the app has no HTTPS.
4. Optional: in Chrome's menu, use "Add to Home screen" to get an icon. Over HTTPS you can [install it as an app](#install-it-as-an-app) instead.

If the page doesn't load, allow incoming connections on port 8000 in the computer's firewall. Reserving the computer's address in your router keeps the link from changing.

On a phone, the draft opens in a **Draft YAML** tab next to **Chat** instead of a split pane.

The bridge (`:8080`) can write to Home Assistant without the confirm step, so it only accepts connections from the computer itself, and only with a key that the backend derives from `HA_TOKEN`.

### Requests from other websites

A website you visit can make your browser send requests to `localhost`. The app refuses requests that come from another site, or that use an address it doesn't know. Another site can only link to the app's page. It knows `localhost`, IP addresses and `*.ts.net`. If you open it under another name, for example behind a reverse proxy, add that name to `APP_ALLOWED_HOSTS` in `.env`.

### Install it as an app

With an HTTPS address, for example from [Tailscale Serve](https://tailscale.com/kb/1312/serve), Chrome on Android can install the app with its own icon and no address bar:

1. Open the HTTPS address in Chrome.
2. In Chrome's menu (⋮), tap "Add to Home screen", then "Install".

The app still runs on your computer, so the computer must be on. If it can't be reached, the app says so and offers to try again. After an update on the computer, close the app on the phone and open it again to get the new version; there is nothing to reinstall.

### Voice input on a phone

The app's microphone button does not work at `http://<address>:8000`. Browsers allow the microphone only on secure pages, meaning HTTPS or `localhost`. The button explains this when you tap it. You can:

- tap the message box and use the microphone key on the phone's keyboard, which needs no setup, or
- put the app behind an HTTPS reverse proxy with a certificate the phone trusts.

In Home Assistant's own app, on a phone or a Mac, follow [Voice](homeassistant-app/DOCS.md#voice) instead. Browsers without speech recognition of their own, and that app, use the speech-to-text engine of Home Assistant's voice assistant if it has one.

Spoken replies don't use the microphone and are not affected by this limit.

### On the power button

Hold the phone's power button and talk to Alfred, through Home Assistant's own voice assistant. See [docs/assist.md](docs/assist.md) for the setup.

### Local speech recognition

The browser's speech recognition doesn't know your device names, and Chrome sends the audio to Google. You can install a model that runs on the computer hosting the app instead, which is given your room and device names. It is a download of about 1 GB, and uses about 1.7 GB of memory while in use:

```bash
just install-speech
```

On Home Assistant it is an option of the app. With Docker, set `SPEECH=true` in `.env` and run `docker compose up --build`. Restart the app, then choose **Browser** or **Local** under the message box. The choice is remembered on each device. A phone needs HTTPS for this too, and sends its audio only to your computer.

The model is [Qwen3-ASR 0.6B](https://github.com/QwenLM/Qwen3-ASR), run by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). It loads when you first use it, which takes a few seconds, and leaves memory after 10 quiet minutes.

## Testing

Everything can be tested without touching your home. `evals/` starts a real Home Assistant with made-up devices, sensors and a few automations that are broken on purpose, and runs the app against it. It needs [`uv`](https://docs.astral.sh/uv/), which downloads Home Assistant the first time.

```bash
just test      # unit tests, then the whole app on the virtual home with scripted Claude replies (free)
just sandbox   # open the app on the virtual home and try things by hand (uses your ANTHROPIC_API_KEY)
just qa        # the same virtual home, for Claude Code to test in a browser (free)
just evals     # the same checks as `just test`, but with the real Claude model (costs money)
```

The checks look at what happened in Home Assistant, not at the wording of a reply. For a broken automation, that means applying the recommended fix, repeating what went wrong and seeing whether the device now does the right thing. Scripted replies show that the app works; only `just evals` shows how well the model understands you. To add a case, copy a test in `evals/test_control.py` or `evals/test_automations.py`.

To have the app tested the way a person uses it, ask Claude Code to "QA Alfred", or type `/qa`. It uses each feature in a real browser, at computer and phone size, compares the screen with Home Assistant and the logs, looks at the pictures, and then tries things of its own. The skill is in `.claude/skills/qa`.

CI runs the free checks on every pull request. The live ones run only when started by hand: Actions, "Live evals", "Run workflow". Claude Code can start them too, after a yes to that run (see `CLAUDE.md`). They need an `ANTHROPIC_API_KEY` repository secret. Run them only when a change could affect how Claude behaves, such as a new model or a big change to the prompt or tools, and only the affected cases where possible. The first full run cost $0.65.

A live run ends with the tokens and dollars each model used. To compare models or spend less, choose the model or only some cases:

```bash
just evals --model claude-haiku-5-5
just evals -k test_control
EXPERT_MODEL=claude-opus-5-6 just evals -k test_automations   # only the model that builds and debugs
```

## Configuration

| Variable | Used by | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | backend | Claude API key |
| `CHAT_MODEL` | backend | Answers every message first, default `claude-haiku-5-5` |
| `EXPERT_MODEL` | backend | Builds and debugs, default `claude-sonnet-5-6` |
| `HARD_MODEL` | backend | Takes over what the expert can't solve, default `claude-opus-5-6` |
| `HA_URL` | bridge | For example `http://homeassistant.local:8123` |
| `HA_TOKEN` | bridge, backend | Long-lived Home Assistant access token. The backend only derives the bridge's key from it |
| `BRIDGE_PORT` | `launch.py` | Port of the bridge, default `8080`. It always listens on `127.0.0.1` only |
| `APP_PORT` | `launch.py` | Port of the app, default `8000` |
| `APP_HOST` | `launch.py`, Docker Compose | Address the app listens on, default `127.0.0.1` (this computer only); `0.0.0.0` lets in your whole network |
| `APP_ALLOWED_HOSTS` | backend | Extra names the app is opened under, comma-separated |
| `TRUSTED_PEER` | backend | Set only by the Home Assistant package: the one address that may connect. It replaces the check for other websites, so leave it empty elsewhere |
| `SESSION_DB_PATH` | backend | SQLite file for saved chats, default `data/sessions.db` |
| `VERSION_DB_PATH` | backend | SQLite file for version history, default `data/versions.db` |
| `SIMULATOR_PYTHON` | backend | Python of the simulator's environment, default `.venv-sim/bin/python` |
| `HELPER_UID` | backend | User id to run the simulator and local speech as, so they can't read the app's keys. Set only in the images, because it needs root |
| `SPEECH_PYTHON` | backend | Python of the local speech environment, default `.venv-speech/bin/python` |
| `SPEECH_MODEL` | backend | Folder of the local speech model, default `speech/model` |
| `SPEECH` | Docker Compose | `true` builds local speech recognition into the image, default `false` |
| `SIMULATOR` | Docker Compose | `false` leaves the simulator out of the image, default `true` |
| `VERSION_SYNC_SECONDS` | backend | How often to look for changes made outside the app, default `300`; `0` turns that and the daily look for ideas off |

The entity domains included in context (lights, switches, climate, covers, media players, scenes, scripts and a few more) are set at the top of `backend/claude_client.py`.

## What it costs

Plain commands cost nothing: Home Assistant understands them by itself, in a few milliseconds. That works for devices shared with Assist, under **Settings → Voice assistants → Expose** in Home Assistant. If a command could mean something else, or would reach only some of the lights in a room because the others aren't shared, Claude answers it instead.

Two more things keep the Claude API bill low. Only building and debugging reach a more expensive model: the inexpensive one has no tools for them, so it has to hand off. That goes to Claude Sonnet. Claude Opus, at twice the price, takes over only when Sonnet is stuck or when you ask for it, as in "use Opus: why does the porch light come on?". It then stays on building and debugging in that chat for half an hour. And the instructions, tools and device list stay identical between messages, so Claude caches them and charges a fraction for reading them again within an hour (five minutes for the expensive model). Reading from the cache is also faster.

If replies feel slow, look for the `timing:` lines the backend prints: how long each Claude request and each tool took.

API spending, in the menu behind Alfred's face, shows what this app spent in the current billing cycle, per model, and when the cycle resets. It is an estimate: the app counts its own tokens and uses the price list in `backend/usage.py`. Other use of the same key is not included, because an ordinary API key can't read your real spending or billing dates. Your real bill and remaining credits are in the [Claude Console](https://platform.claude.com/spending/billing). The reset day is the 1st, when Anthropic's monthly spend limits reset, and you can change it on that screen.

Alfred also alerts you each time another $5 is spent in a billing cycle, on all models together. The alert comes from Home Assistant: to your phone if it is the only one with the Home Assistant app, and otherwise to the notifications in Home Assistant's sidebar, which everyone who signs in there can see. On the spending screen you can choose another amount or phone, turn it off, or send a test. It uses no model, so it costs nothing. It only tells you; it doesn't stop Alfred.

What does stop him is the limit for one message, $1 unless you choose another on the spending screen. It covers everything a reply takes, on all models together, also when the page is closed. Alfred ends the reply before it would cost more, says what he had already changed, and continues if you say "go on". The limit goes by the same estimated prices, so a reply can end a few cents over it, and it can't hold for a model that isn't in the price list.

To have Opus do all building and debugging, set `EXPERT_MODEL=claude-opus-5-6`. All models must support the `effort` setting, so `claude-haiku-4-5` does not work. Claude Opus 5.6 requires Anthropic to keep requests for 30 days; accounts with zero data retention need another `HARD_MODEL`.


## Project layout

```
backend/      FastAPI app: chat endpoint, agent loop, tools, validation, sessions
ha-bridge/    Go service: Home Assistant REST and WebSocket clients, caches, HTTP API
frontend/     React app: chat, split-pane YAML editor, voice, status and deploy banners
speech/       optional local speech recognition, with its own Python environment
custom_components/  small integration for Home Assistant, which lets its voice assistant ask Alfred
homeassistant-app/  what only Home Assistant OS needs: its settings, docs and start script
launch.py     starts the bridge and the backend, however the app is run
extras.py     installs the simulator and local speech, wherever the app runs
evals/        virtual home, and checks of the whole app against it
justfile      setup, install, build, dev, run and test recipes
plan.md       original architecture plan
```

## Limitations

- Built for personal use on a home network. It has a login, but it was not made to face the internet, so do not expose it.
- The browser remembers one conversation at a time. Starting a new one, or picking an entry to edit with `/`, deletes the previous one.
- Chats are stored unencrypted in the SQLite file, including device names and states the agent looked up. Only your user account on the computer can read the file.
- Version history starts when the app first connects. If an entry is edited twice in Home Assistant between two checks, only the later edit is saved.
- Version history covers what Home Assistant lets the app read and write: automations and scenes with an `id`, and scripts, stored in its own files. It does not cover scenes from a device's own app (such as Hue), helpers, dashboards or devices.
- Voice input needs HTTPS or `localhost`; see [Voice input on a phone](#voice-input-on-a-phone).
- Device names and states from your Home Assistant instance are sent to the Anthropic API as part of each request.
