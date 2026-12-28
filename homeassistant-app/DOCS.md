# Alfred

## Install

Needs Home Assistant OS on a 64-bit ARM device, such as Home Assistant Yellow or Green, or a Raspberry Pi 4 or 5. Supervisor must be 2026.10.2 or later: older ones let every Home Assistant user open the app, not only administrators.

1. Go to **Settings → Apps → App store → ⋮ → Repositories** and add
   `https://github.com/moiseyalaev/Alfred`.
2. Open **Alfred** in the store and install it.
3. On the **Configuration** tab, enter your Anthropic API key.
4. Start the app and turn on **Show in sidebar**.

Home Assistant offers new versions like any other update.

If you added the repository under its old address, `https://github.com/moiseyalaev/HomeAssistant-Automation-Assistant`, leave it that way. Updates still arrive, because GitHub forwards the old address. Home Assistant would treat the new address as a different app, without your settings and chats.

## Use it from a phone or another computer

Open Home Assistant as you always do and pick **Alfred** in the sidebar. Whatever reaches Home Assistant reaches the app too, such as Home Assistant Cloud when you're away. Only Home Assistant administrators can open it.

For an icon of its own on an Android phone, open the Home Assistant app and go to **Settings → Companion app → Manage shortcuts**. Create a pinned shortcut to the Dashboard path that you see in a browser's address bar when Alfred is open there. It starts with a slash and ends in `_automation_assistant`.

### Voice

The microphone button uses the browser's own speech recognition, or the local one if you turn it on below. Where the browser has none, as in Home Assistant's own apps, Alfred uses the speech-to-text engine of your voice assistant (**Settings → Voice assistants**). Home Assistant Cloud, called Home Assistant Link in newer versions, includes one. It gets your recording once you stop talking, or in parts if you talk for longer. **Your recording leaves your home if that engine is a cloud service**, such as Home Assistant Cloud's. To keep it at home, choose an engine there that runs on your own device, or turn on local speech recognition below.

The microphone needs HTTPS, which Home Assistant Cloud gives you. At home, Home Assistant's apps may use a local `http://` address instead. Each device has its own setting.

On Android:

1. In the Home Assistant app, open **Settings → Companion app** and pick your server.
2. Under **Home Assistant URL**, turn on **Use Home Assistant Cloud** (or **Link**).
3. Clear the **Internal connection URL**.

On a Mac, iPhone or iPad:

1. On a Mac, choose **Home Assistant → Preferences…** in the menu bar. On an iPhone or iPad, open **Settings → Companion app** in the Home Assistant app. Then pick your server.
2. Open **External URL**, turn on **Home Assistant Cloud** (or **Link**) and save.
3. Open **Internal URL**, clear the address and save. Do this after step 2, because the app refuses to remove its only address.
4. Quit the app and open it again.

The app then needs internet at home too. Until then, use the microphone key on the phone's keyboard, or the Mac's own dictation.

If the switch for Home Assistant Cloud is missing, turn on remote access in Home Assistant's Cloud settings first. If the microphone is blocked on a Mac, allow Home Assistant under **System Settings → Privacy & Security → Microphone**.

### On the power button

