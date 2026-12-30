"""The download queue: files and folders collected from any folder or connection."""

import os
from dataclasses import dataclass

import wx

import client_core as core
import desktop
from ui_common import announce, ask, message


@dataclass(eq=False)
class Entry:
    connection: str
    path: str          # on the server, without a leading slash
    is_dir: bool
    size: int          # negative if the server does not tell it
    active: bool = False  # part of the download that is running
    error: str = ""    # why the last try failed

    @property
    def name(self):
        return self.path.rpartition("/")[2]

    @property
    def place(self):
        return f"{self.connection}: /{self.path.rpartition('/')[0]}"

    @property
    def state(self):
        return "In the running download" if self.active else \
            f"Failed: {self.error}" if self.error else "Waiting"


class DownloadQueue:
    def __init__(self):
        self.entries = []

    def add(self, connection, items):
        """items: (path, is a folder, size). Returns how many were not there yet."""
        there = {(e.connection, e.path) for e in self.entries}
        new = [Entry(connection, *i) for i in items if (connection, i[0]) not in there]
        self.entries += new
        return len(new)

    def remove(self, entries):
        """Everything except what is being downloaded now."""
        self.entries = [e for e in self.entries if e.active or e not in entries]

    def move(self, entries, step):
        """step: -1 is up, 1 is down. Several entries move together. True if any moved."""
        order = self.entries if step < 0 else self.entries[::-1]
        moved = False
        for i in range(1, len(order)):
            if order[i] in entries and order[i - 1] not in entries:
                order[i - 1], order[i] = order[i], order[i - 1]
                moved = True
        self.entries = order if step < 0 else order[::-1]
        return moved

    def rename_connection(self, old, new):
        for e in self.entries:
            if e.connection == old:
                e.connection = new

    def forget_connection(self, name):
        self.remove([e for e in self.entries if e.connection == name])


def local_names(entries):
    """A name on this computer for each entry. No two are the same."""
    used, names = set(), []
    for e in entries:
        name = core.safe_name(e.name)
        start, end = (name, "") if e.is_dir else os.path.splitext(name)
        number = 1
        while name.casefold() in used:
            number += 1
            name = f"{start} ({number}){end}"
        used.add(name.casefold())
        names.append(name)
    return names


def items_text(n):
    return f"{n} item{'' if n == 1 else 's'}"


