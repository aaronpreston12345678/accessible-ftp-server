"""The file client window: FTP, SFTP, WebDAV and cloud storage."""

import os
import threading
import time
import webbrowser
from datetime import datetime

import wx

import client_core as core
import desktop
import feedback
import system
from queue_ui import DownloadQueue, QueueDialog, items_text, local_names
from transfer_ui import TransferFrame, describe, time_text
from ui_common import Form, FormDialog, TextDialog, announce, ask, message

TITLE = "Accessible FTP Client"
GOOGLE_HELP = "https://rclone.org/drive/#making-your-own-client-id"

HELP_TEXT = """\
QUICK START
1. Press Control+N to add a connection, and choose the service.
2. Choose it in the Connection box and press Connect.
3. Use the file list to open folders, download and upload.

KEYBOARD
Control+N: new connection
Control+U: upload files
Control+Shift+U: upload a folder
Control+D: download the selected items
{QUEUE_KEYS}F5: read the folder again
F7: new folder
Control+T: show the transfer window
Control+H: hide the client in the {TRAY}
Control+comma: settings for sounds, speech and updates
Escape: cancel the transfer, after a question
In the file list:
Enter: open a folder
Backspace: go to the parent folder
F2: rename
Delete: delete
{SELECT}Shift with arrows: select several items. Control+A: select all

TRANSFERS
When you download a folder, a message tells you how big it is after you choose where to \
save it. Press Enter to start the download, or Escape to cancel it.
A transfer window opens for every download and upload. It shows the progress, the speed \
and the state of each file. Closing it does not stop the transfer.
If you close the client during a transfer, it continues in the {TRAY}. \
Notifications tell you what is being transferred and when it is finished. {REOPEN}

{QUEUE}SOUNDS AND SPEECH
There are different sounds for a connection that works, a finished download, a finished \
upload, and a failed transfer. The progress is spoken every 10 percent. Press \
Control+comma to hear the sounds, change how often the progress is spoken, or turn \
either of them off. There you can also choose the {VOICE}, which keeps speaking \
while the client is hidden in the {TRAY}.{VOICES}

NAMES FOR CONNECTIONS
Choose any name when you add a connection. To change it later, open the Connection \
menu and choose Edit or rename connection.

NO CACHE
Files go straight to the place you choose, and no copies are kept. Folders are read \
again every time. {SAVED}

CLOUD STORAGE
Dropbox, OneDrive and Google Drive sign in through your web browser. The page asks \
you to allow a program called rclone, which does the transfers for this program. \
Google Drive also needs your own free Google client ID and secret. The Google Drive \
window has a button that opens the instructions.
"""
TRAY = "menu bar" if system.MAC else "system tray"
if system.WINDOWS:
    HELP_PARTS = {
        "QUEUE_KEYS": "Control+Shift+D: add the selected items to the download queue\n"
                      "Control+Q: show the download queue\n",
        "QUEUE": "DOWNLOAD QUEUE\n"
                 "Collect files and folders first, and download them all at once. Select items and "
                 "press Control+Shift+D. Then go to another folder, or another connection, and add "
                 "more. You can also add items while a transfer is running.\n"
                 "Control+Q shows the queue. There, Alt+Up and Alt+Down change the order, Delete "
                 "removes the selected items from the queue, and Download all asks where to save "
                 "everything. If one item fails, the others are still downloaded. Items that "
                 "failed or were cancelled stay in the queue, so you can try them again. If two "
                 "items have the same name, the second one gets a number. The queue is emptied "
                 "when you close the client.\n\n",
        "VOICES": " The list also has every SAPI voice on this computer, so you can choose which "
                  "one you hear. Press Hear the Windows voice to try it.",
        "SELECT": "Control+Space: select or unselect an item\nApplications key: menu of actions\n",
        "REOPEN": "Choose the notification or the tray icon to open the window again. To reach the "
                  "icon with the keyboard, press Windows+B, and look under Show hidden icons if it "
                  "is not there.",
        "SAVED": "Only your connections are saved, encrypted for your Windows account. They cannot "
                 "be used on another computer or by another Windows user."}
else:
    HELP_PARTS = {
        "QUEUE_KEYS": "", "QUEUE": "", "VOICES": "",
        "SELECT": "Shift+F10: menu of actions\n" if not system.MAC else "",
        "REOPEN": ("To open the window again, choose the program in the Dock. The program also has "
                   "an icon in the menu bar. In VoiceOver, press VO+M twice to reach it."
                   if system.MAC else
                   "To open the window again, start the program again. Some desktops also show "
                   "its icon in the system tray."),
        "SAVED": "Only your connections are saved, in an encrypted file. The key is next to it, in "
                 "a folder that only your user account may open, so do not give that folder to "
                 "others."}
for _name, _part in {**HELP_PARTS, "TRAY": TRAY, "VOICE": desktop.VOICE}.items():
    HELP_TEXT = HELP_TEXT.replace("{" + _name + "}", _part)
HELP_TEXT = system.keys(HELP_TEXT)


def size_text(n):
    if n < 0:
        return ""  # for example Google documents, which have no size
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{int(n)} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def download_size_text(what, size, files, unknown):
    text = f"{what}: {size_text(size)} in {files} file{'' if files == 1 else 's'}."
    if unknown:
        text += f" The size of {unknown} of them is not known, so the download may be bigger."
    return text


def date_text(value):
    try:
        when = datetime.fromisoformat(value).astimezone()
        return when.strftime("%Y-%m-%d %H:%M") if when.year > 1980 else ""
    except (ValueError, OSError):
        return ""


