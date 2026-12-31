# Changelog

## 1.12.7

- When you switch off a room's lights, the glow in the house and on the map goes off at once, together with the switch. It used to stay until every lamp had reported.

## 1.12.6

- Alfred now says so when a lock, cover, valve, thermostat, humidifier, media player, alarm, vacuum or lawn mower doesn't do what it was told. Before, he only noticed it for lights, switches, fans and sirens, and otherwise reported nothing wrong.
- Locks, doors and blinds show "Locking" or "Closing" until they report that they are done. Before, a lock could show "Locked" for a moment and then jump back. A garage door that is still closing counts as open.
- Media players and thermostats no longer jump back for a moment when they report late, and play and pause show at once.

## 1.12.5

- Alfred needs about half as much memory, and starts faster. Most of it went to a library for talking to Claude, which is now a small part of Alfred himself. While idle he also leaves more of his memory untouched, so that a device that is short of it has less to fetch back from its disk.
- Moving, renaming or hiding many devices no longer makes Alfred read the whole home again after each one, which cost him and Home Assistant memory every time.
- If a part of Alfred is ended for lack of memory again and again, he keeps trying to start it, with a growing wait of up to a minute. Before, all of him stopped after the second time.

## 1.12.4

- The message box grows with what you write, up to a quarter of the window, also in Home Assistant's Mac app and older versions of Safari. When you are at the end of the conversation, the latest message stays in view.
- In Home Assistant's Mac app, the arrow keys with Shift, Option, Control+Option and Command move and select in text boxes as in other Mac apps, and Option or Command with Backspace deletes a word or the line.
- In Chrome and Safari on a Mac, Control+Option with an arrow moves by words like Option alone, and Control+C copies, besides Command+C.
- The copy buttons work in Home Assistant's Mac app from version 2026.9.1, also over plain http, and so does Control+C. Older versions of that app drop everything copied out of Alfred, so the button now asks you to update the app instead of saying "Copied".
- The 3D map shows the weather and time of day outside, with a garden and trees around your home. The garden is only decoration. The colored specks on the ground should be gone in Safari and Home Assistant's Mac app.
- In the drawn house, Outdoors is now on the left with a garden and trees. The front porch stays on the right.

## 1.12.3

- A light you switch on the home screen no longer jumps back for a moment. A room of Hue lights tells Home Assistant that it is off more than a second after its lamps are, and Alfred took that for a failure. He now waits up to 5 seconds before he says that a light didn't follow, in the chat too.
- When Alfred is interrupted while he switches something, the home screen no longer goes back to the old state. It says that Alfred can't be reached, and shows what the device really did once he is back.

## 1.12.2

- Every message and error in the chat has a button that copies it, also over plain http.
- In Home Assistant's Mac app, a double click selects a word, a third click the paragraph, and Command+C copies the selected text, also where the app itself doesn't do it. Selected text is easier to see everywhere.
- Writing to Alfred works like any other text box when the message starts with `/`. Double click selects a word instead of erasing the message, and Shift, Option and Command with the up and down arrows select text instead of moving through the list. Escape closes the list and keeps what you wrote.
- Option+Enter starts a new line, like Shift+Enter, and Enter no longer sends while it only finishes a character, such as in Japanese.
- In a draft's YAML, undo also takes back Tab, Tab moves all selected lines instead of replacing them, and Shift+Tab moves them back.
- When Alfred finishes answering, he no longer takes you out of a draft you are writing in.
- The conversation stays where you left it when you look at another tab of Alfred or another part of Home Assistant: at the same line, or at the end with any new replies. A message you haven't sent and edits to a draft are kept too.
- When the microphone needs HTTPS or is blocked, Alfred now gives the right steps in Home Assistant's Mac, iPhone and iPad apps. Before, he gave the Android app's steps in all of them.

## 1.12.1

- Alfred's daily look for ideas now runs apart from the rest of him and needs less memory. Before, it needed more with every week of history, and could slow Alfred down or get him ended on a small device. If there isn't enough memory for it, the look is skipped until the next day, and Alfred goes on.
- Alfred waits longer for a busy Home Assistant before he gives up on reading or saving an automation, reading the history, or switching something slow. When it still takes too long, he says so instead of showing an empty error.
- If one part of Alfred ends unexpectedly, only that part starts again. Before, all of him stopped, and stayed off unless **Watchdog** was on.
- When Claude is overloaded, Alfred tries more often by himself, and otherwise says that the problem is Claude's or the connection's, not your home's.

