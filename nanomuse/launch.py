"""The container's first step: take what only root may read, then become Puck.

Whatever a user can read, every program of that user can: a file, the environment of any
process, of ``tini`` and of a ``docker compose exec`` too. So the commands the agent runs get a
user of their own (nanomuse/apart.py; ``NANOMUSE_COMMANDS_AS``, empty: Puck's user), and the
key to the password guard (tresor/README.md) is a file for root. With ``NANOMUSE_RUN_AS`` set
the container starts as root; this step reads the file, gives root up for good and goes on as
Puck in the same process. The key is in no environment, no argument and no open file.

The image starts it with ``python -I``. Otherwise Python would load ``usercustomize`` from the
home folder and modules from the current one, and a command could leave code there that runs
inside Puck, or as root, at the next start.

Before that it sets the rules that keep those commands out of the home network, when they are
wanted, and gives up the right to change them (nanomuse/fence.py).

Nothing but the standard library is imported before root is gone.
"""

from __future__ import annotations

import os
import sys

KEY_FILE = "/run/tresor/token"


def _give_up_root(user: str, group: str = "") -> None:
    if sys.platform == "linux":
        import grp
        import pwd

        account = pwd.getpwnam(user)
        if account.pw_uid == 0:
            raise SystemExit("nanomuse: NANOMUSE_RUN_AS has to name an ordinary user")
        os.setgroups([grp.getgrnam(group).gr_gid] if group else [])
        os.setresgid(account.pw_gid, account.pw_gid, account.pw_gid)
        os.setresuid(account.pw_uid, account.pw_uid, account.pw_uid)
        if os.geteuid() != account.pw_uid or 0 in os.getresuid() or 0 in os.getresgid():
            raise SystemExit("nanomuse: could not give up root")
        os.environ.update(HOME=account.pw_dir, USER=user, LOGNAME=user)
    else:
        raise SystemExit("nanomuse: NANOMUSE_RUN_AS is for the container")


def main() -> None:
    user = os.environ.get("NANOMUSE_RUN_AS", "")
    if user and sys.platform != "win32" and os.geteuid() == 0:
        # before the key is read: the helper that starts the agent's commands stays root
        # and has no use for it (nanomuse/apart.py)
        agent = os.environ.get("NANOMUSE_COMMANDS_AS", "agent")
        group = ""
        if agent:
            if not sys.flags.isolated:
                raise SystemExit("nanomuse: start it with python -I")
            import grp
            import pwd
            from pathlib import Path

            from nanomuse import apart, fence

            config = Path(os.environ.get("NANOMUSE_CONFIG", "config/config.toml"))
            offline = next((g.gr_gid for g in grp.getgrall() if g.gr_name == apart.OFFLINE), 0)
            refused = fence.set_up(
                pwd.getpwnam(agent).pw_uid, config, pwd.getpwnam(user).pw_uid, offline
            )
            if fence.state().state != "on":
                offline = 0  # no rules, so a command without the network cannot be had
            # from here on nobody in the container can change those rules
            fence.give_up()
            apart.start(agent, user, refused, offline)
            group = apart.GROUP
        key = ""
        # only an isolated Python: without -I its modules could be the agent's
        if sys.flags.isolated:
            try:
                with open(KEY_FILE, encoding="ascii") as file:
                    key = file.read(200).strip()
            except (OSError, ValueError):
                pass
        _give_up_root(user, group)
        if group:
            # Puck and the agent's user share the workspace, and nothing with anybody else
            os.umask(0o007)
        if key:
            from nanomuse import tresor

            tresor.keep_key(key)
    from nanomuse.cli import app

    app()


if __name__ == "__main__":
    main()
