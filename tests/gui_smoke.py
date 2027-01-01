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
    if system.WINDOWS:
        queue(f)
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
    voice_choice(f)
    print("voice:", feedback.speak("Test"), "sound:", feedback.play("connected"))


def voice_choice(f):
    """Every installed SAPI voice can be chosen, is saved, and speaks the transfers."""
    installed = feedback.voices()
    print("SAPI voices:", [n for _, n in installed])

    def choose(n):
        with client_ui.ClientSettingsDialog(f, config) as d:
            before = d.voice.GetSelection()
            assert d.voice.GetCount() == 2 + len(installed)
            d.voice.SetSelection(n)
            d.save()
            return before
    for n, (voice, _) in enumerate(installed, 2):
        ui(lambda: choose(n))
        assert sc.Config(data)["sapi_voice"] == voice and config["windows_voice"]
        ui(lambda: f.speak_transfer("Download 50 percent", latest=True))
        assert ui(lambda: feedback._voice.Voice.Id) == voice
    assert ui(lambda: choose(1)) == (1 + len(installed) if installed else 0)
    assert config["windows_voice"] and config["sapi_voice"] == ""
    if installed:  # a voice that was uninstalled: the default one speaks
        default = ui(lambda: feedback._sapi("").Voice.Id)
        assert ui(lambda: feedback.speak("Test", "removed voice"))
        assert ui(lambda: feedback._voice.Voice.Id) == default
        config.update({"sapi_voice": "removed voice"})
    assert ui(lambda: choose(0)) == 1
    assert not config["windows_voice"]


def queue(f):
    """Collect from two folders and two connections, change the order, download at once."""
    for n, text in (("pics/one.txt", "other"), ("gone.txt", "x")):
        with open(os.path.join(home, *n.split("/")), "w") as file:
            file.write(text)
    f.client.save("Second", "ftp", {"host": "127.0.0.1", "port": fp, "user": "bob", "pass": "pw",
                                    "explicit_tls": "false"})

    def add(connection, path, *wanted):
        ui(lambda: f.open(connection, path))
        until(lambda: (f.name, f.path) == (connection, path) and not f.busy, path)
        def choose():
            for i, item in enumerate(f.items):
                f.list.Select(i, item["Name"] in wanted)
            f.add_to_queue()
            return f.status.GetValue()
        return ui(choose)
    assert add("Testserver", "", "one.txt", "gone.txt") == \
        "2 items added to the download queue. 2 items in the queue"
    assert add("Testserver", "", "one.txt") == "Already in the download queue. 2 items in the queue"
    add("Testserver", "pics", "one.txt", "in")
    assert add("Second", "", "two.txt") == "two.txt added to the download queue. 5 items in the queue"
    order = lambda: [(e.connection, e.path) for e in f.downloads.entries]
    wx.CallAfter(f.show_queue)
    d = until(lambda: f.queue_window, "the queue window")
    until(lambda: d.IsShown(), "the queue on the screen")
    import gui_driver
    shown = ui(lambda: [gui_driver.describe(c.GetHandle()) for c in d.GetChildren() if c.AcceptsFocus()])
    print("queue controls:", [(c["role"], c["name"]) for c in shown])
    assert all(c["name"] for c in shown), shown
    assert ui(d.total.GetValue) == "5 items, 36 bytes, not counting 1 folder", ui(d.total.GetValue)

    def pick(*rows):
        for i in range(d.list.GetItemCount()):
            d.list.Select(i, i in rows)
        d.list.Focus(rows[0])
    before = order()
    ui(lambda: (pick(3, 4), d.move(-1)))
    assert order() == before[:2] + before[3:] + before[2:3], order()
    assert ui(lambda: [e.path for e in d.selected()]) == [p for _, p in before[3:]]
    ui(lambda: (d.move(-1), d.move(-1), d.move(-1)))  # the last one is already at the top
    assert order() == before[3:] + before[:3], order()
    ui(lambda: (d.move(1), pick(4), d.remove()))
    assert len(order()) == 4 and ui(d.list.GetItemCount) == 4 and ui(d.list.GetFocusedItem) == 3
    removed = next(e for e in before if e not in order())
    ui(lambda: d.EndModal(wx.ID_CANCEL)); until(lambda: not f.queue_window, "closing")
    add(removed[0], removed[1].rpartition("/")[0], removed[1].rpartition("/")[2])
    assert sorted(order()) == sorted(before)

    # A file that has vanished must not stop the others, and stays in the queue.
    os.remove(os.path.join(home, "gone.txt"))
    seen.clear()
    wx.CallAfter(f.show_queue); d = until(lambda: f.queue_window and f.queue_window.IsShown() and f.queue_window, "the queue")
    ui(d.on_download)
    until(lambda: f.progress and f.progress.failed and not f.transferring, "the queue to finish")
    assert "7 files" not in seen[0] and "get a number" in seen[0], seen
    assert order() == [("Testserver", "gone.txt")], order()
    assert f.downloads.entries[0].state.startswith("Failed: "), f.downloads.entries
    states = ui(lambda: {f.progress.list.GetItemText(i): f.progress.list.GetItemText(i, 1) for i in range(5)})
    assert states == {"one.txt": "Finished", "one (2).txt": "Finished", "two.txt": "Finished",
                      "in": "Finished", "gone.txt": "Failed"}, states
    assert ui(f.progress.GetTitle).startswith("Download partly finished"), ui(f.progress.GetTitle)
    print("queue result:", ui(f.progress.progress.GetValue))
    sizes = sorted(os.path.getsize(os.path.join(save, n)) for n in ("one.txt", "one (2).txt", "two.txt"))
    assert sizes == [5, 10, 20] and os.path.exists(os.path.join(save, "in", "b.bin")), sizes

    # Cancelling keeps what was not downloaded.
    until(lambda: not ui(f.has_dialog), "no dialog")
    ui(lambda: f.downloads.remove(list(f.downloads.entries)))
    add("Testserver", "", "one.txt", "two.txt")
    real = f.client.transfer
    def slow(name, items, upload, progress, cancelled):
        if items[0][1] == "two.txt":
            until(cancelled, "the cancel")
            raise client_ui.core.Cancelled("cancelled")
        return real(name, items, upload, progress, cancelled)
    f.client.transfer = slow
    wx.CallAfter(f.download_queue)
    until(lambda: order() == [("Testserver", "two.txt")], "the first file")
    ui(lambda: f.downloads.remove(list(f.downloads.entries)))
    assert order() == [("Testserver", "two.txt")], "a running download was removed"
    add("Testserver", "pics", "one.txt")  # adding works during a transfer
    ui(f.cancel_transfer); until(lambda: not f.transferring, "cancelling")
    f.client.transfer = real
    assert [e.state for e in f.downloads.entries] == ["Waiting", "Waiting"]
    ui(lambda: f.downloads.rename_connection("Testserver", "New"))
    assert order() == [("New", "two.txt"), ("New", "pics/one.txt")]
    ui(lambda: f.downloads.forget_connection("New"))
    assert not order()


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