class ConnectionDialog(FormDialog):
    """Asks for the details of one connection. The result is in name, values."""

    def __init__(self, parent, kind, taken, name="", old=None, draft=None,
                 new_name=""):
        label = core.SERVICES[kind][0]
        super().__init__(parent, title=f"Edit {name}" if old else f"New {label} connection")
        self.kind, self.taken, self.old = kind, taken, old
        # A draft holds what the user typed before something went wrong.
        draft = draft or {}
        old = {**(old or {}), **draft}
        form = Form(self)
        if self.old:
            suggestion = new_name or name
        else:
            suggestion, n = name or label, 2
            while suggestion.casefold() in taken:
                suggestion, n = f"{label} {n}", n + 1
        self.name_box = form.text("Connection &name (your own choice):", suggestion)
        hint = " (leave empty to keep the current one)" if self.old else ""
        if kind in ("ftp", "sftp"):
            self.host = form.text("&Server address:", old.get("host", ""))
            self.port = form.text("Po&rt:", old.get("port") or (21 if kind == "ftp" else 22))
        if kind == "webdav":
            self.url = form.text("Web &address (URL):", old.get("url", "https://"))
        if kind == "opendrive":
            self.user = form.text("&Email address or user name:", old.get("username", ""))
        elif kind in ("ftp", "sftp", "webdav"):
            self.user = form.text("&User name:", old.get("user", ""))
        if kind in ("ftp", "sftp", "webdav", "opendrive"):
            what = "&Password, or passphrase of the key file" if kind == "sftp" else "&Password"
            self.pw = form.text(f"{what}{hint}:", style=wx.TE_PASSWORD,
                                value=draft.get("pass") or draft.get("password") or
                                draft.get("key_file_pass") or "")
        if kind == "sftp":
            self.key = form.text("Private &key file (optional):", old.get("key_file", ""))
            browse = wx.Button(self, label="&Browse for key file...")
            browse.Bind(wx.EVT_BUTTON, self.on_browse)
            form.sizer.Add(browse, 0, wx.LEFT | wx.BOTTOM, 6)
        if kind == "ftp":
            chosen = 0
            if old:
                chosen = 0 if old.get("explicit_tls") == "true" else 1 if old.get("tls") == "true" else 2
            self.tls = form.choice("&Encryption:", [
                "Explicit TLS (recommended)", "Implicit TLS, usually port 990",
                "None. Passwords and files can be read by others"], chosen)
            self.any_cert = form.check("&Allow any certificate, for a server you know that made its own",
                                       old.get("no_check_certificate") == "true")
        if kind == "webdav":
            self.vendors = ["other", "nextcloud", "owncloud"]
            vendor = old.get("vendor", "other")
            self.vendor = form.choice("Server &type:", ["Other", "Nextcloud", "ownCloud"],
                                      self.vendors.index(vendor) if vendor in self.vendors else 0)
        if kind == "drive":
            self.client_id = form.text("Google &client ID:", old.get("client_id", ""))
            self.secret = form.text(f"Google client &secret{hint}:", draft.get("client_secret", ""),
                                    style=wx.TE_PASSWORD)
            how = wx.Button(self, label="&How to get a Google client ID (opens your web browser)")
            how.Bind(wx.EVT_BUTTON, lambda e: webbrowser.open(GOOGLE_HELP))
            form.sizer.Add(how, 0, wx.LEFT | wx.BOTTOM, 6)
        if core.SERVICES[kind][1]:
            form.add(wx.StaticText(self, label=(
                "Your web browser opens so you can sign in.\n"
                "The page asks you to allow rclone, which does the transfers.")))
        self.finish(form.sizer)
        if core.SERVICES[kind][1]:
            self.FindWindow(wx.ID_OK).SetLabel("Sign &in with your web browser")
            self.Fit()
        for first in (self.name_box, getattr(self, "host", None), getattr(self, "url", None),
                      getattr(self, "user", None), getattr(self, "client_id", None)):
            if first:
                first.SetFocus()
                if first is self.name_box:
                    first.SelectAll()
                break

    def on_browse(self, event):
        with wx.FileDialog(self, "Choose your private key file",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as d:
            if d.ShowModal() == wx.ID_OK:
                self.key.SetValue(d.GetPath())
                self.key.SetFocus()

    def save(self):
        name = self.name_box.GetValue().strip()
        if not core.valid_name(name):
            raise self.Problem(self.name_box, "The name needs at least two characters. Use only "
                                              "letters, numbers, spaces, dots, dashes and underscores.")
        if name.casefold() in self.taken:
            raise self.Problem(self.name_box, f"There is already a connection called {name}.")
        self.name = name
        v, kind = {}, self.kind
        if kind in ("ftp", "sftp"):
            v["host"] = self.host.GetValue().strip()
            if not v["host"] or "/" in v["host"] or " " in v["host"]:
                raise self.Problem(self.host, "Enter only the server's name or address, for example "
                                              "ftp.example.com")
            try:
                v["port"] = int(self.port.GetValue())
            except ValueError:
                v["port"] = 0
            if not 1 <= v["port"] <= 65535:
                raise self.Problem(self.port, "The port must be a number from 1 to 65535.")
        if kind == "webdav":
            v["url"] = self.url.GetValue().strip()
            if not v["url"].lower().startswith(("https://", "http://")) or len(v["url"]) < 10:
                raise self.Problem(self.url, "The web address must start with https:// or http://")
            if v["url"].lower().startswith("http://") and not ask(
                    self, "This address is not encrypted, so others may be able to read your "
                          "password and files. Use it anyway?"):
                raise self.Problem(self.url, "Change the start of the address to https://")
            v["vendor"] = self.vendors[self.vendor.GetSelection()]
        if hasattr(self, "user"):
            user = self.user.GetValue().strip()
            if not user and kind in ("sftp", "opendrive"):
                raise self.Problem(self.user, "Please enter your user name.")
            v["username" if kind == "opendrive" else "user"] = \
                user or ("anonymous" if kind == "ftp" else "")
        if hasattr(self, "pw"):
            pw = self.pw.GetValue()
            key = self.key.GetValue().strip().strip('"') if kind == "sftp" else ""
            if kind == "sftp":
                if key and not os.path.isfile(key):
                    raise self.Problem(self.key, "The key file was not found.")
                v["key_file"] = key
            if not pw and not self.old and not key and kind in ("sftp", "opendrive"):
                raise self.Problem(self.pw, "Please enter a password.")
            if pw:
                v["key_file_pass" if key else "password" if kind == "opendrive" else "pass"] = pw
            elif kind == "ftp" and not self.old:
                v["pass"] = "anonymous@"
        if kind == "sftp":
            # Our transfers need no commands on the server.
            v.update(shell_type="none", disable_hashcheck="true")
        if kind == "ftp":
            choice = self.tls.GetSelection()
            v["explicit_tls"] = "true" if choice == 0 else "false"
            v["tls"] = "true" if choice == 1 else "false"
            v["no_check_certificate"] = "true" if self.any_cert.GetValue() else "false"
        if kind == "drive":
            v["client_id"] = self.client_id.GetValue().strip()
            secret = self.secret.GetValue().strip()
            if not v["client_id"]:
                raise self.Problem(self.client_id, "Google Drive needs your own client ID. Press the "
                                                   "How to get button for instructions.")
            if secret:
                v["client_secret"] = secret
            elif not self.old:
                raise self.Problem(self.secret, "Please enter the client secret.")
            v["scope"] = "drive"
        self.values = v


class SignInDialog(wx.Dialog):
    """Shown while the user signs in with the web browser."""

    def __init__(self, parent, label):
        super().__init__(parent, title=f"Signing in to {label}")
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="&What to do:"), 0, wx.ALL, 8)
        box = wx.TextCtrl(self, size=self.FromDIP(wx.Size(480, 90)),
                          style=wx.TE_MULTILINE | wx.TE_READONLY, value=system.keys(
            f"Sign in to {label} in your web browser and allow access. Then press Alt+Tab to come back here. "
            "This window closes by itself when you are done. Press Escape to cancel."))
        s.Add(box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        s.Add(wx.Button(self, wx.ID_CANCEL, "Cancel"), 0, wx.ALL, 8)
        self.SetSizerAndFit(s)
        self.CentreOnParent()
        box.SetFocus()


class TrustDialog(wx.Dialog):
    """Shows a server's fingerprint in a field that the arrow keys can review."""

    def __init__(self, parent, unknown):
        super().__init__(parent, title="Do you trust this server?")
        form = Form(self)
        form.add(wx.StaticText(self, label=(
            f"You have not connected to {unknown.host} before, or its identity has changed.\n"
            "Compare the fingerprint with the one the server's owner gave you.")))
        box = form.text("Server &fingerprint:", unknown.fingerprint, wx.TE_READONLY)
        row = wx.BoxSizer(wx.HORIZONTAL)
        yes = wx.Button(self, wx.ID_YES, "&Trust this server")
        no = wx.Button(self, wx.ID_CANCEL, "&Do not trust")
        yes.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_YES))
        row.Add(yes, 0, wx.RIGHT, 8)
        row.Add(no)
        form.add(row)
        no.SetDefault()
        self.SetSizerAndFit(form.sizer)
        self.SetSize(max(self.FromDIP(620), self.GetSize().width), self.GetSize().height)
        self.CentreOnParent()
        box.SetFocus()


