"""Accessible FTP Server: the user interface.

Only the system's standard controls are used, each created straight after its
label, so screen readers can name every control.
"""

import argparse
import ipaddress
import os
import socket
import sys
import threading
import traceback

import wx

import client_ui
import desktop
import server_core as core
import system
from tray import TrayIcon
from update_ui import UpdateChecker
from ui_common import Form, FormDialog, TextDialog, announce, ask, copy_text, message

APP = core.APP_NAME
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
PROGRAM_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False)
                                               else __file__))
PORTABLE = os.path.exists(os.path.join(HERE, "portable.flag"))

HELP_TEXT = """\
QUICK START
1. On the Users page, press Add user. Give the person a name, a password and a folder.
2. Press Start server.
3. Open Help, Connection details, and give those details to the person connecting.

FILE CLIENT
Press Control+O to open the file client. It connects to other servers and to cloud \
storage. It has its own help, also on F1.

KEYBOARD
Control+O: open the file client
F5: start the server
Shift+F5: stop the server
Control+N: add a user
Enter on a user: edit that user
Delete on a user: remove that user
Delete on a connection: disconnect it
Control+Tab: next page (Users, Connections, Log)
Control+comma: settings
Control+H: hide the window
F1: this help

{REOPEN}

CONNECTING FROM OUTSIDE YOUR HOME OR OFFICE
Your router must forward the ports to this computer: the FTP port, the passive port \
range, and the SFTP port. For FTP, also enter your public IP address in Settings.

SAFETY
SFTP and FTP with TLS encrypt passwords and files. Plain FTP does not. Over the \
internet, use SFTP, or turn on "Require encryption" in the FTP settings.
"""
if system.WINDOWS:
    TRAY = "notification area"
    REOPEN = ("To bring back the hidden window, click the program's icon in the notification area. "
              "With the keyboard, press Windows+B. If you hear Show hidden icons, press Enter. Use "
              "the arrow keys to find Accessible FTP Server, and press Enter. You can also start "
              "the program again.")
elif system.MAC:
    TRAY = "menu bar"
    REOPEN = ("To bring back the hidden window, choose the program in the Dock. It also has an icon "
              "in the menu bar. In VoiceOver, press VO+M twice to reach it.")
else:
    TRAY = "background"
    REOPEN = ("To bring back the hidden window, start the program again. Some desktops also show "
              "its icon in the system tray.")
HELP_TEXT = system.keys(HELP_TEXT.replace("{REOPEN}", REOPEN))


class NameDialog(FormDialog):
    """First run: asks for the computer name."""

    def __init__(self, parent, name):
        super().__init__(parent, title=f"Welcome to {APP}")
        form = Form(self)
        form.add(wx.StaticText(self, label=(
            "Choose a name for this computer. People see it when they connect by FTP.\n"
            f"This does not change the name of your computer in {system.NAME}.")))
        self.name = form.text(f"Computer &name (does not rename {system.NAME}):", name)
        self.finish(form.sizer)
        self.name.SetFocus()
        self.name.SelectAll()

    def save(self):
        self.value = self.name.GetValue().strip()
        if not self.value:
            raise self.Problem(self.name, "Please enter a computer name.")


