# Privacy

Puck has no central service. The app talks to the server whose address you enter and to the model you choose. The people who publish the app receive no conversations, no accounts and no usage data. There are no ads, no analytics and no tracking, and nothing is collected to train models. [Auf Deutsch](#auf-deutsch)

## What the app stores on your device {#everything-stays-on-your-device}

The iPhone app, the web app and the app for Linux show what your server keeps. The iPhone app also keeps a copy of your chats, pictures and settings in its private storage. The Android app has an agent of its own and keeps conversations, memory, files, tasks and settings in its private storage and in folders you chose yourself.

## What leaves the device

- **Your server, if you signed in to one.** It is run by you or by somebody you trust; that person is responsible for it and can see what is stored there. It keeps your e-mail address, your devices (name, kind, app version, last connection and its address), and what you sync: conversations and their media, memory and profile texts, goals and routines, the feed, and model providers with their keys, which are encrypted at rest. Sync can be turned off under *Settings → Data controls*. By default the server does not keep a second, full copy of each request and answer. Whoever runs it can turn that on (`RECORD_TURNS=1`). Earlier versions of the server kept it unless it was turned off; what they kept stays until you delete it under *Settings → Data controls*. The entry *Delete saved records* is there for as long as something is left. The admin page shows figures, never a conversation. Deleting the account in the app deletes it at the relay, the part of the server the devices sign in to, with its sign-ins, its usage and everything synced there. There a line with the time and a pseudonym that names nobody stays, and for 90 days the fingerprints of the deleted keys, so that a device learns that its account is gone. What Puck itself keeps on your server stays: chats, memory, goals, tasks, files and connections. You delete those in the web app.
- **Your model provider.** Messages, attached pictures and tool results go to the model you use, under that provider's terms. If your server offers a model, they go there through the server.
- **The models for speech.** Voice messages and what you say on a call go as sound to the model chosen under *Models* for recognising speech, and what Puck reads aloud goes as text to the one chosen for reading aloud. Either can run at home or be a service on the internet; for one on the internet the page asks before you choose it. Until you choose one, neither is used. The voices of the iPhone read on the device. Dictating into the message field uses the recognition of the system or the browser, which may send the sound to its maker, Apple for example. On the iPhone you can choose the one that works offline.
- **Apple, for notifications.** If you turn on *Notifications from the server*, your server sends them through Apple. You decide whether the text appears on the lock screen; without it, only the kind of message is sent.
- **The wake-up service for notifications.** A server that has no key from Apple can ask another one, such as `puck.flixcloud.link`, to wake your phone. That one receives your phone's push token and the kind of message, never a text or your name. It passes them to Apple. To limit how often a phone is woken, it keeps the token in memory for up to an hour; it does not save it.
- **Mail, calendars and other accounts you connect.** The app or your server talks to those providers directly. Passwords are kept encrypted.
- **The web, when the agent uses it.** Searches, pages and connected tools receive what your request needs. The Feed also looks around by itself and may compare its finds with sources you connected. At *Cautious* and *Balanced*, once it has asked a private one it searches no more in that round and asks no other service on the internet. At *Independent* it may go on, so words from your calendar, mails or documents can become part of a search. It does not open addresses that stand only in those. *Only when I ask for it in the chat* keeps a source out of it. [What it can and cannot promise](app.md#feed-discovery).
- **Update check.** The Android app, the iPhone app and a server you run ask GitHub whether there is a new version. A test version on the iPhone is updated by TestFlight.
- **TestFlight.** Apple gives the publisher of a test version crash reports and the feedback you send there, under Apple's terms.
- **Backups.** A backup to a place you choose goes there, encrypted with your password.

## The test account for Apple's review

`puck.flixcloud.link` also holds one account for the people who review the app for Apple. Nobody else can sign in there. What they write is answered by a model on the same private network and is not used for anything else.

## Permissions

Each permission is asked for when a feature needs it and is used for that feature only: notifications for the agent's status and reminders; accessibility for operating other apps' screens, which is off until you turn it on; storage folders you mount; the microphone for voice input, [voice messages](app.md#voice-messages) and [calls](app.md#calls). Recordings of voice messages stay on your server and your devices for as long as *Settings → Voice messages → Keep recordings* says, 30 days unless you change it; their words stay in the chat. Puck never stores the sound of a call. Further permissions are contacts, calendar, health and location for the tools of the same names, each callable only after you granted them. The iPhone app uses the location only while you use the app, never in the background.

## What the agent may do without asking

One setting decides how often Puck asks: Cautious, Balanced or Independent. At every level it asks each time before it sends or publishes something in your name, buys or books, deletes for good or uses a login from your password vault. After it has read private data it asks before it passes something on to a place you did not choose, and it does not open web addresses that nobody named. [sentinel.md](sentinel.md#levels) has the whole table.

The Android app still has a setting of its own in *Settings → Permissions*, with approvals it can remember, in three groups:

- **Runs, then tells you**: installing software. Never asks; the agent says so afterwards.
- **Asks first; you may remember it**: deleting and sending. *Allow for this chat* or *Always allow for X* (one folder, one recipient, one site or app).
- **Highest: asks at the moment of paying, every time**: buying, ordering, booking, trading, transferring. There is no "for this chat". *Remember and run next time in X* exists, for one app or site only, and asks for your screen lock (fingerprint, face, PIN) before it takes; it is listed first on the permissions page, and every payment that runs on it is said out loud in the chat.

Passwords, verification codes and card numbers are never typed by the agent; those screens are handed to you. Anything alarming in a command (wiping a disk, force-pushing history, a download piped into a shell) is asked about every time and cannot be remembered. Shopping and trading are fine when you asked for exactly that; nothing unlawful or harmful is done, however it is worded; the agent refuses and says why.

## Feedback

Bug reports go to GitHub Issues from *Settings → Feedback*; the report is pre-filled with the app version and the device model and nothing else. Do not paste API keys or private conversations into an issue.

## Changes

This page changes when the apps' behaviour changes; the history is in the repository. Questions: open an [issue](https://github.com/FelixSteindorff/PuckAgent/issues), or for something private a [confidential report](https://github.com/FelixSteindorff/PuckAgent/security/advisories/new).

## Auf Deutsch

Puck hat keinen zentralen Dienst. Die App spricht mit dem Server, dessen Adresse du einträgst, und mit dem Modell, das du wählst. Wer die App veröffentlicht, bekommt weder Gespräche noch Konten noch Nutzungsdaten. Es gibt keine Werbung, keine Auswertung und keine Verfolgung, und nichts wird gesammelt, um Modelle zu trainieren.

- **Auf dem Gerät:** Auf dem iPhone eine Kopie deiner Gespräche, Bilder und Einstellungen; Web-App und Linux-App zeigen, was dein Server aufbewahrt. Die Android-App hat einen eigenen Agenten und speichert Gespräche, Gedächtnis, Dateien, Aufgaben und Einstellungen selbst.
- **Auf deinem Server:** Mailadresse, Geräteliste und alles, was du abgleichst. Verantwortlich ist, wer den Server betreibt; diese Person kann das Gespeicherte sehen. Schlüssel liegen dort verschlüsselt. Eine zweite, vollständige Kopie jeder Anfrage und Antwort bewahrt der Server in der Voreinstellung nicht auf. Wer ihn betreibt, kann das einschalten (`RECORD_TURNS=1`). Frühere Versionen des Servers bewahrten sie auf, wenn niemand das abgeschaltet hatte; was dabei zusammenkam, bleibt liegen, bis du es unter „Datenkontrolle“ löschst. Der Eintrag zum Löschen steht dort, solange noch etwas da ist. Die Verwaltungsseite zeigt Zahlen, nie ein Gespräch. Den Abgleich kannst du in den Einstellungen abschalten. Löschst du das Konto in der App, ist es am Relay weg, dem Teil des Servers, an dem sich die Geräte anmelden, mit seinen Anmeldungen, dem Verbrauch und allem, was dort abgeglichen liegt. Dort bleiben eine Zeile mit Zeitpunkt und einem Pseudonym, das niemanden nennt, und für 90 Tage die Prüfsummen der gelöschten Schlüssel, damit ein Gerät erfährt, dass es sein Konto nicht mehr gibt. Was Puck selbst auf deinem Server hat, bleibt: Chats, Gedächtnis, Ziele, Aufgaben, Dateien und Verbindungen. Das löschst du in der Web-App.
- **Beim Modellanbieter:** Nachrichten, Bilder und Ergebnisse von Werkzeugen, nach dessen Regeln.
- **Bei den Sprachmodellen:** Sprachnachrichten und was du bei einem Anruf sagst, gehen als Ton an das Modell, das unter „Modelle“ fürs Erkennen gewählt ist. Was Puck vorliest, geht als Text an das Modell fürs Vorlesen. Beide können zu Hause laufen oder ein Dienst im Internet sein; bei einem Dienst im Internet fragt die Seite, bevor du ihn wählst. Solange du keines wählst, wird keines benutzt. Die Stimmen des iPhones lesen auf dem Gerät vor. Diktieren ins Nachrichtenfeld nutzt die Erkennung des Systems oder des Browsers, die den Ton an ihren Hersteller schicken kann, zum Beispiel an Apple. Auf dem iPhone kannst du die wählen, die ohne Netz arbeitet.
- **Aufnahmen:** Sprachnachrichten bleiben so lange auf deinem Server und deinen Geräten, wie es unter „Sprachnachrichten“ eingestellt ist, ohne Änderung 30 Tage. Ihre Worte bleiben im Chat. Den Ton eines Anrufs speichert Puck nie.
- **Im Netz:** Suchen und Seitenaufrufe, die eine Aufgabe braucht. Auch der Feed sieht sich um und darf Funde mit verbundenen Quellen abgleichen. Auf den Stufen „Vorsichtig“ und „Ausgewogen“ gilt: Hat er eine private gefragt, sucht er in diesem Durchgang nicht mehr und fragt keinen anderen Dienst im Internet. Auf der Stufe „Selbstständig“ darf er weitersuchen, dann können Wörter aus Kalender, Mails oder Dokumenten Teil einer Suche werden. Adressen, die nur dort stehen, öffnet er nicht. „Nur auf Nachfrage“ hält eine Quelle heraus.
- **Bei Apple:** Mitteilungen, wenn du sie einschaltest, auf Wunsch ohne Text.
- **Beim Weckdienst** (zum Beispiel `puck.flixcloud.link`), wenn dein Server keinen eigenen Schlüssel von Apple hat: nur die Gerätekennung und die Art der Nachricht. Beides geht an Apple. Die Kennung bleibt höchstens eine Stunde im Arbeitsspeicher, damit niemand ein Gerät zu oft weckt, und wird nicht gespeichert.
- **Bei TestFlight:** Absturzberichte und Rückmeldungen, die Apple an den Herausgeber der Testversion weitergibt.
- **Berechtigungen** wie Kalender, Standort, Mikrofon oder Gesundheit fragt die App erst, wenn eine Funktion sie braucht. Den Standort nutzt die iPhone-App nur, während du sie benutzt, nie im Hintergrund.