class ClientSettingsDialog(FormDialog):
    STEPS = (0, 5, 10, 20, 25, 50)

    def __init__(self, parent, config):
        super().__init__(parent, title="Client settings")
        self.config = config
        form = Form(self)
        self.sounds = form.check("&Play sounds", config["sounds"])
        row = wx.BoxSizer(wx.HORIZONTAL)
        for label, sound in (("Hear &connected", "connected"), ("Hear &download finished", "downloaded"),
                             ("Hear &upload finished", "uploaded"), ("Hear &failed", "failed")):
            b = wx.Button(self, label=label)
            b.Bind(wx.EVT_BUTTON, lambda e, n=sound: feedback.play(n))
            row.Add(b, 0, wx.RIGHT, 6)
        form.add(row)
        every = config["speak_every"]
        self.every = form.choice("Speak the p&rogress of transfers:", [
            f"Every {n} percent" if n else "Never" for n in self.STEPS],
            self.STEPS.index(every) if every in self.STEPS else 2)
        # Each installed SAPI voice has its own line, after the default one.
        installed = feedback.voices()
        self.voice_ids = [""] + [v for v, _ in installed]
        chosen = config["sapi_voice"]
        self.voice = form.choice("Speak transfers &with:", [
            "My screen reader, while the client is in front",
            f"The {'default ' if installed else ''}{desktop.VOICE}, also while the client is hidden",
            *(name for _, name in installed)],
            1 + (self.voice_ids.index(chosen) if chosen in self.voice_ids else 0)
            if config["windows_voice"] else 0)
        test = wx.Button(self, label=f"&Hear the {desktop.VOICE}")
        test.Bind(wx.EVT_BUTTON, lambda e: feedback.speak("Download 50 percent", self.voice_id()) or message(
            self, "The computer could not speak. Check that a voice is installed.", wx.ICON_ERROR))
        form.sizer.Add(test, 0, wx.LEFT | wx.BOTTOM, 6)
        self.updates = form.check("Check for &new versions once a day", config["check_updates"])
        self.finish(form.sizer)
        self.sounds.SetFocus()

    def voice_id(self):
        """The chosen SAPI voice. Empty for the default voice, or for the screen reader."""
        return self.voice_ids[max(self.voice.GetSelection() - 1, 0)]

    def save(self):
        self.config.update({"sounds": self.sounds.GetValue(),
                            "speak_every": self.STEPS[self.every.GetSelection()],
                            "windows_voice": self.voice.GetSelection() > 0,
                            "sapi_voice": self.voice_id(),
                            "check_updates": self.updates.GetValue()})


