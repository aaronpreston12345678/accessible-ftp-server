"""The transfer window: what is being copied, how far it is, and the result."""

import wx

import desktop
from ui_common import message


def describe(names):
    """Names for a title or a notification: "a.txt, b.txt and 3 more"."""
    if len(names) <= 3:
        return ", ".join(names)
    return f"{names[0]}, {names[1]} and {len(names) - 2} more"


def time_text(seconds):
    if seconds < 60:
        n, unit = max(1, int(seconds)), "second"
    elif seconds < 3600:
        n, unit = round(seconds / 60), "minute"
    else:
        n, unit = round(seconds / 3600), "hour"
    return f"about {n} {unit}{'' if n == 1 else 's'} left"


class TransferFrame(wx.Frame):
    """Closing this window never cancels: only the Cancel button does."""

    app_title = "Accessible FTP Client"

    def __init__(self, icon, title, names, route, folder, on_cancel, on_tray, on_closed):
        super().__init__(None, title=title, size=wx.ScreenDC().FromDIP(wx.Size(620, 440)))
        self.SetIcon(icon)
        self.folder, self.on_closed = folder, on_closed
        self.running = True
        self.failed = set()  # rows that failed while the others go on
        root = wx.Panel(self)
        s = wx.BoxSizer(wx.VERTICAL)

        def text(label, value):
            s.Add(wx.StaticText(root, label=label), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
            box = wx.TextCtrl(root, value=value, style=wx.TE_READONLY)
            s.Add(box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            return box
        self.progress = text("&Progress:", "Starting")
        s.Add(wx.StaticText(root, label="Progress bar:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.gauge = wx.Gauge(root, range=100)
        s.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        text("F&rom and to:", route)
        s.Add(wx.StaticText(root, label="&Files and folders:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.list = desktop.ReportList(root, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list.InsertColumn(0, "Name", width=self.FromDIP(400))
        self.list.InsertColumn(1, "State", width=self.FromDIP(150))
        for i, name in enumerate(names):
            self.list.InsertItem(i, name)
            self.list.SetItem(i, 1, "Waiting")
        self.list.Select(0)
        self.list.Focus(0)
        s.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        row = wx.BoxSizer(wx.HORIZONTAL)

        def button(label, action):
            b = wx.Button(root, label=label)
            b.Bind(wx.EVT_BUTTON, lambda e: action())
            row.Add(b, 0, wx.RIGHT, 8)
            return b
        self.tray_button = button("Continue in the system &tray", on_tray)
        self.cancel_button = button("&Cancel transfer", on_cancel)
        self.folder_button = button("&Open the download folder", self.open_folder)
        self.folder_button.Hide()
        self.close_button = button("Close t&his window", self.Close)
        s.Add(row, 0, wx.ALL, 8)
        root.SetSizer(s)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        desktop.name_controls(self)
        self.CentreOnScreen()
        self.progress.SetFocus()

    def set_text(self, text):
        if self.progress.GetValue() != text:
            at = self.progress.GetInsertionPoint()  # someone may be reading it
            self.progress.SetValue(text)
            self.progress.SetInsertionPoint(min(at, len(text)))

    def set_state(self, row, state):
        if self.list.GetItemText(row, 1) != state:
            self.list.SetItem(row, 1, state)

    def update(self, percent, text, finished, state):
        """finished: how many items are done. state: of the item after those."""
        self.gauge.SetValue(percent)
        self.set_text(text)
        for i in range(finished):
            self.set_state(i, "Failed" if i in self.failed else "Finished")
        if finished < self.list.GetItemCount():
            self.set_state(finished, state)

    def finish(self, title, text, state):
        """state: "Finished", or what happened to the item that was being copied."""
        self.running = False
        self.SetTitle(title)
        self.set_text(text)
        self.gauge.SetValue(100 if state == "Finished" else 0)
        for i in range(self.list.GetItemCount()):
            if i in self.failed:
                self.set_state(i, "Failed")
            elif state == "Finished":
                self.set_state(i, state)
            elif self.list.GetItemText(i, 1) == "Waiting" and i:
                self.set_state(i, "Not started")
            elif self.list.GetItemText(i, 1) != "Finished":
                self.set_state(i, state)
        # A disabled button must not keep the focus.
        if wx.Window.FindFocus() in (self.cancel_button, self.tray_button):
            self.close_button.SetFocus()
        self.cancel_button.Hide()
        self.tray_button.Hide()
        self.folder_button.Show(bool(self.folder))
        self.close_button.GetParent().Layout()

    def open_folder(self):
        try:
            desktop.open_folder(self.folder)
        except OSError as e:
            message(self, f"The folder could not be opened. {e.strerror}", wx.ICON_ERROR)

    def on_char(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.Close()
        else:
            event.Skip()

    def on_close(self, event):
        self.Hide()
        self.on_closed()
