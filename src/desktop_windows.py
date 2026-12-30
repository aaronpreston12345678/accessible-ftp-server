"""desktop, for Windows."""

import ctypes
import hashlib
import os

import win32api
import win32con
import win32event
import wx

ReportList = wx.ListCtrl
VOICE = "Windows voice"


def make_app():
    # Sharp text on scaled displays. Must come before any window.
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    return wx.App()


def name_controls(window):
    """Not needed: screen readers use the label created before each control."""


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


def has_dialog(window):
    return not window.IsEnabled() or \
        ctypes.windll.user32.GetLastActivePopup(window.GetHandle()) != window.GetHandle()


def to_front(window):
    """If a dialog is open, it must get the focus, not the window behind it."""
    user32 = ctypes.windll.user32
    return bool(user32.SetForegroundWindow(user32.GetLastActivePopup(window.GetHandle())))


def in_front():
    """Is one of our windows in front? If not, nothing we announce is heard."""
    pid = ctypes.c_ulong()
    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value == os.getpid()


def is_dropped_down(choice):
    return bool(ctypes.windll.user32.SendMessageW(choice.GetHandle(), 0x157, 0, 0))


def open_folder(folder):
    os.startfile(folder)


class SingleInstance:
    """One copy per settings folder: a second start shows the first window."""

    def __init__(self, folder, client):
        # The installer looks for this mutex to know the program is open.
        self.mutex = win32event.CreateMutex(None, False, "AccessibleFTPServerRunning")
        tag = hashlib.sha256(os.path.normcase(folder).encode()).hexdigest()[:16]
        self.show = win32event.CreateEvent(None, False, False, f"AccessibleFTPServer-{tag}")
        self.already_open = win32api.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        self.show_client = win32event.CreateEvent(None, False, False,
                                                  f"AccessibleFTPServer-{tag}-client")
        if self.already_open:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
            win32event.SetEvent(self.show_client if client else self.show)

    def wait(self):
        """Wait for a second start. True if it asked for the client."""
        which = win32event.WaitForMultipleObjects((self.show, self.show_client), False,
                                                  win32event.INFINITE)
        return which == win32con.WAIT_OBJECT_0 + 1
