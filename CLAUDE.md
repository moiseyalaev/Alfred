# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

All commands assume a `.env` file exists (copy from `.env.example`).

```bash
# First-time setup
just setup    # create .env from template
just install  # Go deps + Python venv + npm install
just install-simulator  # optional, ~700 MB: Home Assistant engine for simulated test runs
just install-speech     # optional, ~1 GB: local speech recognition

# Development (hot-reload frontend at localhost:5173, backend at :8000)
just dev

# Production (serves built frontend from FastAPI at localhost:8000)
just run

# Docker (everything in one container, at :8000)
docker compose up --build

# Build only (Go binary + npm run build → frontend-dist/)
just build
```

Tests (see "Testing" in README.md):
```bash
just test     # backend, bridge, and evals/ on a virtual Home Assistant with scripted Claude replies
just sandbox  # the app on that virtual home, to try by hand
just evals    # evals/ with the real model — costs money, so only when asked
```
A change to a tool, the system prompt or device control needs a case in `evals/`. `evals/test_every_device.py` has one device of every kind, which can follow at once, late or never.
Never run the live evals on every PR. Suggest them only when a change could affect how Claude behaves, limited to the affected cases. Every live run needs its own yes from Moisey, given in chat after hearing the branch, the cases and the estimated cost; a yes covers one run. Then start it on GitHub, where the key is (`only` is required, `all` runs everything):
```bash
gh api -X POST repos/{owner}/{repo}/dispatches -f event_type=live-evals \
  -f 'client_payload[branch]=<branch>' -f 'client_payload[only]=test_control'   # optional: client_payload[model]
```
It appears as a new run of `evals.yml` within a minute; if not, look at the run of `start-live-evals.yml`.

Running services individually:
```bash
# Go bridge
HA_URL=... HA_TOKEN=... ./ha-bridge/bin/ha-bridge

# Python backend
ANTHROPIC_API_KEY=... HA_TOKEN=... BRIDGE_URL=http://localhost:8080 \
  .venv/bin/uvicorn backend.main:app --port 8000 --reload

# Frontend dev server (proxies /api/* to :8000)
cd frontend && npm run dev

# Frontend production build (outputs to ../frontend-dist/)
cd frontend && npm run build
```

## One app, three ways to run it

`just run`, Docker and Home Assistant must have the same features and fixes. Never fork them:
- `launch.py` is the only place that starts the services, `extras.py` the only one that installs the optional parts, and `Dockerfile` the only image (stage `home-assistant` for Home Assistant, the last stage for Compose). `evals/` starts the app through `launch.py` too.
- `homeassistant-app/` holds only what Home Assistant needs differently: its settings, sign-in and imports. A feature never goes there, and a check for `trusted_peer` is only for sign-in and for telling people where a setting is.
- A new setting in `backend/config.py` must be passed on in `start.py::environment`, or listed with a reason in `NOT_SET_HERE` in `test_homeassistant_app.py`. A new optional part goes in `extras.FOLDERS` and needs an option in `config.yaml`.
- `homeassistant-app/config.yaml` has the version of all of them. A release publishes the image and tags `v<version>`, which `just update` moves computers to.
- Library versions are pinned: edit `backend/requirements.in`, then regenerate `requirements.txt` with the command at its top.

## Architecture

Three processes collaborate; the browser only ever talks to the FastAPI backend.

