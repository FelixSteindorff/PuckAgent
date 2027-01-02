# Getting started

This page takes you from a running server to the first answer, in the browser or on the iPhone. You need about ten minutes.

## What you need

- **A Puck server.** Your own, or one that somebody you trust lets you use. Setting one up is one command: [Install the server](../server/README.md#install-and-update).
- **Its address**, and the e-mail address that is allowed to sign in there.
- **A model.** Puck thinks with a language model that you choose. Whoever installed the server entered one already.

If somebody else runs the server, that person can see what is stored there. [Privacy](privacy.md) says what that is.

## In the browser

1. Open the link the installer showed at its end. It contains your key, so keep it to yourself. Save the page as a bookmark.
2. *Meet your Puck* says in three points what it does. Choose *Set it up*.
3. *Add a model* shows the model from the installation. Keep it, or choose a provider and enter a key of your own. The key stays encrypted on your server. Which provider suits you: [Bring your own key](own-key.md).
4. *Connect mail, calendar, contacts* can wait. [Connecting services](connecting-services.md) has the details.
5. Choose *Start*. The chat opens. Puck introduces itself, asks what to call you and lets you give it a name.

The Linux app is a window for the same page: [install it](desktop.md#packages), then enter the address or the link.

## On the iPhone

**Get the app.** Open the [public test version](https://testflight.apple.com/join/WqaHE1qv) on the iPhone. Apple's app TestFlight installs it and brings the updates. It can be somewhat behind a new version of the server, because Apple reviews each new version first. You can also build the app yourself on a Mac: [release/README.md](../release/README.md).

1. Start at *Connect to your server*. Enter the server address the installer showed, then your e-mail address.
2. Choose *Send code* and enter the code. When your server sends no mail yet, the code stands in its log: [how to read it](../server/README.md#sign-in-code). Later you can use *Sign in with a password* instead.
3. Set a password if you like. It is optional and saves you the code on the next device.
4. Choose whether Puck may send you notifications. *Skip for now* is fine too.
5. Choose *Start*. You are in the same conversation as in the browser.

The iPhone has no model of its own to set up. *Settings → Models* there shows the page of your server.

## The first message

Write as you would to a person. Some requests to begin with:

- "What can you do for me?"
- "Remind me tomorrow at nine to call the dentist."
- "Every weekday at seven, tell me the weather and what is in my calendar."
- "Find three quiet hotels in Leipzig for the second weekend in May."

You can close the app while Puck works. It goes on, and the answer waits for you. Before it sends, buys or deletes something for good, it asks: [What Puck can do, and what it may do](what-puck-can-do.md#when-puck-asks).

The chat you start in is the **main chat**, the same on every device. For a separate matter open a side chat.

## Notifications

Puck tells you when an answer is ready, when it needs your yes, and when a routine has something to report.

- **iPhone:** *Settings → Background & notifications*. Your server needs a key from Apple or a wake-up service for it: [how to set it up](../server/README.md#notifications-on-the-iphone).
- **Browser:** *Settings → Notifications*. Browsers only allow it when the page is opened over `https`.
- **Linux app:** the same switch. The app shows the notifications itself.

When Puck asks whether it may send a mail, the notification on the iPhone has *Yes* and *No*, also on an Apple Watch. When something important does not fit into it, only *No* is there, and a tap opens the question. Buying and deleting for good are confirmed only in the app.

## With VoiceOver on the iPhone

- **One message is one element.** Swipe to the next message, double tap to read a message in parts.
- **Actions are in the rotor:** *Reply*, *Copy*, *Show steps* and others. A post in the Feed works the same way.
- **Three fingers up or down** move through the conversation. The place where you are stays.
- **When Puck is done,** VoiceOver says so.
- **Voice message:** double tap the button in the message field to begin and again to send. The two-finger double tap does the same. The button is there when your server recognises speech.
- **During a call** the two-finger double tap hangs up.

All the details: [The chat with VoiceOver](ios.md#your-own-server-does-the-work) and [Voice messages](ios.md#voice-messages).

## With a screen reader in the browser

- The places *Chat*, *Feed*, *Ideas*, *Tasks*, *Library* and *Devices* are buttons in the region *Main navigation*. In a narrow window *Devices* is under *Settings*.
- **Alt+R** begins a voice message and sends it. **Alt+P** calls Puck and hangs up. **Alt+M** mutes. The buttons for the first two are there when your server is set up for them.
- When Puck hands you a web page, for example to sign in, *Open the page* shows it as text, links, buttons and fields instead of a picture: [The page as text and controls](browser.md#the-page-as-text-and-controls).

## If something does not work

- **The app finds no server.** Is the address complete, with `http://` or `https://` and the number after the colon? Away from home you need your VPN, unless the server has a domain.
- **No code arrives.** Until mail is set up, it stands in the server's log.
- **Puck does not answer.** *Settings → Models* says whether the provider can be reached.
- **More:** [Troubleshooting](troubleshooting.md).

Next: [What Puck can do, and what it may do](what-puck-can-do.md) and [Connecting services](connecting-services.md).