class UserDialog(FormDialog):
    def __init__(self, parent, config, user=None):
        super().__init__(parent, title=f"Edit user {user['name']}" if user else "Add user")
        self.config, self.old = config, user
        u = user or {"name": "", "folder": "", "enabled": True,
                     "permissions": [k for k, _ in core.PERMISSIONS]}
        form = Form(self)
        self.name = form.text("User &name:", u["name"])
        hint = " (leave empty to keep the current one)" if user else ""
        self.pw = form.text(f"&Password{hint}:", style=wx.TE_PASSWORD)
        self.pw2 = form.text("&Repeat password:", style=wx.TE_PASSWORD)
        self.folder = form.text("&Folder this user can open:", u["folder"])
        browse = wx.Button(self, label="&Browse for folder...")
        browse.Bind(wx.EVT_BUTTON, self.on_browse)
        form.sizer.Add(browse, 0, wx.LEFT | wx.BOTTOM, 6)
        self.enabled = form.check("Account is &enabled", u["enabled"])
        box = wx.StaticBoxSizer(wx.VERTICAL, self, "This user is allowed to")
        self.perms = {}
        for (key, label), mark in zip(core.PERMISSIONS, "Dutmc"):
            i = label.lower().index(mark.lower())
            c = wx.CheckBox(box.GetStaticBox(), label=label[:i] + "&" + label[i:])
            c.SetValue(key in u["permissions"])
            box.Add(c, 0, wx.ALL, 5)
            self.perms[key] = c
        form.add(box)
        self.finish(form.sizer)
        self.name.SetFocus()

    def on_browse(self, event):
        with wx.DirDialog(self, "Choose the folder for this user",
                          self.folder.GetValue()) as d:
            if d.ShowModal() == wx.ID_OK:
                self.folder.SetValue(d.GetPath())
                self.folder.SetFocus()

    def save(self):
        name = self.name.GetValue().strip()
        if not name:
            raise self.Problem(self.name, "Please enter a user name.")
        if any(not c.isprintable() for c in name):
            raise self.Problem(self.name, "The user name contains characters that are not allowed.")
        same = self.old and self.old["name"].casefold() == name.casefold()
        if not same and self.config.user(name):
            raise self.Problem(self.name, f"There is already a user called {name}.")
        pw = self.pw.GetValue()
        if not pw and not self.old:
            raise self.Problem(self.pw, "Please enter a password.")
        if pw != self.pw2.GetValue():
            raise self.Problem(self.pw2, "The two passwords are not the same.")
        folder = self.folder.GetValue().strip().strip('"')
        if not folder:
            raise self.Problem(self.folder, "Please choose a folder.")
        if not os.path.isabs(folder):
            raise self.Problem(self.folder, "Enter the full folder path, for example "
                                            + ("C:\\Shared." if system.WINDOWS else "/home/me/Shared."))
        if not os.path.isdir(folder):
            if not ask(self, f"The folder {folder} does not exist. Create it?"):
                raise self.Problem(self.folder, "Please choose a folder that exists.")
            try:
                os.makedirs(folder)
            except OSError as e:
                raise self.Problem(self.folder, f"The folder could not be created. {e.strerror}")
        self.user = {
            "name": name,
            "password": core.hash_password(pw) if pw else self.old["password"],
            "folder": os.path.normpath(folder),
            "enabled": self.enabled.GetValue(),
            "permissions": [k for k, c in self.perms.items() if c.GetValue()],
        }
        self.config.save_user(self.user, self.old["name"] if self.old else None)