Hold the phone's power button and talk to Alfred, through Home Assistant's own voice assistant. This needs a small integration; see [the instructions](https://github.com/moiseyalaev/Alfred/blob/main/docs/assist.md).

## Move from another computer

This brings over version history and spending. Accounts, profiles and chats stay behind: here, Home Assistant decides who gets in, and everyone starts with a new profile.

1. Start the app here once, then stop it.
2. Stop the app on the other computer, so the files are complete.
3. Copy `sessions.db` and `versions.db` from its `data` folder into this app's folder on Home Assistant. The folder is in `app_configs` (`addon_configs` in some editors) and its name ends in `_automation_assistant`. In Studio Code Server, you can drag the files into it.
4. Start the app here. Its log says `Imported sessions.db` and `Imported versions.db`, and the copies are gone from the folder.

Databases that were here before are kept in the app's storage with `.before-import` added to their names.

## Commands without AI

Plain commands such as "turn off the desk lamp" are free and instant, because Home Assistant understands them by itself. That works for devices shared with Assist: open **Settings → Voice assistants → Expose** and add what is missing, such as locks and scripts. Locks and garage doors still ask you to confirm in Alfred, but sharing them also lets Home Assistant's own Assist open them, without asking.

## Configuration

- **Anthropic API key**: from the [Claude Console](https://platform.claude.com/settings/keys).
- **Model for building and debugging**: Claude Sonnet, which brings in Claude Opus for what it can't solve, or Claude Opus for everything at twice the price. You can also write "use Opus" in a message.
- **Simulated test runs**: off by default. Turning it on downloads about 700 MB in the background when the app starts, and again when an update of the app needs a newer engine. A device with 2 GB of memory can be too small for it, depending on what else runs there; Alfred then works without it, and its log says that the installation failed.
- **Local speech recognition**: off by default. Adds speech recognition that runs on this device and knows your room and device names. Pick **Local** under the message box to use it. It downloads about 1 GB, and uses about 2 GB of memory for up to 10 minutes after you last spoke, so turn it on only if the device has at least 4 GB. It has only been timed on a Mac, and will be slower on a small device.

## Security

| Way in | Who can use it | What stops everyone else |
|---|---|---|
| Sidebar | Home Assistant administrators | Home Assistant's login. The app gets the request only from the Supervisor's own address and refuses every other one, whatever its headers say. |
| Home Assistant's voice assistant, if you add the Alfred integration | Home Assistant administrators | The app connects out to Home Assistant, which says who is speaking. A spoken yes confirms nothing: whatever is more than an ordinary device waits for Confirm in the sidebar. A locked phone can still switch ordinary devices. A shared tablet that is signed in as an administrator counts as that administrator. |
| The app's own accounts | Nobody | Passwords are off here. The app takes your identity from the Supervisor and asks Home Assistant whether you are an administrator. |
| Home network, internet | Nobody | The app opens no port. |
| Other apps on the device | Nobody | They share an internal network with this app, but have a different address, so they are refused. |
| The part that talks to Home Assistant without asking you to confirm | Only the app itself | It listens inside the app's own container and needs a key. |
| The app's folder in `app_configs` | Apps you gave access to every app's folder, such as Studio Code Server | It is only used to bring in databases. The app doesn't keep anything there. |

The app can read and control everything in Home Assistant, because that is its job. It uses a token that Home Assistant gives it, so there is no long-lived token to create or leak. It has no access to Home Assistant's files or its secrets.

To find out why something is offline, the app can read the logs of Home Assistant, its apps, the Supervisor and the host. Home Assistant only allows that to apps with the **manager** role, which also covers installing apps and managing backups. Alfred contains no code for those: the one part that talks to the Supervisor can only read logs and list the installed apps. Still, if someone took over Alfred itself, the role would let them do more than before. Passwords, keys and addresses that can be recognized are removed from logs before they go to Anthropic.

Simulated test runs and local speech recognition, if you turn them on, install software from the Python package index, and the speech model from GitHub. It runs as a separate user that can't read the token, your API key or your chats.

To find ideas for automations, the app keeps 90 days of changes at home: lights, switches, doors, motion, and when each person was home or away. It doesn't store who switched something or where someone was, sends none of this anywhere, and shows it only to administrators. In the Workshop, under Ideas, you can stop it and delete what it kept. Earlier backups still hold a copy, and Home Assistant keeps its own history of the last 10 days.

If you add a [map of your home](https://github.com/moiseyalaev/Alfred/blob/main/docs/home-map.md), it is kept with your chats and shown only to administrators. When Alfred reads it to answer you, room names, sizes and the spots of devices go to Claude.

Backups of the app contain your API key, chats, version history and those changes, so keep Home Assistant's backup encryption on.

Device names and states are sent to Anthropic as part of each request.
