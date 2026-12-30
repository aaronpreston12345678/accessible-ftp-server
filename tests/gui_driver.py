"""Drives the app and reads it through MSAA, as NVDA and JAWS do."""
import ctypes, ctypes.wintypes as wt, subprocess, time
import pythoncom, win32com.client, win32con, win32gui, win32process, win32api

_iid = (ctypes.c_byte * 16).from_buffer_copy(bytes(pythoncom.IID_IDispatch))
OBJID_CLIENT = -4
FOCUSABLE = {"Edit", "Button", "ListBox", "SysListView32", "SysTabControl32", "ComboBox"}
STATES = ((0x1, "unavailable"), (0x2, "selected"), (0x4, "focused"), (0x10, "checked"),
          (0x40, "readonly"), (0x20000000, "protected"))


def acc(hwnd):
    p = ctypes.c_void_p()
    ctypes.oledll.oleacc.AccessibleObjectFromWindow(wt.HWND(hwnd), OBJID_CLIENT & 0xFFFFFFFF,
                                                    ctypes.byref(_iid), ctypes.byref(p))
    return win32com.client.dynamic.Dispatch(
        pythoncom.ObjectFromAddress(p.value, pythoncom.IID_IDispatch))


def get(a, prop, child=0):
    ids = {"name": -5003, "value": -5004, "role": -5006, "state": -5007, "key": -5010}
    try:
        return a._oleobj_.Invoke(ids[prop], 0, pythoncom.DISPATCH_PROPERTYGET, True, child)
    except pythoncom.com_error:
        return None


def role_text(role):
    b = ctypes.create_unicode_buffer(100)
    ctypes.windll.oleacc.GetRoleTextW(role or 0, b, 100)
    return b.value


def describe(hwnd):
    a = acc(hwnd)
    st = get(a, "state") or 0
    return {"hwnd": hwnd, "class": win32gui.GetClassName(hwnd), "name": get(a, "name") or "",
            "role": role_text(get(a, "role")), "value": get(a, "value"), "key": get(a, "key"),
            "state": [t for bit, t in STATES if st & bit]}


class App:
    def __init__(self, exe, *args):
        self.proc = subprocess.Popen([exe, *args])

    def pids(self):
        """The program and its own children (a one-file EXE starts a child)."""
        import win32com.client as c
        rows = c.GetObject("winmgmts:").ExecQuery(
            f"select ProcessId from Win32_Process where ParentProcessId={self.proc.pid}")
        return {self.proc.pid, *(r.ProcessId for r in rows)}

    def windows(self):
        pids, out = self.pids(), []
        def cb(h, _):
            if win32process.GetWindowThreadProcessId(h)[1] in pids and win32gui.IsWindowVisible(h) \
                    and win32gui.GetWindowText(h):
                out.append(h)
        win32gui.EnumWindows(cb, None)
        return out

    def window(self, start, secs=20):
        end = time.time() + secs
        while time.time() < end:
            for h in self.windows():
                if win32gui.GetWindowText(h).startswith(start):
                    time.sleep(.4)
                    return h
            time.sleep(.2)
        raise RuntimeError(f"no window {start!r}; have {[win32gui.GetWindowText(h) for h in self.windows()]}")

    def controls(self, win):
        out = []
        def cb(h, _):
            if win32gui.IsWindowVisible(h):
                out.append(describe(h))
        win32gui.EnumChildWindows(win, cb, None)
        return out

    def show(self, win):
        print("--- WINDOW:", win32gui.GetWindowText(win))
        for c in self.controls(win):
            bad = "  <<< NO NAME" if c["class"] in FOCUSABLE and not c["name"] else ""
            print(f"  {c['role']}: {c['name']!r} value={c['value']!r} key={c['key']} {','.join(c['state'])}{bad}")
            if c["class"] in ("SysListView32", "ListBox"):
                a = acc(c["hwnd"])
                for i in range(1, min(a.accChildCount, 12) + 1):
                    if get(a, "role", i) == 34:
                        print("      item:", get(a, "name", i))

    def find(self, win, name, cls=None):
        for c in self.controls(win):
            if c["name"].startswith(name) and (cls is None or c["class"] == cls):
                return c["hwnd"]
        raise RuntimeError(f"no control {name!r}")

    def click(self, win, name):
        win32gui.PostMessage(self.find(win, name, "Button"), win32con.BM_CLICK, 0, 0)
        time.sleep(.5)

    def set(self, win, name, text):
        win32gui.SendMessage(self.find(win, name, "Edit"), win32con.WM_SETTEXT, 0, text)

    def tab(self, win, index):
        h = next(c["hwnd"] for c in self.controls(win) if c["role"] == "page tab list")
        win32gui.PostMessage(h, 0x1330, index, 0)  # TCM_SETCURFOCUS
        time.sleep(.5)

    def focused(self, win):
        """Name of the control with the focus, even if the window is in the background."""
        class GTI(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD)] + [
                (n, wt.HWND) for n in ("active", "focus", "capture", "menu", "move", "caret")] + [("rc", wt.RECT)]
        g = GTI(); g.cbSize = ctypes.sizeof(g)
        ctypes.windll.user32.GetGUIThreadInfo(win32process.GetWindowThreadProcessId(win)[0], ctypes.byref(g))
        return describe(g.focus) if g.focus else None

    def kill(self):
        for p in self.pids():
            try:
                h = win32api.OpenProcess(1, False, p); win32api.TerminateProcess(h, 0)
            except win32api.error:
                pass


def real_keys(win, *codes):
    """Press real keys, but only if the given window is in front."""
    fg = win32gui.GetForegroundWindow()
    if fg != win:
        raise RuntimeError(f"not in front; front window is {win32gui.GetWindowText(fg)!r}")
    for c in codes:
        win32api.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        win32api.keybd_event(c, 0, 2, 0)
    time.sleep(.7)
