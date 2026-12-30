# Changelog

<!-- support:start – made by tools/build_support.py from docs/support.yaml -->
### Support HouseMind

Thank you to everyone who already supports HouseMind. HouseMind is free for everyone, without paid features. Support pays for the time to build it and to test it in real houses, and keeps it independent.

[![GitHub Sponsors](https://img.shields.io/badge/-GitHub%20Sponsors-informational)](https://github.com/sponsors/mvdwilden) [![Buy Me a Coffee](https://img.shields.io/badge/-Buy%20Me%20a%20Coffee-informational)](https://buymeacoffee.com/mvdwilden)

![Sponsors](https://img.shields.io/github/sponsors/mvdwilden) ![Stars](https://img.shields.io/github/stars/mvdwilden/housemind)

Do you like it? A star on GitHub helps others find it. https://github.com/mvdwilden/housemind

<!-- support:end -->

## 0.7.5 – 30-12-2026

Help and the settings are now in the menu on the left and open as a page. And in the iPhone app you see who rings the doorbell.

- Help, the Tour, Test the house, House settings and My preferences are now at the foot of the menu on the left. On a phone they stay small buttons at the top right.
- They open as a page, with the menu beside it. No window lies over your screen any more.
- When someone rings while you have the iPhone app open, you see the picture of the doorbell at once.
- Ask in the app ‘show me the driveway’ or ‘who is at the door?’, and the picture opens. Also during a call.
- When everyone is away, every ring gives you a notification of its own, with a sound and with the picture. That also holds without the iPhone app.
- Test the house has a drawn phone. It shows the message that would come in that situation, with the buttons and who it is for.
- With ‘Send to my phone’ you really get that message, only you and as a test. The buttons then do nothing.

## 0.7.3 – 29-12-2026

You can now call Vesta too, in the iPhone app of HouseMind. The app itself is still being tested.

- Tap the telephone above the conversation and talk freely with her. That works when your Vesta has a voice from Google and talking freely is on.
- What you both say is in the conversation too, with the buttons under it. You may tap or answer.
- If the connection falls away for a moment, the call goes on by itself. If you say nothing for half a minute, she hangs up.
- In an emergency the call stops at once and your phone reads the warning aloud.
- Do you talk freely with Vesta on a screen or the wall tablet? A ‘yes’ now only counts once you could hear or read her question. If you say it too soon, she asks again.
- Apart from that, nothing changes for you without the iPhone app.

## 0.7.1 – 29-12-2026

Notifications can now also come to HouseMind's own iPhone app while it is closed. The app itself is still being tested.

- A notification comes to your phone with the buttons under it. A button only works once you unlock the phone.
- In an emergency the notification always comes with sound, and again until it is accepted. An emergency always comes through the Home Assistant app too.
- When a question is answered or it is over, the notification goes off your phone too.
- The notification goes through Apple with its text locked. Only your own phone can read it.
- If it does not work through Apple, the message simply comes through the Home Assistant app. Without the iPhone app, nothing changes for you.

## 0.7.0 – 28-12-2026

HouseMind is ready for an iPhone app of its own, in which you talk with your home as in a chat app. The app itself is still being tested.

- In the app you ask a question, type a command or speak a message. Vesta answers there, and you see it in the Logbook too.
- What HouseMind tells and asks comes in the same conversation, with the same buttons. A question someone else answers is over there too.
- Cameras outside you can look at in the app. Cameras inside only when nobody is home or the alarm goes off, and only as an administrator.
- You sign in to your own Home Assistant. Without the app nothing changes for you.

## 0.6.15 – 28-12-2026

HouseMind no longer reports a leak when the water was from before you left, and an open door inside the house no longer counts.

- Water only counts as a leak from the moment the house is empty or asleep. When a tap really keeps running, you still hear so after half an hour.
- The notification about water that keeps running stays until it stops. It used to go away when the house woke up.
- An open door of the toilet, a bedroom or another room inside no longer gives a notification when everyone is away, with rain or before bed. A window or outside door does.
- The alarm that goes on by itself at night no longer waits for such a door inside either.

## 0.6.14 – 28-12-2026

When you talk longer with Vesta, only the conversation scrolls; Vesta, the house, her answer and the buttons stay in place.

- The newest message is always in sight. Scroll up to read back.
- What you just asked now shows at once, also while Vesta is still thinking.
- On a phone everything fits in the window: the choices are in one row that you swipe sideways.
- Ask ‘who am I’ with AI, and Vesta calls you by your name. Your name itself does not go to the AI.

## 0.6.13 – 28-12-2026

Below Vesta it now says better how many people are home, also when you sleep or sit together.

- HouseMind counts the rooms where someone is at the same moment, also the hall and the garage when there is a presence sensor. Outside never counts.
- As long as no outside door opens, the number stays. At night it used to fall back to 1, because a sensor often does not see who lies still.
- When a sensor itself says how many people it sees, HouseMind uses that number.
- The screen and Vesta now say the same number, also with AI.

## 0.6.12 – 28-12-2026

HouseMind solves over thirty small annoyances: light that went off too soon, curtains that stayed closed, heating that went down because of an inside door, and Vesta misunderstanding you.

- Light: are you sitting still in an open kitchen, or can the lamp that dims not be reached? You are no longer left in the dark. And whoever goes to the toilet very early no longer wakes the whole house.
- Curtains: those in the study open again in the morning. If you set a curtain halfway with its own button, HouseMind leaves it alone.
- Heating: an open door between two rooms no longer turns the heating down. If HouseMind does not know where a door leads, it asks once.
- Energy: ‘saved’ only shows an amount when it is certain enough. Otherwise HouseMind says that it does not know yet.
- Vesta: ‘pause the TV’ is now about the TV, and ‘turn the heating off’ works, after your yes. When you ask ‘What is broken?’, she names what really is broken.
- Does Vesta speak with a voice from the cloud, such as Home Assistant's own? Names of people and appointments no longer go along. HouseMind asks an administrator once whether they may.
- Did you replace a lamp or a sensor? Give the new one the same room and name in Home Assistant. HouseMind then asks once whether it is the replacement, and takes over the settings after your yes.
- The file with your settings now also holds the levels, waits and temperatures. If it is damaged, nothing changes.
- If the connection drops just as you tap something, the screen says so after a few seconds and connects again by itself. Such a tap used to vanish without a word.

## 0.6.11 – 28-12-2026

Vesta simply says again what someone or something is called, instead of ‘someone’.

- With the voice from Google Gemini, Vesta said ‘someone’ very often, also in the middle of a sentence. A surname with a small word in it, such as ‘van’ or ‘de’, was the cause. That is fixed.
- Do you want to hear first names too? Then those have to go to Google. HouseMind asks an administrator once whether that is all right. Surnames never go along. Without a yes, names stay at home.
- What the AI writes for Vesta gets the real names back at home: ‘the bedroom of Anna’ instead of ‘bedroom 1’, also for devices the AI may not know.
- Everyday words such as day, sun and home no longer go to the AI as a secret. That is why Vesta understands your questions better.
- With AI, the morning briefing sounds like ordinary language again. The AI kept refusing that sentence.

## 0.6.10 – 28-12-2026

HouseMind no longer says that a machine is running when its power meter stands still, and tells empty from nearly empty.

- Is your washing machine on a plug that measures power, but does that keep giving the same number? It said ‘running’ then, sometimes for days. Now it says ‘its power meter stands still’, so you know the plug needs a look.
- When such a plug starts measuring again, you get no wrong message that the machine is ready. HouseMind still hears a real program.
- If your dishwasher reports that the salt or the rinse aid has really run out, HouseMind now says so too. Before, it always said ‘nearly empty’.

## 0.6.9 – 27-12-2026

Your oven, dishwasher and washing machine now speak up: ready, salt nearly empty or needs help. And Vesta knows them.

- With Household on you get a message at once when an appliance is ready, has preheated, is nearly out of something or needs help. In your quiet hours it waits.
- ‘Ready for autonomy?’ has a new tile Household: each appliance, what it does now and which messages you get. Can it tell more than Home Assistant passes on now? Switch that on there with one tap.
- Ask Vesta ‘Do I have a dishwasher?’, ‘Is the oven on?’ or ‘Is the laundry done?’ Before, she sometimes said that you did not have something that was there. That is repaired, with and without AI.
- In a room an appliance is now one line, such as ‘running, ready at 22:15’. And Household is simply On or Off in the settings.

## 0.6.8 – 27-12-2026

HouseMind takes better care at a leak, with a smoke detector and with an emergency message. The levels of a lamp always go first, and you can now talk freely with Vesta.

- An emergency message now lies on top of every window you have open, also Vesta's. Until now you only saw it when you closed the window.
- Is a valve called ‘Main valve’, but does Home Assistant not say what it is? It now closes at a leak all the same. If the main tap is behind a switch, HouseMind first asks whether the water is shut when it is off.
- Does something look like a smoke detector, but does Home Assistant not know? HouseMind now asks every administrator, on every level, before all other questions. Until you say yes, that detector does not count.
- The almost empty battery of a smoke, carbon monoxide, gas or leak detector no longer waits behind other notices. You get it at once, by day, as an important message.
- The call button on your phone now knows more than 80 countries and territories, with the fire brigade at a fire and the police at a break-in. If HouseMind is not sure of the number, there is no button.
- HouseMind no longer switches off a switch that is only called ‘Alarm’, and no longer switches on ‘Cooking island’, not even when you ask. First an administrator says in Brain › What I know what it is. Did you choose ‘the power switch of a cooking appliance’ for a switch? Then nobody switches it on through HouseMind any more. Switching it off still works.
- If you chose 2 minutes at Levels, it is 2 minutes, also if HouseMind learned 6 minutes for that room. ‘Ready for autonomy?’ now says the same time, and per lamp when they differ.
- A lamp goes on at the level you set. If you make it brighter or softer yourself, that counts for that moment. Before, HouseMind started there by itself after three times; it no longer does.
- The lamp at the front door or on the driveway also keeps to its own minutes when you come home. With the levels off, HouseMind chooses by itself, as it learned.
- This works when Vesta has a voice from Google Gemini, on a screen with a microphone and on the wall tablet, where she speaks aloud. Tap her once and just talk.
- First HouseMind asks an administrator for a separate yes, because in such a conversation your voice goes to Google too. Without a yes, talking stays as it was.
- The conversation stops by itself when you say nothing for a moment. You can also say ‘that's it’, type, or tap ‘Stop the conversation’.
- HouseMind understands and decides, as always. Google only passes on your words and says the answer. If HouseMind is not sure what you said, it does nothing and Vesta asks again.
- Everyone can switch it off for themselves in My preferences › Talk freely. A question costs about half a cent and counts in the monthly amount for the voice.
- Also repaired: when a question of Vesta was still open and you gave a big command, such as ‘switch off the lights everywhere’, your ‘yes’ did not work. Now that command has its own Yes and No, also through a voice device.

## 0.6.5 – 27-12-2026

Vesta only does what you name, and only says that something is on when it really is.

- If you said ‘turn on the bed lamps’, the bed heating could get a command too. That no longer happens, nor the other way round. It goes for lamps, heating, ventilation, music and window coverings.
- Does a lamp or plug not react? Then Vesta says that she is still waiting, and no longer that it worked.
- You can now always call a plug with ‘heating’ in its name just that. She did not always understand it before.

## 0.6.4 – 27-12-2026

Do you give Vesta another name? Then your voice devices stay with her.

- Until now a voice device went back to Home Assistant's default assistant after a new name, without you seeing it. You could then no longer reach HouseMind there with your voice.
- A voice device with another assistant does not change. The wake word stays as it is too; you choose that at the device itself.
- Does another assistant in Home Assistant already have that name? Then Vesta's is called ‘Name (HouseMind)’ there, so your device never ends up with the wrong one.
- Did you give her another name before? Then look once at Settings › Devices & services, at your voice device, and choose her there as the assistant.

## 0.6.3 – 27-12-2026

Vesta has a new window: you see the room it is about, with more buttons. And she now really listens after her question.

- Vesta is on the left, and on the right is the room as it is now, with her question and the buttons below it. After your answer you see there what changes. On a phone everything is below each other.
- There are two more answers: ‘In an hour’ asks it again later, and ‘Dim’ or ‘Half shut’ is something in between, if the device can do it.
- Did HouseMind do something after your yes? Then ‘Undo’ is right under her answer.
- If Vesta asks something out loud, she listens as soon as she has finished speaking. The microphone sometimes opened too early, and she listened to herself. After an ordinary answer she does not listen, as before.
- The ‘Listen’ button with the voices from Google makes sound again.
- On a wall tablet her window stutters less: the blur behind it is gone, and her voice only begins when enough of the sound is ready.

## 0.6.2 – 26-12-2026

HouseMind keeps your home cool: curtains shut against the sun, and an awning that always goes in at wind and rain.

- Is a room too warm, is the sun on it and is nobody there? Then the curtains or shutters there close. When someone comes in or the sun is gone, they open again.
- Are window coverings on Autonomous with you? Then HouseMind does this itself at once. If you do not want that, switch it off in Brain › Ready for autonomy?, at ‘closing the curtains against the heat’.
- Do you have an awning? Then HouseMind asks once which way is rolled up. Take a look outside and choose That's right or Not right. Until then it leaves the awning alone.
- After that the awning goes out when it is too warm inside and the sun shines. In strong wind, rain, snow or a thunderstorm it always goes in, also when you let it out.
- If HouseMind does not know how hard the wind blows, an awning never goes out by itself. A weather report or a wind sensor in Home Assistant is enough.
- If an awning does not come in when the weather is bad, whoever is home gets a message. You can also tell Vesta: ‘bring in the awning’.

## 0.6.1 – 26-12-2026

Vesta can now speak with a more natural voice, with a voice from Google Gemini. It is your choice.

- Fill in your own key from Google at House settings › Vesta and choose Save. Then HouseMind shows what goes to Google, and asks for your yes once. Without a yes nothing goes there.
- The voice sounds everywhere Vesta speaks aloud. You choose from the voices in the language of the house and can hear them first.
- Her words stay HouseMind's. Google only pronounces the sentence, and never gets a person's name.
- No internet, the amount for the month used up, or does it take too long? Then Vesta speaks with her ordinary voice. She never falls silent.
- Warnings for smoke, gas, water or a break-in are ready in the house and never wait for the internet.
- If you do nothing, nothing changes. If you want the new voice, HouseMind asks you once to restart Home Assistant.
- HouseMind now always does one thing at a time in its memory. When it was very busy, ‘Forget me’, for example, could sometimes fail.

## 0.5.1 – 26-12-2026

Vesta does exactly what you ask, and HouseMind no longer turns off an automation that does something of its own.

- A question to Vesta, or a sentence with “not”, no longer starts anything. “What are we cooking?” sometimes put the kitchen light on.
- If you name a room or a lamp, Vesta does only that one. “Everything off in the kitchen” is only the kitchen. If she does not follow part of your sentence, she asks first.
- If an automation has something of its own, such as a fixed time, a colour or “not during a film”, HouseMind no longer turns it off by itself. It asks once whether it may, and says what stops then.
- An automation that only turns everything off, at eleven or when you leave, no longer keeps the light in the house from working.
- If an earlier version already turned off such an automation, that stays so. HouseMind says once how to get it back.
- An automation for smoke or gas, or one that works a lock or the alarm, always stays on. HouseMind no longer asks about it either.
- A button or switch on the wall that works through a relay or another module keeps working. If HouseMind is not sure that it is a button, it asks once.
- Do you have a pet, and does someone without a phone in Home Assistant live there? Then the light now simply goes on for whoever is home alone. It can also go on for the dog for four hours after everyone has left.
- After a restart or an update HouseMind still knows who is out, and whether you chose Away yourself. The cat gets no light then. And a neighbour who feeds the cat does not end vacation mode. When you come back yourselves it does end, also without a phone in Home Assistant.
- After the update there is nothing to set up again.

## 0.5.0 – 25-12-2026

A big round of upkeep: faster and surer in an emergency, more honest about what worked, and better in homes that are different from most.

- With smoke, gas or water the message leaves at once, even when a device in the house does not answer. HouseMind then checks whether everything did what it should.
- A garage door, gate or lock never opens by itself, also not when it shows as a lamp or a switch in Home Assistant. An oven or hob never goes on by itself. If HouseMind is not sure whether something is a lamp or a door, it asks once.
- One lamp that does not answer no longer holds up the light in the rest of the house.
- When the burglar alarm goes off, the lamps stay on until the alarm is off. And the alarm does not go on by itself if HouseMind cannot see whether a resident is home.
- Only an administrator makes a house rule for a whole room, now also when you ask for it through Home Assistant.
- If something breaks in one part, the rest keeps working. The administrator sees what is missing.
- If you turn a thermostat yourself, also on the wall, it stays your way until the next part of the day, or until the house mode changes.
- If you give a device another code in Home Assistant, everything HouseMind knows about it moves along.
- If HouseMind does not know a button, the automation that belongs to it stays on. HouseMind asks first.
- If Vesta cannot follow a word, such as “not” or “later”, she does nothing and says which word it was. She does understand “two degrees warmer” now. Ask for two things in one sentence without AI, and she asks you to say them one by one.
- HouseMind now also works well in a home without linked phones, with a pet, with night shifts or with lamps behind switches.
- Energy: the peak limit now really counts, tomorrow's prices are found with more integrations, and the heat pump can also cool a little beforehand.
- The name of a person, or a name you gave something yourselves, never goes to AI.
- House settings and My preferences have one Save button. “Saved.” only shows when it is really so.
- In the Logbook you can also see what someone else did, with a switch, an app or an automation. The manual is now on the website too.
- After the update you do not need to set anything up again.

## 0.4.58 – 24-12-2026

A bright day's rhythm no longer puts your lamps on Full: by day they simply get your Bright.

- A lamp with Levels goes to Bright by day, Normal in the evening and Dimmed at night. How bright the old day's rhythm was no longer matters.
- If the old day's rhythm went up to 100%, such a lamp jumped to Full by day. That is over.
- If you choose another level yourselves three times, that still goes first.
- After the update you do not need to set anything up again.

## 0.4.57 – 24-12-2026

Your Levels now also go before what HouseMind learned earlier: a lamp goes on at the level that belongs to the part of the day.

- A lamp with Levels goes on at Bright by day, Normal in the evening and Dimmed at night. It could get stuck on the level it happened to be on.
- HouseMind only learns another level when someone changes a lamp that is on and leaves it that way for a minute. After three times it starts there.
- If an automation turns on one lamp of a group, that no longer counts as your choice for the whole group.
- If you change the Levels of a lamp, those count again at once.
- After the update you do not need to set anything up again.

## 0.4.56 – 24-12-2026

What you set at Levels now always goes first: how bright a lamp is, and that the light goes on again when you were away for a moment.

- If HouseMind turned the light off while you were away for a moment, it goes on again as soon as you are back. It used to stay dark if you were back within two minutes.
- A lamp with Levels gets at least Bright by day, at least Normal in the evening and Dimmed at night. The old day's rhythm could keep it on Dimmed all day.
- If you often set a lamp differently yourselves, HouseMind learns that, as always.
- The Logbook says nothing any more about a lamp on Always on or Always off. At the lamp itself you read why it stays on or off.
- After the update you do not need to set anything up again.

## 0.4.55 – 24-12-2026

HouseMind now also understands switches that switch the lamp over, and automations that flip such a switch.

- At a switch of your own it now says what a press does, at Brain › Devices: on is on and off is off, or every press switches the lamp over.
- If an automation flips your switch, such as when a toilet door opens, HouseMind knows which lamps go on and off because of it.
- If the light there is on Autonomous, HouseMind now does that itself, with your Levels. The automation goes off. The switch stays yours.
- Every press on the switch works, also when HouseMind switched the light on or off in the meantime.
- If you let the light burn for a number of minutes at most, HouseMind keeps to that, also when the door stays open.
- After the update you do not need to set anything up again.

## 0.4.54 – 23-12-2026

If the light is set to go off at once, the lamp behind a switch now does so too, also after a shower.

- A lamp behind a switch or plug now has a Levels window too, at Brain › Devices.
- If you set nothing, that lamp goes off with the other lamps in the same place, when those all have a time of their own. Its row then says ‘like the other lamps here’.
- If you come back shortly after, all the lamps go on again. Before, the others stayed off because that one lamp was still on.
- If a presence sensor in the bathroom sees you in the shower too, HouseMind learns that. From then on the light goes off as soon as you have left.
- If the sensor loses you behind the shower curtain, the light stays on, as before.
- After the update you do not need to set anything up again.

## 0.4.53 – 18-12-2026

A switch you use to work another lamp is no longer shown as a lamp.

- If you flip a switch and an automation then works another lamp, HouseMind now knows that the switch itself gives no light.
- On the card, in the line of the room and in the drawing it no longer counts. You only see the lamp that is really on.
- In Devices and in the window of the room it is called ‘your own switch’. HouseMind never flips it itself and no longer asks about it.
- If you tell Vesta to turn the lamps off, she leaves that switch alone.
- Is there a lamp on the switch itself as well? Then at Brain › What I know choose ‘Something else…’ and ‘a lamp’.
- After the update you do not need to set anything up again.

## 0.4.52 – 18-12-2026

When a lamp behind a switch is on in a room, that room now also says ‘light on’.

- A lamp that cannot dim, such as a switch, says ‘on’ on the card instead of ‘100%’.
- The line below the room then says ‘light on’, also when you tap the room in the network. For a switch it did not say so yet.
- In the drawing of the room the light is on as well.
- A lamp that dims still shows how bright it is, also at 100%.
- After the update you do not need to set anything up again.

## 0.4.51 – 18-12-2026

A lamp that cannot dim, such as a switch, now says ‘on’ instead of 100%.

- On the cards in Home such a lamp says ‘on’ instead of ‘100%’.
- Tap a room in the network and it says ‘light on’ instead of ‘light 100%’.
- If a lamp that dims is on as well, you see there how bright that one is.
- A lamp that dims still shows how bright it is, also at 100%.
- After the update you do not need to set anything up again.

## 0.4.50 – 18-12-2026

The light no longer comes on in the morning while everyone sleeps, the dog in the hall no longer gets light by day either, and a closet lamp on Always on no longer keeps a room dark.

- Light to wake up slowly now only comes for an alarm on your phone. Without an alarm no light comes on, not at your usual time to get up either.
- If the sensor in the hall saw only the pet at night, that stays the pet when the house wakes up, until the sensor sees nobody or a person is in the hall.
- A lamp on Always on no longer counts as light someone chose. Come into the dark and the other lamps go on as usual.
- With more than one weather source, the morning briefing tells the weather of a source that agrees with itself. Heavy rain with 0 mm of rain does not count.
- After the update you do not need to set anything up again.

## 0.4.49 – 16-12-2026

The house goes to sleep at night again, and a pet in the hall no longer gets light when you go to bed.

- A toilet door that closed behind someone who had already left made HouseMind think someone sat on the toilet all night. Then the house did not go to sleep. Now: closed and dark is nobody.
- A lamp on Always on in a bedroom no longer counts as someone who is awake.
- In a hall with a pet, no light goes on for the animal in the evening any more: at once with a camera that tells a person from an animal, otherwise as soon as nobody is in the living room. A person still gets light.
- The pet no longer keeps the house awake either.
- After the update you don't need to set anything again.

## 0.4.48 – 16-12-2026

You switch the levels on or off per lamp, and the minutes until off now always go first, also when someone turned the lamp on by hand.

- At the top of the Levels window is one switch. On: what you set goes before what HouseMind learned. Off: HouseMind chooses by itself, as it learned. What you set is kept.
- If someone turned a lamp on by hand in an empty room, it sometimes stayed on for half an hour. Now it goes off after the minutes you chose for the lamp.
- The window is simpler: Today with this lamp, Show all four and Let HouseMind learn it are gone. At the bottom are only Back to start values and Save.
- After Save, Saved shows briefly at the top right, as everywhere.
- After the update you don't need to set anything again: lamps you already set are on.

## 0.4.47 – 14-12-2026

While the house sleeps, a lamp or switch that cannot dim no longer gives full light when a lamp in the room goes on dimmed.

- When you came into a room at night, the lamp that dims went on at Dimmed. A switch or lamp that only goes on and off went on with it, at full light.
- Now it stays off as long as a lamp in the room goes on dimmed.
- If there is no lamp that dims, or it is on Always off, it does go on. So you never stand in the dark.
- After the update you don't need to set anything again.

## 0.4.46 – 14-12-2026

When HouseMind puts a lamp back on because it is on Always on, the lamp now says Always on too.

- In Brain › Devices you see what happened to a lamp today. When HouseMind put the lamp back on because it is on Always on, an unreadable word stood there. Now it says Always on.
- Wherever else HouseMind names a rule, this rule is now called Always on too.
- This holds in Dutch, English, German and French.
- After the update you do not need to set anything up again.

## 0.4.45 – 11-12-2026

HouseMind now only ever closes a garage door, gate or door with a plain close, everywhere.

- HouseMind never sets a garage door, gate or door to a position, not even 0. A door whose position runs the other way round would open then.
- In your home this was already so once HouseMind had found its doors. Now it holds straight away and everywhere.
- The checks before every new version now always test this, not only now and then.
- After the update you do not need to set anything up again.

## 0.4.44 – 11-12-2026

After an update the Check-up now shows more: also after an integration, an app or firmware, and beforehand what touches your home.

- After an update of an integration, an app or the firmware of a device, HouseMind looks at what no longer works, just as after an update of Home Assistant. Two updates shortly after each other count as one.
- Automations and scripts that gave an error since the update are there too, with Open in Home Assistant to what went wrong.
- After the last look one line in the Logbook says how it went. Below it you see the five updates before, with what went wrong then.
- When a new version of Home Assistant is ready, Check-up › After the update shows which changes touch an integration of your home. HouseMind reads the public release notes for this; nothing about your home goes along.
- After the update you do not need to set anything up again.

## 0.4.43 – 11-12-2026

In the Levels window you can now also choose Always on or Always off, and all four levels may be at 100%.

- All four levels of a lamp may be at 100%. Slide one lower and the levels below it come along; slide one higher and the levels above it come along.
- At the top you choose By its levels, Always on or Always off. Always on keeps the lamp on at the level you choose, also in an empty room; Always off leaves it off. With smoke all lamps still go on.
- The window is simpler: the try for the whole room is gone, and you keep everything with one Save.
- If you choose Home or Sleep yourself, it holds until the night begins or ends. Then HouseMind looks for itself again.
- After the update you do not need to set anything up again.

## 0.4.42 – 11-12-2026

A switch for a fan or heater now joins in too.

- If a plug or switch powers a heater, HouseMind sees it in the room: it gets warmer while it is on. If it goes on when the air is damp or stuffy, it is a fan.
- After That's right HouseMind works it like the heating or a fan: the heater on when it is too cold and off when it is warm enough, the fan on when the air is damp or stuffy.
- You can choose it yourself too: Something else… now also has a fan or extractor and a heater.
- A switch HouseMind does not know the purpose of, it still only watches.

## 0.4.41 – 10-12-2026

A switch that powers a lamp now goes on too when someone comes in.

- A switch or plug that powers a lamp counts as a lamp. Switch it on yourself once, and HouseMind puts it on too when someone comes into that room in the dark.
- Did an automation put lamps and switches on when someone came in, and did HouseMind take it over? Then HouseMind puts them all on, as the automation did.
- A switch for something else, such as a heater, stays as it was: HouseMind only watches it.
- After the update you do not have to set anything up again.

## 0.4.40 – 10-12-2026

The check-up now has tabs, like Brain.

- At the top are System, What is broken, Automations, After the update, Names and order and Switched off. You see one part at a time.
- A number on a tab says how much there is to look at; in orange, something is important.
- HouseMind remembers which tab you had open last, also on another device.
- View on a notification opens the right tab at once.

## 0.4.39 – 10-12-2026

What I learned per room now shows every room where HouseMind learned something.

- Under Brain › Rhythm, What I learned per room now lists every room where HouseMind learned something, in alphabetical order.
- If the AI described a room, you read its story. Otherwise you see HouseMind's own sentences.
- The block is there without AI too.
- After the update you do not have to set anything up again.

## 0.4.38 – 10-12-2026

Vesta understands you better and does what you ask, short and clear.

- Ask Vesta to do something, such as ‘close the blinds downstairs’ or ‘set the heating to 20 degrees’: she does it at once and says what really happened.
- For the whole house or many at once, for the heating off and for something that runs long, she first asks yes or no. She never opens a door or switches the alarm off.
- What you ask her counts as your hand: HouseMind learns from it, just as from a switch on the wall.
- She answers briefly, in plain names. If she does not understand, she says so, with an example of what works.
- She only speaks aloud on a device with a microphone, and only when you switch on ‘Vesta aloud on this device’ in My preferences.
- All your conversations are in Logbook, also what you said through Assist, a voice device or the wall tablet.

## 0.4.37 – 10-12-2026

The Logbook now gives the date with each line, and it keeps a week.

- Each line in the Logbook now gives the date beside the time, such as Dec 10 08:22.
- What HouseMind decided says its outcome once: no more ‘Done’ before ‘done’ or ‘not done’.
- Under the bar of checks there is no sentence any more: the colours already show how far it got.
- The Logbook goes back 7 days. HouseMind throws away what is older by itself at night; of a question to the AI only its cost stays.
- After the update you do not have to set anything up again.

## 0.4.36 – 09-12-2026

A sensor now says at once when no one is there any more, a camera too, and the wall tablet speaks the language of the house.

- Someone a camera sees is there for as long as the camera sees them. When the camera sees no one any more, HouseMind knows at once.
- Then the light goes off after the lamp's wait. When that is 0, at once.
- When a motion sensor sees no more motion, no one is there at once. Someone sitting still keeps the light anyway: the lamp first waits its wait.
- Putting a lamp out no longer keeps anyone in a room with a sensor; putting it on is someone only for a moment.
- The outside light of a camera stays on while someone is there, and then goes off after the lamp's wait, otherwise after 5 minutes.
- The wall tablet now speaks the language of the house, in all four languages. Choose another and the tablet follows at once.
- After the update you do not have to set anything up again.

## 0.4.35 – 09-12-2026

A demo house now starts set up.

- Turn demo mode on, and HouseMind opens the demo house at once, without the setup screen.
- A demo house that still stood on the setup screen goes on by itself after the update, and keeps what it had.
- After the factory settings of a demo house, it is set up again at once.
- While demo mode is on, HouseMind does not run your real house. The manual now says so too.

## 0.4.34 – 09-12-2026

On Home the cards now stand per floor, and you see which lamps are on.

- The cards on Home now stand per floor, as in Home Assistant. A room on no floor is at the bottom, under Other rooms.
- Every card shows how bright each lamp is that is on, and has a bright edge when someone is there.
- The floor plan is gone: what it showed is now on the cards. Under Rooms you choose Cards or Network.
- After the update you do not have to set anything up again.

## 0.4.33 – 08-12-2026

When you open Home, you now always see the rooms as cards first.

- On Home, everyone now sees the rooms as cards first, with a drawing of how it is there. Before, Involved started with the floor plan and Expert with the network.
- Prefer the floor plan or the network? Choose it under Rooms. Your choice stays until you open HouseMind again.
- After the update you do not have to set anything up again.

## 0.4.32 – 07-12-2026

The house on your screen now has a garage, a terrace and a garden, if you have them.

- Is a room in Home Assistant called garage, terrace or garden? Then it is now beside the house on your screen too.
- If a lamp is on there, you see it: in the garage, above the terrace and in the garden.
- You also see when the garage door is open, if Home Assistant knows.
- On a computer you now see the whole car. Before, the cards lay over it.
- After the update you do not have to set anything up again.

## 0.4.31 – 07-12-2026

The Home screen is nicer and calmer, and the light goes on by itself in more rooms.

- The house on your screen is bigger. The cards lie on its edge, and on the left are Vesta, how things are and the weather.
- What I thought is now a short list: what HouseMind did and why. A tick is done, a question mark was asked.
- The cards of the rooms are calmer: a drawing, the name, and whether someone is there.
- In a garage the light now also goes on when you come in and it is dark. Before, HouseMind only did that there if an automation did it too.
- Does an automation put on a lamp, such as behind the TV? Then the normal light still goes on when someone comes into the room.
- After the update you do not have to set anything up again.

## 0.4.30 – 07-12-2026

A light sensor that sees no daylight no longer gives a message. It now says so at the sensor itself.

- If a light sensor sees nothing by day, for example because of a curtain, it says so at that sensor in Brain › Devices. You also read what HouseMind looks at there instead: the sun, and the weather and the cameras outside if you have them.
- The message in Waiting for you goes away by itself. There was nothing you could do with it.
- Once the sensor sees the daylight again, HouseMind uses it again by itself after a while.
- After the update you do not have to set anything up again.

## 0.4.29 – 07-12-2026

At Ready for autonomy? every tile now says in how many rooms HouseMind does something.

- On the tile of a part, such as Lighting, every room counts once. Before, HouseMind counted the rules there and called them rooms.
- For an automation, too, the number of its rooms that are ready is now right. A room is ready when HouseMind itself does everything there that the automation does.
- After the update you do not have to set anything up again.

## 0.4.28 – 07-12-2026

You now see the house itself on your screen, with the weather, the sun and the lights of this moment.

- On the wall tablet the house fills the whole screen, with Vesta beside it. On your phone and computer it is at the top of Home, and on Carefree behind Vesta.
- The weather is real: sun, clouds, rain, snow, fog or a thunderstorm. The sun rises, stands high or low, and sets again. At night you see the moon.
- The windows glow where a light is on. Solar panels, home battery and charge point are only there if your house has them.
- When HouseMind does something, a small light goes from Vesta to that window.
- Every room now has its own drawing: from kitchen and bedroom to music room, home cinema, library or attic. Give the room an icon in Home Assistant if you want another one.
- Want to try it first? In a demo house, tap Try the wall tablet at the top. You change the time and the weather yourself, and see what happens to the house. The example is also on HouseMind's website.
- After the update you do not have to set anything up again.

## 0.4.27 – 07-12-2026

The proposals in Names and order now fit your house better.

- The Check-up has had Names and order for a short while: proposals for clear names, rooms, labels and categories in Home Assistant. Nothing changes until you tap Go ahead.
- If your names mostly begin with the room, like 'Kitchen lamp', HouseMind now really keeps to that. Lamps you leave alone count for it too.
- A device is never again called only after a resident, or just 'left' or 'upstairs'.
- The switches in the fuse box stay there. HouseMind no longer proposes to move them or to give them another label.
- After the update you do not have to set anything up again.

## 0.4.26 – 07-12-2026

If HouseMind does something on Autonomous, the automation for it now goes off by itself, and back on when HouseMind stops.

- If HouseMind does everything an automation does on Autonomous, that automation goes off by itself, without a question. That goes for lamps, curtains, heating and everything else HouseMind operates.
- If you make a new automation for such a device later, it goes off by itself too. The administrators get a message about it.
- If HouseMind no longer does it, for example because you set it back or leave it alone, the automation goes back on at once.
- What you turn on or off yourself stays that way.
- If an automation also does something HouseMind does not do, it stays on and HouseMind leaves its devices alone. Buttons, signals and help with danger, such as smoke, water or a storm, always stay on.
- The manual has a new look, with drawings and clear steps.
- After the update you do not have to set anything up again.

## 0.4.25 – 07-12-2026

The Check-up now proposes clear names, rooms, labels and categories, and changes them in Home Assistant when you say yes.

- New in the Check-up: Names and order. You see what is unclear in Home Assistant, such as a technical name or a lamp without a room, and what HouseMind would make of it.
- Tick what you want, change a name yourself if you like another one better, and tap Go ahead. Only then does something change.
- The rule: the name says what it is, the room says where it is. If you do it another way, HouseMind follows yours.
- Your automations and dashboards keep working, and so does the old name when you say it. With Put back everything is as it was.
- With AI on, it thinks of a plain name for a device that only has a code. Without AI the rest works too.
- After the update you do not have to set anything up again.

## 0.4.24 – 07-12-2026

If you leave something alone, HouseMind is now honest about it, and the rest of the house simply works on.

- Setting a group of lamps over several rooms to Leave alone no longer quietly stops whole rooms. Only that group is left alone; the lamps work on as usual, room by room.
- Want those lamps left alone too? Choose that at the lamps themselves. A group in one room still keeps everything in it still.
- Brain now says Left alone instead of Autonomous when HouseMind keeps off something because you asked. The step and what it learned are kept.
- Did HouseMind take over an automation, and do you leave alone something it operates? Then it goes back on at once. Undo that, and HouseMind takes it over again by itself.
- If you set a window sensor to Leave alone, HouseMind no longer loses what it learned about the heating with a window open.
- After the update you do not have to set anything up again.

## 0.4.23 – 07-12-2026

If the air in a room is bad for too long, you now hear it on your phone at once.

- If someone is in a room with too much CO₂ for a quarter of an hour, everyone at home gets a message at once to air the room. Before, it only came in the overview of the day.
- The message is also on Home. Once the air is fresh again or the house goes to sleep, it goes away by itself.
- HouseMind now looks at the CO₂ every minute instead of every quarter of an hour. So breathing on the sensor for a moment gives no message.
- You get it at most once a day per room, and not while the house sleeps or in your quiet hours. With Don't show again it stops for that room.

## 0.4.22 – 07-12-2026

HouseMind adapts better to every house: degrees, money, the weekend and more than one boiler.

- If Home Assistant uses Fahrenheit, HouseMind now thinks and talks in Fahrenheit too.
- Amounts are in Home Assistant's currency everywhere, also what AI costs.
- The weekend is the one of your country. In some countries that is Friday and Saturday.
- If you have more boilers or heat pumps, they all take part in the energy plan. Before, HouseMind only looked at the first one.
- When a device reports a dangerous fault, such as overheating, HouseMind now sees that in German and French too.
- Tested with Home Assistant 2026.12. On that version, HouseMind no longer needs to be extra careful.
- If you use Celsius and euros and have one boiler, nothing changes.

## 0.4.21 – 07-12-2026

A lamp that blinks as a warning goes off by itself again afterwards, as usual.

- When an automation made a lamp blink, for example because of bad air, HouseMind sometimes thought another system controlled that lamp. The lamp then stayed on in an empty room. That is fixed.
- A lamp that switches over and back within a minute is blinking. That now also goes for a switch that is a lamp.
- The warning keeps working. HouseMind only keeps off the lamp while it blinks.
- If a lamp switches over just once, or it takes longer than a minute, nothing changes: HouseMind only watches.

## 0.4.20 – 04-12-2026

A remote or button now always counts as your hand, whatever it operates: lights, curtains, music or anything else.

- An automation that only starts when someone presses a button or flips a switch counts as your hand, whatever it operates: lamps, curtains, music, heating, a scene or the alarm. Also when a message goes along.
- HouseMind never takes over such an automation, learns from every press and leaves the device alone for a while afterwards, just as when you operate it yourself.
- A device is never its own button. If a switch starts an automation that operates that same switch, it stays a lamp HouseMind can operate.
- Today with this lamp says 'You, with a button' when someone used a remote or button.
- HouseMind never turns the alarm off and never opens a lock, not even after a press of a button.

## 0.4.19 – 01-12-2026

You hear the morning briefing and the check before bed again, also when people without a phone of their own live in the house.

- If people without a phone of their own live in the house, HouseMind still says the morning briefing and the check before bed aloud, when someone at home has them on.
- What HouseMind said aloud in the morning and before bed is in the Logbook: in which room, and word for word.
- Everything else stays quiet on shared speakers while someone without a phone may be home, and with guests in the house HouseMind does not say the briefing either.

## 0.4.18 – 01-12-2026

A room where the light stayed off once no longer learns that it must always stay off.

- Only people teach when it is dark enough. If light on entry is on Autonomous and nobody touches anything, HouseMind learns nothing from it.
- When it is really dark outside, what HouseMind learned never keeps the light off; it only moves the line in the twilight.
- Brain says at the rule when the light in a room only goes on, and Forget this also forgets what HouseMind learned there about the dark.

## 0.4.17 – 30-11-2026

On Expert the Logbook shows the checks of a decision as a bar.

- Six segments: green passed, orange is where it stopped, grey was not reached.
- Under it you read ‘6 of 6 passed’ or ‘Stopped at Now.’; the reason is said once.
- Tap a check to read in one sentence what it means.

## 0.4.16 – 30-11-2026

Choosing for the alarm is clear now: per room, with short names.

- Under House settings › House › Security, what opens at a burglar alarm, the signal lamps and what opens at a fire each have one line: what you chose, and Choose.
- Choose opens a window per room. The tick on a room chooses everything in it, and Lamp 1 to Lamp 10 share one line.
- A lamp is named there without the name of its room, and in a long list you can search.
- Only Save keeps it; if you close the window, everything stays as it was.

## 0.4.15 – 30-11-2026

Your choice stays, the light goes on dimmed at night, and a sensor behind a curtain no longer turns the light on by day.

- If you set a step yourself, such as Autonomous or Observe, it stays. HouseMind no longer moves it back; what someone puts back teaches it how bright and how long.
- A step HouseMind earned itself only goes back when someone often puts it back or says no in a week: at least 5 times, and more than a quarter of the times. An automation does not count.
- While the house sleeps, a lamp never goes brighter than Dimmed. In a hall, the toilet or the bathroom the light when you come in is never too dark.
- In a room with pets, at night the camera that tells a person from an animal decides. Without a camera, only a clear sign of a person counts.
- A light sensor that sees little or nothing by day gets a line of its own; if it sees nothing, HouseMind looks at the sun, the weather and the cameras outside. You get one message about it.
- When sensors in two rooms see someone at the same time, it says 'at least 2 people home'.
- Good night dims for a minute first and only then turns off. About HouseMind shows the reaction time with a label and honestly, and Vesta names groups with a spot of their own, such as the coat rack, by that spot.

## 0.4.13 – 29-11-2026

Every lamp has its own levels, and Vesta names things better.

- A lamp never takes over the levels of another lamp any more, not even one of the same make. Without levels of its own it starts on the start values.
- A lamp in a group follows the levels of its group, and its row shows the name of that group.
- Vesta names a group after all its lamps: ‘the lamps in the bedroom’.
- When more lamps share the same word, Vesta adds a word or says ‘one of the lamps above the dining table’. A spot that is also a room gets the room added.
- A helper from Home Assistant no longer counts as a device: a curtain next to ‘Curtains automatic’ is simply ‘the curtain in the kitchen’.

## 0.4.12 – 29-11-2026

Energy no longer shows a second car.

- The charger inside an inverter, which charges the home battery, stood on Energy as a second car. That is fixed.
- If Home Assistant's Energy settings name a charge point, that is the car. HouseMind then does not look for another one by name.
- A charger in the same energy system as the battery is never the car, also when the energy settings name no charge point.

## 0.4.11 – 29-11-2026

Energy shows the home battery and the car again, and the sum adds up.

- ‘Now and today’ shows the home battery and the car again, with how full they are. Each battery has its own box. HouseMind does not steer them.
- What comes in also goes out: the sum stands below the flow and below Today, and the house is the rest. If a measurement is missing, HouseMind says so, and Check-up says what is missing.
- The day clock shows again how full the battery is. Before now, the chart shows the battery and the car as measured.
- HouseMind reads everything from Home Assistant's energy settings, also the power. Phases add up, and HouseMind learns by itself which way is ‘charging’.
- On a phone, long names run over two lines instead of being cut off.

## 0.4.10 – 29-11-2026

The cards show your own temperatures.

- When a room has its own Temperatures, the cards for heating, cooling, sleeping, away and waking up show those numbers, no longer a usual start value.
- The details say ‘your own’, and the card no longer says HouseMind is still learning which temperature you like.
- With ‘Only after’ set to at once, the card says: lower as soon as everyone is away.

## 0.4.9 – 28-11-2026

Energy only shows the sun, the grid and the house.

- Energy no longer shows the home battery and the car: not in the flow of now, not at Today, not in the day clock and not in the chart. HouseMind does not steer them, and Home Assistant's Energy dashboard already shows them.
- HouseMind still counts what Home Assistant measures of the battery and the car, so the use of the house is right.
- In About HouseMind › Good to know, the heading above the licence now says ‘License’.
- If you added a language file yourself, HouseMind can also pick that language as the house language when it is set up.

## 0.4.8 – 28-11-2026

The thumbs are gone from HouseMind.

- After something HouseMind did, and at ‘Why?’, there are no thumbs any more. HouseMind no longer asks ‘Was that right?’ either.
- HouseMind keeps learning from what you put back yourself, with a switch or in the app, and from ‘Undo’.
- The Logbook no longer shows thumbs under a line. The Brain and this week's house report only count how often someone put something back or undid it.
- In Home Assistant the action for a thumb up or down is gone.
- Everything HouseMind already learned stays. If a question ‘Was that right?’ was still open, it goes away by itself, also from your phone.

## 0.4.7 – 28-11-2026

Temperatures per room, and a question only once.

- At a thermostat you now choose the temperature for Home, Sleep and Away yourself, in half degrees: in Brain › Devices › Temperatures. With ‘Only after’ you choose how long everyone must be away before it becomes Away.
- If you work a lamp yourself, with a switch or in the app, that stays for half an hour at most. After that HouseMind takes over again, also the colour and brightness.
- A question is answered once: as soon as someone answers, it is gone everywhere, also from other people's phones. An old button does nothing after that.
- A no to the question whether the alarm may go on by itself from now on, and a no to care, are kept: that question does not come back.
- The Temperatures window has real buttons, writes temperatures the way you do, and opens on Cooling when the thermostat cools.

## 0.4.4 – 27-11-2026

HouseMind has your lamps to itself.

- When a light rule of a room is on Autonomous, HouseMind also does the day's rhythm of those lamps itself, with their levels. Adaptive Lighting no longer steers them.
- While you set a lamp's levels, Adaptive Lighting rests for that lamp. Only you steer it then; after Done the group steers again.
- In What I know you choose what a switch switches: a lamp, an appliance or another device. Switches that became a lamp through a label are there now too.
- The Levels window says at the top in short where the values and the colour come from, and one Save keeps everything: the levels and the waiting time.
- No beta any more: HouseMind is free to install and use. The code is open to read, but not to change or pass on. The changelog starts at 0.4.0.

## 0.4.3 – 27-11-2026

Updating keeps everything HouseMind knows.

- An update through Home Assistant keeps everything: what HouseMind learned, your settings, levels and waiting times. The setup and the introduction do not come back; you only see this message.
- The manual says how to update, and that you never remove HouseMind for it: removing throws everything away.
- A new test checks with every version that an update forgets nothing.

## 0.4.2 – 27-11-2026

Choose per lamp after how many minutes it goes off, and levels come first.

- For each lamp, a slider chooses after how many minutes it goes off once nobody is there: from at once to 30 minutes. Choose nothing and HouseMind learns it as always.
- A lamp with levels always gets one of its four levels, with the brightness and colour you saved. If Dimmed is purple, the night light is purple.
- The day's rhythm only picks a level for such a lamp too, so it changes in steps.
- Just before off, such a lamp dims for a moment in Dimmed's colour. Come back and it gets its light and colour back.

## 0.4.1 – 26-11-2026

HouseMind 0.4.1 is tested with Home Assistant 2026.11.

- On Home Assistant 2026.11, HouseMind is no longer extra careful: it again does what it may by itself, without asking first.
- The tests against a real Home Assistant now run on GitHub for every version: with 2026.4, with this month's version and with next month's beta.
- The manual names the tested versions: 2026.4, 2026.10 and 2026.11.

## 0.4.0 – 25-11-2026

HouseMind 0.4.0 is ready to become the first public beta.

- Soon anyone can install HouseMind from GitHub, with ready-made, signed packages for ordinary computers and for ARM, such as a Raspberry Pi.
- While it is a beta, the App shows as experimental in Home Assistant.
- A new front page and a short, honest summary of how HouseMind is tested.
- A new installation makes its database in one step; an installation from 0.2.0 on simply grows along.