```
Browser (React/Vite :5173 dev / :8000 prod)
  │  POST /api/chat  →  SSE stream
  │  POST /api/validate
  ▼
FastAPI backend (:8000)          Python, .venv/
  ├── access.py                  who may talk to the app: host and origin checks, CSP
  ├── auth.py                    who is signed in and what they may do; login, profile and people routes
  ├── admin_only.py              what members may not use or see, and the devices an admin has marked
  ├── users.py                   accounts, profiles and logins, in the sessions database
  ├── session.py                 {history, pending_automation, user_id} per session, saved in SQLite
  ├── versions.py                version history in SQLite; every HA write goes through deploy()
  ├── stopping.py                the Stop button: which replies are running, and ending one
  ├── replies.py                 runs each reply on its own, so that it goes on while the page is closed
  ├── claude_client.py           the agentic loop — streams text, dispatches tools
  ├── claude_api.py              the request to Claude itself: streaming, retries, errors
  ├── context_builder.py         one stable system prompt per model, plus the live context of each message
  ├── usage.py                   tokens and dollars per API request, in the sessions database
  ├── budget.py                  the most one message may cost, over all requests of its reply
  ├── spending_alert.py          notifies through Home Assistant when spending passes another step
  ├── tools.py                   read tools + propose_*/create_* for automations, scripts and scenes
  ├── edits.py                   puts the lines Claude changes into a complete copy of an automation or script
  ├── scenes.py                  scene checks, and the warning when one reaches a lock or similar
  ├── devices.py                 control_device: allowed services, confirmation gate, execution
  ├── expected.py                what a device reports once it has followed, and what is wrong if it doesn't
  ├── organize.py                organize_home: rooms, floors, names and hiding, and what of it needs a yes
  ├── speech.py                  speech to text, by Home Assistant's engine or the local model
  ├── simple_commands.py         plain commands that Home Assistant's Assist understands, without a model
  ├── questions.py               what a press on the home screen, or a spoken request, still needs a yes for
  ├── assist.py                  answers what people say through Home Assistant's voice assistant
  ├── home.py                    what the home screen shows: rooms, devices, scenes, recent changes
  ├── house_map.py               the optional map of the real home: checks, storage, and how Claude reads it
  ├── for_now.py                 the list on the home screen: what looks off, and what is usual around this time
  ├── activity.py                the logbook for the home screen, read only from where it left off
  ├── workshop.py                the workshop: automations with their last runs and certain problems
  ├── plain_words.py             an automation as When / Only if / Then, without Claude
  ├── checks.py                  what would stop an automation from working, asked of Home Assistant
  ├── changes.py                 what changed at home and who did it, kept for 90 days; the only store of it
  ├── habits.py                  finds habits in those changes by counting, without a model
  ├── ideas.py                   shadow mode: notes habits as ideas, and judges them on later days
  ├── improvements.py            what could be better about the automations that are there, by counting
  ├── connections.py             which integrations and devices aren't connected, for check_connections
  ├── repairs.py                 restarts of integrations, apps and Home Assistant, after a yes
  ├── setup_forms.py             Home Assistant's forms for connecting things, in terms the card can show
  ├── logs.py / redact.py        shortens logs, and takes secrets out before Claude reads them
  ├── bridge_client.py           httpx calls to Go bridge
  ├── page.py                    serves frontend-dist/ without stale pages, and names the current script
  └── main.py                    FastAPI routes
  ▼
Go bridge (:8080)                ha-bridge/
  ├── ha/state_stream.go         WebSocket state_changed subscription; full resync on (re)connect
  ├── ha/client.go               HA REST calls; refreshes /api/states every 5 min, every 10s while the stream is down
  ├── ha/websocket.go            area/device/entity registries over WebSocket
  ├── ha/registry.go             reads and changes those registries, only the fields it lists
  ├── ha/cache.go                RWMutex entity cache; merges snapshots with events that arrive meanwhile
  └── api/handlers.go            entities, resolve, history, automations/scripts/scenes read+write, health
  ▼
Home Assistant (:8123)
  └── REST API — read states, write automations via /api/config/automation/config/{id}
```

### Key data flows

**Chat request:** Browser `POST /api/chat` → backend syncs `edited_yaml` into session → builds the system prompts and the live context (device states, pending automation YAML) → streams Claude response as SSE (a `working` event names the tool being prepared or run; `workingPhrases.js` turns it into the line next to the animated Alfred, so a new tool needs a phrase there) → tool calls dispatched inline → `propose_automation` tool stores automation in `session["pending_automation"]` and emits `data: {"automation": ...}` SSE event.

**Stop:** the browser sends a `request_id` with each chat request, and `POST /api/chat/stop` presses `stopping.Stop` for it. `stream_chat` then cancels the request to Claude or the running tool, answers the calls that didn't run with `NOT_RUN`, and ends with what had already run. A tool that changes the home belongs in `CHANGES_HOME` in `tools.py`: it is finished once begun, never cancelled. The browser keeps reading until the reply ends, to show what had already happened.

**Leaving during a reply:** Home Assistant closes the page whenever another part of it is opened, so a reply never depends on the connection: `replies.py` runs it as a task, and only Stop, a new message in that chat or clearing the chat ends it early. `GET /api/session/{id}` returns a reply no page has shown to its end, as `reply` with its events so far; the page goes on with `GET /api/session/{id}/reply/{reply_id}?after=<events seen>` and says it is done with `DELETE`. Until then the cards in it, such as solutions, are only there, not in the history. `replyEvents.js` turns events into a message, live and after coming back, so a new kind of event goes there.

**Commands without a model:** `simple_commands.answer` runs before the models. The bridge's `POST /understand` asks Assist what the sentence means, with a command that carries nothing out; never let Assist execute it, because it unlocks doors without asking. What it understood runs through `devices.control` and joins the history as a normal tool call. Return None, so that the chat model answers, whenever it isn't certain which devices are meant. In `evals/`, no device is shared with Assist unless a test does it, or the cases for the model would never reach it.

