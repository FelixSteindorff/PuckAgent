# Approving on the iPhone

**State: built, and tried in the simulator only.** The simulator imitates Face ID and cannot bind a key to a face, so [what only a real iPhone shows](#what-only-a-real-iphone-shows) is still open. This page says how the iPhone app answers a request of the [password vault](README.md) so that neither the server nor the relay ever holds something that can approve. How to set it up: [SETUP.md](SETUP.md#on-an-iphone).

## In short

- The iPhone makes a key in its Secure Enclave, the chip that lets no key out. Every use of it takes Face ID or Touch ID.
- The guard gets the public half once, while the person types the code from the server into the app.
- To approve, the app shows the request as the guard wrote it, and the key signs exactly that text after Face ID. The guard checks the signature.
- No PIN and no password is typed for that, so none can be seen on the way. What the app sends is also sealed for the guard, so the relay does not even learn which website it is.

## Who can do what

| | sees | can do | cannot do |
|---|---|---|---|
| Relay | which device talks to which, when, how large; that a request is waiting; whether the vault is open or set up; the guard's public key | delay or drop messages | read the website, the reason, the answer; approve |
| Puck's server | the same, and the website and the reason, because it asked | the same, and ask | approve, change the vault |
| Apple, for a notification | the notification's text, which names no website and no reason | delay or drop it | anything else |
| iPhone, locked or without the right face | | nothing | approve |
| Guard | everything about the request | open the vault after a valid signature | |

A relay or a Puck that somebody has taken over can therefore stop approvals, but not make one. It cannot replay an old one either: each request has a random number, its own id, the guard's id and an end, and all of that is in the signed text.

## Decided

1. **Face ID or Touch ID only, never the iPhone's passcode.** The passcode is what a thief sees over somebody's shoulder. Who cannot use either approves in the web app with a passkey or the PIN.
2. **After a new face or finger, pair again.** Whoever knows the passcode and adds their own face makes the key useless.
3. **Removing a device takes no code**, only a connected browser or app. Adding one always takes a code from the server.
4. **Account, collection, PIN and passkeys are set up in the web app.** The iPhone shows them and does not change them.

## The parts

All in `android/src/ios/NanoMuse/`:

| File | What it does |
|---|---|
| `PuckTresorSeal.swift` | sealing and the text to sign, checked against `tests/examples.json`, which the guard and the web app are checked against too |
| `PuckTresorKey.swift` | the key in the Secure Enclave and what the keychain keeps |
| `PuckTresor.swift` | the calls to the guard, the request, what is open and what was put off |
| `PuckTresorSheet.swift` | the question, and putting it over whatever is on the screen |
| `PuckTresorPage.swift` | *Connectors*, *Passwords*: pairing, state, lock, remove |

At Puck only the hub calls `tresor.status` and `tresor.person` ([docs/hub.md](../docs/hub.md)), which pass sealed messages on, and `vault_waits` in the rooms ([docs/cloud.md](../docs/cloud.md)), the time since when a request is open. It tells an open app within seconds to look, with every version of the relay. A closed app gets a notification.

## The key

```
SecAccessControl: kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly
                  [.privateKeyUsage, .biometryCurrentSet]
SecureEnclave.P256.Signing.PrivateKey(dataRepresentation:, authenticationContext:)
```

- `ThisDeviceOnly`: in no backup, not in iCloud Keychain, not moved to a new iPhone.
- `WhenPasscodeSet`: switching the passcode off deletes it.
- `biometryCurrentSet`: only the faces or fingers that were set up when the key was made.
- A new `LAContext` for every approval, `touchIDAuthenticationAllowableReuseDuration` 0, so one look approves one request.
- `BiometricAuth`, which locks the app, is not used for this: it gives the app a yes or no, which a changed app could skip, and it accepts the passcode. Here the signature itself depends on the face.

What the enclave gives back as `dataRepresentation` is an encrypted handle and no key. It lies in the keychain beside:

- `client`, the word that lets this app see requests. It cannot approve.
- the guard's `id` and public `key`, from the pairing. **Never taken from Puck again:** a guard that cannot open what was sealed for that key means "this is not the vault you paired with", and the app says so.

There is one entry for each account, on this device only, readable only while it is unlocked, never in `UserDefaults`, a log or a synchronised setting. The agent has no tool for it.

A simulator has no passcode and its enclave refuses such a key. There, and only there (`#if targetEnvironment(simulator)`), the app asks for the face itself and uses a key without that condition.

## How it goes

### Pairing

1. The person gets a code on the server (`tresor-code.sh`) and opens *Passwords* in the app, under *Connectors*.
2. The app makes the key and signs one test text. That shows the person what will happen, and an iPhone without Face ID does not use the code up.
3. The app asks `tresor.status` for the guard's key and sends the sealed `pair` with the code. Only the guard, which knows the code, can answer. The code has 80 bits and lasts ten minutes, so somebody in between who offers a false key cannot find it out by trying.
4. The app sends the public half of its key as `change`, `what: "device"`.

### Approving

1. A request comes. The open app sees `vault_waits`; the closed one gets a notification that names neither the website nor the reason. There is no approving from the notification: it could not show the whole request.
2. If the app lock is on, that comes first. The app asks `state`, sealed, and gets the request as text.
3. It checks before it shows anything: `guard` is the paired one, `until` is not over, all fields are there. Otherwise it shows only the reason why not.
4. The sheet: website, a warning if the person did not name it, Puck's reason, their own last message, page, for how long. Then *Approve with Face ID*, *Refuse* and *Later*.
5. *Approve* signs **the same string** that was shown, not the fields put together again. Face ID, with "Approve the login for shop.com" as its sentence.
6. `decide`, sealed. The guard checks and opens the vault, which can take some seconds. The app says "Approved for shop.com." or why not.

*Refuse* needs no Face ID: saying no must be easy. After *Later* a button over the message field opens the sheet again. Answered somewhere else, the sheet goes and the app says so. An iPhone that is not paired shows the button too; it leads to the page for pairing.

### VoiceOver

- The sheet's title is a heading and gets the focus. Next in order: website, warning, reason, own message, page, duration, *Approve*, *Refuse*, *Later*.
- The website has an action *Spell*, because `shop.com` and `sh0p.com` sound nearly the same.
- *Approve* works only after the sheet has stood for about a second, so that a finger that is still somewhere does not approve.
- The magic tap and the escape gesture mean *Later*, never *Approve*.
- The result is announced once the sheet has gone. A failed Face ID says what to do next and gets the focus.
- With large text the buttons stand below each other and scroll with the request.

## When the iPhone is lost

What the finder has: a locked phone, whose key works with one face only. Even with the passcode they cannot approve, and adding their own face destroys the key. With the passcode they can open the app, though, if its lock is off, and see or refuse requests, lock the vault, and take other devices off the list.

What the person does, in this order:

1. In a connected browser: *Lock now*, then *Remove* at the iPhone. That takes no code.
2. In the account, sign the iPhone's session out. Then it cannot reach the hub at all.
3. With no other device: on the server, a new code, a new browser, *Remove* there. The vault always stays reachable for whoever has the server.
4. If in doubt, in the password manager take the collection away from Puck's account.

A new iPhone from a backup has no key and no `client` and has to be paired. If the iPhone was the only way to approve and web approval is off, a code from the server is the only way back; the page says so.

## What stays

- The app can only show what the guard says, and the guard believes Puck about which page is open ([limits](README.md#what-it-does-not-protect-from)). It takes away the weakness that a taken-over Puck could show a false page to approve in, because the app does not come from Puck's server.
- The guard cannot check that a key really is in a Secure Enclave. It trusts whoever has the code. Apple's App Attest could prove it, but takes Apple's servers and binds the guard to one app id. Not worth it for a vault of one's own.
- A changed app on a phone somebody else controls could show one website and sign another. Nobody can rule that out from outside.
- Face ID needs somebody to look at the phone, or with the attention check off only the face. An approval while asleep is therefore possible in theory. Refusing by default after ten minutes does not change that.

## What only a real iPhone shows

To try with a throwaway vault before relying on it: approve, refuse, *Later*; a wrong face; Face ID blocked after too many tries; a new face added; the passcode switched off; a request while the app is closed; the app lock on; no network; answered in the web app meanwhile; removed meanwhile; restored from a backup.