class ClientFrame(wx.Frame):
    app_title = TITLE

    def __init__(self, exe, data_dir, main):
        super().__init__(None, title=TITLE, size=wx.ScreenDC().FromDIP(wx.Size(860, 600)))
        self.SetIcon(main.GetIcon())
        self.main = main      # the server window, which owns the tray icon
        self.client = core.Client(exe, data_dir)
        self.saved = []       # (name, type)
        self.name = ""        # the open connection, or empty
        self.path = ""
        self.items = []
        self.busy = False     # one folder action at a time
        self.queue = []       # actions waiting for the current one
        self.changing = ""    # what is being changed on the server, if anything
        self.loaded = False
        self.last_status = 0
        self.transferring = False
        self.progress = None  # the transfer window
        self.downloads = DownloadQueue()  # only filled on Windows
        self.queue_window = None          # while it is open
        self.unseen = False   # a transfer ended while everything was hidden
        self.doing = ("", "") # title and text for notifications
        self.cancel_event = threading.Event()
        self.closed = False
        self.build_menu()
        self.build_window()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.CentreOnScreen()
        self.load_connections(first=True)

    # -- building

    def build_menu(self):
        bar = wx.MenuBar()

        def menu(title, *items):
            m = wx.Menu()
            for item in items:
                if item is None:
                    m.AppendSeparator()
                    continue
                entry = m.Append(wx.ID_ANY, item[0])
                self.Bind(wx.EVT_MENU, lambda e, a=item[1]: a(), entry)
                if item[1] == self.cancel_transfer:
                    self.cancel_item = entry
            bar.Append(m, title)

        menu("Conne&ction", ("&New connection...\tCtrl+N", self.new_connection),
             ("&Edit or rename connection...", self.edit_connection),
             ("&Remove connection...", self.remove_connection), None,
             ("Se&ttings...\tCtrl+,", self.settings),
             ("&Show the server window", self.main.bring_back),
             (f"&Hide in the {TRAY}\t{'Shift+' if system.MAC else ''}Ctrl+H", self.hide), ("&Close", self.Close))
        menu("&File", ("&Open folder (Enter)", self.open_selected),
             ("&Parent folder (Backspace)", self.go_up),
             ("Re&fresh\tF5", self.refresh), None,
             ("&Upload files...\tCtrl+U", self.upload_files),
             ("Up&load a folder...\tCtrl+Shift+U", self.upload_folder),
             ("&Download...\tCtrl+D", self.download),
             *((("&Add to the download queue\tCtrl+Shift+D", self.add_to_queue),
                ("Download &queue...\tCtrl+Q", self.show_queue)) if system.WINDOWS else ()),
             ("&Transfer window\tCtrl+T", self.show_progress),
             ("&Cancel transfer (Escape)", self.cancel_transfer), None,
             ("&New folder...\tF7", self.new_folder), ("Rena&me... (F2)", self.rename),
             ("D&elete... (Delete)", self.delete))
        menu("&Help", ("&Help\tF1", self.help),
             ("&Check for updates...", lambda: self.main.updates.check(self)))
        self.cancel_item.Enable(False)
        self.SetMenuBar(bar)

    def build_window(self):
        root = wx.Panel(self)
        s = wx.BoxSizer(wx.VERTICAL)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(root, label="Co&nnection:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.choice = wx.Choice(root)
        row.Add(self.choice, 1, wx.RIGHT, 8)
        self.buttons(root, row, ("C&onnect", self.connect), ("Ne&w...", self.new_connection))
        s.Add(row, 0, wx.EXPAND | wx.ALL, 8)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(root, label="Curren&t folder:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.where = wx.TextCtrl(root, style=wx.TE_READONLY, value="Not connected")
        row.Add(self.where, 1)
        s.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        s.Add(wx.StaticText(root, label="F&iles and folders:"), 0, wx.ALL, 8)
        self.list = desktop.ReportList(root, style=wx.LC_REPORT)
        for i, (name, width) in enumerate((("Name", 380), ("Type", 80), ("Size", 110), ("Changed", 170))):
            self.list.InsertColumn(i, name, width=self.FromDIP(width))
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self.open_selected())
        self.list.Bind(wx.EVT_KEY_DOWN, self.on_list_key)
        self.list.Bind(wx.EVT_CONTEXT_MENU, self.on_context_menu)
        s.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.buttons(root, row, ("&Upload files...", self.upload_files), ("&Download...", self.download),
                     *((("&Add to queue", self.add_to_queue), ("&Queue...", self.show_queue))
                       if system.WINDOWS else ()),
                     ("New folde&r...", self.new_folder), ("Rena&me...", self.rename),
                     ("D&elete...", self.delete))
        s.Add(row, 0, wx.ALL, 8)

        s.Add(wx.StaticText(root, label="Transfer progress:"), 0, wx.LEFT, 8)
        self.gauge = wx.Gauge(root, range=100)
        s.Add(self.gauge, 0, wx.EXPAND | wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(root, label="&Status:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.status = wx.TextCtrl(root, style=wx.TE_READONLY)
        row.Add(self.status, 1)
        s.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        root.SetSizer(s)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char)
        desktop.name_controls(self)
        self.choice.SetFocus()

    @staticmethod
    def buttons(parent, sizer, *entries):
        for label, action in entries:
            b = wx.Button(parent, label=label)
            b.Bind(wx.EVT_BUTTON, lambda e, a=action: a())
            sizer.Add(b, 0, wx.RIGHT, 8)

    # -- helpers

    def say(self, text, speak=True):
        text = system.keys(text)
        if self.status.GetValue() != text:
            at = self.status.GetInsertionPoint()
            self.status.SetValue(text)
            self.status.SetInsertionPoint(min(at, len(text)))
        if speak:
            announce(self, text)

    def has_dialog(self):
        return desktop.has_dialog(self)

    def idle(self):
        """Check before asking the user anything, so no answer is wasted."""
        if self.busy:
            self.say("Please wait, still busy")
        return not self.busy

    def work(self, text, job, done=None, failed=None, changing=False):
        """Run job in the background, then done(result) in the window."""
        if self.busy:
            self.queue.append((text, job, done, failed, changing))
            return
        self.busy = True
        self.changing = text if changing else ""
        self.say(text, speak=False)
        running = [True]

        def still_busy(words, again):
            if running[0] and not self.closed:
                announce(self, words)
                wx.CallLater(again, still_busy, f"Still working. {text}", 15000)
        # Quick actions stay quiet. Slow ones must not sound like a dead button.
        wx.CallLater(1000, still_busy, text, 15000)

        def finish(result, error):
            running[0] = False
            if self.closed:
                return
            self.release()
            self.say("Ready", speak=False)
            if error:
                if not (failed and failed(error)):
                    self.problem(error)
            elif done:
                done(result)
            self.next_job()

        def run():
            result = error = None
            try:
                result = job()
            except Exception as e:
                error = e
            wx.CallAfter(finish, result, error)
        threading.Thread(target=run, daemon=True).start()

    def release(self):
        self.busy, self.changing = False, ""

    def next_job(self):
        if self.queue and not self.busy and not self.closed:
            self.work(*self.queue.pop(0))

    def when_free(self, action):
        """Do something that needs the user, once no other dialog is open."""
        if self.closed:
            return
        if self.has_dialog():
            wx.CallLater(300, self.when_free, action)
        else:
            action()

    def problem(self, error):
        self.when_free(lambda: self.show_problem(error))

    @staticmethod
    def error_text(error):
        return str(error) if isinstance(error, core.ClientError) else \
            f"Something went wrong. {type(error).__name__}: {error}"

    def show_problem(self, error):
        message(self, self.error_text(error), wx.ICON_ERROR)

    def selected(self):
        out, i = [], self.list.GetFirstSelected()
        while i >= 0:
            out.append(self.items[i])
            i = self.list.GetNextSelected(i)
        return out

    def need_selection(self):
        if not self.connected():
            return []
        items = self.selected()
        if not items:
            message(self, "Select a file or folder in the list first." if self.items else
                    "This folder is empty.")
        return items

    def connected(self):
        if not self.name:
            message(self, "Connect first. Choose a connection and press Connect.")
        return bool(self.name)

    # -- connections

    def load_connections(self, select=None, then=None, first=False):
        def done(found):
            current = select or (self.saved[self.choice.GetSelection()][0]
                                 if self.choice.GetSelection() >= 0 else None)
            self.saved, self.loaded = found, True
            self.choice.Set([f"{n} ({core.SERVICES[k][0]})" for n, k in found])
            names = [n for n, _ in found]
            if found:
                self.choice.SetSelection(names.index(current) if current in names else 0)
            if then:
                then()
            elif not found:
                self.say("No connections yet. Press Control+N to add one.")
            elif first:
                self.say(f"{len(found)} connection{'' if len(found) == 1 else 's'}. "
                         f"{self.choice.GetStringSelection()} selected")
        self.work("Reading your connections", self.client.connections, done)

    def chosen(self):
        i = self.choice.GetSelection()
        if i >= 0:
            return self.saved[i]
        if self.busy:
            self.say("Still reading your connections, please wait")
        elif not self.loaded:
            self.load_connections(first=True)  # reading failed before: try again
        else:
            message(self, "There are no connections yet. Press Control+N to add one.")
        return None, None

    def new_connection(self):
        if not self.idle():
            return
        kinds = list(core.SERVICES)
        with wx.SingleChoiceDialog(self, "Which service do you want to connect to?",
                                   "New connection", [core.SERVICES[k][0] for k in kinds]) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            kind = kinds[d.GetSelection()]
        self.connection_form(kind, "", None)

    def edit_connection(self):
        name, kind = self.chosen()
        if name and self.idle():
            self.work("Reading the connection", lambda: self.client.get(name),
                      lambda old: self.connection_form(kind, name, old))

    def connection_form(self, kind, name, old, draft=None, new_name=""):
        """Show the form. If saving fails it comes back with everything filled in."""
        taken = [n.casefold() for n, _ in self.saved if not (old and n == name)]
        with ConnectionDialog(self, kind, taken, name, old, draft, new_name) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            wanted, values = d.name, d.values
        if not old:
            name = wanted

        def again():
            if old or kind not in ("dropbox", "onedrive"):  # new ones have nothing to type
                self.connection_form(kind, name, old, values, wanted)

        if old and wanted != name:
            if self.transferring:
                message(self, "A transfer is running. Wait for it to finish before you rename a "
                              "connection.")
                again()
                return
            if core.SERVICES[kind][1] and all(str(old.get(k, "")) == v for k, v in values.items()):
                # Only the name of a cloud connection: no need to sign in again.
                self.work("Renaming the connection", lambda: self.client.rename_connection(name, wanted),
                          lambda _: self.saved_connection(name, wanted), changing=True)
                return

        def failed(error):
            def show():
                self.show_problem(error)
                again()
            self.when_free(show)
            return True

        if kind != "sftp":
            self.store(name, wanted, kind, values, bool(old), failed, again)
            return

        def unknown(error):
            if not isinstance(error, core.UnknownHost):
                return failed(error)

            def ask_trust():
                with TrustDialog(self, error) as d:
                    trusted = d.ShowModal() == wx.ID_YES
                if trusted:
                    self.client.trust(error)
                    self.store(name, wanted, kind, values, bool(old), failed, again)
                else:
                    again()
            self.when_free(ask_trust)
            return True
        values["known_hosts_file"] = self.client.rc.known_hosts
        self.work("Checking the server", lambda: self.client.check_host(
            values["host"], values["port"], replace=True),
            lambda _: self.store(name, wanted, kind, values, bool(old), failed, again), unknown)

    def saved_connection(self, old, new):
        if self.name == old:
            self.name = new
        self.downloads.rename_connection(old, new)
        self.load_connections(new, lambda: self.open(new, "", connecting=True))

    def store(self, name, wanted, kind, values, existing, failed, again):
        """name: as it is saved now. wanted: the name it should have."""
        def saved(_=None):
            if name == wanted:
                self.saved_connection(name, name)
            else:
                self.work("Renaming the connection", lambda: self.client.rename_connection(name, wanted),
                          lambda _: self.saved_connection(name, wanted), changing=True)
        if core.SERVICES[kind][1]:
            self.sign_in(name, kind, values, existing, saved, failed, again)
        else:
            self.work("Saving the connection",
                      lambda: self.client.save(name, kind, values, existing), saved, failed)

    def sign_in(self, name, kind, values, existing, saved, failed, again):
        """Cloud services: wait for the web browser in a window with Cancel."""
        stop = threading.Event()
        with SignInDialog(self, core.SERVICES[kind][0]) as d:
            def close(_=None):
                if d and d.IsModal():
                    d.EndModal(wx.ID_OK)

            def job():
                try:
                    self.client.save(name, kind, values, existing, stop.is_set)
                finally:
                    wx.CallAfter(close)

            def done(_):
                self.come_forward()
                saved()

            def not_done(error):
                if isinstance(error, core.Cancelled):
                    self.say("Sign in cancelled")
                    self.when_free(again)
                    return True
                self.come_forward()
                return failed(error)
            finished = threading.Event()

            def job_and_flag():
                try:
                    job()
                finally:
                    finished.set()
            self.work("Signing in", job_and_flag, done, not_done)
            if d.ShowModal() == wx.ID_OK or finished.is_set():
                return
        stop.set()
        self.say("Cancelling the sign in")

        def give_up():
            while not finished.wait(0.5):
                self.client.cancel_sign_in()
        threading.Thread(target=give_up, daemon=True).start()

    def remove_connection(self):
        name, kind = self.chosen()
        if not name or not self.idle() or \
                not ask(self, f"Remove the connection {name}? Files on the server are not deleted."):
            return

        def reloaded():
            self.choice.SetFocus()
            self.say(f"{name} removed." + ("" if self.saved else
                                            " No connections left. Press Control+N to add one."))

        def done(_):
            self.downloads.forget_connection(name)
            if self.name == name:
                self.name, self.path, self.items = "", "", []
                self.list.DeleteAllItems()
                self.where.SetValue("Not connected")
                self.SetTitle(TITLE)
            self.load_connections(then=reloaded)
        self.work("Removing", lambda: self.client.remove(name), done)

    def connect(self):
        name, _ = self.chosen()
        if name and self.idle():
            self.open(name, "", connecting=True)

    # -- browsing

    def open(self, name, path, select=None, focus=True, note="", speak=True,
             connecting=False):
        started_at = wx.Window.FindFocus()

        def done(items):
            # When the same folder is read again, stay where the user is now.
            same = (name, path) == (self.name, self.path)
            at = self.list.GetFocusedItem()
            chosen = {i["Name"] for i in self.selected()} if same and not select else set()
            here = self.items[at]["Name"] if same and 0 <= at < len(self.items) else None
            self.name, self.path, self.items = name, path, items
            self.where.SetValue(f"{name}: /{path}")
            self.SetTitle(f"{path.rsplit('/', 1)[-1] or name} - {TITLE}")
            self.list.Freeze()
            self.list.DeleteAllItems()
            for i, item in enumerate(items):
                self.list.InsertItem(i, item["Name"])
                self.list.SetItem(i, 1, "Folder" if item["IsDir"] else "File")
                self.list.SetItem(i, 2, "" if item["IsDir"] else size_text(item["Size"]))
                self.list.SetItem(i, 3, date_text(item.get("ModTime", "")))
            self.list.Thaw()
            if items:
                names = [i["Name"] for i in items]
                wanted = select or here
                if wanted in names:
                    at = names.index(wanted)
                else:
                    at = min(max(at, 0), len(items) - 1) if same else 0
                for i, n in enumerate(names):
                    if n in chosen:
                        self.list.Select(i)
                if self.list.GetFirstSelected() < 0:
                    self.list.Select(at)
                self.list.Focus(at)
            # Do not pull the focus away if the user has moved on meanwhile.
            if focus and not self.has_dialog() and wx.Window.FindFocus() in (started_at, None):
                self.list.SetFocus()
            count = f"{len(items)} item{'' if len(items) == 1 else 's'}" if items else "empty folder"
            if connecting:
                self.sound("connected")
            self.say(f"{'Connected to ' if connecting else ''}{note}{'. ' if note else ''}{path.rsplit('/', 1)[-1] or name}, {count}",
                     speak=speak)

        def failed(error):
            if note:
                self.say(note)  # what was done before is still true
            return False
        self.work("Opening the folder", lambda: self.client.list(name, path), done, failed)

    def refresh(self, select=None, note=""):
        if self.connected():
            self.open(self.name, self.path, select, focus=False, note=note)

    def open_selected(self):
        items = self.need_selection()
        if len(items) > 1:
            message(self, "Select only one folder to open.")
        elif items and items[0]["IsDir"]:
            if self.idle():
                self.open(self.name, self.join_to(self.path, items[0]["Name"]))
        elif items:
            message(self, "This is a file. Press Control+D to download it. Files are never opened "
                          "from a hidden copy.")

    def go_up(self):
        if not self.connected() or not self.idle():
            return
        if not self.path:
            self.say("This is the top folder")
            return
        parent, _, leaf = self.path.rpartition("/")
        self.open(self.name, parent, select=leaf)

    def on_list_key(self, event):
        key = event.GetKeyCode()
        if event.GetModifiers() == wx.MOD_CONTROL and key == ord("A"):
            for i in range(self.list.GetItemCount()):
                self.list.Select(i)
            self.say(f"{len(self.items)} selected")
        elif event.HasAnyModifiers():
            event.Skip()
        elif key == wx.WXK_SPACE:
            # Only selects. Passing it on would also open the folder.
            i = self.list.GetFocusedItem()
            if i >= 0:
                self.list.Select(i)
        elif key == wx.WXK_BACK:
            self.go_up()
        elif key == wx.WXK_F2:
            self.rename()
        elif key in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
            self.delete()
        else:
            event.Skip()

    def on_context_menu(self, event):
        menu = wx.Menu()
        for label, action in (("&Open folder", self.open_selected), ("&Download...", self.download),
                              *((("&Add to the download queue", self.add_to_queue),)
                                if system.WINDOWS else ()),
                              ("&Upload files...", self.upload_files), ("&New folder...", self.new_folder),
                              ("Rena&me...", self.rename), ("D&elete...", self.delete)):
            entry = menu.Append(wx.ID_ANY, label)
            # After the menu has closed, so dialogs get the focus properly.
            self.list.Bind(wx.EVT_MENU, lambda e, a=action: wx.CallAfter(a), entry)
        self.list.PopupMenu(menu)
        menu.Destroy()

    def on_char(self, event):
        dropped = desktop.is_dropped_down(self.choice)
        if event.GetKeyCode() == wx.WXK_ESCAPE and self.transferring and not dropped:
            # The transfer window closes with Escape too: one press too many must not cancel.
            if ask(self, "Cancel the transfer?"):
                self.cancel_transfer()
        else:
            event.Skip()

    # -- changing files

    def ask_name(self, prompt, title, value=""):
        """Ask for a file name that is not used in this folder yet."""
        original, taken = value, {i["Name"].casefold() for i in self.items}
        while True:
            with wx.TextEntryDialog(self, prompt, title, value) as d:
                if d.ShowModal() != wx.ID_OK:
                    return None
                value = d.GetValue().strip()
            if original and value == original:
                self.say("The name was not changed")
                return None
            if not value or "/" in value or "\\" in value or value in (".", ".."):
                message(self, "Enter a name without slashes.", wx.ICON_ERROR)
            elif value.casefold() in taken and value.casefold() != original.casefold():
                message(self, f"There is already something called {value} here.", wx.ICON_ERROR)
            else:
                return value

    # The folder is noted before each question. Answers always apply to it, even
    # if the window shows something else by then.

    def show_result(self, name, path, select, note):
        if (self.name, self.path) == (name, path):
            self.refresh(select, note)
        else:
            self.say(note)

    def new_folder(self):
        if not self.connected() or not self.idle():
            return
        name, path = self.name, self.path
        new = self.ask_name("Name of the new folder:", "New folder")
        if new:
            self.work("Creating the folder", lambda: self.client.mkdir(name, self.join_to(path, new)),
                      lambda _: self.show_result(name, path, new, f"{new} created"), changing=True)

    def rename(self):
        items = self.need_selection()
        if len(items) > 1:
            message(self, "Select only one item to rename.")
        elif items and self.idle():
            name, path, old = self.name, self.path, items[0]
            new = self.ask_name("New name:", f"Rename {old['Name']}", old["Name"])
            if new:
                a, b = self.join_to(path, old["Name"]), self.join_to(path, new)
                self.work("Renaming", lambda: self.client.rename(name, a, b, old["IsDir"]),
                          lambda _: self.show_result(name, path, new, "Renamed"), changing=True)

    def delete(self):
        items = self.need_selection()
        if not items or not self.idle():
            return
        name, path = self.name, self.path
        jobs = [(self.join_to(path, i["Name"]), i["IsDir"]) for i in items]
        # Afterwards, stay near the place where the user was.
        gone = {i["Name"] for i in items}
        first = self.items.index(items[0])
        near = [i["Name"] for i in self.items[first:] if i["Name"] not in gone] or \
               [i["Name"] for i in reversed(self.items[:first]) if i["Name"] not in gone] or [None]
        what = items[0]["Name"] if len(items) == 1 else f"these {len(items)} items"
        inside = " and everything inside" if any(i["IsDir"] for i in items) else ""
        if not ask(self, f"Delete {what}{inside} from {name}? You may not be able to undo this."):
            return
        finished = []

        def job():
            for item, is_dir in jobs:
                self.client.delete(name, item, is_dir)
                finished.append(item)

        def failed(error):
            self.problem(error)
            stay = items[len(finished)]["Name"]  # the one that could not be deleted
            self.show_result(name, path, stay, f"{len(finished)} of {len(jobs)} deleted")
            return True
        self.work("Deleting", job, lambda _: self.show_result(name, path, near[0], "Deleted"),
                  failed, changing=True)

    # -- transfers

    def may_transfer(self):
        if self.transferring:
            message(self, "A transfer is already running. Wait for it to finish, or cancel it first.")
            return False
        return self.connected()

    def upload_files(self):
        if not self.may_transfer() or not self.idle():
            return
        name, path = self.name, self.path
        with wx.FileDialog(self, f"Upload to {name}",
                           style=wx.FD_OPEN | wx.FD_MULTIPLE | wx.FD_FILE_MUST_EXIST) as d:
            if d.ShowModal() == wx.ID_OK:
                self.upload(name, path, [(p, False) for p in d.GetPaths()])

    def upload_folder(self):
        if not self.may_transfer() or not self.idle():
            return
        name, path = self.name, self.path
        with wx.DirDialog(self, f"Choose a folder to upload to {name}",
                          style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST) as d:
            if d.ShowModal() == wx.ID_OK:
                if os.path.basename(d.GetPath()):
                    self.upload(name, path, [(d.GetPath(), True)])
                else:
                    message(self, "Choose a folder, not a whole drive.")

    def upload(self, name, path, sources):
        self.transferring = True  # from here on, no other transfer may start

        def done(present):
            names = {i["Name"].casefold() for i in present}
            jobs = [(p, self.join_to(path, os.path.basename(p)), is_dir) for p, is_dir in sources]
            clash = [os.path.basename(p) for p, _ in sources if os.path.basename(p).casefold() in names]

            def decide():
                if self.may_replace(clash):
                    self.run_transfer(name, jobs, True, path)
                else:
                    self.transferring = False
            self.when_free(decide)

        def failed(error):
            self.transferring = False
            return False
        self.work("Checking the folder", lambda: self.client.list(name, path), done, failed)

    @staticmethod
    def join_to(path, leaf):
        return f"{path}/{leaf}" if path else leaf

    def may_replace(self, clash):
        if not clash:
            return True
        what = f"{clash[0]} already exists" if len(clash) == 1 else f"{len(clash)} items already exist"
        return ask(self, f"{what} there. Replace? In folders, files with the same name are replaced.")

    def download(self):
        if not self.may_transfer() or not self.idle():
            return
        items = self.need_selection()
        if not items:
            return
        name, path = self.name, self.path
        with wx.DirDialog(self, "Choose where to save the download") as d:
            if d.ShowModal() != wx.ID_OK:
                return
            target = d.GetPath()
        # The server chooses these names, so they must not lead anywhere else.
        jobs = [(os.path.join(target, core.safe_name(i["Name"])),
                 self.join_to(path, i["Name"]), i["IsDir"]) for i in items]
        if len({local.casefold() for local, _, _ in jobs}) < len(jobs):
            message(self, "Some of these names are the same on this computer, so one would replace the "
                          "other. Download them one at a time to different folders.")
            return

        def refused():
            self.transferring = False

        def start():
            if self.may_replace([os.path.basename(p) for p, _, _ in jobs if os.path.exists(p)]):
                self.run_transfer(name, jobs, False, target)
            else:
                refused()
        self.transferring = True  # from here on, no other transfer may start
        if not any(i["IsDir"] for i in items):
            start()  # the list already shows the size of files
            return
        self.tell_size([(name, remote, is_dir, i["Size"]) for i, (_, remote, is_dir)
                        in zip(items, jobs)], "", start, refused)

    def tell_size(self, parts, note, start, refused):
        """Tell how big a download is, then start() it or not. note: more to tell.

        parts: (connection, path, is a folder, size)."""
        def measure():
            size = files = unknown = 0
            for name, remote, is_dir, known in parts:
                found = self.client.size(name, remote) if is_dir else (max(0, known), 1, known < 0)
                size, files, unknown = size + found[0], files + found[1], unknown + found[2]
            return size, files, unknown

        def tell(text):
            def show():
                if self.may_download(text + note):
                    start()
                else:
                    refused()
            self.when_free(show)

        def failed(error):  # not knowing the size is no reason to refuse the download
            tell(f"The size of {what} could not be found. " +
                 ("It took too long to count." if isinstance(error, core.Cancelled) else
                  self.error_text(error)))
            return True
        what = describe([remote.rpartition("/")[2] for _, remote, _, _ in parts])
        self.work("Checking the size of the download", measure,
                  lambda found: tell(download_size_text(what, *found)), failed)

    def may_download(self, text):
        """Tell the size. Enter goes on with the download, Escape cancels it."""
        with wx.MessageDialog(self, text, "Download size", wx.OK | wx.CANCEL |
                              wx.ICON_INFORMATION) as d:
            d.SetOKCancelLabels("&Download", "&Cancel")
            return d.ShowModal() == wx.ID_OK

    # -- the download queue

    def add_to_queue(self):
        items = self.need_selection()
        if not items:
            return
        new = self.downloads.add(self.name, [(self.join_to(self.path, i["Name"]), i["IsDir"],
                                              i["Size"]) for i in items])
        what = items[0]["Name"] if len(items) == 1 else items_text(new)
        if not new:
            text = "Already in the download queue"
        else:
            text = f"{what} added to the download queue"
            if new < len(items):
                text += f", {len(items) - new} already there"
        self.say(f"{text}. {items_text(len(self.downloads.entries))} in the queue")

    def show_queue(self):
        if not self.downloads.entries:
            message(self, "The download queue is empty. Select files or folders in the list, and "
                          "press Control+Shift+D to add them.")
            return
        with QueueDialog(self, self.downloads, size_text, lambda: self.transferring) as d:
            self.queue_window = d
            try:
                answer = d.ShowModal()
            finally:
                self.queue_window = None
        if answer == wx.ID_OK:
            self.download_queue()

    def queue_changed(self):
        if self.queue_window:
            self.queue_window.refresh()

    def download_queue(self):
        batch = list(self.downloads.entries)
        if self.transferring or not batch or not self.idle():
            return
        with wx.DirDialog(self, "Choose where to save everything in the queue") as d:
            if d.ShowModal() != wx.ID_OK:
                return
            target = d.GetPath()
        names = local_names(batch)
        jobs = [(os.path.join(target, n), e.path, e.is_dir) for n, e in zip(names, batch)]
        self.transferring = True  # from here on, no other transfer may start
        for e in batch:
            e.active = True

        def refused():
            self.transferring = False
            for e in batch:
                e.active = False
            self.say("Not started. The download queue is kept")

        def start():
            if self.may_replace([n for n, (p, _, _) in zip(names, jobs) if os.path.exists(p)]):
                for e in batch:
                    e.error = ""
                self.run_transfer("", jobs, False, target, batch)
            else:
                refused()
        other = [n for n, e in zip(names, batch) if n != core.safe_name(e.name)]
        note = f"\n\nSome items have the same name, so these get a number: {describe(other)}." \
            if other else ""
        self.tell_size([(e.connection, e.path, e.is_dir, e.size) for e in batch], note,
                       start, refused)

    def transfer_batch(self, batch, jobs, progress, cancelled, ended):
        """Download from several places. One that fails does not stop the others.

        ended(number, error text) is called after each one."""
        for number, (entry, job) in enumerate(zip(batch, jobs)):
            if cancelled():
                raise core.Cancelled("The transfer was cancelled.")
            error = ""
            try:
                self.client.transfer(
                    entry.connection, [job], False,
                    lambda done, _, stats, n=number: done < 1 and progress(n + done, len(jobs), stats),
                    cancelled)
            except core.Cancelled:
                raise
            except Exception as e:
                if self.client.rc.closed:
                    raise
                error = self.error_text(e)
            ended(number, error)
            progress(number + 1, len(jobs), {})

    def run_transfer(self, name, jobs, upload, folder, batch=None):
        """folder: on the server for uploads, on this computer for downloads.

        batch: the entries of the download queue, if that is what is downloaded.
        """
        verb = "Upload" if upload else "Download"
        names = [os.path.basename(p) if upload else r.rsplit("/", 1)[-1] for p, r, _ in jobs]
        if batch:
            names = [os.path.basename(p) for p, _, _ in jobs]  # may have got a number
        what = describe(names)
        here = os.path.dirname(jobs[0][0])
        there = f"{name}: /{jobs[0][1].rpartition('/')[0]}"
        if batch:
            there = describe(list(dict.fromkeys(e.place for e in batch)))
        route = f"From {here} to {there}" if upload else f"From {there} to {here}"
        self.doing = (f"{verb}ing {what}", route)
        self.transferring, self.unseen = True, False
        cancel = self.cancel_event = threading.Event()
        self.cancel_item.Enable(True)
        self.gauge.SetValue(0)
        self.say(f"{verb} started", speak=False)
        self.main.tray.update(activity=self.doing[0])
        if self.progress:
            self.progress.Destroy()
        window = self.progress = TransferFrame(
            self.GetIcon(), self.doing[0], names, route, None if upload else folder,
            self.cancel_transfer, self.hide, self.progress_closed)
        # Shown once the file dialog has closed, so it keeps the focus.
        wx.CallLater(200, lambda: window and window is self.progress and self.IsShown() and
                     self.show_progress())
        spoken, problems = [0], []

        def show(done, total, stats):
            if self.closed or not self.transferring:
                return
            percent = int(100 * done / total)
            self.gauge.SetValue(percent)
            step = self.main.config["speak_every"]
            reached = percent // step * step if step else 0
            speak = percent < 100 and reached > spoken[0]
            if cancel.is_set() or (not speak and done < total and
                                   time.monotonic() - self.last_status < 2):
                return
            self.last_status = time.monotonic()
            text = f"{percent} percent"
            if stats.get("totalBytes"):
                text += f", {size_text(stats.get('bytes', 0))} of {size_text(stats['totalBytes'])}"
            if stats.get("speed"):
                text += f", {size_text(stats['speed'])} per second"
            if stats.get("eta"):
                text += f", {time_text(stats['eta'])}"
            current = [f["name"] for f in stats.get("transferring") or [] if f.get("name")]
            window.update(percent, text + (f". Now: {current[0]}" if current else ""),
                          int(done), f"{verb}ing")
            self.say(f"{verb} {text}", speak=False)
            self.main.tray.update(activity=f"{self.doing[0]}, {percent} percent")
            if speak:
                spoken[0] = reached
                self.speak_transfer(f"{verb} {reached} percent", latest=True)

        def ended(number, problem):
            """One item of the queue is done."""
            if self.closed:
                return
            entry = batch[number]
            entry.active, entry.error = False, problem.split("\n")[0]
            if problem:
                problems.append(f"{entry.name}: {problem}")
                window.failed.add(number)
            else:
                self.downloads.remove([entry])
            window.set_state(number, "Failed" if problem else "Finished")
            self.queue_changed()

        def finish(error):
            if self.closed:
                return
            self.transferring = False
            if batch:
                for e in batch:
                    e.active = False
                self.queue_changed()
                if problems and not error:
                    good = len(jobs) - len(problems)
                    error = core.ClientError(
                        f"{good} of {items_text(len(jobs))} downloaded. {len(problems)} failed and "
                        f"stayed in the download queue. {problems[0]}")
            self.cancel_item.Enable(False)
            self.gauge.SetValue(0)
            self.main.tray.update(activity="")
            cancelled = isinstance(error, core.Cancelled)
            failed = bool(error) and not cancelled
            count = f"{len(jobs)} item{'' if len(jobs) == 1 else 's'}"
            state = "Cancelled" if cancelled else "Failed" if failed else "Finished"
            if batch and failed and len(problems) < len(jobs):
                state = "Partly finished"
            result = f"{verb} {state.lower()}" + ("" if error else f", {count}")
            if batch and cancelled:
                result += ". What was not downloaded is still in the queue"
            detail = f"{result}. {self.error_text(error)}" if failed else result
            window.finish(f"{verb} {state.lower()}: {what}", detail, state)
            self.unseen = not self.IsShown()
            if not cancelled:
                self.sound("failed" if failed else f"{verb.lower()}ed")
            if not self.in_front():
                self.main.tray.notify(f"{verb} {state.lower()}",
                                      f"{what}. {self.error_text(error)}" if failed else
                                      f"{what}. {'Uploaded' if upload else 'Saved'} to "
                                      f"{there if upload else here}" if not error else what)
            refresh = upload and (self.name, self.path) == (name, folder)
            shown = window.IsShown()
            if shown or self.main.config["windows_voice"]:
                self.say(result, speak=False)
                self.speak_transfer(detail if shown else result)
                if failed and not shown and self.IsShown():
                    self.problem(error)
            else:
                self.say(result, speak=not refresh and not failed)
                if failed and self.IsShown():
                    self.problem(error)
            if refresh:  # this also speaks the result, unless the transfer window does
                self.open(name, folder, focus=False, note="" if failed else result,
                          speak=not shown and not self.main.config["windows_voice"])

        def run():
            error = None
            try:
                if batch:
                    self.transfer_batch(batch, jobs, lambda *a: wx.CallAfter(show, *a), cancel.is_set,
                                        lambda *a: wx.CallAfter(ended, *a))
                else:
                    self.client.transfer(name, jobs, upload, lambda *a: wx.CallAfter(show, *a),
                                         cancel.is_set)
            except Exception as e:
                error = e
            wx.CallAfter(finish, error)
        threading.Thread(target=run, daemon=True).start()

    @staticmethod
    def in_front():
        return desktop.in_front()

    def speak_transfer(self, text, latest=False):
        if self.main.config["windows_voice"]:
            feedback.speak(text, self.main.config["sapi_voice"])
        else:
            announce(self.progress if self.progress.IsActive() else self, text, latest)

    def sound(self, name):
        if self.main.config["sounds"]:
            feedback.play(name)

    def show_progress(self):
        if not self.progress:
            message(self, "Nothing has been downloaded or uploaded yet.")
            return
        self.unseen = False
        self.progress.Show()
        if self.progress.IsIconized():
            self.progress.Iconize(False)
        desktop.to_front(self.progress)

    def progress_closed(self):
        """The transfer window was closed. The transfer itself goes on."""
        if not self.IsShown():
            return
        self.come_forward()
        if self.transferring:
            wx.CallLater(400, lambda: self.transferring and not self.closed and
                         announce(self, "The transfer continues. Press Control+T to see it"))

    def cancel_transfer(self):
        if self.transferring and self.cancel_item.IsEnabled() and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.say("Cancelling", speak=False)
            self.speak_transfer("Cancelling")

    # -- window

    def settings(self):
        with ClientSettingsDialog(self, self.main.config) as d:
            d.ShowModal()

    def help(self):
        with TextDialog(self, "File client help", "&Help:", HELP_TEXT) as d:
            d.ShowModal()

    def in_tray(self):
        """Is a transfer running, so that the client must stay alive when hidden?"""
        return self.transferring and self.cancel_item.IsEnabled()

    def hide(self):
        """Hide everything in the system tray. A transfer goes on."""
        if self.has_dialog():
            return
        if self.progress:
            self.progress.Hide()
        self.Hide()
        if not self.main.IsShown():
            self.main.last_used = self.main.open_client
        self.tell_transfer()

    def tell_transfer(self):
        if self.in_tray():
            self.main.tray.notify(*self.doing)
        else:
            self.main.tray.notify("Accessible FTP Client", f"The client is in the {TRAY}. "
                                  "Choose its icon to open it again." if system.WINDOWS else
                                  "The client is hidden. Start the program again to open it.")

    def come_forward(self):
        was_hidden = not self.IsShown()
        self.Show()
        if self.IsIconized():
            self.Iconize(False)
        if not desktop.to_front(self):
            self.RequestUserAttention()  # Windows did not let us come to the front
        if was_hidden and self.progress and (self.transferring or self.unseen) \
                and not self.has_dialog():
            self.show_progress()

    def may_close(self):
        if self.has_dialog():
            self.come_forward()  # a question or dialog is still open
            return False
        if self.changing:
            return ask(self, f"{self.changing} is not finished. If you close now, it may be only "
                             "partly done. Close anyway?")
        if self.transferring:
            return ask(self, "A transfer is running. Cancel it and close?")
        waiting = len(self.downloads.entries)
        return not waiting or ask(self, f"The download queue still has {items_text(waiting)}. Close "
                                        "the client and empty the queue?")

    def on_close(self, event):
        if event.CanVeto() and self.in_tray() and self.main.config["close_to_tray"] \
                and not self.has_dialog():
            event.Veto()
            self.hide()
            return
        if event.CanVeto() and not self.may_close():
            event.Veto()
            return
        self.shut()
        self.main.client_closed()

    def shut(self):
        self.closed = True
        self.cancel_event.set()
        self.client.rc.stop()
        self.main.tray.update(activity="")
        if self.progress:
            self.progress.Destroy()
        self.Destroy()
