# Seamless `/edit` for Existing Automations & Scripts

**Status:** Design approved, plan pending
**Date:** 2026-04-16

## Summary

Add a seamless way to load an existing Home Assistant automation or script into the current chat + AutomationPanel flow for LLM-assisted editing. Triggered by typing `/` in the chat input, which opens a popover listing all automations and scripts. Selecting one (after a confirmation modal) resets the chat session and opens the existing edit panel preloaded with the item's YAML, with the LLM given context that it is editing an existing entity.

No new landing page, no journey switcher, no sidebar — the only entry point is the slash command. The existing AutomationPanel and chat UI are reused, branching only on a new `kind` and `is_existing` flag in the session's pending entry.

## Goals

- Users can pick from a complete list of their existing automations and scripts and edit them through the same LLM + panel experience used for creation.
- The LLM produces high-quality edits because it has the full current YAML and a tightly scoped tool surface for the right kind (automation vs script).
- The frontend feels uniform — users do not have to think about whether something is an automation or a script; the UI adapts.
- Implementation reuses existing components and patterns; new code is limited to a focused picker, a small confirmation modal, mirrored backend endpoints/tools for scripts, and minor session/prompt extensions.

## Non-Goals

- A landing page rework or multi-journey hub. (Considered and explicitly deferred.)
- A persistent sidebar or header switcher.
- Slash commands beyond `/edit` (the picker should be designed so other slash commands can be added later, but no other commands are in scope).
- Editing other Home Assistant entity types (scenes, input_booleans, etc.).
- Diff/version history of edits.
- Multi-select editing.

## User Flow

1. User types `/` (or `/edit`) at the start of an empty chat input.
2. A `SlashPicker` popover opens above the input, listing every automation and script.
   - Each row shows: kind icon, name/alias, kind badge, last-modified timestamp.
   - Filter narrows as the user types after `/edit `.
   - `↑` / `↓` navigate, `Enter` selects, `Esc` closes.
3. User selects an entry (e.g. "Sunset Lights").
4. A `ConfirmModal` appears: *"Start a new editing session for 'Sunset Lights'? Your current chat will be cleared."* with Cancel / Confirm.
5. On Confirm:
   - Frontend calls `POST /api/load-for-edit` with `{id, kind}` (and optional `session_id`).
   - Backend resets the session, fetches the YAML from the bridge, populates `pending_automation` with `kind` and `is_existing: true`, and runs Claude with a synthetic user turn (`"I want to edit my existing {kind} '{name}'."`).
   - Claude's response is streamed back as SSE exactly like a normal chat turn.
6. The split-pane appears with the chat on one side and the AutomationPanel preloaded on the other. Panel header reads `"Editing · Sunset Lights"`; deploy button reads `"Update in Home Assistant"`.
7. User chats freely and/or edits YAML directly. The existing edited-YAML sync mechanism is unchanged.
8. On Deploy, the backend dispatches `create_automation` or `create_script` with the same id; HA overwrites the existing entry in place.

If the user types something at the start of an input that begins with `/` but is not a recognized slash command and presses Enter, the picker closes and the text is sent as a normal chat message (no special handling).

## Frontend

### New components

| Component | Purpose |
|---|---|
| `SlashPicker.jsx` | Popover above the chat input. Renders the filterable list of automations + scripts. Keyboard nav. Calls `onPick(item)` on selection. |
| `ConfirmModal.jsx` | Small reusable modal (title, body, Cancel/Confirm). Used here for "discard chat?"; designed for reuse on other destructive prompts. |

### Modified components

- **`ChatInput.jsx`** — detects `/` at the start of an empty-or-slash-only input and opens `SlashPicker`. Picker is a sibling overlay positioned relative to the input. While the picker is open, `↑` `↓` `Enter` `Esc` are intercepted. If the input text doesn't match a slash command, the picker closes and `Enter` falls through to send as a normal message.
- **`AutomationPanel.jsx`** — reads `automation.kind` and `automation.is_existing` and branches:
  - Header title: `"Editing · {name}"` when `is_existing`, else current label.
  - Badge: `"Editing existing"` vs current `"Ready to deploy" / "Edited locally"`.
  - Filename label: `automation.yaml` vs `script.yaml`.
  - Deploy button label: `"Update in Home Assistant"` vs `"Deploy to Home Assistant"`.
- **`EmptyState.jsx`** — adds a small footer hint: *"Tip: type `/` to edit an existing automation or script."*

### Hook surface (`useChat`)

- `loadExistingForEdit({ id, kind })` — POSTs `/api/load-for-edit` and consumes the SSE stream identically to a normal chat turn.
- `pendingAutomation` shape grows: `{ id, name, description, yaml, kind, is_existing }`.

### New hook (`useEditableList`)

- `GET /api/editable` → `{ automations: [{id, name, last_modified}], scripts: [{id, name, last_modified}] }`. Called once on mount and again when the picker opens (manual refresh acceptable for v1; no live polling).

### Input state machine