## 1.12.0

- The home screen can show an optional 3D map of your real home, with each device where it is. Turn it, zoom in, and tap a room to see and switch what is in it. Alfred can read the map when it matters where something is, and points out devices that are in the wrong room in Home Assistant. To turn it on, open **Map** on the home screen, paste your map and press **Use this map**; `docs/home-map.md` in the repository says how to make one. Only administrators see it, and without a map nothing changes.
- Alfred no longer keeps restarting on a device with little memory while it installs **Simulated test runs** or **Local speech recognition**. When memory runs out, the installation or the simulation stops, and Alfred and the rest of Home Assistant go on.

## 1.11.0

- Each suggested fix opens to show exactly what it changes, or the whole new automation, before you pick it. Opening it is free.
- Alfred now writes only the lines a fix changes, and the app puts them into your complete automation. Everything else in it stays as it was. You still review and confirm a complete automation, and can go back to an older version.
- Debugging costs a little less, more so with long automations: Alfred no longer writes them out in full for every fix, and doesn't pay again for long lookups from his earlier answers.
- On the home screen, suggested fixes are no longer cut off on the right.

## 1.10.3

- One message can cost at most $1, over everything Alfred does to answer it, also when the page is closed. He stops before going over, says what he had already changed, and continues if you say "go on". Administrators can choose another limit, or none, on the spending screen. It goes by Alfred's own estimate of the prices, so a reply can end a few cents over.

## 1.10.2

- Alfred tells you what he is doing while he builds or looks into a problem: a short update when he starts, finds something or changes his plan, written as it comes. Before, you waited for the whole answer. The updates stay in the chat, and make building and debugging cost slightly more.
- After you open one of several suggested fixes and press Confirm, Alfred saves that one instead of asking which you meant.

## 1.10.1

- Alfred keeps working when you open another part of Home Assistant. When you come back you see what he has done so far, or the finished answer with its draft or suggested fixes, and Stop still works. A reply you leave now runs, and costs, until it is done. To end it early, press Stop, send another message or clear the chat.
- If your phone or computer loses the connection for a moment, the page picks up the reply again by itself.
- Alfred no longer asks for a username and password inside Home Assistant after your computer or phone was asleep. No password could work there. He now waits a few seconds for Home Assistant to renew its own sign-in, and keeps what you were writing.

## 1.10.0

- Alfred can organize your devices. Ask him to move, rename, hide or show one, to add, rename or remove a room, or to put rooms on a floor. He changes Home Assistant only, not the rooms in a maker's own app such as Hue. Only administrators can do this, and removing a room waits for your yes.
- He uses the names you gave your devices, and finds them by maker or model too.
- Suggested fixes are options to pick from, with a tap, a number key or the arrow keys. A fix done by hand can be picked too, and Alfred takes you through it. "Something else…" lets you write what you want instead, and when two fixes work well together, he can offer both at once.
- When Alfred builds or repairs, he can try templates on your home's current states. Drafts of automations and scripts are checked with Home Assistant before you see them.
- He can read Home Assistant's action history, to tell an automation that never asked from a device that didn't listen. This needs Home Assistant 2026.11 or later.
- Coming back from another part of Home Assistant opens the page of Alfred you were on, instead of Home.
- You can scroll up while Alfred is thinking or answering, and long replies stay in view if you don't.
- A 3D printer no longer distorts a room's temperature on Home.

## 1.9.0

- Home has a new list, "For now", in place of the lamp scenes. It shows at most three things with one button each: first what looks off, such as a light left on much longer than usual or a door still open at night, then what you usually do around this time. It never offers to open or unlock a door. It costs nothing, only administrators see it, and your usual actions need Ideas to be on. Scenes made in Home Assistant or with Alfred stay on Home; the Hue app's still work from the chat.
- Ideas has a second list, "Improve existing": automations whose changes keep being undone or finished by hand, that turn lights off too soon, that rely on sensors that miss people or only on phones, or that haven't run for a month. "Suggest a change" asks Claude for a fix, which costs as much as asking in the chat.
- "More ideas" opens and closes and has pages. Ideas that Alfred is less certain about come last.
- Blinds that already follow a sunrise, sunset or clock schedule are no longer suggested, and blinds that report opening and closing at once are read correctly. Ideas you haven't judged yet are found again right after the update.

