"""desktop, for macOS and Linux."""

import ctypes
import fcntl
import os
import subprocess
import threading

import wx
import wx.dataview as dv

from system import MAC

VOICE = "Mac voice" if MAC else "computer's voice"
_open = []     # the modal dialogs that are open, newest last
_keep = []     # objects that must live as long as the program

if MAC:
    import AppKit
    import objc


class App(wx.App):
    on_reopen = None

    def MacReopenApp(self):
        """The icon in the Dock was chosen, or the program was opened again."""
        if self.on_reopen:
            self.on_reopen()


class DialogWatch(wx.ModalDialogHook):
    def Enter(self, dialog):
        _open.append(dialog)
        name_controls(dialog)
        return wx.ID_NONE

    def Exit(self, dialog):
        if _open:
            _open.pop()


def make_app():
    app = App()
    hook = DialogWatch()
    hook.Register()
    _keep.append(hook)
    return app


# ------------------------------------------------------------ names of controls

def name_controls(window):
    """Give each control the text of the label created before it.

    Windows does this by itself. VoiceOver and Orca need to be told."""
    label = None
    for child in window.GetChildren():
        if isinstance(child, wx.StaticText):
            label = wx.StaticText.RemoveMnemonics(child.GetLabel()).strip().rstrip(":")
            continue
        if label and isinstance(child, (wx.TextCtrl, wx.Choice, wx.ListBox, wx.Gauge, ReportList)):
            try:
                _set_name(child, label)
            except (AttributeError, OSError, ValueError, TypeError):
                pass  # the control still works, only without a name
        label = None
        if not child.IsTopLevel():
            name_controls(child)


if MAC:
    def _set_name(control, text):
        view = objc.objc_object(c_void_p=int(control.GetHandle()))
        view.setAccessibilityLabel_(text)
        if view.respondsToSelector_("documentView") and view.documentView():
            view.documentView().setAccessibilityLabel_(text)

    def announce(window, text, latest=False):
        """Ask VoiceOver to speak text without moving the focus."""
        def post():
            app = AppKit.NSApplication.sharedApplication()
            target = app.keyWindow() or app.mainWindow()
            if target:
                AppKit.NSAccessibilityPostNotificationWithUserInfo(
                    target, AppKit.NSAccessibilityAnnouncementRequestedNotification,
                    {AppKit.NSAccessibilityAnnouncementKey: text,
                     AppKit.NSAccessibilityPriorityKey: 50 if latest else 90})
        # Just after a key press VoiceOver would talk over it.
        wx.CallLater(150, post)
        return True
else:
    _gtk = ctypes.CDLL("libgtk-3.so.0")
    _gobject = ctypes.CDLL("libgobject-2.0.so.0")
    _atk = ctypes.CDLL("libatk-1.0.so.0")
    _ptr, _text = ctypes.c_void_p, ctypes.c_char_p
    _gtk.gtk_widget_get_accessible.argtypes = [_ptr]
    _gtk.gtk_widget_get_accessible.restype = _ptr
    _gtk.gtk_bin_get_child.argtypes, _gtk.gtk_bin_get_child.restype = [_ptr], _ptr
    _gtk.gtk_scrolled_window_get_type.restype = ctypes.c_size_t
    _gobject.g_type_check_instance_is_a.argtypes = [_ptr, ctypes.c_size_t]
    _atk.atk_object_set_name.argtypes = [_ptr, _text]
    _atk.atk_object_get_type.restype = ctypes.c_size_t
    _gobject.g_signal_lookup.argtypes = [_text, ctypes.c_size_t]

    def _set_name(control, text):
        widget = int(control.GetGtkWidget())
        while widget:
            _atk.atk_object_set_name(_gtk.gtk_widget_get_accessible(widget), text.encode())
            if not _gobject.g_type_check_instance_is_a(widget, _gtk.gtk_scrolled_window_get_type()):
                break
            widget = _gtk.gtk_bin_get_child(widget)

    def announce(window, text, latest=False):
        """Ask Orca to speak text without moving the focus. Needs ATK 2.46."""
        kind = _atk.atk_object_get_type()
        found = _gtk.gtk_widget_get_accessible(int(window.GetGtkWidget()))
        send = _gobject.g_signal_emit_by_name
        if _gobject.g_signal_lookup(b"notification", kind):
            send(_ptr(found), _text(b"notification"), _text(text.encode()),
                 ctypes.c_int(1 if latest else 2))  # polite, or assertive
        elif _gobject.g_signal_lookup(b"announcement", kind):
            send(_ptr(found), _text(b"announcement"), _text(text.encode()))
        else:
            return False
        return True


# ------------------------------------------------------------ windows

