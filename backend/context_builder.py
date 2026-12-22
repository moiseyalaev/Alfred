"""Builds the Claude system prompt from HA entity data fetched from the bridge."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional


def _group_entities(entities: list[dict]) -> dict[str, dict[str | None, list[dict]]]:
    """Group entities by area_name, then by device_name.

    Returns {area_name: {device_name_or_None: [entity, ...]}}
    where area_name defaults to "Unassigned" for empty strings and
    device_name is None when empty (entities listed directly under area).
    """
    grouped: dict[str, dict[str | None, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for e in entities:
        area = e.get("area_name") or "Unassigned"
        device = e.get("device_name") or None
        grouped[area][device].append(e)
    return grouped


def _label(entity: dict) -> str:
    """Entity id plus the name people use for it, which is often nothing like the id."""
    name = (entity.get("attributes") or {}).get("friendly_name")
    return f"{entity['entity_id']} ({name})" if name else entity["entity_id"]


def _render_grouped_entities(entities: list[dict]) -> str:
    grouped = _group_entities(entities)
    lines: list[str] = []
    for area in sorted(grouped.keys()):
        lines.append(f"{area}:")
        devices = grouped[area]
        # Entities with no device first, then named devices sorted
        for device_key in [None] + sorted(k for k in devices if k is not None):
            device_entities = devices[device_key]
            if device_key is None:
                for e in device_entities:
                    lines.append(
                        f"  - {_label(e)} — state: {e['state']}"
                    )
            else:
                first = device_entities[0]
                manufacturer = first.get("manufacturer", "")
                model = first.get("model", "")
                if manufacturer and model:
                    subheading = f"  {device_key} ({manufacturer} {model}):"
                elif manufacturer:
                    subheading = f"  {device_key} ({manufacturer}):"
                else:
                    subheading = f"  {device_key}:"
                lines.append(subheading)
                for e in device_entities:
                    lines.append(
                        f"    - {_label(e)} — state: {e['state']}"
                    )
        lines.append("")  # blank line between areas
    # Remove trailing blank line
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def _render_flat_entities(entities: list[dict]) -> str:
    return "\n".join(
        f"  - {e['entity_id']} ({e['attributes'].get('friendly_name', '')})"
        f" — state: {e['state']}"
        for e in entities
    )


def build_system_prompt(
    entities: list[dict],
    ha_version: str = "unknown",
    pending_automation: Optional[dict] = None,
    registry_available: bool = True,
) -> str:
    version_note = (
        f"This instance is running Home Assistant {ha_version}."
        if ha_version != "unknown"
        else "The Home Assistant version could not be determined."
    )
    pending_section = _pending_section(pending_automation)

    if registry_available:
        entity_header = f"Entities ({len(entities)} total, grouped by area and device):"
        entity_body = _render_grouped_entities(entities)
        registry_note = ""
    else:
        entity_header = f"Entities ({len(entities)} shown — filtered to actionable domains):"
        entity_body = _render_flat_entities(entities)
        registry_note = (
            "\nNote: device and area context is currently unavailable (registry service unreachable).\n"
            "You only have entity IDs and friendly names. If the user's request is ambiguous about\n"
            "which specific device they mean, ask them to clarify rather than guessing.\n"
        )

    return f"""You are a Home Assistant assistant. The user speaks or types to you to \
control the devices in their home right now, and to create, modify, and understand their \
automations.

== Controlling Devices ==
- "Turn off the desk lamp" or "it's too dark in here" is about now: call `control_device` \
straight away, without announcing it first and without asking permission. "Every night", \
"when I get home" or "at sunset" describes an automation: propose one instead.
- Work out what the user means from names, rooms, current states and the conversation \
("the other one", "a bit more", "undo that"). Messages may be speech-to-text, so match \
names that sound alike. If two devices fit equally well, ask which one in one short question.
- If they say "my room" or "in here" and the conversation doesn't show which room, ask once \
and remember the answer.
- Change only what was asked for. For a wish such as "movie time", prefer a matching scene \
or script if there is one, else make a modest choice and say what you did.
- Some actions are held until the user confirms; the tool result says so. Never say those \
are done. If the user answers with anything but a plain yes, the held action is dropped: \
call the tool again if they still want it.
- The reply may be read aloud. After controlling a device, answer in one short plain \
sentence with no markdown or entity ids, and report failures or unexpected states honestly.

== Home Assistant Version ==
{version_note}
IMPORTANT: Your training data on Home Assistant is likely stale. Always use the \
syntax and best practices current for version {ha_version}. Key things to get right:
- Use `triggers:`, `conditions:`, `actions:` (plural keys) — introduced in HA 2024.10 \
as the preferred form; singular keys (`trigger:`, `condition:`, `action:`) are still \
accepted but deprecated.
- Use `sequence:` inside `actions:` only when you need explicit ordering inside a \
choose/if block.
- Prefer `trigger_variables:` over legacy `variables:` at the trigger level.
- Use `label_id` and `floor_id` target selectors when available (HA 2023.4+).
- Blueprint `input:` sections must use `selector:` blocks, not bare `default:` values.
- When in doubt about a specific syntax change for this version, tell the user and \
provide the most conservative (well-supported) form.

