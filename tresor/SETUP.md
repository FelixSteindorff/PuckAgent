# Setting up the password vault, step by step

[Deutsch](SETUP.de.md)

This is for the person who uses Puck. It takes about 20 minutes. You need a computer with a browser, and somebody who can type two commands on the server, perhaps you. No iPhone is needed, but one can [approve too](#on-an-iphone).

Afterwards you can write to Puck: "Sign me in at www.shop.com." Puck asks you, you say yes, and Puck signs in. Its language model never sees the password.

Everything works with the keyboard and a screen reader. Buttons and fields are named here as they are read out. In the web app every part of this has a heading, so the key for the next heading (H in NVDA and Orca, VO and Command and H in VoiceOver) brings you on.

## What you decide first

**Which logins may Puck use?** Only those you would also give to a helper: a shop, a forum, the library.

Leave out:

- your bank and everything that pays,
- your main mail account. Whoever reads your mail can set new passwords everywhere else,
- the account of your password manager itself,
- accounts of other people.

## Part 1: in your password manager

This works with Vaultwarden and Bitwarden. Do it in the web page of your password manager, in your own account.

1. **Make an account for Puck.** Sign up a new account with an e-mail address of its own, one you can read. Give it a long master password that you use nowhere else. If signing up is closed on your Vaultwarden, whoever runs it has to invite the address.
2. **Make an organization**, if you have none. In the web page this is *New organization*. The free one is enough. An organization is what lets two accounts share logins.
3. **Make a collection in it only for Puck.** Call it "Puck", for example. A collection is a folder that is shared.
4. **Put the logins in.** Open a login, choose to share it with the organization or to assign it to collections, and choose "Puck". Each one needs the address of its website, with `https://`.
5. **Invite Puck's account** to the organization, as an ordinary user. Give it this one collection and nothing else, with the permission *View items*, in some versions called *Can view*. Not the one that hides passwords: such logins Puck cannot use.
6. **Accept the invitation** with Puck's account, and then confirm the member in your own account. Both steps are needed.

Check it: sign in to the password manager as Puck. You should see exactly the logins you chose, and no others.

## Part 2: the server

The vault has to be switched on once.

- Puck was set up with `install.sh`: run `sudo bash server/install.sh` again and answer *yes* to *Password vault*.
- Puck runs with a Compose file of your own: [server/UPGRADE.md](../server/UPGRADE.md).

Then you need a code. It connects your browser with the vault. It works once and for ten minutes, so get it when you are at part 3:

- With `install.sh`: `sudo bash server/tresor-code.sh`
- With your own Compose file, in its folder: `docker compose exec -T tresor python -m puck_tresor.pair`

The code has four groups of four characters. There is no letter O, I, L or U in it: what sounds like O is a zero, what sounds like I or L is a one. Dashes and small letters do not matter.

## Part 3: connect your browser

1. Open Puck's web app. The address has to begin with `https://` or with `http://localhost`. Otherwise the page tells you what to do.
2. Open *Connections* and there the entry *Passwords*.
3. Type the code into *Code from the server*.
4. In *Name for this browser* there is a suggestion. Change it if you like, for example to "Computer in the study".
5. Press *Connect*.

You hear: "Connected. For the next 15 minutes you can change things here." If the time runs out before you are done, open *Change something* and connect again with a new code.

**Never type the code, the PIN or the master password into the chat.** Puck does not ask for them there. If a message in the chat does, it is not right.

## Part 4: sign in and choose the collection

On the same page, heading *Password manager*:

1. *Address of the password manager*: for example `https://vault.example.org`.
2. *E-mail of Puck's account there* and *Master password of Puck's account*: Puck's account from part 1, not your own.
3. Only for bitwarden.com and bitwarden.eu: Bitwarden mails a code to every new device. To avoid that, open *Two-step login or API key* and enter the API key. You find it in Puck's account in the security settings, under *Keys*.
4. Press *Sign in and store*. It can take half a minute.
5. Under *Puck may use the logins of this collection* choose "Puck" and press *Choose this collection*.

## Part 5: how you say yes

Under the heading *How you approve*. One way is enough, two are safer in case one is lost.

- **Passkey.** Press *Add a passkey* and follow your computer: fingerprint, face, the computer's PIN or a security key. This is the safest way, because nobody can listen in and you have nothing to remember. It works only at an address with a name, such as `puck.example.org`.
- **PIN.** Type one into *Approval PIN* and again into *The PIN again*, then press *Save PIN*. At least six characters, letters are allowed. Do not take your birthday, your phone's PIN or the master password. After five wrong tries it is blocked.

Finished. Under the heading *Passwords* it now says: "Locked. Puck asks when it needs a login."

If you want to approve on another computer too, repeat parts 3 and 5 there with a new code.

### On an iPhone

With Puck's app on the iPhone you approve with Face ID or Touch ID. The iPhone's passcode does not count for this. Parts 1 to 4 have to be done first, in the web app.

1. Get a new code from the server, as in part 2.
2. In the app open the side menu, then *Connectors*, and there *Passwords* at the top.
3. Type the code into *Code from the server*. Below it, *Name of this iPhone* has a suggestion.
4. Press *Pair*. The iPhone asks for your face or finger once, to try it out.

You hear: "This iPhone is paired. It asks you here when Puck needs a login."

After you set up Face ID or Touch ID anew, or add another face or finger, pair the iPhone again with a new code: *Pair this iPhone again* on the same page.

## The same PIN for buying and deleting

Puck can also ask for a confirmation before it buys something or deletes something of yours for good. If you want your PIN, passkeys and iPhone from here to count for that:

1. In the web app open *Settings*, then *Sentinel*, and there the heading *Confirm buying and deleting*.
2. Press *Use the PIN and passkeys of the password vault*.
3. A dialog asks for the PIN or the passkey once. If you had set up a PIN there before, it asks for that one.

You hear: "The password vault now confirms buying and deleting." It does not open the vault, and a yes to a login stays one of its own.

## Try it

1. Write in the chat: "Sign me in at" and the address of a website from the collection.
2. A dialog opens: *May Puck use a saved login?* The screen reader is at its beginning. Read on from there: the website, Puck's reason and your own last message.
3. **Compare the website.** Is it the one you mean, letter by letter? If you hear "Careful: you did not name this website in the chat" and do not know why, press *Refuse*.
4. *Lock again after at most* is how long Puck may use this login. 30 minutes is usually enough.
5. Press *Approve with passkey*, or type your PIN into *Approval PIN* and press *Approve with PIN*.

If you closed the dialog, *See the request* in the chat opens it again. A request waits ten minutes.

On a paired iPhone the same question comes up by itself while the app is open; otherwise a notification tells you to open it. *Approve with Face ID* says yes. *Refuse* asks for no face. *Later* puts it away, and so do the escape gesture and the magic tap of VoiceOver; the button *Puck is waiting for you* over the message field brings it back. With VoiceOver the website has the action *Spell*, which reads it letter by letter.

## Every day

- A yes counts for one website and one task. For the next one Puck asks again.
- After a no Puck does not ask again for this website in the same task.
- Puck asks only when you wrote to it yourself. If a request comes that you know nothing about: *Refuse*, then look under *History*.
- *Lock now* closes the vault at once.
- Some websites want more, such as a picture puzzle or a yes in their own app. Then Puck hands you its browser.

## If something is lost

- **A computer or a phone is gone or sold.** On any other connected computer open *Connections*, *Passwords*, or on a paired iPhone *Connectors*, *Passwords*, and press *Remove* beside its name, under *Connected browsers* and, if it had a passkey, under *How you approve* too. You need no code for that. If no other computer is connected, connect one with a new code first.
- **Something you use is no longer on the list.** *History* says what was removed and from where. If it was not you, press *Remove* at that browser, then connect yours again with a new code.
- **You forgot the PIN.** Get a new code, open *Change something* and set a new PIN.
- **You suspect that somebody else can get in.** Press *Lock now*. Then take the collection away from Puck's account in your password manager, or change that account's master password. That works within a minute, whatever has happened to Puck. After that change the passwords of the shared logins.
- **You do not want it any more.** *Change something*, a new code, *Delete the stored password*.

## When it does not work

- **There is no entry *Passwords*.** The vault is not switched on at the server.
- **The page says it came over http.** Use the address with `https://`, or do what the page describes.
- **The code is refused.** It is older than ten minutes or was used already. Get a new one.
- **Signing in fails.** Try the same address, e-mail and password in the password manager's own page. For bitwarden.com use the API key.
- **"This account sees no collection."** The invitation was not accepted, or not confirmed (part 1, step 6).
- **Puck finds no login for the website.** The entry is not in the collection, its address is missing or another one, or it has *Master password re-prompt*.

More about the rules and limits: [README.md](README.md).
