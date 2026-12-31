"""The helper: Puck's hands on a computer whose owner uses the thin app.

Puck itself runs on a server. The helper sits on the person's computer, takes the calls that
server sends over the hub and carries them out there. It does not think: there is no model, no
agent loop and no key for either in it. Every step is judged here, by the rules of
:mod:`nanomuse.permissions`, whatever the server said about it: allowed, asked or refused.

``rules`` judges a step, ``box`` keeps a command away from what is closed, ``work`` carries a
step out, ``questions`` asks the person, ``core`` ties them together and ``__main__`` is the
program the app starts. The contract with the app and the server: docs/hub.md.
"""
