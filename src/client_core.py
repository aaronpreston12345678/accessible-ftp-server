"""File client engine: talks to FTP, SFTP, WebDAV and cloud storage.

rclone does the transfers. It runs in the background and is reached only from
this computer, with a password that changes every time. Nothing is cached:
folders are read again every time, and files go straight to their destination.
"""

import asyncio
import base64
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.request

import asyncssh
import win32api
import win32con
import win32crypt
import win32job

CREATE_NO_WINDOW = 0x08000000

# key: (label, uses the web browser to sign in)
SERVICES = {
    "ftp": ("FTP", False),
    "sftp": ("SFTP", False),
    "webdav": ("WebDAV", False),
    "dropbox": ("Dropbox", True),
    "opendrive": ("OpenDrive", False),
    "onedrive": ("OneDrive", True),
    "drive": ("Google Drive", True),
}


class ClientError(Exception):
    """An error whose text can be shown to the user."""


class Cancelled(ClientError):
    pass


class UnknownHost(ClientError):
    """The SFTP server's key is new. Ask the user before trusting it."""

    def __init__(self, host, port, lines, fingerprint):
        super().__init__("The server is not known yet.")
        self.host, self.port, self.lines, self.fingerprint = host, port, lines, fingerprint


def explain(text):
    """Turn rclone's error text into something readable."""
    low = text.lower()
    for words, meaning in (
        (("knownhosts: key mismatch",), "The server's identity has changed since you first "
         "connected. This can mean someone is intercepting the connection. If you know the "
         "server was changed, edit the connection to accept the new identity."),
        (("#530", "unable to authenticate", "#401", "invalid username", "login incorrect",
          "invalid_client", "wrong user"), "The sign in was refused. Check the user name and "
         "password, or sign in again."),
        (("invalid_grant", "token expired", "couldn't fetch token", "empty token"),
         "The sign in has expired. Choose Edit connection to sign in again."),
        (("certificate",), "The server's security certificate is not trusted. If this is a "
         "server you know, edit the connection and allow any certificate."),
        (("no such host",), "The server name was not found. Check the address."),
        (("connection refused", "actively refused"), "The server did not accept the connection. "
         "Check the address and port, and that the server is running."),
        (("i/o timeout", "timed out", "did not properly respond"), "The server did not answer in time."),
        (("#403", "#550", "#553", "permission denied", "access is denied", "insufficient"),
         "The server or Windows did not allow this."),
        (("object not found", "directory not found", "#404", "no such file", "no such directory"),
         "The file or folder was not found. Press F5 to refresh."),
        (("quota", "#507", "not enough space", "disk full"), "There is not enough storage space."),
    ):
        # "#530" means the status code 530, not a 530 inside a file name.
        if any(re.search(rf"(^|: |error ){w[1:]}\b", low) if w[0] == "#" else w in low
               for w in words):
            return f"{meaning}\n\nDetails: {text[:300]}"
    return text[:500]