class SettingsDialog(FormDialog):
    def __init__(self, parent, config):
        super().__init__(parent, title="Settings")
        self.config = config
        self.book = wx.Notebook(self)
        c = config

        f = self.page("General")
        self.name = f.text("Computer &name:", c["computer_name"])
        self.welcome = f.text("&Welcome message (FTP only):", c["welcome"])
        self.maxc = f.text("&Maximum connections, 1 to 200:", c["max_connections"])
        self.autoban = f.check("&Block an address for 10 minutes after 10 failed sign ins",
                               c["autoban"])
        self.auto = f.check("&Start the server when this program opens", c["start_on_open"])
        self.tray = f.check(f"&Keep running in the {TRAY} when the window is closed",
                            c["close_to_tray"])
        self.newer = f.check("&Check for new versions once a day", c["check_updates"])

        f = self.page("FTP")
        self.ftp = f.check("Turn on &FTP", c["ftp_enabled"])
        self.ftp_port = f.text("FTP &port:", c["ftp_port"])
        self.tls = f.check("&Require encryption (TLS). Plain FTP programs cannot connect",
                           c["ftp_require_tls"])
        self.pfrom = f.text("F&irst passive port:", c["passive_from"])
        self.pto = f.text("&Last passive port:", c["passive_to"])
        self.ext = f.text("Public IP &address, only for internet use:", c["external_ip"])

        f = self.page("SFTP")
        self.sftp = f.check("Turn on &SFTP", c["sftp_enabled"])
        self.sftp_port = f.text("SFTP &port:", c["sftp_port"])

        self.finish(self.wrap())
        self.book.SetFocus()

    def page(self, title):
        panel = wx.Panel(self.book, style=wx.TAB_TRAVERSAL)
        form = Form(panel)
        panel.SetSizer(form.sizer)
        self.book.AddPage(panel, title)
        return form

    def wrap(self):
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.book, 1, wx.EXPAND)
        return s

    def show_control(self, ctrl):
        for i in range(self.book.GetPageCount()):
            if ctrl.GetParent() is self.book.GetPage(i):
                self.book.SetSelection(i)

    def number(self, ctrl, what, low, high):
        try:
            value = int(ctrl.GetValue().strip())
        except ValueError:
            value = -1
        if not low <= value <= high:
            raise self.Problem(ctrl, f"{what} must be a number from {low} to {high}.")
        return value

    def save(self):
        name = self.name.GetValue().strip()
        if not name:
            raise self.Problem(self.name, "Please enter a computer name.")
        v = {
            "computer_name": name,
            "welcome": self.welcome.GetValue().strip(),
            "max_connections": self.number(self.maxc, "Maximum connections", 1, 200),
            "autoban": self.autoban.GetValue(),
            "start_on_open": self.auto.GetValue(),
            "close_to_tray": self.tray.GetValue(),
            "check_updates": self.newer.GetValue(),
            "ftp_enabled": self.ftp.GetValue(),
            "ftp_port": self.number(self.ftp_port, "The FTP port", 1, 65535),
            "ftp_require_tls": self.tls.GetValue(),
            "passive_from": self.number(self.pfrom, "The first passive port", 1024, 65535),
            "passive_to": self.number(self.pto, "The last passive port", 1024, 65535),
            "external_ip": self.ext.GetValue().strip(),
            "sftp_enabled": self.sftp.GetValue(),
            "sftp_port": self.number(self.sftp_port, "The SFTP port", 1, 65535),
        }
        if v["passive_to"] < v["passive_from"]:
            raise self.Problem(self.pto, "The last passive port must not be lower than the first.")
        if v["external_ip"]:
            try:
                ipaddress.IPv4Address(v["external_ip"])
            except ValueError:
                raise self.Problem(self.ext, "The public IP address must look like 203.0.113.5, "
                                             "or be empty.")
        if not v["ftp_enabled"] and not v["sftp_enabled"]:
            raise self.Problem(self.ftp, "Turn on FTP, SFTP or both.")
        if v["ftp_enabled"] and v["sftp_enabled"] and v["ftp_port"] == v["sftp_port"]:
            raise self.Problem(self.sftp_port, "FTP and SFTP need different ports.")
        self.config.update(v)


class Tray(TrayIcon):
    def __init__(self, frame, icon):
        super().__init__(icon, frame.open_from_tray, self.items)
        self.frame = frame
        self.server = "stopped"
        self.activity = ""  # what the client is transferring

    def update(self, server=None, activity=None):
        self.server = self.server if server is None else server
        self.activity = self.activity if activity is None else activity
        self.set_tip(f"{self.activity or 'Server ' + self.server}. {APP}")

    def items(self):
        return [("&Open", self.frame.open_from_tray),
                ("Open &server window", self.frame.bring_back),
                ("Open file &client", self.frame.open_client),
                ("S&top server" if self.frame.manager.running else "Start se&rver",
                 self.frame.toggle_from_tray),
                ("E&xit", self.frame.exit)]