## 1.8.2

- Ideas shows a much shorter list, with the best five first. What something else probably does already, such as the Hue app, is set aside, and blinds that move together count as one press. Ideas you haven't judged yet are found again.
- The microphone works inside Home Assistant's phone app. Tap it, speak, tap stop, and edit the words before you send them. Alfred uses the speech-to-text of your Home Assistant voice assistant there, so with Home Assistant Cloud the recording goes to their service. It needs HTTPS; if the app uses a local http:// address, Alfred now says which settings to change.

## 1.8.1

- Ideas now works in homes with a long history. In 1.8.0 the first look asked Home Assistant for too much at once and kept nothing. Alfred now reads one day at a time and leaves out devices that change all the time.
- "Forget everything" works at once, also while Alfred is looking.
- Alfred can answer in Home Assistant's voice assistant, so holding the power button on an Android phone can open him. It needs a short setup, described in [the instructions](https://github.com/moiseyalaev/Alfred/blob/main/docs/assist.md). On a locked phone he switches ordinary devices; anything riskier waits for Confirm on Alfred's home screen.
- Alfred can tell you when spending climbs: each time another $5 is spent on Claude in a billing cycle, you get a notification on your phone or in Home Assistant. Change the amount, choose the phone, send a test or turn it off on the spending screen. The alert itself costs nothing.

## 1.8.0

- The Workshop has a new tab, Ideas. Once a day, Alfred looks for what you keep doing by hand and notes which automations could do it, then counts how often each idea would have been right. It is an experiment: he doesn't build or change anything, and it costs nothing.
- He also notes automations that people keep undoing, motion sensors that miss people, and times when every phone was away but someone was still home.
- For this, Alfred keeps 90 days of what was switched, doors, motion, and when each person was home or away. Only administrators can see it, and it isn't sent anywhere. Under Ideas you can stop it and delete what was kept. See "Security" in the documentation.

## 1.7.0

- Plain commands such as "turn off the desk lamp" no longer cost anything. Home Assistant understands them by itself, for devices shared with Assist. Locks and garage doors still ask you to confirm.
- Building and fixing costs less. Claude Sonnet does it now, and brings in Claude Opus when it gets stuck or when you write something like "use Opus". If Opus is saved under **Configuration**, it stays until you change it there.
- Claude reads a shorter list of your home, which makes requests cheaper. Hidden devices and device settings are left out until they are needed.
- While Alfred answers, the Send button is a Stop button. He then tells you what had already run.
- Alfred checks the fixes he suggests with Home Assistant before he shows them. When an automation has a mistake in it, the plain correction comes first.
- The Workshop, the chat and "What just happened" are faster. An edit made by hand in a YAML file shows up once Home Assistant has reloaded it.

## 1.6.0

- The home screen is made for phones. The house has at most three stories and fills the screen, and a tap on a room opens its devices below it. One tap shows what is on, your locks and doors, the climate, your scenes and what just happened.
- Rooms look like what they are called: bedrooms, a laundry, a gym, a workshop, a server closet and many more.
- The house shows what is really on. Each lamp shines in its own color, and TVs, fans and washers run when they do.
- It shows the weather outside, with the temperature: rain, snow, fog, wind, clouds and thunderstorms.
- Alfred's face at the top left is now the menu, with your profile, spending and version history. On a phone there is no bar at the top any more.
- After an update, Alfred no longer keeps showing his old screens. A page that was open during the update offers to reload.

## 1.5.0

- Alfred opens on your home, drawn as a house. Rooms light up with their lamps, and a tap on one gives you its devices. Locks and garage doors still ask you to confirm. The chat is its own tab.
- "What just happened" lists the changes of the last 24 hours and what caused each one.
- The new Workshop shows every automation as When, Only if and Then in plain words, with its last runs. One that can't work is marked where it is broken, and "Find a fix" asks Alfred.
- The Workshop also lists your connections, with buttons to reconnect, sign in again or set up what Home Assistant found.
- Someone who isn't an admin can no longer find out whether a hidden device exists.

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
