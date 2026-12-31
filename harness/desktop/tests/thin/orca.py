"""What a screen reader gets from the thin app, read and operated through AT-SPI (see orca.sh)."""

import os
import subprocess
import sys
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

PART, LINK, *PROGRAM = sys.argv[1:]


def nodes(root=None):
    """Every node of the app with (role, name), the window first."""
    found = []
    # libatspi learns of new windows and changed names from events, and this script has no main loop
    while GLib.MainContext.default().iteration(False):
        pass
    todo = [root] if root else []
    if not todo:
        desktop = Atspi.get_desktop(0)
        for i in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(i)
            if app is not None and app.get_name() in (os.path.basename(PROGRAM[0]), "Puck"):
                todo.append(app)
    while todo:
        node = todo.pop(0)
        try:
            node.clear_cache_single()
            found.append((node.get_role_name(), node.get_name() or "", node))
            todo.extend(
                c for c in (node.get_child_at_index(i) for i in range(node.get_child_count())) if c
            )
        except Exception:  # noqa: BLE001 - a page that is just being replaced
            continue
    return found


def wait(what, find, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        hit = find()
        if hit:
            print(f"ok - {what}", flush=True)
            return hit
        time.sleep(0.3)
    print(f"not ok - {what}")
    desktop = Atspi.get_desktop(0)
    print(
        "    apps:",
        [desktop.get_child_at_index(i).get_name() for i in range(desktop.get_child_count())],
    )
    for role, name, _ in nodes():
        print(f"    {role}: {name}")
    with open(LOG.name) as f:
        print(f.read()[-1500:])
    with open(os.path.join(os.environ["PUCK_PREVIEW_HOME"], "desktop.log")) as f:
        print(f.read()[-1500:])
    sys.exit(1)


def find(role, name="", focused=False):
    for r, n, node in nodes():
        if r in role.split("|") and name in n:
            if not focused or node.get_state_set().contains(Atspi.StateType.FOCUSED):
                return node
    return None


def press(node):
    node.get_action_iface().do_action(0)


#: the main window, on the address page or with the web app
MAIN = "^(.* · )?Puck$|^Mit deinem Puck verbinden$"


def keys(*what, title=MAIN):
    """Real key presses in the throwaway screen; there is no window manager to give the focus."""
    shown = subprocess.run(
        ["xdotool", "search", "--onlyvisible", "--name", title],
        capture_output=True,
        text=True,
    )
    subprocess.run(["xdotool", "windowfocus", "--sync", shown.stdout.split()[0]], check=True)
    subprocess.run(["xdotool", *what], check=True)


def start():
    app = subprocess.Popen(PROGRAM, stdout=subprocess.DEVNULL, stderr=LOG)
    # libatspi sees only programs that registered before it was asked first
    RUNNING.append(app)
    time.sleep(4)
    Atspi.init()
    return app


def small_windows():
    """Settings, find, downloads, About and the word about closing: named, described, by keyboard."""
    main = MAIN
    keys("key", "ctrl+comma", title=main)
    wait("settings: the heading", lambda: find("heading", "Einstellungen dieser App"))
    switches = {
        "Weiterlaufen, wenn das Fenster": True,
        "Mit dem Computer starten": False,
        "Mitteilungen zeigen": True,
        "Puck von überall": False,
        "Symbol in der Leiste": True,
        "Melden, wenn eine neue Fassung": True,
        "Puck darf diesen Rechner benutzen": False,
    }
    wait("settings: the first switch has the focus", lambda: find("check box", "Weiter", True))
    for name, on in switches.items():
        box = wait(f"settings: {name}", lambda name=name: find("check box", name))
        checked = box.get_state_set().contains(Atspi.StateType.CHECKED)
        if checked != on or not box.get_description():
            sys.exit(f"not ok - {name}: on={checked}, says {box.get_description()!r}")
    wait("settings: the list of keys has its name", lambda: find("combo box", "Taste"))
    wait(
        "settings: notifications come",
        lambda: (
            "Puck meldet Antworten" in find("check box", "Mitteilungen zeigen").get_description()
        ),
    )
    keys("key", "Escape", title="^Einstellungen dieser App")
    wait("settings: closed with Escape", lambda: not find("heading", "Einstellungen dieser App"))

    keys("key", "ctrl+f", title=main)
    wait("find: the field has its label and the focus", lambda: find("entry", "Text", True))
    keys("type", "Puck", title="^Auf der Seite suchen")
    keys("key", "Return", title="^Auf der Seite suchen")
    wait("find: the result is said", lambda: find("static|label|status bar|notification", " von "))
    keys("key", "Escape", title="^Auf der Seite suchen")
    wait("find: closed with Escape", lambda: not find("entry", "Text", True))

    keys("key", "ctrl+j", title=main)
    wait("downloads: the heading", lambda: find("heading", "Downloads"))
    keys("key", "Escape", title="^Downloads")
    wait("downloads: closed with Escape", lambda: not find("heading", "Downloads"))

    # by keyboard: the menu Hilfe, and About is its last entry
    keys("key", "alt+h", title=main)
    time.sleep(1)
    subprocess.run(["xdotool", "key", "Up"], check=True)
    time.sleep(0.5)
    subprocess.run(["xdotool", "key", "Return"], check=True)
    ok = wait("about: OK has the focus", lambda: find(BUTTON, "OK", True))
    if "Build" not in ok.get_description():
        sys.exit(f"not ok - about says the version: {ok.get_description()!r}")
    keys("key", "Return", title="^Über Puck$")
    wait("about: closed", lambda: not find(BUTTON, "OK"))

    keys("key", "ctrl+w", title=main)
    first = wait(
        "closing: the word about it, with the focus on the first button",
        lambda: find(BUTTON, "Weiterlaufen lassen", True),
    )
    if "bleibt im Hintergrund" not in first.get_description():
        sys.exit(f"not ok - the button carries the text: {first.get_description()!r}")
    press(find(BUTTON, "Puck beenden"))


LOG = open(os.path.join(os.environ["WORK"], "app.log"), "w")  # noqa: SIM115
RUNNING = []
BUTTON = "push button|button"
if PART == "online":
    app = start()
    try:
        wait("the window is called Puck", lambda: find("frame", "Puck"))
        wait(
            "the address page has its heading", lambda: find("heading", "Mit deinem Puck verbinden")
        )
        field = wait(
            "the field has its label and the focus",
            lambda: find("entry", "Adresse oder Anmeldelink", focused=True),
        )
        wait(
            "the menu bar is there, in German",
            lambda: all(
                find("menu item|menu|push button|button", n)
                for n in ("Puck", "Bearbeiten", "Ansicht", "Hilfe")
            ),
        )

        press(find(BUTTON, "Verbinden"))
        wait(
            "an empty address is announced as an alert",
            lambda: any(
                "Gib zuerst eine Adresse ein" in n
                for a in nodes()
                if a[0] in ("alert", "notification")
                for _, n, _ in nodes(a[2])
            ),
        )

        # from here on by keyboard alone, as a person with a screen reader does it
        keys("type", LINK)
        keys("key", "Return")
        wait(
            "the page of the server is there",
            lambda: (
                find("heading|landmark|document web")
                and not find("heading", "Mit deinem Puck")
                and len(nodes()) > 30
                and find(BUTTON)
            ),
        )
        time.sleep(3)
        tree = nodes()
        print(
            f"# server's page: {len(tree)} nodes, {sum(r == 'heading' for r, _, _ in tree)} headings, {sum(r in BUTTON.split('|') for r, _, _ in tree)} buttons"
        )
        print("# title:", next(n for r, n, _ in tree if r == "frame"))
        unnamed = [
            r for r, n, _ in tree if r in ("push button", "button", "link", "entry") and not n
        ]
        print(f"# controls without a name: {len(unnamed)}")
        total = 0
        home = os.environ["PUCK_PREVIEW_HOME"]
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    line = f.read().decode(errors="replace")
                if int(pid) != app.pid and home not in line:
                    continue
                with open(f"/proc/{pid}/smaps_rollup") as f:
                    total += next(int(x.split()[1]) for x in f if x.startswith("Pss:"))
            except (OSError, StopIteration):
                continue
        print(f"# memory of the app with this page: {total // 1024} MB (sum of Pss)")
        small_windows()
        app.wait(15)
        print("ok - Quit from the first-close window ends the app")
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(15)
else:
    app = start()
    try:
        wait(
            "without a server: heading of the app's own page",
            lambda: find("heading", "Keine Verbindung zu deinem Puck"),
        )
        button = wait(
            "Try again has the focus", lambda: find(BUTTON, "Erneut versuchen", focused=True)
        )
        if "antwortet niemand" not in (button.get_description() or ""):
            sys.exit(f"not ok - the button carries the reason: {button.get_description()!r}")
        print("ok - the button carries the reason")
        wait("Change address is there", lambda: find(BUTTON, "Adresse ändern"))
    finally:
        app.terminate()
        app.wait(15)