class MainFrame(wx.Frame):
    MAX_LOG = 2000

    @staticmethod
    def scaled(width, height):
        return wx.ScreenDC().FromDIP(wx.Size(width, height))

    def __init__(self, config):
        super().__init__(None, title=APP, size=self.scaled(820, 560))
        self.config = config
        self.exiting = False
        self.client = None
        self.last_used = self.bring_back  # which window the tray icon opens
        self.hide_explained = False
        self.manager = core.ServerManager(
            config,
            on_log=lambda line: wx.CallAfter(self.add_log, line),
            on_sessions=lambda: wx.CallAfter(self.refresh_sessions))
        icon = wx.Icon(os.path.join(HERE, "app.ico"), wx.BITMAP_TYPE_ICO)
        self.SetIcon(icon)
        self.tray = Tray(self, icon)
        self.updates = UpdateChecker(self)
        self.build_menu()
        self.build_window()
        desktop.name_controls(self)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.refresh_users()
        self.refresh_status()
        self.Centre()

    # -- building

    def build_menu(self):
        bar = wx.MenuBar()

        def menu(title, *items):
            m = wx.Menu()
            for item in items:
                if item is None:
                    m.AppendSeparator()
                    continue
                label, action = item
                # A Mac has its own menu for these.
                known = {self.exit: wx.ID_EXIT, self.settings: wx.ID_PREFERENCES,
                         self.about: wx.ID_ABOUT} if system.MAC else {}
                entry = m.Append(known.get(action, wx.ID_ANY), label)
                self.Bind(wx.EVT_MENU, lambda e, a=action: a(), entry)
                if action == self.start:
                    self.start_item = entry
                elif action == self.stop:
                    self.stop_item = entry
            bar.Append(m, title)

        menu("Ser&ver", ("&Start server\tF5", self.start), ("S&top server\tShift+F5", self.stop),
             None, ("Open file &client...\tCtrl+O", self.open_client),
             ("Settin&gs...\tCtrl+,", self.settings),
             (f"&Hide window\t{'Shift+' if system.MAC else ''}Ctrl+H", self.hide), None, ("E&xit", self.exit))
        menu("&Users", ("&Add user...\tCtrl+N", self.add_user),
             ("&Edit user...", self.edit_user), ("&Remove user...", self.remove_user))
        menu("&Help", ("&Help\tF1", self.help),
             ("&Connection details...", self.details),
             ("Check for &updates...", lambda: self.updates.check(self)), None, ("&About...", self.about))
        self.SetMenuBar(bar)

    def build_window(self):
        root = wx.Panel(self)
        s = wx.BoxSizer(wx.VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.button = wx.Button(root, label="&Start server")
        self.button.Bind(wx.EVT_BUTTON, lambda e: self.toggle())
        row.Add(self.button, 0, wx.RIGHT, 12)
        client = wx.Button(root, label="Open &file client...")
        client.Bind(wx.EVT_BUTTON, lambda e: self.open_client())
        row.Add(client, 0, wx.RIGHT, 12)
        row.Add(wx.StaticText(root, label="Status:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.status = wx.TextCtrl(root, style=wx.TE_READONLY)
        row.Add(self.status, 1, wx.ALIGN_CENTER_VERTICAL)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 10)

        self.book = wx.Notebook(root)
        self.users = self.list_page("Users", "Users:", (
            ("User name", 150), ("Account", 90), ("Folder", 250), ("Allowed", 260)), (
            ("&Add user...", self.add_user), ("&Edit user...", self.edit_user),
            ("&Remove user...", self.remove_user)), self.edit_user, self.remove_user)
        self.conns = self.list_page("Connections", "Connections:", (
            ("User", 180), ("Protocol", 90), ("Address", 180), ("Connected since", 140)), (
            ("&Disconnect", self.disconnect),), None, self.disconnect)

        page = wx.Panel(self.book)
        ps = wx.BoxSizer(wx.VERTICAL)
        ps.Add(wx.StaticText(page, label="Log, newest at the end:"), 0, wx.ALL, 6)
        # A list box keeps the reading position when new lines arrive.
        self.log = wx.ListBox(page, style=wx.LB_SINGLE | wx.LB_HSCROLL)
        ps.Add(self.log, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        copy = wx.Button(page, label="&Copy log")
        copy.Bind(wx.EVT_BUTTON, lambda e: copy_text(self, "\n".join(self.log.GetStrings())))
        ps.Add(copy, 0, wx.ALL, 6)
        page.SetSizer(ps)
        self.book.AddPage(page, "Log")

        s.Add(self.book, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        root.SetSizer(s)
        self.button.SetFocus()

    def list_page(self, title, label, columns, buttons, on_enter, on_delete):
        page = wx.Panel(self.book)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(page, label=label), 0, wx.ALL, 6)
        lst = desktop.ReportList(page, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for i, (name, width) in enumerate(columns):
            lst.InsertColumn(i, name, width=self.FromDIP(width))
        if on_enter:
            lst.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: on_enter())

        def key(e):
            if e.GetKeyCode() in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE) and not e.HasAnyModifiers():
                on_delete()
            else:
                e.Skip()
        lst.Bind(wx.EVT_KEY_DOWN, key)
        s.Add(lst, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for text, action in buttons:
            b = wx.Button(page, label=text)
            b.Bind(wx.EVT_BUTTON, lambda e, a=action: a())
            row.Add(b, 0, wx.RIGHT, 8)
            if action == self.add_user:
                self.add_button = b
        s.Add(row, 0, wx.ALL, 6)
        page.SetSizer(s)
        self.book.AddPage(page, title)
        lst.keys = []
        return lst

    # -- keeping the window up to date

    @staticmethod
    def fill(lst, rows):
        """Update a list in place so the selected row stays selected."""
        chosen = lst.GetFirstSelected()
        new = [key for key, _ in rows]
        for i in reversed(range(len(lst.keys))):
            if lst.keys[i] not in new:
                lst.DeleteItem(i)
                del lst.keys[i]
        for i, (key, values) in enumerate(rows):
            if i >= len(lst.keys) or lst.keys[i] != key:
                lst.InsertItem(i, values[0])
                lst.keys.insert(i, key)
            for col, value in enumerate(values):
                if lst.GetItemText(i, col) != value:
                    lst.SetItem(i, col, value)
        if rows and lst.GetFirstSelected() < 0:
            i = min(max(chosen, 0), len(rows) - 1)
            lst.Select(i)
            lst.Focus(i)

    def refresh_users(self):
        labels = dict(core.PERMISSIONS)
        short = {k: v.split()[0] for k, v in labels.items()}
        self.fill(self.users, [(u["name"], (
            u["name"], "Enabled" if u["enabled"] else "Disabled", u["folder"],
            ", ".join(short[p] for p in u["permissions"]) or "Listing only"))
            for u in self.config["users"]])

    def refresh_sessions(self):
        self.fill(self.conns, [(s.id, (s.user or "Not signed in", s.protocol, s.address, s.since))
                               for s in self.manager.sessions()])
        self.refresh_status()

    def refresh_status(self):
        c, m = self.config, self.manager
        if m.running:
            parts = [f"{label} on port {service.port}" for service, label in
                     ((m.ftp, "FTP"), (m.sftp, "SFTP")) if service]
            n = len(m.sessions())
            text = f"Running. {', '.join(parts)}. {n} connection{'' if n == 1 else 's'}"
        else:
            text = "Stopped"
        if self.status.GetValue() != text:
            reading_at = self.status.GetInsertionPoint()
            self.status.SetValue(text)
            self.status.SetInsertionPoint(min(reading_at, len(text)))
        label = "&Stop server" if m.running else "&Start server"
        if self.button.GetLabel() != label:
            self.button.SetLabel(label)
        self.start_item.Enable(not m.running)
        self.stop_item.Enable(m.running)
        self.SetTitle(f"{c['computer_name']} - {'Running' if m.running else 'Stopped'} - {APP}")
        self.tray.update("running" if m.running else "stopped")

    def add_log(self, line):
        if self.log.GetCount() >= self.MAX_LOG:
            chosen = self.log.GetSelection()
            keep = self.log.GetStrings()[self.MAX_LOG // 4:]
            self.log.Set(keep)
            if chosen >= 0:
                self.log.SetSelection(max(0, chosen - self.MAX_LOG // 4))
        self.log.Append(line)

    # -- actions

    def has_open_dialog(self):
        return desktop.has_dialog(self)

    def toggle_from_tray(self):
        # Screen readers only speak our announcements while the window is in front.
        self.bring_back()
        if not self.has_open_dialog():
            self.toggle()

    def toggle(self):
        self.stop() if self.manager.running else self.start()

    def start(self, quiet=False):
        if self.manager.running:
            return
        with wx.BusyCursor():
            problems = self.manager.start()
        self.refresh_status()
        if problems:
            self.bring_back()
            if self.manager.running:
                problems.append(f"The rest of the server did start. {self.status.GetValue()}")
            message(self, "\n\n".join(problems), wx.ICON_ERROR)
        else:
            announce(self, f"Server started. {self.status.GetValue()}")
        if not problems and not quiet and not self.config["users"]:
            self.bring_back()
            message(self, "The server is running, but there are no users yet, so nobody can "
                          "sign in. Press Control+N to add a user.")

    def stop(self):
        n = sum(1 for s in self.manager.sessions() if s.user)
        if n:
            self.bring_back()
        if n and not ask(self, f"{n} signed-in user{'' if n == 1 else 's'} will be disconnected. "
                               "Stop the server?"):
            return
        self.stop_now()
        self.refresh_status()
        announce(self, "Server stopped")

    def stop_now(self):
        with wx.BusyCursor():
            self.manager.stop()

    def selected_user(self):
        i = self.users.GetFirstSelected()
        if i < 0:
            message(self, "Select a user on the Users page first." if self.users.keys else
                    "There are no users yet. Press Control+N to add a user.")
            return None
        return self.config.user(self.users.keys[i])

    def select_user(self, name):
        self.book.SetSelection(0)
        i = self.users.keys.index(name)
        self.users.Select(i)
        self.users.Focus(i)
        self.users.SetFocus()

    def add_user(self):
        self.user_dialog(None)

    def edit_user(self):
        user = self.selected_user()
        if user:
            self.user_dialog(user)

    def user_dialog(self, user):
        with UserDialog(self, self.config, user) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            new = d.user
        if user and (not new["enabled"] or any(new[k] != user[k]
                                                for k in ("name", "password", "folder"))):
            self.manager.disconnect_user(user["name"])
        self.refresh_users()
        self.select_user(new["name"])

    def remove_user(self):
        self.book.SetSelection(0)
        user = self.selected_user()
        if not user:
            return
        self.users.SetFocus()
        if ask(self, f"Remove the user {user['name']}? "
                              "The files in the folder are not deleted."):
            try:
                self.config.remove_user(user["name"])
            except OSError as e:
                message(self, f"The user could not be removed. {e}", wx.ICON_ERROR)
                return
            self.manager.disconnect_user(user["name"])
            self.refresh_users()
            (self.users if self.users.keys else self.add_button).SetFocus()
            announce(self, f"User {user['name']} removed")

    def disconnect(self):
        i = self.conns.GetFirstSelected()
        if i < 0:
            message(self, "Select a connection first." if self.conns.keys else
                    "Nobody is connected.")
            return
        # Remember who was chosen: the list can change while the question is open.
        chosen = self.conns.keys[i]
        for s in self.manager.sessions():
            if s.id == chosen and ask(self, f"Disconnect {s.user or 'the connection'} "
                                            f"from {s.address}?"):
                s.close()
                announce(self, "Disconnected")
        self.conns.SetFocus()

    def settings(self):
        with SettingsDialog(self, self.config) as d:
            if d.ShowModal() != wx.ID_OK:
                return
        self.refresh_status()
        if self.manager.running and ask(self, "Settings are saved. Port and encryption changes "
                                              "need a restart of the server, which disconnects "
                                              "everyone. Restart it now?"):
            self.stop_now()
            self.start()

    def details(self):
        c = self.config
        host = socket.gethostname()
        addresses = core.local_addresses()
        lines = [f"Computer name: {c['computer_name']}", f"Network name: {host}",
                 "Addresses on your network: " + (", ".join(addresses) or "none found"), ""]
        if c["sftp_enabled"]:
            lines += [f"SFTP port: {c['sftp_port']}",
                      f"SFTP key fingerprint: {self.manager.fingerprint()}", ""]
        if c["ftp_enabled"]:
            lines += [f"FTP port: {c['ftp_port']}",
                      "Encryption: " + ("required, choose explicit FTP over TLS"
                                        if c["ftp_require_tls"] else
                                        "optional, explicit FTP over TLS"),
                      f"Passive ports: {c['passive_from']} to {c['passive_to']}", ""]
        lines += [f"Server status: {self.status.GetValue()}",
                  "If you changed the settings, they apply after the server is restarted.",
                  f"Settings and log folder: {c.data_dir}"]
        self.show_text("Connection details", "Connection &details:", "\n".join(lines))

    def help(self):
        self.show_text("Help", "&Help:", HELP_TEXT)

    def show_text(self, title, label, text):
        with TextDialog(self, title, label, text) as d:
            d.ShowModal()

    def about(self):
        message(self, f"{APP} {core.APP_VERSION}{', portable version' if PORTABLE else ''}\n\n"
                      "An FTP, FTPS and SFTP server with user accounts, and a file client.\n"
                      "File transfers use rclone (rclone.org), under the MIT licence.\n"
                      "This is an independent program and is not connected to FileZilla.")

    # -- the file client window

    def open_client(self):
        if not self.client:
            exe = os.path.join(HERE, "rclone", system.RCLONE)
            self.client = client_ui.ClientFrame(exe, self.config.data_dir, self)
        self.last_used = self.open_client
        self.client.come_forward()

    def open_from_tray(self):
        self.last_used()

    def client_closed(self):
        """The client was closed. Leave the program if nothing else is in use."""
        self.client = None
        self.last_used = self.bring_back
        if not self.IsShown() and not self.manager.running:
            self.Close(force=True)
        elif self.IsShown():
            self.bring_back()

    # -- window and exit

    def hide(self):
        if not self.hide_explained:
            self.hide_explained = True
            message(self, f"The window will be hidden. The server is "
                          f"{'still running' if self.manager.running else 'stopped'}.\n\n"
                          + ("To bring the window back, choose the program's icon in the "
                             f"{TRAY}, or start the program again." if system.WINDOWS else REOPEN))
        self.Hide()
        if not (self.client and self.client.IsShown()):
            self.last_used = self.bring_back

    def bring_back(self):
        self.last_used = self.bring_back
        self.Show()
        if self.IsIconized():
            self.Iconize(False)
        desktop.to_front(self)

    def end_session(self, event):
        """The computer is shutting down or signing out: clean up, ask nothing."""
        self.manager.on_log = lambda line: None
        self.manager.on_sessions = lambda: None
        self.manager.stop()
        if self.client:
            self.client.closed = True
            self.client.client.rc.stop()
        self.tray.remove()

    def on_close(self, event):
        if event.CanVeto() and self.has_open_dialog():
            event.Veto()
            self.bring_back()
            return
        if event.CanVeto() and not self.exiting and self.client and not self.manager.running \
                and (self.client.IsShown() or self.client.in_tray()):
            event.Veto()
            self.Hide()  # the client is still in use
            self.last_used = self.open_client
            if not self.client.IsShown():
                self.client.tell_transfer()
            return
        if event.CanVeto() and not self.exiting and self.manager.running \
                and self.config["close_to_tray"]:
            event.Veto()
            self.hide()
            return
        if event.CanVeto() and self.manager.running and not ask(
                self, "The server is running. Stop it and exit?"):
            self.exiting = False
            event.Veto()
            return
        if self.client:
            if event.CanVeto() and not self.client.may_close():
                self.exiting = False
                event.Veto()
                return
            self.client.shut()
        # The window is going away, so it must not receive further updates.
        self.manager.on_log = lambda line: None
        self.manager.on_sessions = lambda: None
        self.updates.stop()
        try:
            self.stop_now()
        finally:
            self.tray.remove()
            self.Destroy()

    def exit(self):
        self.bring_back()
        if self.has_open_dialog():
            return
        self.exiting = True
        self.Close()


def suggested_name():
    """The name typed in the installer, or None."""
    try:
        with open(os.path.join(PROGRAM_DIR, "computer-name.txt"), encoding="utf-8-sig") as f:
            return f.read().strip() or None
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir")
    parser.add_argument("--minimized", action="store_true")
    parser.add_argument("--client", action="store_true")
    args, _ = parser.parse_known_args()

    app = desktop.make_app()
    # Internal toolkit notes must never pop up as message boxes.
    wx.Log.SetActiveTarget(wx.LogStderr())
    app.SetAppName(APP)
    if args.data_dir:
        data_dir = os.path.abspath(args.data_dir)
    elif PORTABLE:
        data_dir = os.path.join(PROGRAM_DIR, "Accessible FTP Server Data")
    else:
        data_dir = system.data_dir(APP)

    try:
        instance = desktop.SingleInstance(data_dir, args.client)
    except OSError as e:
        message(None, f"The settings folder {data_dir} could not be opened.\n\n{e}", wx.ICON_ERROR)
        return
    if instance.already_open:
        return

    try:
        config = core.Config(data_dir)
        if not config["computer_name"]:
            name = suggested_name()
            if not name and args.client:
                name = socket.gethostname()  # only the server needs a name
            if not name:
                with NameDialog(None, socket.gethostname()) as d:
                    if d.ShowModal() != wx.ID_OK:
                        return
                    name = d.value
            config.update({"computer_name": name})
    except (OSError, ValueError) as e:
        message(None, f"The settings in {data_dir} could not be opened or saved.\n\n{e}",
                wx.ICON_ERROR)
        return

    frame = MainFrame(config)
    app.on_reopen = frame.open_from_tray
    if system.MAC:  # Quit in the program menu, whichever window is in front
        app.Bind(wx.EVT_MENU, lambda e: frame.exit(), id=wx.ID_EXIT)
    # Not skipping the first event tells the system it may go ahead.
    app.Bind(wx.EVT_QUERY_END_SESSION, lambda e: None)
    app.Bind(wx.EVT_END_SESSION, frame.end_session)

    def unexpected(kind, error, trace):
        where = traceback.extract_tb(trace)[-1] if trace else None
        frame.manager.log(f"Unexpected error: {kind.__name__}: {error} "
                          f"({where.name if where else '?'})")
        wx.CallAfter(message, None, f"Something went wrong. {error}\n\n"
                                    "The details are in the log.", wx.ICON_ERROR)
    sys.excepthook = unexpected

    def wait_for_show():
        while True:
            wx.CallAfter(frame.open_client if instance.wait() else frame.bring_back)
    threading.Thread(target=wait_for_show, daemon=True).start()

    if args.client:
        frame.open_client()
    elif not args.minimized:
        frame.Show()
    if config["start_on_open"] or args.minimized:
        wx.CallAfter(frame.start, True)
    app.MainLoop()


if __name__ == "__main__":
    main()
