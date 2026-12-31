# What there is to test

"Walk" means that `scripts/walk.mjs` uses it. Everything else is for you to try, a few each time, changed ones first.

| Feature | Walk | Try by hand |
|---|---|---|
| Home: rooms, switches, dimmer, heating, scenes | yes | blinds, "Lights off", many rooms, a room without devices, an unavailable device |
| Home: late and silent devices | yes | the same from the chat and on a phone |
| Home: locks and garage door ask first | yes | the garage door, two questions at once, an answer after two minutes |
| Home: "For now" and "What just happened" | opened | tips such as a door left open; what is usual needs weeks of history, see `evals/test_home_screen.py` |
| Home: weather | no | needs a weather entity; `Weather.jsx` |
| Map of the home | add, room, remove | edit, move a device or wall, turn and pinch, on a phone, two people editing |
| Chat: control, questions, Stop | yes | several devices, Stop during a change, a message while he works |
| Chat after a reload or a crash | yes | reload in the middle of a reply, another browser tab |
| Drafts of automations and scenes | yes | edit the YAML by hand, invalid YAML, dismiss, scripts, a scene that reaches a lock |
| Suggested fixes | first option | "Something else…", keys 1 to 3, doing several together |
| Version history | restore | an edit made in Home Assistant, a deleted automation |
| `/` to edit | yes | arrows, Escape, no match, scripts and scenes |
| Test button (simulated runs) | no | `just install-simulator` first; `backend/tests/test_simulator.py` |
| Workshop: automations | yes | turning on again, last runs, "Show only those" |
| Workshop: connections | reconnect, connect | wrong password (`break_hub` with `denied`), offline, Cancel |
| Workshop: ideas and improvements | look, forget | judging; ideas need made-up history, see `evals/test_ideas.py` |
| Rooms, names and hiding through the chat | no | `organize_home`, see `evals/test_organize.py` |
| Spending, limit and alert | yes | a reply that reaches the limit, `evals/test_message_limit.py` |
| Profile and people | saved | password change, adding and removing people, admin-only devices |
| Members | phone | chat as a member, a locked device in a scene, an admin's address typed by hand |
| Copy buttons and keys in the text box | no | copy, Shift+Enter, long text, Shift+Option+arrow |
| Assist and voice | no | `evals/test_assist.py`, `evals/test_speech.py`; the microphone itself needs a person |
| Update banner | no | replace `frontend-dist` while a page is open |
| Killed for memory | backend | the bridge, during a press, during a save |
| Memory | printed | compare with the last run; growth over many walks on one start is a leak |

## Out of reach from here

Say so in the report when a change touches one of these. Only a person or a real device can test them:

- Home Assistant's own apps for Mac, iPhone and Android. Safari's engine can be tried on Linux with `webkit2gtk-driver`, `xvfb` and Selenium.
- Real devices, such as Hue groups, Matter locks and Zigbee.
- The Yellow with 2 GB of memory, and the sidebar in Home Assistant (`evals/home_assistant_app.py` imitates the latter).
- How well the real Claude understands people.