class QueueDialog(wx.Dialog):
    """Look at the queue and change it. Returns wx.ID_OK to download everything."""

    def __init__(self, parent, queue, size_text, is_running):
        super().__init__(parent, title="Download queue",
                         size=wx.ScreenDC().FromDIP(wx.Size(820, 480)),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.queue, self.size_text, self.is_running = queue, size_text, is_running
        self.shown = []  # the entries in the list, row by row
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="&Files and folders in the queue:"), 0, wx.ALL, 8)
        self.list = desktop.ReportList(self, style=wx.LC_REPORT)
        for i, (name, width) in enumerate((("Name", 240), ("Type", 70), ("Size", 90),
                                           ("From", 210), ("State", 170))):
            self.list.InsertColumn(i, name, width=self.FromDIP(width))
        self.list.Bind(wx.EVT_KEY_DOWN, self.on_list_key)
        s.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self, label="&Total:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.total = wx.TextCtrl(self, style=wx.TE_READONLY)
        row.Add(self.total, 1)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for label, action in (("&Download all...", self.on_download),
                              ("Move &up", lambda: self.move(-1)),
                              ("Move do&wn", lambda: self.move(1)),
                              ("&Remove", self.remove), ("&Empty the queue...", self.clear)):
            b = wx.Button(self, label=label)
            b.Bind(wx.EVT_BUTTON, lambda e, a=action: a())
            row.Add(b, 0, wx.RIGHT, 8)
        row.Add(wx.Button(self, wx.ID_CANCEL, "Close"))
        s.Add(row, 0, wx.ALL, 8)
        self.SetSizer(s)
        self.refresh()
        self.CentreOnParent()
        self.list.SetFocus()

    def refresh(self, select=None):
        """Show the queue again. select: entries, or the user stays at the same place."""
        at = max(0, self.list.GetFocusedItem())
        here = self.shown[at] if at < len(self.shown) else None
        select = self.selected() if select is None else select
        self.shown = list(self.queue.entries)
        self.list.Freeze()
        self.list.DeleteAllItems()
        for i, e in enumerate(self.shown):
            self.list.InsertItem(i, e.name)
            for column, text in enumerate(("Folder" if e.is_dir else "File",
                                           "" if e.is_dir else self.size_text(e.size),
                                           e.place, e.state), 1):
                self.list.SetItem(i, column, text)
        self.list.Thaw()
        if self.shown:
            rows = [i for i, e in enumerate(self.shown) if e in select]
            at = self.shown.index(here) if here in self.shown else min(at, len(self.shown) - 1)
            for i in rows or [at]:
                self.list.Select(i)
            self.list.Focus(at)
            self.list.EnsureVisible(at)
        text = self.total_text()
        if self.total.GetValue() != text:
            self.total.SetValue(text)

    def total_text(self):
        if not self.shown:
            return "The queue is empty"
        folders = sum(e.is_dir for e in self.shown)
        unknown = sum(not e.is_dir and e.size < 0 for e in self.shown)
        text = items_text(len(self.shown))
        if folders < len(self.shown):
            text += f", {self.size_text(sum(max(0, e.size) for e in self.shown if not e.is_dir))}"
        left_out = [f"{n} {word}{'' if n == 1 else 's'}" for n, word in
                    ((folders, "folder"), (unknown, "file of unknown size")) if n]
        left_out = [t.replace("file of unknown sizes", "files of unknown size") for t in left_out]
        return text + (f", not counting {' and '.join(left_out)}" if left_out else "")

    def selected(self):
        return [e for i, e in enumerate(self.shown) if self.list.IsSelected(i)]

    def need_selection(self):
        found = self.selected()
        if not found:
            message(self, "Select something in the list first." if self.shown else
                    "The queue is empty.")
        return found

    def move(self, step):
        chosen = self.need_selection()
        if not chosen:
            return
        if not self.queue.move(chosen, step):
            announce(self, "Already at the top" if step < 0 else "Already at the bottom")
            return
        self.refresh(chosen)
        what = chosen[0].name if len(chosen) == 1 else items_text(len(chosen))
        announce(self, f"{what}, now {self.shown.index(chosen[0]) + 1} of {len(self.shown)}")

    def remove(self):
        chosen = self.need_selection()
        if chosen:
            self.take_out(chosen)

    def clear(self):
        if not self.shown:
            message(self, "The queue is empty.")
        elif ask(self, "Remove everything from the queue? No files are deleted."):
            self.take_out(self.shown)

    def take_out(self, entries):
        busy = sum(e.active for e in entries)
        self.queue.remove(entries)
        self.refresh([])
        text = f"{items_text(len(entries) - busy)} removed, {len(self.shown)} left"
        if busy:
            text += f". {items_text(busy)} cannot be removed while the download is running"
        announce(self, text)

    def on_download(self):
        if self.is_running():
            message(self, "A transfer is already running. Wait for it to finish, or cancel it first. "
                          "The queue is kept.")
        elif not self.shown:
            message(self, "The queue is empty.")
        else:
            self.EndModal(wx.ID_OK)

    def on_list_key(self, event):
        key = event.GetKeyCode()
        if event.GetModifiers() == wx.MOD_CONTROL and key == ord("A"):
            for i in range(self.list.GetItemCount()):
                self.list.Select(i)
            announce(self, f"{len(self.shown)} selected")
        elif event.GetModifiers() == wx.MOD_ALT and \
                key in (wx.WXK_UP, wx.WXK_DOWN, wx.WXK_NUMPAD_UP, wx.WXK_NUMPAD_DOWN):
            self.move(-1 if key in (wx.WXK_UP, wx.WXK_NUMPAD_UP) else 1)
        elif not event.HasAnyModifiers() and key in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
            self.remove()
        else:
            event.Skip()
