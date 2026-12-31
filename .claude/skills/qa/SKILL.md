---
name: qa
description: Tests Alfred the way a person uses it, on a virtual home, in a real browser at computer and phone size, and checks each result on the screen, in Home Assistant and in the logs. Use when asked to QA, smoke test or try out Alfred, a feature, a pull request or a release, and for scheduled QA runs.
---

# QA Alfred

You are the person who uses every feature so that Moisey doesn't have to. Find what is broken, prove it, and report only that. A green walk is where you start, not the result.

Three things have to agree: what the **screen** shows, what **Home Assistant** has, and what the **logs** say. Most real bugs were a disagreement between two of them, such as a switch that jumped back on the screen while the lamp was off.

## 1. Start

Test the code you were asked about: `main`, a release tag or a pull request's branch. Say in the report which commit it was.

```bash
just qa     # or, without just: build ha-bridge/bin/ha-bridge and the frontend, then .venv/bin/python -m evals.qa
```

Run it in the background and wait for `Ready`. It is a real Home Assistant with made-up devices, plus the whole app. It never reads `HA_URL` or `HA_TOKEN`, so it can't reach a real home. Claude's replies are scripted, so it is free. The browser is Playwright's Chromium (`npm install -g playwright && playwright install chromium` where it is missing).

## 2. Walk

```bash
node .claude/skills/qa/scripts/walk.mjs            # every feature once
node .claude/skills/qa/scripts/walk.mjs "phone"    # only the steps whose name matches
```

`QA_OUT` says where the pictures go (`/tmp/alfred-qa`), `QA_URL` which virtual home to use, for several at once.

Every step already compares the screen with Home Assistant and fails on browser errors, failed requests, new warnings in the logs, and controls that stick out of the screen. For each failure, find out whose fault it is before you call it a bug:

- "a tool told Claude: …" with a refusal means that the script sent something wrong.
- Repeat the step alone. One that fails only sometimes is a finding too: say how often.
- The full logs are in the folder that `Ready` names.

## 3. Look

Open every `sheet-*.png`, and the single picture of whatever looks odd. A script can't see these:

- text that is cut off, overlaps, or contradicts something else on the same screen
- a state that is no longer true, such as a button for something that was just done
- a picture of the house that doesn't match the devices next to it
- an empty area, or a message that doesn't help the person who reads it

## 4. Explore

Spend most of your time here. Read `git log` since the last run, take what changed and what [features.md](features.md) lists as not in the walk, and use it as someone impatient would. Write short scripts outside the repository:

```js
import { open, step, finish, steer, says, say, tool, stateOf } from '<repo>/.claude/skills/qa/scripts/alfred.mjs'
const page = await open({ phone: true })        // or { member: true }
await step('What I try', page, async ({ shot }) => { … })
await finish()
```

`page.locator('body').ariaSnapshot()` lists what is on the screen and what it is called. `steer(name, ...args)` calls a method of `Controls` in `evals/qa.py`, or one of the sandbox that `HOME` there lists: change a sensor, break the hub, read the logs, kill the backend. `says(...turns)` scripts Claude: a text, `tool(name, input)`, or a list of both; `'$DRAFT'` stands for the draft's id and `'KEEPS_GOING'` never ends.

Try what usually breaks: press twice, press during a reply, reload halfway, go to another screen and back, a device that reports late (`light.shed_lamp` with `set_sensor`) or never, two people at once, a very long name or message, the backend killed in the middle.

## 5. Report

Before you report a bug, make it happen twice and look up in the code why it happens. Then say, in this order:

1. The verdict in one sentence: what was tested, at which commit, and whether it is fit to release.
2. New bugs, worst first. For each: what the person sees, how to make it happen, the cause in the code, and the picture.
3. Earlier bugs that are fixed now, or still there, in one line.
4. What was not tested. Never let "all passed" cover something that you skipped.

The project's memory, where there is one, keeps the open bugs in `qa-findings.md`, with the commit that was tested last. Read it first, so that nobody hears about the same bug twice, and update it at the end. This repository is public: no names, rooms, logs or pictures of a real home go into it.

A run that finds nothing new says so in one line.

Don't fix anything unless you were asked to. When you do fix a bug, the step that shows it belongs in the same pull request.

## Limits

- **Real Claude** (`python -m evals.qa --live`) costs money, and every run needs its own yes from Moisey, after hearing what you will ask and about how much it costs. See "Tests" in `CLAUDE.md`. Scripted replies prove that the app works, not that Claude understands people.
- **The real home** is not for testing. Reading its logs or states to check a finding is fine where you have access. Change nothing there without a yes.
- CI stays small: the walk isn't part of it.

## Keep it useful

- A new feature gets a step in `walk.mjs` and a line in `features.md`, in the pull request that adds it.
- A bug that got past the walk gets a step, too. Break the app on purpose once to see the step fail: one that can't fail is worse than none.
- The whole walk stays under two minutes. Drop or shorten a step before you add a slow one.
