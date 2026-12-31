"""The icon in the Mac menu bar or the Linux system tray, and notifications.

Some Linux desktops have no system tray. There, starting the program again
brings back a hidden window.
"""

import subprocess

import wx
import wx.adv

from system import MAC, keys

SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)",
          "end run")


class _Icon(wx.adv.TaskBarIcon):
    def __init__(self, owner):
        if MAC:
            super().__init__(wx.adv.TBI_CUSTOM_STATUSITEM)
        else:
            super().__init__()
        self.owner = owner

    def CreatePopupMenu(self):
        menu = wx.Menu()
        for label, action in self.owner.menu_items():
            entry = menu.Append(wx.ID_ANY, label)
            menu.Bind(wx.EVT_MENU, lambda e, a=action: wx.CallAfter(a), entry)
        return menu


class TrayIcon:
    """The same as in tray_windows."""

    def __init__(self, icon, on_open, menu_items):
        self.on_open, self.menu_items = on_open, menu_items
        self.tip = ""
        self.icon = self.shown = None
        if wx.adv.TaskBarIcon.IsAvailable():
            size = 18 if MAC else 24
            # wx.Bitmap(icon) and wx.Icon(bitmap) do not work on every system.
            picture = wx.Bitmap()
            picture.CopyFromIcon(icon)
            image = picture.ConvertToImage().Scale(size, size, wx.IMAGE_QUALITY_HIGH)
            self.icon = wx.Icon()
            self.icon.CopyFromBitmap(wx.Bitmap(image))
            self.shown = _Icon(self)
            if not MAC:  # on a Mac, a click opens the menu
                for event in (wx.adv.EVT_TASKBAR_LEFT_UP, wx.adv.EVT_TASKBAR_LEFT_DCLICK):
                    self.shown.Bind(event, lambda e: wx.CallAfter(self.on_open))

    def set_tip(self, tip):
        if tip != self.tip:
            self.tip = tip
            if self.shown:
                self.shown.SetIcon(self.icon, tip)

    def notify(self, title, text):
        """Show a notification. Screen readers speak it by themselves."""
        title, text = title[:120], keys(text)[:500]
        if MAC:
            command = ["osascript", *(part for line in SCRIPT for part in ("-e", line)), title, text]
        else:
            command = ["notify-send", "--app-name=Accessible FTP Server", "--", title,
                       text.replace("&", "&amp;").replace("<", "&lt;")]
        try:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return False

    def remove(self):
        if self.shown:
            self.shown.RemoveIcon()
            self.shown.Destroy()
            self.shown = None
