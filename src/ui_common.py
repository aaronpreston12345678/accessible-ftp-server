"""Accessible building blocks shared by the server and client windows."""

import ctypes

import wx

from server_core import APP_NAME as APP


def announce(window, text, latest=False):
    """Ask the screen reader to speak text without moving the focus.

    latest: skip older texts of this kind that it has not spoken yet.
    """
    try:
        uia, ole = ctypes.windll.UIAutomationCore, ctypes.windll.oleaut32
        ptr = ctypes.c_void_p
        ole.SysAllocString.argtypes, ole.SysAllocString.restype = [ctypes.c_wchar_p], ptr
        ole.SysFreeString.argtypes = [ptr]
        uia.UiaHostProviderFromHwnd.argtypes = [ptr, ptr]
        uia.UiaRaiseNotificationEvent.argtypes = [ptr, ctypes.c_int, ctypes.c_int, ptr, ptr]
        provider = ptr()
        if uia.UiaHostProviderFromHwnd(window.GetHandle(), ctypes.byref(provider)) != 0:
            return False
        words, tag = ole.SysAllocString(text), ole.SysAllocString("progress" if latest else "status")
        try:  # 2 = action completed. Then 2 = speak all, 3 = only the most recent
            return uia.UiaRaiseNotificationEvent(provider, 2, 3 if latest else 2, words, tag) == 0
        finally:
            ole.SysFreeString(words)
            ole.SysFreeString(tag)
            release = ctypes.cast(ctypes.cast(provider, ctypes.POINTER(ptr))[0],
                                  ctypes.POINTER(ptr))[2]
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ptr)(release)(provider)
    except (AttributeError, OSError):
        return False  # Windows older than 10 version 1709


def title_for(window):
    """The name of the program part that is speaking: server or client."""
    while window:
        if hasattr(window, "app_title"):
            return window.app_title
        window = window.GetParent()
    return APP


def message(parent, text, icon=wx.ICON_INFORMATION):
    wx.MessageBox(text, title_for(parent), wx.OK | icon, parent)


def ask(parent, text):
    """Yes or No question. No is the default, and Escape means No."""
    with wx.MessageDialog(parent, text, title_for(parent), wx.OK | wx.CANCEL | wx.CANCEL_DEFAULT |
                          wx.ICON_QUESTION) as d:
        d.SetOKCancelLabels("&Yes", "&No")
        return d.ShowModal() == wx.ID_OK


class Form:
    """Lays out labelled controls. The label is always created first."""

    def __init__(self, panel):
        self.panel = panel
        self.sizer = wx.BoxSizer(wx.VERTICAL)

    def add(self, item, proportion=0):
        self.sizer.Add(item, proportion, wx.EXPAND | wx.ALL, 6)
        return item

    def text(self, label, value="", style=0):
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self.panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        ctrl = wx.TextCtrl(self.panel, value=str(value), style=style)
        row.Add(ctrl, 1)
        self.add(row)
        return ctrl

    def choice(self, label, options, selected=0):
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self.panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        ctrl = wx.Choice(self.panel, choices=options)
        ctrl.SetSelection(selected)
        row.Add(ctrl, 1)
        self.add(row)
        return ctrl

    def check(self, label, value):
        ctrl = self.add(wx.CheckBox(self.panel, label=label))
        ctrl.SetValue(bool(value))
        return ctrl


class FormDialog(wx.Dialog):
    """Dialog with OK and Cancel. Subclasses raise Problem from save()."""

    class Problem(Exception):
        def __init__(self, ctrl, text):
            super().__init__(text)
            self.ctrl = ctrl

    def finish(self, sizer):
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(sizer, 1, wx.EXPAND | wx.ALL, 6)
        outer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(outer)
        self.SetMinSize(self.GetSize())
        self.SetSize((max(self.FromDIP(560), self.GetSize().width), self.GetSize().height))
        self.CentreOnParent()
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)

    def on_ok(self, event):
        try:
            self.save()
        except self.Problem as p:
            message(self, str(p), wx.ICON_ERROR)
            self.show_control(p.ctrl)
            p.ctrl.SetFocus()
            if isinstance(p.ctrl, wx.TextCtrl):
                p.ctrl.SelectAll()
        except OSError as e:
            message(self, f"Could not save. {e}", wx.ICON_ERROR)
        else:
            self.EndModal(wx.ID_OK)

    def show_control(self, ctrl):
        pass


def copy_text(parent, text):
    done = wx.TheClipboard.Open()
    if done:
        done = wx.TheClipboard.SetData(wx.TextDataObject(text))
        wx.TheClipboard.Flush()
        wx.TheClipboard.Close()
    if done:
        message(parent, "Copied to the clipboard.")
    else:
        message(parent, "The text could not be copied. Please try again.", wx.ICON_ERROR)


class TextDialog(wx.Dialog):
    """Read-only text that can be reviewed with the arrow keys."""

    def __init__(self, parent, title, label, text):
        super().__init__(parent, title=title, size=wx.ScreenDC().FromDIP(wx.Size(640, 480)),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=label), 0, wx.ALL, 8)
        box = wx.TextCtrl(self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY)
        s.Add(box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        copy = wx.Button(self, label="&Copy all")
        copy.Bind(wx.EVT_BUTTON, lambda e: copy_text(self, text))
        row.Add(copy, 0, wx.RIGHT, 8)
        row.Add(wx.Button(self, wx.ID_CANCEL, "Close"))
        s.Add(row, 0, wx.ALL, 8)
        self.SetSizer(s)
        self.CentreOnParent()
        box.SetInsertionPoint(0)
        box.SetFocus()
