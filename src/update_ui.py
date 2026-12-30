"""Asks about updates in the background and tells the user about a new version."""

import threading
import time
import webbrowser

import wx

import server_core as core
import updates
from ui_common import announce, message, title_for

DAY = 24 * 60 * 60


class UpdateDialog(wx.Dialog):
    def __init__(self, parent, version, notes):
        super().__init__(parent, title=f"Version {version} is available",
                         size=wx.ScreenDC().FromDIP(wx.Size(600, 400)),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="&What is new:"), 0, wx.ALL, 8)
        box = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, value=(
            f"Version {version} is available. You have version {core.APP_VERSION}.\n\n{notes}"))
        s.Add(box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        yes = wx.Button(self, label="&Open the download page")
        yes.Bind(wx.EVT_BUTTON, lambda e: (webbrowser.open(updates.page()), self.EndModal(wx.ID_OK)))
        row.Add(yes, 0, wx.RIGHT, 8)
        row.Add(wx.Button(self, wx.ID_CANCEL, "&Later"))
        s.Add(row, 0, wx.ALL, 8)
        self.SetSizer(s)
        self.CentreOnParent()
        box.SetInsertionPoint(0)
        box.SetFocus()


class UpdateChecker:
    """main: the server window, which has the settings and the tray icon."""

    def __init__(self, main):
        self.main = main
        self.checking = False
        self.told = None
        self.timer = wx.CallLater(8000, self.automatic)

    def automatic(self):
        """At the start and then once a day, unless it is turned off."""
        self.timer = wx.CallLater(60 * 60 * 1000, self.automatic)
        config = self.main.config
        if updates.REPO and config["check_updates"] and \
                not 0 <= time.time() - config["last_update_check"] < DAY:
            self.check(None)

    def check(self, window):
        """window: where the user asked for it, or None for the daily check."""
        if self.checking:
            return
        self.checking = True
        if window:
            announce(window, "Checking for updates")

        def run():
            found = error = None
            try:
                found = updates.newer()
            except updates.UpdateError as e:
                error = str(e)
            wx.CallAfter(self.finished, window, found, error)
        threading.Thread(target=run, daemon=True).start()

    def finished(self, window, found, error):
        self.checking = False
        if not self.main:  # the program is closing
            return
        if not error:
            try:
                self.main.config.update({"last_update_check": time.time()})
            except OSError:
                pass
        if window:
            if error:
                message(window, error, wx.ICON_ERROR)
            elif found:
                with UpdateDialog(window, *found) as d:
                    d.ShowModal()
            else:
                message(window, f"You have the newest version, {core.APP_VERSION}.")
        elif found and found[0] != self.told:
            # Never open a window by surprise: a notification can be answered later.
            self.told = found[0]
            self.main.tray.notify(f"Version {found[0]} is available",
                                  "To see what is new, open the Help menu and choose Check for updates.")

    def stop(self):
        self.timer.Stop()
        self.main = None