**Assist (the phone's power button):** Home Assistant's voice assistant asks Alfred through the integration in `custom_components/alfred`, the only code of ours that runs inside Home Assistant. Alfred connects to it, never the other way round: the bridge's `GET /assist/questions` holds a WebSocket with `alfred/listen`, `assist.listen_forever` reads it, and `POST /assist/answers` replies. Home Assistant's `user_id` says who is speaking (`auth.speaking`); no user, no answer. Such a session has `spoken` set: short replies, no `hand_off`, never saved. Whoever holds the phone may be anyone, so an admin gets the `SPOKEN` role with a member's tools and visibility, and `devices.control` holds whatever a member would be refused. A spoken yes must never confirm anything, because Assist opens on a locked phone; what is held goes to `questions.py`, and `GET /api/home` shows it as `asking`. The integration is installed apart from the app, so both must keep working with an older copy of the other; raise `version` in its `manifest.json` when it changes. Setup for people is in `docs/assist.md`.

**Model routing:** `claude_client.py::stream_chat` starts every message with the `CHAT` role (cheap). Calling `hand_off` switches the rest of that reply to the `EXPERT` role; the next message starts with `CHAT` again. The split is enforced by tools, not the prompt: `_CHAT_TOOL_NAMES` in `tools.py` lists what the chat model gets, so a new tool is expert-only until it is added there. People who aren't admins get a third list, `_MEMBER_TOOL_NAMES`. The expert (`EXPERT_MODEL`) can call `get_help` to bring in the `HARD` role (`HARD_MODEL`), and so can the user by naming the model (`asks_for_hard_model`); hand-offs in that chat then go to `HARD` for half an hour.

**Spending alert:** `usage.record` returns the dollars to alert about when a request takes the cycle's total past a multiple of `alert_every`. It compares the total before and after, so nothing has to remember which alerts were sent. `spending_alert.py` sends it through the bridge's `POST /notify`, which reaches only `notify.mobile_app_*` and Home Assistant's own notifications. Claude has no tool for it.

**Limit per message:** `_ask` asks the reply's `budget.Budget` before every request. It lowers `max_tokens` to what is left of the limit (`usage.get_message_limit`, $1 by default), or raises `OverLimit`, which ends the reply the way Stop does. Every request to Claude must go through `_ask`, or the limit misses it.

**Prompt caching:** The list of the home leaves out hidden entities and settings of devices (`_is_listed`), because every request pays for it; `find_entities` finds them. `build_chat_prompt` and `build_expert_prompt` must return the same text for every message. Anything that changes (states, the draft, the time) belongs in `build_turn_context`, which goes into the newest user message and is never saved. Thinking blocks are replayed only within one reply and to the same model. So the next message pays for the last reply again, and tool results longer than `MAX_OLD_RESULT` are then left out, except of a reply that was cut short (`cut_short`), because "go on" needs them. The saved history keeps them.

**Notes between steps:** the newest Sonnet, Opus and Fable return what they write between two tool calls as thinking with a text, and it is empty unless the request asks for it (`_SHOW_NOTES` in `claude_client.py`). They are shown as text while Alfred works, and saved as text (`_to_save`). Add a new model of theirs to `_HIDE_NOTES`, or Alfred goes silent until his whole answer is there; Haiku must not be on it.

**One request per command:** `control_device` takes a `reply`, what to tell the user if it works. `devices.finished_reply` ends the turn with it only when every call of that turn is confirmed by the states read back; in any other case the model gets the results and answers itself. The chat model's system prompt is cached for an hour, the expert's for 5 minutes. The backend logs `timing:` and `usage:` lines for every request.

**Logs and names from outside:** logs, integration titles and repair texts can hold secrets and text written by strangers. Whatever a tool returns from them goes through `redact()` and carries `logs.NOTE`. A tool that returns such text belongs in `OUTSIDE_TEXT_TOOLS` in `tools.py`: after it, `control_device` holds every call for the rest of the reply, and later requests get the history without its result. Test a new kind of secret in `test_logs.py`. App, Supervisor and host logs come from the Supervisor: directly with the `manager` role on Home Assistant OS (`SUPERVISOR_URL`), through Home Assistant elsewhere. `ha-bridge/ha/supervisor.go` is the only code that may use that role, and only for reading logs and the list of apps.

**Confirm/deploy:** Browser sends `confirmed: true` → backend enforces gate in `tools.py` → `create_automation` tool calls `versions.deploy`, which saves the current HA version, then calls `bridge_client.write_automation` → Go bridge parses YAML, POSTs config to HA, triggers reload.

**Bridge access:** the bridge skips every confirm step, so `launch.py` always keeps it on loopback, and it requires a key derived from `HA_TOKEN` on everything but `/health`. `api/auth.go` and `bridge_client.bridge_key` must stay in step.

**Access:** `APP_HOST` defaults to loopback, and `backend/access.py` runs first and refuses unknown hosts, other sites' origins and Tailscale Funnel, and sets the CSP. A page resource from a new host needs a CSP change there; there is none now, not even for the font, so that the page opens without internet. Confirm covers only the draft that was pending when the request started (`approved` in `stream_chat`).

**Login and roles:** `backend/auth.py` refuses every `/api/` request without a login, and everything outside `_FOR_MEMBERS` to people who aren't admins, so a new route is admin-only by default. `test_auth.py` walks all routes; update its lists on purpose. Members get the `MEMBER` role in `claude_client.py`, with only `_MEMBER_TOOL_NAMES` and no `hand_off`; `devices.control` refuses them whatever an admin would have to confirm and whatever `admin_only.py` recognizes or an admin has marked, also inside scenes, groups and scripts. A tool or route that shows members entities must pass them through `admin_only.visible`. A session belongs to one person: always pass `user_id` to `session.get`. With `TRUSTED_PEER` set, passwords are off, the person comes from `X-Remote-User-Id`, and only Home Assistant says who is an administrator (bridge `GET /users`), never our database. A matching name only suggests a Home Assistant link. What the app learns about a person later belongs to their `users` row, and reaches the model through `_user_section` in `context_builder.py`, never through the cached system prompt.

**On Home Assistant:** `homeassistant-app/start.py` turns the app's options into environment variables and calls `launch.run`. The page is served under a path, so the frontend's URLs never start with a slash (`fetch('api/…')`; ESLint checks). `TRUSTED_PEER` replaces the checks in `access.py`: only the Supervisor's address gets in, because Home Assistant does the login. The Supervisor says who that is in `X-Remote-User-Id`, `-Name` and `-Display-Name`; believe these only while `TRUSTED_PEER` is set, because anyone can send them otherwise. `config.yaml` must not gain ports or permissions; a test lists what it has. Bump its `version` to release.

**Small devices:** Alfred also runs on 2 GB shared with Home Assistant. Start anything that needs much memory with `extras.FIRST_TO_GO`, so that Linux ends it and not Alfred, and don't try it again right after that. `launch.py` starts a service again that ended by itself after a minute or more, and one that is killed keeps being tried. Look at what an import costs before adding a library to the backend: Anthropic's took 50 of its 90 MB, which is why `claude_api.py` exists. `gc.freeze()` in `main.py` keeps the searches for garbage away from what was loaded at the start, so that it can stay in swap. Pass on from the bridge only the fields that are used, and don't read the registries again after a change: `apply` in `ha-bridge/ha/registry.go` takes Home Assistant's answer. Time limits grow outwards: `backend/bridge_client.py` waits longer than `ha-bridge/ha/client.go`, or a save is reported as failed and then made after all.

**Expired sign-in in the sidebar:** Home Assistant's sign-in for the page ends 15 minutes after its last renewal, such as while a computer sleeps. The Supervisor then answers `401: Unauthorized` as plain text, and the backend never sees the request. `reach` in `request.js` waits for the renewal and sends it again. Only a 401 in JSON is the backend's own and shows the sign-in form, so call the API through `request.js`.

**After an update:** `backend/page.py` makes browsers ask for the page every time and keep only the hashed files in `assets/`. `GET /api/status` names the current script; a page running another one shows `UpdateBanner.jsx`, because Home Assistant's phone app can keep a page open for days.

**Simulated test runs:** `backend/simulator.py::run(config, scenarios, ...)` starts `simulator/run_scenarios.py` in `.venv-sim` as a separate process and returns one result per scenario. It needs no bridge or HA, so tests and scripts can call it directly. The runner is a pytest file because HA's test harness is a pytest plugin. `run_with_live_home` adds the real home's states and location, read-only. Its tests skip when the simulator isn't installed.

**Speech:** `useVoice.js` listens with the browser, or through `recordedSpeech.js`, which records 16 kHz audio for `POST /api/speech`: `engine=local` when installed and chosen, or `engine=home_assistant` where the browser has no recognition. Web views, such as Home Assistant's apps, count as having none (`webView.js`), and Android's have no `speechSynthesis` either. The Android, Mac and iPhone apps name their settings differently, so messages about them go by `homeAssistantApp`. The local engine gets the part being spoken over and over (`segments.js` cuts long speech to fit the model). Home Assistant's gets every part once, because it can be a cloud service: the bridge's `/speech` picks the preferred voice assistant's engine.

**Local speech:** `backend/speech.py` keeps `speech/worker.py` running in `.venv-speech`, passes room and device names as hints, and retries without them when the model reads the hints back. Tests use a stand-in worker, so they need no download.

**Version history:** `backend/versions.py`. Never call `bridge_client.write_*` directly; use `versions.deploy`, which refuses to write if the version being replaced can't be saved. `versions.sync_forever` runs from the lifespan handler to pick up edits made in HA. `GET /api/history`, `GET /api/history/{kind}/{id}` and `GET /api/version/{id}` read; `POST /api/version/restore` writes, after the user confirms in `HistoryPanel.jsx`.

**Remembered configs:** Home Assistant parses its whole YAML file for every config it is asked for. `versions.read_listed` and `versions.sync` read an entry again only when the bridge's list has a new `last_modified`, which Home Assistant sets whenever it loads another config. Use it only for showing; whatever saves or writes needs `fetch_current`.

**Draft diff:** for a draft of an existing entry, `AutomationPanel.jsx` shows Changes (`DraftDiff.jsx`) or Edit. `POST /api/diff` → `versions.compare_draft` parses the draft as a write would and compares it with what Home Assistant has now, so key order, quotes and comments never show up as changes. It returns every line; `diffRows.js` folds the unchanged ones and marks the changed part of a line.

**YAML validation:** Browser `POST /api/validate` → pyyaml parse → field checks → entity ID walk (only under `entity_id`/`entity_ids` keys in parsed structure, not raw regex, to avoid matching service names).

### Claude tool contract

| Tool | When called | Backend action |
|------|-------------|----------------|
| `hand_off` | chat model only: building, debugging, "why did…" | switches the reply to the expert model |
| `get_help` | expert only: tried and still stuck | switches the reply to the strongest model |
| `get_entity_details` | needs device info | `GET /entities/{id}` |
| `control_device` | user wants something changed now | `POST /services`, or held in `session["pending_action"]` if risky |
| `organize_home` | a device is in the wrong room or has the wrong name; rooms, floors, hiding | `backend/organize.py` → `POST /registry`. Admins only. Held in `session["pending_action"]` if a rule that goes by the name would stop applying, for removing a room, and after a log was read |
| `find_entities` | needs a sensor; they are left out of the prompt to save tokens | bridge `GET /entities`, filtered by words, max 40 |
| `read_home_map` | where something is matters: distances, sun, walking paths | the map from `house_map.load` as text (`in_words`). Admins only |
| `propose_automation` | ready to show YAML | stores in session, SSE push to frontend |
| `create_automation` | only when `confirmed=true` in request | writes YAML to HA via bridge |
| `propose_script` / `create_script` | same as above, for scripts | same gate, writes via `POST /scripts` |
| `propose_scene` / `create_scene` | same, for scenes | same gate, writes via `POST /scenes`; the draft carries a `warning` if it reaches a lock, garage door or similar |
| `list_existing` | needs to see what exists | lists all automations, scripts and editable scenes (read-only) |
| `read_existing` | before editing an entry | returns that entry's full YAML (read-only) |
| `list_versions` / `read_version` | user asks what changed or wants a version back | reads saved versions (`list_versions` also saves outside edits first) |
| `resolve_ids` | YAML has opaque hex ids (device triggers) | bridge `GET /resolve/{id}` → entity id, device, area |
| `test_automation` | trying a draft, reproducing a problem or checking a fix, also as `edits` | `backend/simulator.py`; results go to the UI as a `tests` SSE event |
| `diagnose` | something misbehaves | config, states and `GET /traces`, summarized by `backend/diagnose.py`; missing actions and why it won't load from `backend/checks.py` |
| `get_activity` | what changed a device | bridge `GET /logbook` → each change with its cause |
| `get_action_history` | did the automation ask, or did the device not listen? | bridge `GET /action-calls` (HA 2026.11+) → `diagnose.summarize_action_calls`. Data can hold messages and codes, so it is outside text and `_without_secrets` |
| `try_template` | before a template goes into YAML | bridge `POST /templates` → rendered on the current states |
| `check_connections` | something is offline or won't connect | bridge `GET /connections` → summarized by `backend/connections.py` |
| `read_logs` | why an integration fails | Home Assistant's errors (bridge `GET /errors`), app, Supervisor and host logs (`GET /logs`) or the app's own log, through `backend/logs.py` |
| `repair_connection` | a restart can fix a connection | always held in `session["pending_action"]`; `backend/repairs.py` → `POST /repairs` |
| `open_setup_form` | connecting something new, a new sign-in, an open repair | puts a card in the chat (`setup` SSE event); `SetupCard.jsx` ↔ `/api/setup` ↔ `backend/setup_forms.py`. What the user types never reaches Claude, our database or a log; keep it so |
| `propose_solutions` | cause found | stores 2-3 options in session, SSE push `solutions` (options in chat, `SolutionCards.jsx`). A fix to an existing entry comes as `edits`, which `edits.py` puts into the complete YAML before anything else sees it; one that doesn't fit exactly one place goes back. `together` offers doing several; a bad one is left out, not sent back. `checks.what_would_fail` sends back a fix that uses something missing or that Home Assistant rejects |
| `choose_solution` | user picks one in words | stages it as the pending draft; an option with YAML uses `POST /api/solutions/choose`. The others send a message that names them only by number (`solutionOptions.js`), because titles are Claude's words and may come from a log |
| `get_history` | judging how a sensor behaves | bridge `GET /history` → summarized by `backend/history.py` |

`propose_automation` and `propose_script` run `checks.py` first: a draft that Home Assistant rejects, or with a new template that fails, goes back to the model and never reaches the user. Missing entities and actions are only reported, because the user may still have to add them.

Passing `existing_id` to `propose_*` targets an existing entry (checked to exist first), so confirming overwrites it instead of creating a duplicate.

`create_automation` silently fails if `confirmed` is not set — this is the safety gate and is enforced in `tools.py::dispatch`, not in Claude.

Risky `control_device` calls (locks, alarms, garage doors, valves, sirens, and scenes, groups or scripts that reach them) are held in the session until the next message. `devices.answer_pending` settles them before the model runs: only the Confirm button or a plain "yes" within two minutes executes the stored call, and any other message drops it. New services must be added to `ALLOWED_SERVICES` in `backend/devices.py`.

### Home screen

`App.jsx` has three views: Home (`HomeView.jsx`, or `PhoneHome.jsx` at phone width; shown first), Workshop (admins) and Chat. `AlfredMenu.jsx` is the menu everywhere; a phone has no header, so what is at the top left there leaves space for it. `useHome.js` asks `GET /api/home` every 3 seconds while Home is visible. `DeviceRow.jsx` and `DeviceTile.jsx` control a device.

- `housePlan.js` places the rooms for the size that `House.jsx` measures: Home Assistant's floors, else a guess from the names, never more than three stories. A new kind of room needs words in `KINDS`, a place in `DOWNWARDS` and furniture in `RoomScene.jsx`.
- `RoomScene.jsx` draws only what is true: something looks switched on only if a device says so (`runs`, `lightColors.js`). `Weather.jsx` draws `weather` from `GET /api/home`.

- `POST /api/devices` → `devices.press` runs the same `_check` as `control_device`, so a rule added there covers both. It takes only the services in `home.CONTROLS`, so a new control goes there too. What needs a yes waits in `questions.py` for `POST /api/confirm`.
- A pressed device shows where it is going until Home Assistant reports it (`expectations.js`), because Hue rooms, locks and TVs report late. Locks, doors and blinds show "Locking" or "Closing" meanwhile: they must never look locked or closed before they are. The bridge waits for what `expected.py` says, at most 5 or 10 seconds, and `devices._run` says when it doesn't come. A new service that leads to a certain state goes there.
- A press on a group, such as a room of Hue lights, counts for the devices in it too, and a group goes off with its last lamp (`alsoChanged`, from `members` in `home.describe`). Otherwise the room goes on glowing after its switch is off.
- `home.describe` leaves out what members may not know about; `may_use` only hides controls, `devices.press` decides.
- `GET /api/for-now` is the list that replaced the scenes: `for_now.py` puts at most two tips (fixed rules on the current state) before what people usually do by hand around this time. No model. It is for admins, because it tells when people are home, and reads the history only while Ideas is on. Never offer to open or unlock anything there, whatever people usually do. What it learned is in memory only, and `for_now.forget` drops it with the history.
- `habits.without_machines` leaves out what follows something else after a steady delay, nearly every time, and what runs on a schedule by the clock or the sun (`habits.scheduled`). Without it, "usual" fills with what the lamps' and blinds' own apps do.
- `home.describe` lists only scenes with an `id`, those made in Home Assistant or here. Lamp apps add dozens of others; the chat still knows them.
- `GET /api/activity` is for admins, because the logbook names people. `activity.py` keeps what it read and asks Home Assistant only for what came after.
- Home Assistant throws the page away whenever another part of it is opened. `useLastPlace.js` keeps the view, the workshop's tab and item, the draft's tab and the unsent message in `sessionStorage`, so coming back shows the same place and a fresh start shows Home. A new tab or view needs to be listed in `lastPlace.js`.
- The chat stays mounted and is only hidden, so that what is open or half filled in there survives switching. `useFollowEnd.js` puts it back where the reader was: at the end, or at the same line of the same message (`chatPlace.js` finds it by `data-message`). Unsent edits to a draft are kept by `useChat.js`, until the draft itself changes. What is typed into a `SetupCard` is never stored.
- What someone asks from Home is answered there (`talk` in `App.jsx`); a new draft switches to Chat. The message box's text lives in `App.jsx`, so it survives switching.

### Map of the real home

`HomePicture.jsx` switches Home between `House.jsx` and `HomeMap.jsx`, for admins, because the map shows where people sleep and which doors have locks. The guide and the format are in `docs/home-map.md`.

- This repository is public. A map, photo or room name of a real home never goes into it: tests and docs use made-up homes.
- The map loads as its own chunks, only when it is open. three.js and the furniture are more than the rest of the page together, so nothing outside `HomeMap.jsx` and what it imports may import three.js.
- `MapScene.jsx` draws the rooms with three.js, and the SVG over it in `HomeMap.jsx` has what someone taps. It draws only when something changed, never in a loop. Everything that looks alike is one mesh, and lamps and shadows have a limit (`MOST_LIGHTS`, `MOST_SHADOWS`), for phones.
- The garden (`garden.js`) is made up around the rooms and always comes out the same. `hidesRoom` leaves out trees in front of a room. The weather lies in an SVG behind the canvas, whose ground lets it through, so that it never rains into a room and nothing is drawn in a loop; only light, ground and leaves change with it in `MapScene.jsx`.
- Textures come from `mapTextures.js`, never from a canvas: Safari and Home Assistant's Mac app change pixels read from one, which showed as colored specks.
- A drag turns the map (`pose`), and as long as nobody zoomed or moved it (`moved`), what is looked at keeps filling the screen. `wallTops` lowers the walls between the viewer and the rooms, so only the walls are built anew while turning.
- Furniture is modelled by a Blender script; `frontend/models/README.md` says how to rebuild `furniture.glb`. No Draco or meshopt compression: their decoders need WebAssembly, which the CSP forbids.
- Icons stay rare: open doors and locks, what a note is about, and what someone tapped. Everything else is a small dot, only in the chosen room.
- `house_map.HouseMap` checks everything that is pasted; a new field goes there, in `in_words` if Claude should know it, and in the guide. The map isn't in the prompt: Claude asks for it with `read_home_map`, so that it costs nothing otherwise.
- `mapNotes.js` says only what is certain, without Claude. Its message to the chat names devices by id.
- Saving sends the version it started from. A 409 means that someone else changed the map, and the page loads theirs.

### Workshop

`WorkshopView.jsx` lists automations (`GET /api/workshop`) and connections (`GET /api/connections`), for admins. Neither uses Claude, so opening it is free.

- `workshop.py` reports only what is certainly wrong, such as an entity that no longer exists. Whether an automation does what someone wanted is for Claude: "Find a fix" sends a message to the chat. Better miss a problem than show a false one.
- `evals/test_find_a_fix.py` has a case for each kind of problem and tries every suggested fix on the virtual home. A new kind needs one.
- A trigger, condition or action that `plain_words.py` doesn't know is named by its type. Add a method for it and a case in `test_plain_words.py`.
- `connections.overview` says what helps: one of Home Assistant's forms (`SetupCard.jsx`, the same as in the chat) or a repair. `POST /api/repairs` always goes through `repairs.prepare` and `questions.ask`.
- A message to the chat names an automation or connection only by its id (`idForChat.js`). A device or a shared automation can have a name that reads like an order, and Claude would take it for the person's own words.

### Ideas

The Ideas tab of the workshop is in shadow mode: `ideas.look` notes what an automation could do and changes nothing. It runs once a day from the lifespan handler, or with "Look now", and never calls Claude. The counting (`_think`) runs in a process of its own, because it takes minutes and hundreds of MB on a small device; keep heavy work out of the backend's process. Keep both true until Moisey ends the shadow mode.

- `changes.py` is the only place that stores history of the home. It says when people are home and awake, so keep it small: who is home or away but never where, not who switched something, no device trackers, `KEEP_DAYS`, a file only the app can read, and admin-only routes. Anything new in it needs a reason, and "Forget everything" must delete it.
- `changes.read_new` reads a day at a time and keeps each day at once, because ten days of a real home don't fit in one answer. What changes most often is left out (`_too_many`).
- "Forget everything" can come in the middle of a look: whatever a look writes needs `changes.may_write` first, in the same transaction.
- An idea is judged only on changes after it was noted (`habits.check`). Never judge it on the days it was found in.
- An action that follows after nearly the same time each time is a machine's, often the lamps' own app: `steady` in `habits.py`, set aside on the page. Such things reach Home Assistant without a cause, just like a wall switch.
- What happens at nearly the same moment by the clock or the sun is a schedule's, such as blinds that follow the sunset: `habits.scheduled` takes those presses out before the search, unless Home Assistant knows that a person made them.
- Covers report late and one after another, so `Log` counts them from the moment they start to move, and those that move within a minute are one press. Some report opening and closing in turns while they move: `_moves` makes that one change, and where the cover came to rest says which.
- Raise `_RULES` in `ideas.py` when `habits.py` finds different things: ideas nobody has judged are then found again, as soon as the app starts. Ideas in one `_group` are one row with one verdict.
- `habits.UNSURE` finds more with looser limits, for the end of "More ideas". Such an idea (`is_unsure`) becomes a normal one when the `SURE` limits find it too, and goes when it isn't seen any more.
- "Improve existing" is the second list of the tab. `improvements.py` finds them in the same look, `ideas.py` keeps them with the ideas under the kind `better`, and `GET /api/ideas` returns them as `improvements`, one row for each automation.
- An improvement counts only what happened after the automation was last edited, and is hidden as soon as it is edited (`ideas._changed`). Better miss one than show a false one, such as a timer or a lamp that is linked to another.
- "Suggest a change" sends `ask` to the chat, with ids instead of names and only states from `PLAIN_STATES`, because either can read like an order (`improvements.for_claude`). A new kind of improvement needs a case in `test_improvements.py`, and `evals/test_improvements.py` tries a suggested change on the virtual home.
- `habits.find` compares with the same time on other days. After changing it, try homes without habits as well as homes with them.

### Frontend split-pane design

When `pendingAutomation` state is non-null, `App.jsx` renders a draggable split pane (left/right or top/bottom). The automation YAML panel stays open during further chat — Claude always receives the current edited YAML via `edited_yaml` in every request body, which the backend syncs into `session["pending_automation"]` before building the live context.

At phone width (`PHONE_QUERY` in `hooks/useMediaQuery.js`) the split becomes Chat / Draft YAML tabs. Both panes stay mounted so unsaved YAML edits survive switching.

**Keys in text boxes:** `hooks/textKeys.js` has what Alfred's text boxes do with keys. A handler for arrows, Enter or Escape must let keys with Shift, Option, Ctrl or Command and unfinished characters (`isComposing`) through, or selecting text breaks. Change text from a key with `document.execCommand`, as `handleTab` does, because setting the value loses undo.

**Copying and Home Assistant's Mac app:** copy with `copyText` in `hooks/copyText.js`, because the Clipboard API is missing over plain http. The Mac app is an iPad app, so `hooks/macApp.js` does there what its web view leaves out: double clicks, and arrows with Shift, Option and Command (`handleMacMove`). In every Mac browser but Firefox, `helpMacKeys` adds Control+Option with arrows and Control+C, which do nothing there otherwise. Cmd+C, Cmd+X and Cmd+V never reach the page, because the app takes them. Before 2026.9.1 the app drops everything copied out of Alfred, and no page can change that: `cannotCopy` recognizes it, and the copy button asks for an update of the app.

### Session state

Sessions are dicts in `backend/session.py`, cached in memory and written through to SQLite. Callers mutate the dict in place, so call `save(session_id)` after every change. `confirmed` is per request and must never be stored. The browser keeps the session id in `localStorage` and restores the chat with `GET /api/session/{id}`. The structure is:
```python
{"history": [...], "pending_automation": {"id", "name", "description", "yaml"} | None, "user_id": "...",
 "solutions": {"id", "problem", "solutions": [...], "together"?: {"numbers", "description"}}}  # only after propose_solutions
```

### Environment variables

| Variable | Used by | Description |
|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | backend | Claude API key |
| `CHAT_MODEL` | backend | Model that answers first, default `claude-haiku-5-5` |
| `EXPERT_MODEL` | backend | Model that builds and debugs, default `claude-sonnet-5-6` |
| `HARD_MODEL` | backend | Model for what the expert can't solve, default `claude-opus-5-6` |
| `HA_URL` | Go bridge | e.g. `http://homeassistant.local:8123` |
| `HA_TOKEN` | Go bridge, backend | Long-lived HA access token; the backend only derives the bridge's key from it |
| `SUPERVISOR_URL` | Go bridge | Where to read logs of apps; set by `homeassistant-app/start.py`, empty elsewhere |
| `BRIDGE_PORT` | `launch.py` | Port of the bridge, default `8080`; `launch.py` derives `BRIDGE_URL` from it and sets `BRIDGE_HOST` |
| `APP_HOST` / `APP_PORT` | `launch.py`, Compose | Listen address and port, default `127.0.0.1` and `8000` |
| `APP_ALLOWED_HOSTS` | backend | Extra host names `access.py` accepts, comma-separated |
| `TRUSTED_PEER` | backend | Only this client address may connect; set by `homeassistant-app/start.py` |
| `SESSION_DB_PATH` | backend | SQLite file for saved sessions, default `data/sessions.db` |
| `VERSION_DB_PATH` | backend | SQLite file for version history, default `data/versions.db` |
| `SIMULATOR_PYTHON` | backend | Python of the simulator venv, default `.venv-sim/bin/python` |
| `HELPER_UID` | backend | User id to run the simulator and speech as, so that they can't read the backend's secrets; needs root, set by the `Dockerfile` and `homeassistant-app/start.py` |
| `SPEECH_PYTHON` / `SPEECH_MODEL` | backend | Local speech environment and model, default `.venv-speech/bin/python` and `speech/model` |
| `VERSION_SYNC_SECONDS` | backend | Seconds between checks for outside edits, default `300`, `0` = off, and the daily look for ideas too |

### Models

Set by `CHAT_MODEL`, `EXPERT_MODEL` and `HARD_MODEL`; effort and token limits per role are in `backend/claude_client.py`. When adding a model, add its price to `backend/usage.py`. Domains included in entity context are set in `CONTEXT_DOMAINS`.