```
idle  ──[user types "/"]──►  picker-open
picker-open  ──[Esc | non-slash text]──►  idle
picker-open  ──[Enter on selection | click row]──►  confirming
confirming  ──[Cancel]──►  picker-open (or idle)
confirming  ──[Confirm]──►  loading → editing-session-active
```

The split-pane layout itself does not change — `pendingAutomation != null` already triggers it, so no new layout wiring is required.

## Backend

### Go bridge — new endpoints

| Method | Path | Behavior |
|---|---|---|
| `GET` | `/automations` | Returns `[{id, alias, last_modified}]` from HA `/api/states` filtered to `automation.*`. |
| `GET` | `/automations/{id}` | Returns the full YAML config from HA `/api/config/automation/config/{id}`. |
| `GET` | `/scripts` | Returns `[{id, alias, last_modified}]` filtered to `script.*`. |
| `GET` | `/scripts/{id}` | Returns the full YAML config from HA `/api/config/script/config/{id}`. |
| `POST` | `/scripts` | Writes/updates a script (mirrors the existing `POST /automations`). |

`POST /automations` already performs upsert by id, so editing an automation requires no new write endpoint — the id in the YAML is the key. `POST /scripts` is the new mirror for scripts.

### FastAPI backend

- **`bridge_client.py`** — add `list_automations()`, `get_automation(id)`, `list_scripts()`, `get_script(id)`, `write_script(yaml)`.
- **`main.py`** — two new routes:
  - `GET /api/editable` — proxies bridge list calls and returns `{automations, scripts}`.
  - `POST /api/load-for-edit` `{id, kind, session_id?}` — resets the session, fetches YAML from the bridge, populates `session["pending_automation"]` with `{id, name, description, yaml, kind, is_existing: true}`, then runs Claude with a synthetic user turn (`"I want to edit my existing {kind} '{name}'."`) and streams the response as SSE just like `/api/chat`. The synthetic user turn is **stored in session history but not rendered in the chat UI** (a `hidden: true` flag on the message; the frontend filters these out when rendering). Only Claude's streamed response is shown to the user — that response IS the user-visible intro, with no hardcoded copy in the route.
- **`session.py`** — `pending_automation` shape grows two fields:
  ```python
  {
    "id": str,
    "name": str,
    "description": str,
    "yaml": str,
    "kind": "automation" | "script",
    "is_existing": bool,
  }
  ```

### Tools (`tools.py`)

Add two new tools alongside the existing pair:

| Tool | Purpose | Backend action |
|---|---|---|
| `propose_script` | Show YAML for a script (new or edited). Tool description documents *only* the script schema (`alias`, `sequence`, `mode`, `variables`). | Stores in session with `kind="script"`; SSE-pushes to frontend. |
| `create_script` | Deploy a script. Same `confirmed=true` safety gate as `create_automation`. | `bridge_client.write_script`. |

The existing `propose_automation` and `create_automation` tools are unchanged. The dispatch layer routes the `create_*` call based on `pending_automation.kind`. The `confirmed` gate enforcement is identical to today.

### Context builder (`context_builder.py`)

The system prompt grows two clearly labeled sections — one for automations, one for scripts — each with its own schema explanation and tool-name pointer. When `pending_automation.kind == "script"`, the active-pending YAML block is rendered under the script header; same for automations. This anchors the model's "which schema am I in" signal to a section heading rather than inferring it from a field.

When `is_existing == true`, the prompt adds a brief block:

> *"You are editing an existing {kind} (id: `{id}`). The current YAML is shown above. When the user confirms changes, calling `create_{kind}` will overwrite the existing entry — the id is preserved."*

### Deploy semantics

- Edit existing automation → `create_automation` with the same `id` → HA overwrites in place.
- Edit existing script → `create_script` with the same `id` → HA overwrites in place.
- Create new (today's flow) → unchanged.

The id is always carried inside the YAML, so create-vs-update is implicit at the HA layer; no new tool variants are needed.

## Why these choices

**Separate tools per kind on the backend, abstracted on the frontend.** The model picks tools by name and description. A focused `propose_script` whose description documents only the script schema gives a sharper signal than a generalized `propose_config(kind=...)` whose description must teach two schemas at once. Tool-name routing is one of the strongest signals available and removes a class of "model used the wrong field for the wrong kind" errors. Users see a single unified picker and a single panel that adapts based on `kind`; HA's own REST API already splits the two, so the bridge naturally has parallel routes.

**Reset chat with confirmation.** A reset gives the LLM a clean editing context and avoids stale references to an unrelated prior task. The confirmation modal protects in-progress work — the cost of one click is far smaller than the cost of silently nuking a half-finished create flow.

**Slash command as the only entry point (for now).** Adding a hub, sidebar, or header switcher would commit to a navigation pattern before there are enough journeys to justify one. The slash command is additive, discoverable via the EmptyState hint, and leaves the door open for a real navigation rework later.

## Open questions / deferred

- Live polling vs manual refresh for the editable list — v1 uses on-mount + on-open fetch only.
- Other slash commands (`/create`, `/delete`, `/help`) — picker is designed to host them later, none are in scope here.
- Diff view of edits vs original — out of scope.
- Editing scenes, input_booleans, etc. — out of scope.
