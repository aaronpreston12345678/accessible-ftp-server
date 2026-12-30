"""The icon in the notification area (system tray), and its notifications.

Written straight on the Windows functions: the toolkit's own icon stops
answering the Enter key once it has shown a notification.
"""

import ctypes
import ctypes.wintypes as wt

import win32con
import win32gui
import wx

NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO, NIF_SHOWTIP = 1, 2, 4, 16, 128
NIN_SELECT, NIN_KEYSELECT, NIN_BALLOONUSERCLICK = 0x400, 0x401, 0x405
CALLBACK = win32con.WM_APP + 1


class IconData(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", wt.DWORD * 4), ("hBalloonIcon", wt.HICON)]


def clip(text, size):
    """Shorten text to fit a Windows field, which counts UTF-16 units."""
    if len(text.encode("utf-16-le", "replace")) // 2 < size:
        return text
    while len(text.encode("utf-16-le", "replace")) // 2 > size - 4:
        text = text[:-1]
    return text + "..."


class TrayIcon:
    """on_open: the icon or a notification was chosen, by mouse or keyboard.

    menu_items() returns the (label, action) pairs of the menu.
    """

    def __init__(self, icon, on_open, menu_items):
        self.icon, self.on_open, self.menu_items = icon, on_open, menu_items
        self.tip = ""
        self.menu_open = False
        self.created = win32gui.RegisterWindowMessage("TaskbarCreated")
        wc = win32gui.WNDCLASS()
        wc.lpszClassName = "AccessibleFTPTray"
        wc.lpfnWndProc = self.on_message
        self.atom = win32gui.RegisterClass(wc)
        self.hwnd = win32gui.CreateWindow(self.atom, "", 0, 0, 0, 0, 0, 0, 0, 0, None)

    def _send(self, command, flags=0, **values):
        data = IconData(cbSize=ctypes.sizeof(IconData), hWnd=self.hwnd, uID=1, uFlags=flags, **values)
        return bool(ctypes.windll.shell32.Shell_NotifyIconW(command, ctypes.byref(data)))

    def set_tip(self, tip):
        tip = clip(tip, 128)
        if tip != self.tip:
            self.tip = tip
            if not self._send(NIM_MODIFY, NIF_TIP | NIF_SHOWTIP, szTip=tip):
                self.add()

    def add(self):
        self._send(NIM_ADD, NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP, uCallbackMessage=CALLBACK,
                   hIcon=self.icon.GetHandle(), szTip=self.tip)
        self._send(NIM_SETVERSION, uVersion=4)

    def notify(self, title, text):
        """Show a Windows notification. Screen readers speak it by themselves."""
        values = {"szInfoTitle": clip(title, 64), "szInfo": clip(text, 256), "dwInfoFlags": 1}
        if self._send(NIM_MODIFY, NIF_INFO, **values):
            return True
        self.add()
        return self._send(NIM_MODIFY, NIF_INFO, **values)

    def on_message(self, hwnd, message, wparam, lparam):
        if message == self.created:  # Windows Explorer was restarted
            self.add()
        elif message == CALLBACK:
            event = lparam & 0xFFFF
            if event in (NIN_SELECT, NIN_KEYSELECT, NIN_BALLOONUSERCLICK):
                wx.CallAfter(self.on_open)
            elif event == win32con.WM_CONTEXTMENU:
                self.show_menu(ctypes.c_short(wparam & 0xFFFF).value,
                               ctypes.c_short(wparam >> 16 & 0xFFFF).value)
            return 0
        return win32gui.DefWindowProc(hwnd, message, wparam, lparam)

    def show_menu(self, x, y):
        if self.menu_open:
            return
        self.menu_open = True
        menu = win32gui.CreatePopupMenu()
        try:
            items = self.menu_items()
            for i, (label, _) in enumerate(items, 1):
                win32gui.AppendMenu(menu, win32con.MF_STRING, i, label)
            try:
                win32gui.SetForegroundWindow(self.hwnd)  # or the menu would not close
            except win32gui.error:
                pass
            chosen = win32gui.TrackPopupMenu(menu, win32con.TPM_RETURNCMD | win32con.TPM_NONOTIFY |
                                             win32con.TPM_RIGHTBUTTON, x, y, 0, self.hwnd, None)
            win32gui.PostMessage(self.hwnd, win32con.WM_NULL, 0, 0)
            if chosen:
                wx.CallAfter(items[chosen - 1][1])
        finally:
            win32gui.DestroyMenu(menu)
            self.menu_open = False

    def remove(self):
        self._send(NIM_DELETE)