def has_dialog(window):
    return bool(_open) or not window.IsEnabled()


def to_front(window):
    """If a dialog is open, it must get the focus, not the window behind it."""
    if MAC:
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    (_open[-1] if _open else window).Raise()
    return True


def in_front():
    """Is one of our windows in front? If not, nothing we announce is heard."""
    if MAC:
        return bool(AppKit.NSApplication.sharedApplication().isActive())
    return any(w.IsActive() for w in wx.GetTopLevelWindows()
               if isinstance(w, wx.TopLevelWindow) and w.IsShown())


def is_dropped_down(choice):
    return False  # an open list gets the keys itself


def open_folder(folder):
    subprocess.Popen(["open" if MAC else "xdg-open", folder],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class ReportList(dv.DataViewListCtrl):
    """The system's own list, used like wx.ListCtrl.

    wx.ListCtrl is drawn by hand on these systems, so VoiceOver and Orca
    could not read it."""

    def __init__(self, parent, style=0):
        super().__init__(parent, style=dv.DV_SINGLE if style & wx.LC_SINGLE_SEL else dv.DV_MULTIPLE)
        self.on_activate = self.on_key = self.on_menu = None
        super().Bind(wx.EVT_CHAR_HOOK, self._keys)
        super().Bind(dv.EVT_DATAVIEW_ITEM_ACTIVATED,
                     lambda e: self.on_activate and wx.CallAfter(self.on_activate, None))
        super().Bind(dv.EVT_DATAVIEW_ITEM_CONTEXT_MENU, lambda e: self.on_menu and self.on_menu(e))

    def Bind(self, event, handler, *args, **kwargs):
        if event is wx.EVT_LIST_ITEM_ACTIVATED:
            self.on_activate = handler
        elif event is wx.EVT_KEY_DOWN:
            self.on_key = handler
        elif event is wx.EVT_CONTEXT_MENU:
            self.on_menu = handler
        else:
            super().Bind(event, handler, *args, **kwargs)

    def _keys(self, event):
        key = event.GetKeyCode()
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and self.on_activate \
                and not event.HasAnyModifiers():
            self.on_activate(None)
        elif self.on_menu and (key in (wx.WXK_MENU, wx.WXK_WINDOWS_MENU) or
                               key == wx.WXK_F10 and event.ShiftDown()):
            self.on_menu(None)
        elif self.on_key:
            self.on_key(event)
        else:
            event.Skip()

    def InsertColumn(self, i, name, width=-1):
        self.AppendTextColumn(name, width=width)

    def InsertItem(self, row, text):
        super().InsertItem(row, [text] + [""] * (self.GetColumnCount() - 1))

    def SetItem(self, row, column, text):
        self.SetTextValue(text, row, column)

    def GetItemText(self, row, column=0):
        return self.GetTextValue(row, column)

    def Select(self, row, on=True):
        if isinstance(row, dv.DataViewItem):  # the toolkit calls this too
            return super().Select(row)
        (self.SelectRow if on else self.UnselectRow)(row)

    def Focus(self, row):
        chosen, item = self.GetSelections(), self.RowToItem(row)
        self.SetCurrentItem(item)
        if self.HasFlag(dv.DV_MULTIPLE):  # moving there may have changed the selection
            self.SetSelections(chosen)
        self.EnsureVisible(item)

    def GetFocusedItem(self):
        item = self.GetCurrentItem()
        return self.ItemToRow(item) if item.IsOk() else -1

    def GetNextSelected(self, row):
        return next((i for i in range(row + 1, self.GetItemCount()) if self.IsRowSelected(i)), -1)

    def GetFirstSelected(self):
        return self.GetNextSelected(-1)


# ------------------------------------------------------------ a second start

class SingleInstance:
    """One copy per settings folder: a second start shows the first window."""

    def __init__(self, folder, client):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        pipe = os.path.join(folder, "show.pipe")
        self.pipe = None
        self.lock = open(os.path.join(folder, "running.lock"), "w")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.already_open = False
        except BlockingIOError:
            self.already_open = True
        try:
            if self.already_open:
                fd = os.open(pipe, os.O_WRONLY | os.O_NONBLOCK)
                os.write(fd, b"c" if client else b"s")
                os.close(fd)
            else:
                if os.path.lexists(pipe):
                    os.remove(pipe)
                os.mkfifo(pipe, 0o600)
                self.pipe = os.open(pipe, os.O_RDWR)
        except OSError:
            pass  # for example a disk that has no pipes

    def wait(self):
        """Wait for a second start. True if it asked for the client."""
        if self.pipe is None:
            threading.Event().wait()
        return os.read(self.pipe, 1) == b"c"
