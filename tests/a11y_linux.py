"""Reads our windows through AT-SPI, as Orca does. Run with the system's python3.

usage: a11y_linux.py [seconds to look]. Fails if a control that takes the focus has no name.
"""
import sys, time
import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib

spoken = []
def heard(event):
    spoken.append((event.type, event.any_data if isinstance(event.any_data, str) else str(event.any_data)))
listener = Atspi.EventListener.new(heard)
for kind in ("object:announcement", "object:notification"):
    try:
        listener.register(kind)
    except GLib.Error as e:
        print("cannot listen to", kind, e.message)

NEED = {Atspi.Role.TEXT, Atspi.Role.ENTRY, Atspi.Role.PASSWORD_TEXT, Atspi.Role.COMBO_BOX, Atspi.Role.PUSH_BUTTON,
        Atspi.Role.CHECK_BOX, Atspi.Role.TREE_TABLE, Atspi.Role.TABLE, Atspi.Role.PROGRESS_BAR}
bad, controls = set(), {}


def look(node, depth=0, window=""):
    try:
        role, name = node.get_role(), node.get_name() or ""
        if role in (Atspi.Role.FRAME, Atspi.Role.DIALOG):
            window = name
        shown = node.get_state_set().contains(Atspi.StateType.SHOWING)
        if role in NEED and shown:
            controls[(window.split(" - ")[-1], node.get_role_name(), name)] = 1
            if not name:
                bad.add((window, node.get_role_name()))
        if role in (Atspi.Role.TREE_TABLE, Atspi.Role.TABLE):
            rows = [node.get_child_at_index(i).get_name() for i in range(min(node.get_child_count(), 8))]
            controls[(window.split(" - ")[-1], "cells", " | ".join(r or "" for r in rows))] = 1
            return
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child:
                look(child, depth + 1, window)
    except GLib.Error:
        pass  # it went away while we looked


end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 20)
context = GLib.MainContext.default()
while time.time() < end:
    desk = Atspi.get_desktop(0)
    for i in range(desk.get_child_count()):
        a = desk.get_child_at_index(i)
        if a and (a.get_name() or "").lower() not in ("", "at-spi-registryd"):
            look(a)
    stop = time.time() + .5
    while time.time() < stop:
        context.iteration(False); time.sleep(.01)
for c in controls:
    print(*c, sep=" / ")
print("SPOKEN:", spoken[:20])
print("WITHOUT A NAME:", sorted(bad))
sys.exit(1 if bad or not controls else 0)
