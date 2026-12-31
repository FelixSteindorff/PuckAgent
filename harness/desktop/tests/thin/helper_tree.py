"""What a screen reader finds in one window of the app: ``role | name | focused | description``, one a
line, for the window whose title starts with the words given (helper.mjs)."""

import sys
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

wanted = sys.argv[1]


def below(node):
    node.clear_cache_single()
    yield node
    for i in range(node.get_child_count()):
        child = node.get_child_at_index(i)
        if child is not None:
            yield from below(child)


for _ in range(40):
    while GLib.MainContext.default().iteration(False):
        pass
    desktop = Atspi.get_desktop(0)
    frames = []
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app is not None:
            frames += [app.get_child_at_index(k) for k in range(app.get_child_count())]
    for frame in frames:
        try:
            if frame is None or not (frame.get_name() or "").startswith(wanted):
                continue
            found = [
                " | ".join(
                    (
                        n.get_role_name(),
                        (n.get_name() or "").replace("\n", " "),
                        "focused" if n.get_state_set().contains(Atspi.StateType.FOCUSED) else "",
                        (n.get_description() or "").replace("\n", " "),
                    )
                )
                for n in below(frame)
            ]
        except GLib.Error:  # a page that is just being drawn
            continue
        if sum(line.startswith(("push button", "button")) for line in found) >= 2:
            print("\n".join(found))
            sys.exit()
    time.sleep(0.25)
sys.exit(f"no window {wanted!r}")
