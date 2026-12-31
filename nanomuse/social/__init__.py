"""Mastodon and Bluesky, spoken to directly (docs/app.md, *Connectors*).

Neither has an MCP server of its own, and the ones others publish are small programs of single
authors that would hold a token able to post in somebody's name. So the runtime brings the few
tools an assistant needs itself. To the rest of the runtime they look like the tools of any
connected server: the same switch for reading only, the same questions before anything is
published, the same page to connect and disconnect them.
"""
