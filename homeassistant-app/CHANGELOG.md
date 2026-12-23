# Changelog

## 1.4.0

- Alfred finds out why a device or integration is offline. He checks its state and reads the logs of Home Assistant, its apps, the Supervisor and the host. Secrets he recognizes are removed first.
- He can reload an integration, or restart an app or Home Assistant, after you confirm.
- He connects new devices, opens Zigbee pairing (ZHA) and renews sign-ins with a form in the chat. What you type there goes to Home Assistant, never to Claude.
- After Alfred has read a log, every change to a device in that reply waits for Confirm.
- To read those logs, the app now has the **manager** role. See "Security" in the documentation.

## 1.3.0

- Local speech recognition, as an option. It knows your room and device names.
- Simulated test runs are downloaded again only when an update needs a newer engine, not after every update. The first start of this version downloads them once more.
- Your profile shows which version of Alfred this is. A computer that runs Alfred now gets the same releases.

## 1.2.0

- Editing an automation, script or scene shows what changes, line by line, next to the editor.
- The editor uses the full height of its panel.
- Alfred has a face, and shows what he is doing while he works.

## 1.1.1

- Alfred now starts without an Anthropic API key and tells you where to enter it. Before, Home Assistant only said "Error starting the app".
- A key that Claude refuses is explained in the chat.

## 1.1.0

- Each person has a profile, matched to who is signed in to Home Assistant. What they write there is shared with Claude.
- Chats belong to the person who started them.
- Scripts that start automations or events ask for Confirm first.
- Alfred can draft, save and edit scenes, and answers simple device commands faster.

## 1.0.1

- The app is now called Alfred. Your settings, chats and version history stay as they are.

## 1.0.0

- First version that runs on Home Assistant.