def safe_name(name):
    """A server's file name, made safe as one Windows file name."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.IGNORECASE):
        name = "_" + name
    return name or "_"


class Rclone:
    """Starts rclone hidden and sends it commands."""

    def __init__(self, exe, data_dir):
        self.dir = os.path.join(data_dir, "client")
        os.makedirs(self.dir, exist_ok=True)
        self.exe = exe
        self.config = os.path.join(self.dir, "connections.conf")
        self.known_hosts = os.path.join(self.dir, "known_hosts")
        self.proc = None
        self.closed = False
        self._lock = threading.Lock()
        self._job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(
            self._job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(
            self._job, win32job.JobObjectExtendedLimitInformation, info)

    def _config_password(self):
        """Password of the connections file, readable only by this Windows user."""
        path = os.path.join(self.dir, "key.bin")
        if os.path.exists(path):
            with open(path, "rb") as f:
                try:
                    return win32crypt.CryptUnprotectData(f.read(), None, None, None, 0)[1].decode()
                except Exception as e:
                    raise ClientError(
                        "The saved connections belong to another Windows user or computer and "
                        f"cannot be read here. To start again, delete the folder {self.dir}") from e
        password = secrets.token_urlsafe(32)
        with open(path, "wb") as f:
            f.write(win32crypt.CryptProtectData(password.encode(), "connections",
                                                None, None, None, 0))
        return password

    def _env(self):
        # Ignore rclone settings the user may have for other purposes.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RCLONE_")}
        self._secret = secrets.token_urlsafe(24)
        env.update(RCLONE_RC_USER="app", RCLONE_RC_PASS=self._secret,
                   RCLONE_CONFIG_PASS=self._config_password())
        return env

    def _encrypted(self):
        try:
            with open(self.config, encoding="utf-8", errors="replace") as f:
                return "RCLONE_ENCRYPT_V0:" in f.read(500)
        except FileNotFoundError:
            return False

    def _encrypt(self, env):
        """Never let rclone run with a file it would save unencrypted."""
        if not os.path.exists(self.config):
            open(self.config, "w").close()
        try:
            subprocess.run([self.exe, "config", "encryption", "set", "--config", self.config,
                            "--password-command", "cmd /c echo %RCLONE_CONFIG_PASS%"],
                           env=env, creationflags=CREATE_NO_WINDOW, timeout=30,
                           stdin=subprocess.DEVNULL, capture_output=True)
        except subprocess.TimeoutExpired:
            pass
        if not self._encrypted():
            raise ClientError("The file for your connections could not be encrypted, so the "
                              "client did not start. Please try again.")

    def start(self):
        with self._lock:
            if self.closed:
                raise ClientError("The client is closed.")
            if self.proc and self.proc.poll() is None:
                return
            env = self._env()
            if not self._encrypted():
                self._encrypt(env)
            self.proc = subprocess.Popen(
                [self.exe, "rcd", "--rc-addr", "127.0.0.1:0", "--config", self.config,
                 "--contimeout", "20s", "--timeout", "2m", "--retries", "1",
                 "--low-level-retries", "3", "--ask-password=false",
                 "--rc-job-expire-duration", "1h"],
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                creationflags=CREATE_NO_WINDOW)
            if self.closed:  # closed while we were starting
                self.proc.kill()
                raise ClientError("The client is closed.")
            handle = win32api.OpenProcess(win32con.PROCESS_ALL_ACCESS, False, self.proc.pid)
            win32job.AssignProcessToJobObject(self._job, handle)
            seen = []
            for line in self.proc.stderr:
                seen.append(line)
                found = re.search(r"http://127\.0\.0\.1:\d+/", line)
                if found:
                    self.url = found.group(0)
                    break
            else:
                raise ClientError("The transfer engine did not start. " + "".join(seen)[-300:])
            # Keep reading, or rclone would stop when the pipe is full.
            threading.Thread(target=self.proc.stderr.read, daemon=True).start()

    def stop(self):
        self.closed = True
        if self.proc:
            self.proc.kill()
            self.proc.wait(5)

    def call(self, command, timeout=180, **values):
        self.start()
        request = urllib.request.Request(
            self.url + command, json.dumps(values).encode(),
            {"Content-Type": "application/json", "Authorization": "Basic " +
             base64.b64encode(f"app:{self._secret}".encode()).decode()})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                text = json.load(e).get("error", str(e))
            except ValueError:
                text = str(e)
            raise ClientError(explain(text)) from None
        except TimeoutError:
            raise ClientError("The server did not answer in time.") from None
        except OSError as e:
            raise ClientError(f"The transfer engine stopped. Please try again. {e}") from None


def valid_name(name):
    """rclone allows these characters. One letter would look like a drive."""
    return len(name) > 1 and re.fullmatch(r"[\w.+@][\w.+@ -]*[\w.+@-]", name) is not None


class Client:
    def __init__(self, exe, data_dir):
        self.rc = Rclone(exe, data_dir)

    # -- saved connections

    def connections(self):
        """Names and types, sorted by name."""
        dump = self.rc.call("config/dump")
        return sorted(((n, v.get("type", "")) for n, v in dump.items()
                       if v.get("type") in SERVICES), key=lambda x: x[0].casefold())

    def get(self, name):
        return self.rc.call("config/get", name=name)

    def save(self, name, kind, values, existing=False, cancelled=lambda: False):
        """Create or change a connection. Cloud services open the web browser."""
        browser = SERVICES[kind][1]
        parameters = {k: str(v) for k, v in values.items()}
        opt = {"nonInteractive": True, "obscure": True}
        before = self.get(name) if existing else None
        try:
            if existing:
                question = self.rc.call("config/update", 600, name=name, parameters=parameters, opt=opt)
            else:
                question = self.rc.call("config/create", 600, name=name, type=kind,
                                        parameters=parameters, opt=opt)
            for _ in range(20):
                if cancelled():
                    raise Cancelled("The sign in was cancelled.")
                if not browser or not question.get("State"):
                    break
                if question.get("Error"):
                    raise ClientError(explain(question["Error"]))
                option = question.get("Option") or {}
                answer = option.get("DefaultStr") or ""
                if option.get("Name") in ("config_is_local", "config_refresh_token"):
                    answer = "true"
                elif option.get("Exclusive") and not answer and option.get("Examples"):
                    answer = option["Examples"][0]["Value"]
                question = self.rc.call("config/update", 600, name=name, parameters={},
                                        opt={**opt, "continue": True, "state": question["State"],
                                             "result": answer})
            if browser and not self.get(name).get("token"):
                raise ClientError("The sign in was not completed.")
        except ClientError:
            if existing:  # put the working settings back
                back = {k: before.get(k, "") for k in {*parameters, *before} if k != "type"}
                self.rc.call("config/update", name=name, parameters=back,
                             opt={"nonInteractive": True, "noObscure": True})
            else:
                self.remove(name)
            if cancelled():
                raise Cancelled("The sign in was cancelled.") from None
            raise
        self.rc.call("fscache/clear")

    def rename_connection(self, old, new):
        """Give a saved connection another name. Passwords and sign ins are kept."""
        if old == new:
            return
        before = self.get(old)
        if any(n.casefold() == new.casefold() and n != old for n in self.rc.call("config/dump")):
            raise ClientError(f"There is already a connection called {new}.")
        try:
            # The stored passwords are already obscured and must stay as they are.
            self.rc.call("config/create", name=new, type=before["type"],
                         parameters={k: v for k, v in before.items() if k != "type"},
                         opt={"nonInteractive": True, "noObscure": True})
            if self.get(new) != before:
                raise ClientError("The connection could not be renamed. It still has its old name.")
        except ClientError:
            self.rc.call("config/delete", name=new)
            raise
        self.remove(old)

    def cancel_sign_in(self):
        """Stop waiting for the browser. Fails harmlessly if it is not waiting."""
        try:
            self.rc.call("config/oauthstop", 10)
        except ClientError:
            pass

    def remove(self, name):
        self.rc.call("config/delete", name=name)
        self.rc.call("fscache/clear")

    # -- SFTP server identity

    def check_host(self, host, port, replace=False):
        """Raise UnknownHost if this server has not been trusted before."""
        tag = host if port == 22 else f"[{host}]:{port}"
        if not replace and os.path.exists(self.rc.known_hosts):
            with open(self.rc.known_hosts, encoding="utf-8") as f:
                if any(line.split(" ")[0] == tag for line in f):
                    return

        async def fetch(algorithm):
            try:
                key = await asyncio.wait_for(asyncssh.get_server_host_key(
                    host, port, server_host_key_algs=[algorithm], config=None), 20)
                return key
            except asyncssh.KeyExchangeFailed:
                return None

        async def every():
            return [await fetch(a) for a in
                    ("ssh-ed25519", "ecdsa-sha2-nistp256", "rsa-sha2-256")]
        try:
            keys = [k for k in asyncio.run(every()) if k]
        except (OSError, asyncssh.Error, TimeoutError) as e:
            raise ClientError(explain(str(e) or "timed out")) from None
        if not keys:
            raise ClientError("The server does not offer an identity this program can check.")
        lines = [f"{tag} {k.export_public_key().decode().strip()}" for k in keys]
        if os.path.exists(self.rc.known_hosts):
            with open(self.rc.known_hosts, encoding="utf-8") as f:
                if set(lines) <= set(f.read().splitlines()):
                    return
        raise UnknownHost(host, port, lines, keys[0].get_fingerprint())

    def trust(self, unknown):
        path, tag = self.rc.known_hosts, unknown.lines[0].split(" ")[0]
        old = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                old = [line.rstrip("\n") for line in f if line.split(" ")[0] != tag]
        with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(old + unknown.lines) + "\n")
        os.replace(path + ".tmp", path)

    # -- files. Paths use / and have no leading slash.

    def list(self, name, path):
        self.rc.call("fscache/clear")  # forget folder ids, so the listing is fresh
        found = self.rc.call("operations/list", fs=f"{name}:", remote=path)["list"] or []
        return sorted(found, key=lambda i: (not i["IsDir"], i["Name"].casefold()))

    def size(self, name, path, seconds=60):
        """Everything inside a folder: (bytes, files, files that report no size).

        Reads every folder inside it, so it gives up with Cancelled after a while."""
        end = time.monotonic() + seconds
        found = self.job("operations/size", cancelled=lambda: time.monotonic() > end,
                         fs=f"{name}:{path}")
        return found["bytes"], found["count"], found.get("sizeless", 0)

    def mkdir(self, name, path):
        self.rc.call("operations/mkdir", fs=f"{name}:", remote=path)

    def delete(self, name, path, is_dir):
        self.job("operations/purge" if is_dir else "operations/deletefile",
                 fs=f"{name}:", remote=path)

    def rename(self, name, old, new, is_dir):
        """Rename within one folder. Never replaces anything."""
        folder, _, leaf = new.rpartition("/")
        old_leaf = old.rpartition("/")[2]
        names = [i["Name"] for i in self.list(name, folder)]
        if any(n.casefold() == leaf.casefold() and n != old_leaf for n in names):
            raise ClientError(f"There is already something called {leaf} here.")
        if old != new and old.casefold() == new.casefold():
            # Many servers see both names as the same file, and a direct
            # rename would then delete it. Go through a different name.
            between = f"{old}.{secrets.token_hex(4)}.rename"
            self._move(name, old, between, is_dir)
            try:
                self._move(name, between, new, is_dir)
            except ClientError:
                self._move(name, between, old, is_dir)
                raise
        else:
            self._move(name, old, new, is_dir)

    def _move(self, name, old, new, is_dir):
        if is_dir:
            self.job("sync/move", srcFs=f"{name}:{old}", dstFs=f"{name}:{new}",
                     createEmptySrcDirs=True, deleteEmptySrcDirs=True)
        else:
            self.job("operations/movefile", srcFs=f"{name}:", srcRemote=old,
                     dstFs=f"{name}:", dstRemote=new)

    # -- long jobs

    def job(self, command, progress=lambda stats: None, cancelled=lambda: False, **values):
        """Run a command to its end, however long it takes. Returns its answer."""
        job = self.rc.call(command, _async=True, **values)["jobid"]
        missed = 0
        while True:
            try:
                status = self.rc.call("job/status", 30, jobid=job)
                missed = 0
            except ClientError:
                missed += 1
                if missed >= 3 or self.rc.closed:
                    self._stop_job(job)
                    raise
                time.sleep(1)
                continue
            if status["finished"]:
                if not status["success"]:
                    raise ClientError(explain(status["error"]))
                return status.get("output") or {}
            if cancelled():
                self._stop_job(job)
                raise Cancelled("The transfer was cancelled.")
            try:
                progress(self.rc.call("core/stats", 30, group=f"job/{job}"))
            except ClientError:
                pass  # only the progress display
            time.sleep(0.2)

    def _stop_job(self, job):
        try:
            self.rc.call("job/stop", 30, jobid=job)
            for _ in range(100):
                if self.rc.call("job/status", 30, jobid=job)["finished"]:
                    return
                time.sleep(0.1)
        except ClientError:
            pass

    # -- transfers: (local path, remote path, is a folder)

    def transfer(self, name, items, upload, progress=lambda done, total, stats: None,
                 cancelled=lambda: False):
        """Copy items one after another. Raises Cancelled or ClientError.

        progress gets rclone's figures: bytes, totalBytes, speed, eta, transferring.

        Existing files are always replaced: the user has agreed to that.
        """
        config = {"IgnoreTimes": True}
        if upload and self.get(name).get("type") == "ftp":
            # Some FTP servers refuse to rename a finished upload over an old file.
            config["Inplace"] = True
        for number, (local, remote, is_dir) in enumerate(items):
            if is_dir:
                if upload:  # some servers fail when asked about a missing folder
                    self.mkdir(name, remote)
                ends = [local, f"{name}:{remote}"]
                command, values = "sync/copy", {"createEmptySrcDirs": True}
                values["srcFs"], values["dstFs"] = ends if upload else reversed(ends)
            else:
                command = "operations/copyfile"
                here = (os.path.dirname(local), os.path.basename(local))
                there = (f"{name}:", remote)
                src, dst = (here, there) if upload else (there, here)
                values = dict(srcFs=src[0], srcRemote=src[1], dstFs=dst[0], dstRemote=dst[1])

            def show(s, number=number):
                part = min(1, s.get("bytes", 0) / max(1, s.get("totalBytes", 0)))
                progress(number + part, len(items), s)
            self.job(command, show, cancelled, _config=config, **values)
            progress(number + 1, len(items), {})
