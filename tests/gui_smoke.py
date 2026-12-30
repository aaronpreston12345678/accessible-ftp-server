"""Uses the real windows on any system: connect, look, download, and a second start.

usage: gui_smoke.py [folder for a picture]. Exit code 0 means everything worked.
"""
import faulthandler, os, socket, subprocess, sys, tempfile, threading, time, traceback
faulthandler.dump_traceback_later(100, exit=True)
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, SRC)
import wx
import app as program, client_ui, desktop, feedback, server_core as sc, system

base = os.path.realpath(tempfile.mkdtemp())
home, save, data = (os.path.join(base, x) for x in ("home", "save", "data"))
os.makedirs(os.path.join(home, "pics", "in")); os.makedirs(save)
for name, size in (("pics/a.bin", 1500000), ("pics/in/b.bin", 500000), ("one.txt", 10), ("two.txt", 20)):
    with open(os.path.join(home, *name.split("/")), "wb") as f:
        f.write(b"x" * size)


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


fp = port()
config = sc.Config(data)
config.update({"computer_name": "Test", "ftp_port": fp, "sftp_port": port(), "check_updates": False,
               "sounds": False, "passive_from": 50200, "passive_to": 50220})
config.save_user({"name": "bob", "password": sc.hash_password("pw"), "folder": home, "enabled": True,
                  "permissions": [k for k, _ in sc.PERMISSIONS]})
app = desktop.make_app()
instance = desktop.SingleInstance(data, False)
assert not instance.already_open
main = program.MainFrame(config)
main.Show()
threading.Thread(target=lambda: [wx.CallAfter(main.open_client if instance.wait() else main.bring_back)
                                 for _ in range(1)], daemon=True).start()

seen, picks = [], []


class Answer(wx.ModalDialogHook):
    """Answers questions instead of the user."""
    def Enter(self, dialog):
        if isinstance(dialog, wx.MessageDialog):
            seen.append(dialog.GetMessage())
            return wx.ID_OK
        return wx.ID_NONE


class Folder:
    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def ShowModal(self): return wx.ID_OK
    def GetPath(self): return save


answer = Answer(); answer.Register()
wx.DirDialog = Folder


def ui(fn):
    done, got = threading.Event(), []
    def run():
        try:
            got.append((fn(), None))
        except BaseException as e:
            got.append((None, e))
        done.set()
    wx.CallAfter(run)
    assert done.wait(20), "the window does not answer"
    if got[0][1]:
        raise got[0][1]
    return got[0][0]


def until(fn, what, secs=20):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(.1)
    raise AssertionError("waited for: " + what)


def test():
    print("system:", system.NAME, "wx", wx.version())
    ui(main.start)
    assert main.manager.running, seen
    assert ui(lambda: main.users.GetItemText(0, 0)) == "bob"
    # A second start asks the first one to open the client.
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import desktop; "
            "print(desktop.SingleInstance(sys.argv[2], True).already_open)")
    out = subprocess.run([sys.executable, "-c", code, SRC, data], capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == "True", out
    f = until(lambda: main.client, "the client window")
    until(lambda: f.loaded and not f.busy, "the connections")
    f.client.save("Testserver", "ftp", {"host": "127.0.0.1", "port": fp, "user": "bob", "pass": "pw",
                                        "explicit_tls": "false"})
    ui(lambda: f.load_connections()); until(lambda: f.saved and not f.busy, "the new connection")
    ui(f.connect)
    until(lambda: f.items and not f.busy, "the folder")
    names = [i["Name"] for i in f.items]
    assert names == ["pics", "one.txt", "two.txt"], names
    assert ui(lambda: [f.list.GetItemText(i, 1) for i in range(3)]) == ["Folder", "File", "File"]
    assert ui(lambda: (f.list.GetFirstSelected(), f.list.GetFocusedItem())) == (0, 0)

    def choose(*wanted):
        for i, n in enumerate(names):
            f.list.Select(i, n in wanted)
        f.list.Focus(names.index(wanted[-1]))
        return [i["Name"] for i in f.selected()]
    assert ui(lambda: choose("one.txt", "two.txt")) == ["one.txt", "two.txt"]
    assert ui(lambda: choose("pics")) == ["pics"]
    assert ui(lambda: desktop.announce(f, "Test")) in (True, False)
    print("announcements work:", ui(lambda: desktop.announce(f, "Test")))
    seen.clear(); wx.CallAfter(f.download)
    until(lambda: f.progress and not f.transferring, "the download")
    assert seen == ["pics: 1.9 MB in 2 files."], seen
    for n in ("a.bin", os.path.join("in", "b.bin")):
        with open(os.path.join(save, "pics", n), "rb") as got, open(os.path.join(home, "pics", n), "rb") as src:
            assert got.read() == src.read(), n
    assert ui(lambda: f.progress.list.GetItemText(0, 1)) == "Finished"
    assert "finished" in ui(f.status.GetValue), ui(f.status.GetValue)
    ui(lambda: f.open("Testserver", "pics")); until(lambda: f.path == "pics" and not f.busy, "pics")
    ui(f.go_up); until(lambda: f.path == "" and not f.busy, "the top folder")
    assert ui(lambda: f.items[f.list.GetFocusedItem()]["Name"]) == "pics"
    # Every dialog can be built, and closes again.
    for make in (lambda: program.UserDialog(main, config), lambda: program.SettingsDialog(main, config),
                 lambda: client_ui.ConnectionDialog(f, "sftp", set()), lambda: client_ui.ConnectionDialog(f, "drive", set()),
                 lambda: client_ui.ClientSettingsDialog(f, config)):
        def modal(make=make):
            with make() as d:
                wx.CallLater(400, lambda: d.EndModal(wx.ID_CANCEL))
                return d.ShowModal()
        assert ui(modal) == wx.ID_CANCEL
    assert not ui(lambda: desktop.has_dialog(f))
    ui(f.hide); assert not f.IsShown()
    ui(main.open_client); assert f.IsShown()
    names_of_controls()
    if len(sys.argv) > 1:
        time.sleep(float(os.environ.get("SMOKE_WAIT", "1")))  # others may look at us now
    print("voice:", feedback.speak("Test"), "sound:", feedback.play("connected"))


def names_of_controls():
    """macOS: what VoiceOver gets. Linux is checked from outside, by a11y_linux.py."""
    if not system.MAC:
        return
    import objc
    def label(c):
        v = objc.objc_object(c_void_p=int(c.GetHandle()))
        return v.accessibilityLabel()
    f = main.client
    found = ui(lambda: [label(c) for c in (f.choice, f.where, f.list, f.status, main.status, main.users)])
    print("names:", found)
    assert found == ["Connection", "Current folder", "Files and folders", "Status", "Status", "Users"], found


code = [1]


def run():
    try:
        test()
        code[0] = 0
        print("ALL WORKED")
    except BaseException:
        traceback.print_exc()
    sys.stdout.flush()
    wx.CallAfter(lambda: main.Close(force=True))
    time.sleep(6)
    print("closed by itself:", False); sys.stdout.flush()
    os._exit(2)


threading.Thread(target=run, daemon=True).start()
app.MainLoop()
sys.stdout.flush()
os._exit(code[0])
