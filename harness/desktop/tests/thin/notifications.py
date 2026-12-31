"""Stands in for the desktop's notification service on a throwaway D-Bus (background.mjs).

Writes one JSON line per event to standard output, and presses the notification whose number comes
in on standard input.
"""

import json
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node><interface name="org.freedesktop.Notifications">
<method name="GetCapabilities"><arg direction="out" type="as"/></method>
<method name="GetServerInformation"><arg direction="out" type="s"/><arg direction="out" type="s"/>
<arg direction="out" type="s"/><arg direction="out" type="s"/></method>
<method name="Notify"><arg direction="in" type="s"/><arg direction="in" type="u"/>
<arg direction="in" type="s"/><arg direction="in" type="s"/><arg direction="in" type="s"/>
<arg direction="in" type="as"/><arg direction="in" type="a{sv}"/><arg direction="in" type="i"/>
<arg direction="out" type="u"/></method>
<method name="CloseNotification"><arg direction="in" type="u"/></method>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
</interface></node>"""
PATH, NAME = "/org/freedesktop/Notifications", "org.freedesktop.Notifications"
count = 0


def say(**event):
    print(json.dumps(event), flush=True)


def call(bus, _sender, _path, _interface, method, args, invocation):
    global count
    if method == "GetCapabilities":
        invocation.return_value(GLib.Variant("(as)", (["body", "actions"],)))
    elif method == "GetServerInformation":
        invocation.return_value(GLib.Variant("(ssss)", ("stub", "puck", "1", "1.2")))
    elif method == "Notify":
        # not the hints: they hold the picture, byte by byte
        replaces, title, body, actions = (args.get_child_value(i).unpack() for i in (1, 3, 4, 5))
        count += 1
        number = replaces or count
        invocation.return_value(GLib.Variant("(u)", (number,)))
        say(kind="shown", id=number, title=title, body=body, actions=actions)
    else:
        number = args.unpack()[0]
        invocation.return_value(None)
        say(kind="closed", id=number)
        bus.emit_signal(None, PATH, NAME, "NotificationClosed", GLib.Variant("(uu)", (number, 3)))


def pressed(channel, _condition):
    line = channel.readline()
    if not line:
        loop.quit()
        return False
    BUS.emit_signal(None, PATH, NAME, "ActionInvoked", GLib.Variant("(us)", (int(line), "default")))
    return True


BUS = Gio.bus_get_sync(Gio.BusType.SESSION)
BUS.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
Gio.bus_own_name_on_connection(
    BUS, NAME, Gio.BusNameOwnerFlags.REPLACE, lambda *_: say(kind="ready"), None
)
GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, pressed)
loop = GLib.MainLoop()
loop.run()
