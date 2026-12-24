# Alfred on your phone's power button

Hold the power button, say what you want, and Alfred answers. This uses Home Assistant's own voice assistant, Assist, which its Android app can open that way. Assist turns your speech into text, Alfred answers, and Assist reads the answer aloud.

It works the same whether Alfred runs on Home Assistant, on a computer or in Docker.

## Set it up

### 1. Add Alfred to Home Assistant

This is a small integration, separate from the Alfred app. It only passes on what you say.

Your profile in Alfred shows which version you have. It has to be newer than 1.8.0. Open the **Terminal & SSH** app and run this, with your version instead of `x.y.z`:

```bash
VERSION=x.y.z
cd /homeassistant 2>/dev/null || cd /config
wget -qO- https://github.com/moiseyalaev/Alfred/archive/refs/tags/v$VERSION.tar.gz | tar xz --strip-components=1 Alfred-$VERSION/custom_components
```

This installs a release, not whatever is newest in the repository, because it runs inside Home Assistant. To update it later, run the same lines with the new version; the changelog says when that is needed.

Then restart Home Assistant, go to **Settings → Devices & services → Add integration**, and pick **Alfred**. The Alfred app connects by itself within a minute.

### 2. Let Alfred answer in Assist

1. Go to **Settings → Voice assistants** and add an assistant, or open the one you have.
2. Under **Conversation agent**, pick **Alfred**.
3. Leave **Prefer handling commands locally** off. Home Assistant would then carry out some commands itself, without Alfred's question before a garage door opens. Alfred already answers plain commands without a model.
4. Pick a speech-to-text and a text-to-speech engine. Home Assistant Cloud has both.
5. If you have several assistants, make this one the preferred one (⋮ → **Set as preferred**).

Devices that you share with Assist (**Expose**) are quicker and free to control, because Home Assistant can read plain commands about them. Alfred can use the others too.

If Alfred runs on a computer or in Docker, also link your account to your Home Assistant user, under People in Alfred. On Home Assistant he knows you already.

### 3. Put it on the power button

On the phone, open the Home Assistant app and go to **Settings → Companion app → Assist for Android → Set as default**, then choose Home Assistant as the default digital assistant. Some phones also need the power button itself set to open the digital assistant.

Only one app can have the button. To give it back to Alexa or Google, choose that app in the same place.

## What is different from the chat

- **Locks, garage doors, alarms and the like need Confirm on Alfred's home screen**, within two minutes. So do thermostats, heaters, plugs that must stay on, automations, and devices you marked as admin-only. A spoken "yes" is not enough, because Assist also opens on a locked phone. The question says that it was asked by voice, and when.
- For the same reason he doesn't tell where people are, what your automations do or anything about admin-only devices, even to an admin.
- Alfred doesn't build or debug automations here. That takes longer than a voice assistant can wait, so he asks you to do it in the app.
- Someone who picks up your locked phone can still switch lights and ask about the home, as with other voice assistants. If you don't want that, look in Android's settings for a way to turn off the assistant on the lock screen.
- Whoever uses a shared device counts as the person who is signed in there. On a tablet on the wall, sign in to Home Assistant with an account that isn't an administrator.
- He answers only where someone is signed in to Home Assistant, which a phone is and a voice speaker isn't.
- These conversations are not saved in Alfred. Home Assistant forgets them after 5 minutes too.

## If it doesn't work

- **"Alfred isn't connected"**: the Alfred app isn't running, or is older than this feature.
- **"I don't know you yet"**: link your account to your Home Assistant user, see step 2.
- If you run two copies of Alfred, the one on Home Assistant answers.
