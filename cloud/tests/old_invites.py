"""Invitations as a relay before 0.38 left them in its database: a code on an account and a
friend linked to it. Nothing makes them any more; what they brought is still kept, settled
and shown to the operator, so the tests put them there themselves."""

from __future__ import annotations

from nanomuse_cloud.service import Cloud


def code_for(cloud: Cloud, account_id: str) -> str:
    code = account_id[:8].upper()
    cloud.db.set_invite_code(account_id, code)
    return code


def link(cloud: Cloud, code: str, newcomer_id: str) -> None:
    inviter = cloud.db.account_by_invite_code(code)
    assert inviter is not None
    cloud.db.link_invite(inviter["id"], newcomer_id)
    cloud.db.add_event(inviter["id"], "invite.accepted", newcomer_id[:8])
    cloud.db.add_event(newcomer_id, "invite.used", inviter["id"][:8])