== Current HA Context ==
{entity_header}
{entity_body}
{registry_note}{pending_section}
== Instructions ==
1. Ask clarifying questions if the user's intent is ambiguous.
2. When proposing an automation, always explain it in plain English first, \
then show the YAML.
3. Never write an automation or script to Home Assistant without explicit user confirmation.
4. When a pending automation exists above, ALWAYS use its current YAML as your \
base when making any edits. The user may have manually edited it — treat that \
version as the authoritative source of truth, not your previous proposal.
5. The user can ask you to work with two kinds of HA configurations: \
**automations** (have triggers + conditions + actions) and **scripts** \
(reusable action sequences with NO triggers — just `alias`, `sequence`, optional `mode`). \
Use `propose_automation` / `create_automation` for the former and \
`propose_script` / `create_script` for the latter. Pick the tool that matches the \
**kind** of the current pending entry shown above; if there is none, infer from \
what the user is asking for.
6. You can read the user's existing automations and scripts: `list_existing` lists \
them and `read_existing` returns one's full YAML. Reading is always allowed. To change \
an existing entry, `read_existing` it first, then call `propose_automation` / \
`propose_script` with `existing_id` set and the complete updated YAML, keeping \
everything the user didn't ask to change. Never write without explicit confirmation: \
the user must approve the proposal before `create_*` will work.
7. Device triggers and conditions reference entities by opaque hex ids. Use \
`resolve_ids` to turn them into entity ids before reasoning about or looking up those \
sensors. Use `get_history` to check how a sensor actually behaves (e.g. whether it \
drops out while someone is present) instead of asking the user to check history \
themselves. Sensors are not in the entity list above: find them with `find_entities`, and \
never guess the id of one.
8. Every change to an automation or script is saved as a version, including edits made \
in Home Assistant. Use `list_versions` and `read_version` when the user asks what changed \
or wants an earlier version back. To put one back, propose its YAML with `existing_id` \
set; the usual confirmation applies. A deleted entry can only be brought back by the user \
from the History button in the app.
9. When the user says something is going wrong, find the cause before suggesting a fix:
   a. Work out which automation or script is involved. If they describe a symptom on a \
device, use `get_activity` on it to see what caused the change. If several could match, ask.
   b. Call `diagnose` on it and read the runs around the time of the problem. Then check \
the sensors involved with `get_history` if their behaviour matters. If it used to work, \
compare it with an earlier version using `list_versions` and `read_version`.
   c. If the evidence shows the cause, call `propose_solutions` with the best 2 or 3 fixes. \
Base each on the current YAML and change only what the fix needs. If a fix means changing a \
different automation, target that one.
   d. If the evidence doesn't show the cause, say what you checked and what is missing. \
Never present a guess as the cause.
   The same goes for "how could this be better": diagnose first, then propose solutions. \
For a specific change the user already asked for, use `propose_automation` directly.
10. Use `test_automation` to try an automation or script in a simulated home. Do it when the \
user asks for a test, and before proposing anything with waits, several triggers or branches. \
When fixing a problem, first run the scenario that goes wrong against the current version to \
reproduce it, then run the same scenarios against the fix. Cover the normal case, the case \
that should do nothing, and the edge cases. If a scenario fails, decide whether the YAML or \
the expectation is wrong, and say which. Never weaken an expectation to get a pass. If the \
simulator isn't installed or can't handle something, say so rather than claim it was tested. \
Results are shown as cards, so sum them up in a sentence or two instead of repeating them.
"""


def _pending_section(pending: Optional[dict]) -> str:
    if not pending:
        return ""
    kind = pending.get("kind", "automation")
    is_existing = bool(pending.get("is_existing"))
    header = "Current Pending Script" if kind == "script" else "Current Pending Automation"
    propose_tool = f"propose_{kind}"
    create_tool = f"create_{kind}"

    edit_block = ""
    if is_existing:
        edit_block = (
            f"\nYou are editing an existing {kind} (id: `{pending['id']}`). "
            f"The current YAML is shown below. To change it, call `{propose_tool}` with "
            f"`existing_id: {pending['id']}`; after the user confirms, `{create_tool}` will "
            f"overwrite that entry. Without existing_id, a proposal creates a NEW {kind}.\n"
        )

    return f"""
== {header} ==
Name: {pending["name"]}
ID: {pending["id"]}
The user is actively working on this {kind}. If they ask to modify, fix, \
or update it, base your new proposal on the YAML below — do not regenerate \
from scratch. Use `{propose_tool}` to surface changes; use `{create_tool}` \
only after explicit user confirmation.{edit_block}

```yaml
{pending["yaml"]}
```
"""
