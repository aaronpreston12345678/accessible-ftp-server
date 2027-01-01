"""FTP, FTPS and SFTP server engine. No user interface code lives here."""

import asyncio
import base64
import copy
import datetime
import hashlib
import hmac
import ipaddress
import itertools
import json
import logging
import logging.handlers
import os
import posixpath
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import asyncssh
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from OpenSSL import SSL
from pyftpdlib.authorizers import AuthenticationFailed
from pyftpdlib.filesystems import AbstractedFS
from pyftpdlib.handlers import TLS_FTPHandler
from pyftpdlib.ioloop import IOLoop
from pyftpdlib.servers import FTPServer

import system

APP_NAME = "Accessible FTP Server"
APP_VERSION = "1.4.1"

# (key, label shown to the user)
PERMISSIONS = [
    ("download", "Download files"),
    ("upload", "Upload and overwrite files"),
    ("delete", "Delete files and folders"),
    ("rename", "Rename and move files and folders"),
    ("mkdir", "Create folders"),
]

DEFAULTS = {
    "computer_name": "",
    "welcome": "",
    "ftp_enabled": True,
    # Elsewhere, only the administrator may use ports below 1024.
    "ftp_port": 21 if system.WINDOWS else 2121,
    "ftp_require_tls": False,
    "passive_from": 50000,
    "passive_to": 50100,
    "external_ip": "",
    "sftp_enabled": True,
    "sftp_port": 22 if system.WINDOWS else 2222,
    "max_connections": 50,
    "autoban": True,
    "start_on_open": False,
    "close_to_tray": True,
    "check_updates": True,
    "last_update_check": 0,
    "sounds": True,          # these four are for the client
    "speak_every": 10,       # percent, 0 is off
    "windows_voice": False,
    "sapi_voice": "",        # which Windows voice, empty is the default one
    "users": [],
}

quiet = logging.getLogger("pyftpdlib")
quiet.addHandler(logging.NullHandler())
quiet.propagate = False
logging.getLogger("asyncssh").setLevel(logging.CRITICAL)


# ---------------------------------------------------------------- passwords

def hash_password(password):
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def check_password(password, stored):
    try:
        _, salt, key = stored.split("$")
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt),
                                n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, base64.b64decode(key))
    except (ValueError, AttributeError, UnicodeError):
        return False


# Checked when the user name is unknown, so timing does not reveal valid names.
_DUMMY_HASH = hash_password("no such user")


# ------------------------------------------------------------ configuration

class Config:
    """Settings and accounts, saved as JSON. Safe to read from any thread."""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        system.make_private(data_dir)
        self.path = os.path.join(data_dir, "settings.json")
        self._lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        self.is_new = not os.path.exists(self.path)
        if not self.is_new:
            with open(self.path, encoding="utf-8") as f:
                self.data.update(json.load(f))

    def __getitem__(self, key):
        with self._lock:
            return copy.deepcopy(self.data[key])

    def update(self, values):
        with self._lock:
            data = {**self.data, **copy.deepcopy(values)}
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            self.data = data  # only once it is safely on disk

    def user(self, name):
        """Return a copy of the account, or None. Names ignore case."""
        with self._lock:
            for u in self.data["users"]:
                if u["name"].casefold() == name.casefold():
                    return copy.deepcopy(u)
        return None

    def save_user(self, user, old_name=None):
        with self._lock:
            key = (old_name or user["name"]).casefold()
            users = [u for u in self["users"] if u["name"].casefold() != key]
            users.append(user)
            users.sort(key=lambda u: u["name"].casefold())
            self.update({"users": users})

    def remove_user(self, name):
        with self._lock:
            self.update({"users": [u for u in self["users"]
                                   if u["name"].casefold() != name.casefold()]})

    def allows(self, name, permission):
        u = self.user(name)
        return bool(u and u["enabled"] and permission in u["permissions"])


# ------------------------------------------------------------- path safety

def is_inside(root, path):
    """True if path, with every link resolved, is root or below it."""
    def norm(p):
        return os.path.normcase(os.path.realpath(p)).rstrip("\\/" if system.WINDOWS else "/") + os.sep
    return norm(path).startswith(norm(root))


def safe_parts(parts):
    """Reject names that the system would interpret as something else."""
    for part in parts:
        if "/" in part or "\0" in part or part == "..":
            return False
        if system.WINDOWS and (":" in part or "\\" in part or part.endswith((" ", "."))):
            return False
    return True


# ---------------------------------------------------------------- sessions

class Session:
    _ids = itertools.count(1)

    def __init__(self, protocol, address, close):
        self.id = next(self._ids)
        self.protocol = protocol
        self.address = address
        self.user = ""
        self.since = time.strftime("%H:%M:%S")
        self.close = close  # must be callable from any thread


class ServerManager:
    """Starts and stops both servers and tracks who is connected."""

    BAN_FAILURES = 10
    BAN_WINDOW = 600
    BAN_SECONDS = 600

    def __init__(self, config, on_log=None, on_sessions=None):
        self.config = config
        self.on_log = on_log or (lambda line: None)
        self.on_sessions = on_sessions or (lambda: None)
        self._lock = threading.RLock()
        self._sessions = {}
        self._failures = {}
        self._bans = {}
        self.ftp = None
        self.sftp = None
        self._file_log = logging.Logger("server-file")
        handler = logging.handlers.RotatingFileHandler(
            os.path.join(config.data_dir, "server.log"),
            maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=True)
        self._file_log.addHandler(handler)

    # -- logging and sessions

    def log(self, text):
        # Remote clients control parts of this text: keep it on one line.
        text = "".join(c if c.isprintable() else "?" for c in text)
        self._file_log.info(time.strftime("%Y-%m-%d %H:%M:%S ") + text)
        self.on_log(time.strftime("%H:%M:%S ") + text)

    def sessions(self):
        with self._lock:
            return list(self._sessions.values())

    def is_full(self):
        with self._lock:
            return len(self._sessions) >= self.config["max_connections"]

    def add_session(self, session):
        with self._lock:
            self._sessions[session.id] = session
        self.log(f"{session.protocol}: connection from {session.address}")
        self.on_sessions()

    def remove_session(self, session):
        with self._lock:
            if self._sessions.pop(session.id, None) is None:
                return
        who = session.user or "not signed in"
        self.log(f"{session.protocol}: {session.address} ({who}) disconnected")
        self.on_sessions()

    def signed_in(self, session, user):
        session.user = user
        with self._lock:
            self._failures.pop(session.address, None)
        self.log(f"{session.protocol}: {user} signed in from {session.address}")
        self.on_sessions()

    def disconnect_user(self, name):
        for s in self.sessions():
            if s.user.casefold() == name.casefold():
                s.close()

    # -- signing in

    def authenticate(self, name, password):
        """Return the account if the name and password are right, else None."""
        user = self.config.user(name)
        ok = check_password(password, user["password"] if user else _DUMMY_HASH)
        if not (ok and user and user["enabled"]):
            return None
        if not os.path.isdir(user["folder"]):
            self.log(f"{user['name']} could not sign in: the folder "
                     f"{user['folder']} does not exist")
            return None
        return user

    def failed(self, protocol, address, name):
        self.log(f"{protocol}: failed sign in as {name!r} from {address}")
        if not self.config["autoban"]:
            return
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._failures.get(address, []) if now - t < self.BAN_WINDOW]
            recent.append(now)
            self._failures[address] = recent
            banned = len(recent) >= self.BAN_FAILURES
            if banned:
                self._bans[address] = now + self.BAN_SECONDS
                del self._failures[address]
        if banned:
            self.log(f"{address} is blocked for {self.BAN_SECONDS // 60} minutes "
                     "after too many failed sign ins")

    def is_banned(self, address):
        with self._lock:
            until = self._bans.get(address)
            if until is None:
                return False
            if self.config["autoban"] and time.monotonic() < until:
                return True
            del self._bans[address]
            return False

    # -- start and stop

    @property
    def running(self):
        return bool(self.ftp or self.sftp)

    def start(self):
        """Start the enabled servers. Returns a list of problems, if any."""
        problems = []
        if self.running:
            return problems
        for enabled, attr, cls, label, port in (
                ("ftp_enabled", "ftp", FtpService, "FTP", "ftp_port"),
                ("sftp_enabled", "sftp", SftpService, "SFTP", "sftp_port")):
            if not self.config[enabled]:
                continue
            number = self.config[port]
            try:
                setattr(self, attr, cls(self))
                self.log(f"{label} server started on port {number}")
            except Exception as e:
                text = describe_error(e, number)
                self.log(f"{label} server could not start: {text}")
                problems.append(f"The {label} server could not start. {text}")
        if not self.running and not problems:
            problems.append("Both FTP and SFTP are turned off. Turn on at least one in Settings.")
        return problems

    def stop(self):
        for attr, label in (("ftp", "FTP"), ("sftp", "SFTP")):
            service = getattr(self, attr)
            if not service:
                continue
            try:
                service.stop()
            except Exception as e:  # for example a disk that does not answer
                self.log(f"{label} server did not stop cleanly: {e or type(e).__name__}")
            finally:
                setattr(self, attr, None)
            # Closing the FTP loop drops its queued disconnect calls.
            for session in self.sessions():
                if session.protocol == label:
                    self.remove_session(session)
            self.log(f"{label} server stopped")

    def fingerprint(self):
        """SHA256 fingerprint of the main SFTP host key."""
        return host_keys(self.config.data_dir)[0].get_fingerprint()


def describe_error(e, port):
    # The FTP library re-raises socket errors with only their text.
    found = re.search(r"(?:WinError|Errno) (\d+)", str(e))
    code = int(found.group(1)) if found else getattr(e, "errno", None)
    if code in (10048, 98, 48):  # Windows, Linux, macOS
        return (f"Port {port} is already being used by another program. "
                "Close that program, or choose another port in Settings.")
    if code in (10013, 13):
        why = "" if system.WINDOWS or port >= 1024 else " Ports below 1024 are only for administrators."
        return (f"{system.NAME} did not allow the use of port {port}.{why} "
                "Choose another port in Settings.")
    return str(e) or type(e).__name__


# --------------------------------------------------------------------- FTP

class _Authorizer:
    """Lets pyftpdlib use our accounts. Permissions are looked up live."""

    LETTERS = {"r": "download", "a": "upload", "w": "upload", "T": "upload",
               "d": "delete", "f": "rename", "m": "mkdir"}

    def __init__(self, manager):
        self.manager = manager

    def validate_authentication(self, username, password, handler):
        if self.manager.is_banned(handler.remote_ip) or \
                not self.manager.authenticate(username, password):
            raise AuthenticationFailed("Wrong user name or password.")

    def get_home_dir(self, username):
        user = self.manager.config.user(username)
        if not user:
            raise AuthenticationFailed("Wrong user name or password.")
        return os.path.realpath(user["folder"])

    def has_user(self, username):
        return self.manager.config.user(username) is not None

    def has_perm(self, username, perm, path=None):
        if perm in "el":
            user = self.manager.config.user(username)
            return bool(user and user["enabled"])
        needed = self.LETTERS.get(perm)
        return bool(needed) and self.manager.config.allows(username, needed)

    def get_perms(self, username):
        return "".join(p for p in "elradfmwT" if self.has_perm(username, p))

    def get_msg_login(self, username):
        return self.manager.config["welcome"] or "Login successful."

    def get_msg_quit(self, username):
        return "Goodbye."

    def impersonate_user(self, username, password):
        pass

    def terminate_impersonation(self, username):
        pass


class _FtpFilesystem(AbstractedFS):
    def validpath(self, path):
        try:
            rel = os.path.relpath(path, self.root)
        except ValueError:
            return False
        parts = [] if rel == "." else rel.split(os.sep)
        return safe_parts(parts) and is_inside(self.root, path)

    def rename(self, src, dst):
        # As on other systems, a renamed file replaces an existing file.
        if os.path.isfile(src) and os.path.isfile(dst):
            os.replace(src, dst)
        else:
            os.rename(src, dst)


class _FtpServer(FTPServer):
    manager = None

    def _accept_new_cons(self):
        return not self.manager.is_full()


class _FtpHandler(TLS_FTPHandler):
    manager = None
    external_ip = ""
    session = None
    use_sendfile = False
    abstracted_fs = _FtpFilesystem
    # TLS 1.2 only: with 1.3, uploads from rclone and similar programs stall
    # inside pyftpdlib. test_client.py covers this.
    ssl_options = (TLS_FTPHandler.ssl_options | SSL.OP_NO_TLSv1 | SSL.OP_NO_TLSv1_1 |
                   SSL.OP_NO_TLSv1_3)

    def ftp_MLSD(self, path):
        # The library answers 501, which some programs do not take as "not found".
        if not self.fs.isdir(path):
            self.respond("550 No such directory.")
            return None
        return super().ftp_MLSD(path)

    def on_connect(self):
        if self.manager.is_banned(self.remote_ip):
            self.close()
            return
        if self.external_ip and not ipaddress.ip_address(self.remote_ip).is_private:
            self.masquerade_address = self.external_ip
        self.kick = False
        self.session = Session("FTP", self.remote_ip, lambda: setattr(self, "kick", True))
        self.manager.add_session(self.session)

    def on_disconnect(self):
        if self.session:
            self.manager.remove_session(self.session)

    def on_login(self, username):
        self.manager.signed_in(self.session, username)

    def on_login_failed(self, username, password):
        self.manager.failed("FTP", self.remote_ip, username)

    def _file_event(self, what, path):
        self.manager.log(f"FTP: {self.username} {what} {self.fs.fs2ftp(path)}")

    def on_file_sent(self, file):
        self._file_event("downloaded", file)

    def on_file_received(self, file):
        self._file_event("uploaded", file)

    def on_incomplete_file_sent(self, file):
        self._file_event("did not finish downloading", file)

    def on_incomplete_file_received(self, file):
        self._file_event("did not finish uploading", file)


class FtpService:
    def __init__(self, manager):
        c = manager.config
        self.port = c["ftp_port"]
        name = c["computer_name"] or APP_NAME
        handler = type("Handler", (_FtpHandler,), {
            "manager": manager,
            "authorizer": _Authorizer(manager),
            "banner": f"{name} FTP server ready.",
            "certfile": certificate(c.data_dir, name),
            "tls_control_required": c["ftp_require_tls"],
            "tls_data_required": c["ftp_require_tls"],
            "passive_ports": range(c["passive_from"], c["passive_to"] + 1),
            "external_ip": c["external_ip"],
        })
        self.ioloop = IOLoop()
        try:
            cls = type("Server", (_FtpServer,), {"manager": manager})
            self.server = cls(("0.0.0.0", c["ftp_port"]), handler, ioloop=self.ioloop)
        except BaseException:
            self.ioloop.close()
            raise
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="ftp", daemon=True)
        self.thread.start()

    def _run(self):
        while not self._stop.is_set():
            self.ioloop.loop(timeout=0.25, blocking=False)
            for channel in list(self.ioloop.socket_map.values()):
                if getattr(channel, "kick", False):
                    channel.close()
        self.server.close_all()

    def stop(self):
        self._stop.set()
        self.thread.join(10)


def certificate(data_dir, name):
    """Path of the FTPS certificate; a self-signed one is made if needed."""
    path = os.path.join(data_dir, "ftps_certificate.pem")
    if os.path.exists(path):
        return path
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name[:64])])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM,
                            serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    _write_file(path, pem + cert.public_bytes(serialization.Encoding.PEM))
    return path


def _write_file(path, data):
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


# -------------------------------------------------------------------- SFTP

def host_keys(data_dir):
    keys = []
    for filename, algorithm, options in (("sftp_key_ed25519", "ssh-ed25519", {}),
                                         ("sftp_key_rsa", "ssh-rsa", {"key_size": 3072})):
        path = os.path.join(data_dir, filename)
        if not os.path.exists(path):
            key = asyncssh.generate_private_key(algorithm, **options)
            _write_file(path, key.export_private_key())
        keys.append(asyncssh.read_private_key(path))
    return keys


class _SshServer(asyncssh.SSHServer):
    def __init__(self, service):
        self.service = service
        self.manager = service.manager
        self.session = None

    def connection_made(self, conn):
        self.conn = conn
        self.address = conn.get_extra_info("peername")[0]
        if self.manager.is_banned(self.address) or self.manager.is_full():
            conn.abort()
            return
        loop = self.service.loop
        self.session = Session("SFTP", self.address,
                               lambda: loop.call_soon_threadsafe(conn.abort))
        self.manager.add_session(self.session)

    def connection_lost(self, exc):
        if self.session:
            self.manager.remove_session(self.session)

    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    async def validate_password(self, username, password):
        if self.session is None or self.manager.is_banned(self.address):
            return False
        user = await self.service.loop.run_in_executor(
            self.service.pool, self.manager.authenticate, username, password)
        if user:
            self.manager.signed_in(self.session, user["name"])
            return True
        self.manager.failed("SFTP", self.address, username)
        return False


class _SftpFiles(asyncssh.SFTPServer):
    """File access limited to the account's folder and permissions."""

    def __init__(self, chan, manager):
        self.manager = manager
        self.user = chan.get_extra_info("username")
        account = manager.config.user(self.user)
        if not account:
            raise asyncssh.SFTPPermissionDenied("Account not found")
        self.root = os.path.realpath(account["folder"])
        super().__init__(chan, chroot=self.root)

    def _need(self, permission):
        if not self.manager.config.allows(self.user, permission):
            raise asyncssh.SFTPPermissionDenied("Your account does not allow this")

    def _log(self, what, path):
        text = self.realpath(path).decode("utf-8", "replace")
        self.manager.log(f"SFTP: {self.user} {what} {text}")

    # -- paths

    @staticmethod
    def _normal(path):
        return posixpath.normpath(posixpath.join("/", os.fsdecode(path))).lstrip("/")

    def map_path(self, path):
        parts = [p for p in self._normal(path).split("/") if p]
        if not safe_parts(parts):
            raise asyncssh.SFTPNoSuchFile("Invalid file name")
        local = os.path.join(self.root, *parts)
        if not is_inside(self.root, local):
            raise asyncssh.SFTPPermissionDenied("Outside your folder")
        mapped = os.fsencode(local.replace("\\", "/") if system.WINDOWS else local)
        return b"/" + mapped if mapped[1:2] == b":" else mapped

    def realpath(self, path):
        return os.fsencode("/" + self._normal(path))

    # -- operations that need a permission

    def _opened(self, file_obj, path, writing):
        self._log("started uploading" if writing else "started downloading", path)
        return file_obj

    def open(self, path, pflags, attrs):
        writing = bool(pflags & (asyncssh.FXF_WRITE | asyncssh.FXF_APPEND |
                                 asyncssh.FXF_CREAT | asyncssh.FXF_TRUNC))
        if writing:
            self._need("upload")
        if pflags & asyncssh.FXF_READ or not writing:
            self._need("download")
        return self._opened(super().open(path, pflags, attrs), path, writing)

    def open56(self, path, desired_access, flags, attrs):
        # Only SFTP version 3 is offered, which never uses this call.
        raise asyncssh.SFTPOpUnsupported("Not supported")

    def setstat(self, path, attrs):
        self._need("upload")
        return super().setstat(path, attrs)

    def lsetstat(self, path, attrs):
        self._need("upload")
        return super().lsetstat(path, attrs)

    def fsetstat(self, file_obj, attrs):
        self._need("upload")
        return super().fsetstat(file_obj, attrs)

    def remove(self, path):
        self._need("delete")
        super().remove(path)
        self._log("deleted", path)

    def rmdir(self, path):
        self._need("delete")
        self._not_root(path)
        super().rmdir(path)
        self._log("deleted folder", path)

    def mkdir(self, path, attrs):
        self._need("mkdir")
        super().mkdir(path, attrs)
        self._log("created folder", path)

    def _not_root(self, path):
        if not self._normal(path):
            raise asyncssh.SFTPPermissionDenied("This is your main folder")

    def rename(self, oldpath, newpath):
        self._need("rename")
        self._not_root(oldpath)
        super().rename(oldpath, newpath)
        self._log("renamed a file to", newpath)

    def posix_rename(self, oldpath, newpath):
        self._need("rename")
        self._not_root(oldpath)
        self._need("upload")  # this form may overwrite an existing file
        super().posix_rename(oldpath, newpath)
        self._log("renamed a file to", newpath)

    def symlink(self, oldpath, newpath):
        raise asyncssh.SFTPOpUnsupported("Links are not supported")

    def link(self, oldpath, newpath):
        raise asyncssh.SFTPOpUnsupported("Links are not supported")


class SftpService:
    def __init__(self, manager):
        self.manager = manager
        keys = host_keys(manager.config.data_dir)
        self.port = port = manager.config["sftp_port"]
        self.pool = ThreadPoolExecutor(4)
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="sftp", daemon=True)
        self.thread.start()
        try:
            self.server = asyncio.run_coroutine_threadsafe(
                self._listen(keys, port), self.loop).result(30)
        except BaseException:
            self._finish()
            raise

    async def _listen(self, keys, port):
        return await asyncssh.create_server(
            lambda: _SshServer(self), "0.0.0.0", port,
            server_host_keys=keys,
            sftp_factory=lambda chan: _SftpFiles(chan, self.manager),
            sftp_version=3, allow_scp=False, agent_forwarding=False,
            public_key_auth=False, kbdint_auth=False, gss_host=None,
            login_timeout=60, keepalive_interval=60)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        self.loop.close()

    async def _close(self):
        self.server.close()
        for s in self.manager.sessions():
            if s.protocol == "SFTP":
                s.close()
        await asyncio.sleep(0.2)
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for t in others:
            t.cancel()
        await asyncio.gather(*others, return_exceptions=True)

    def _finish(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(10)
        self.pool.shutdown(wait=False)

    def stop(self):
        try:
            asyncio.run_coroutine_threadsafe(self._close(), self.loop).result(10)
        finally:
            self._finish()


def local_addresses():
    try:
        found = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        found = set()
    return sorted(a for a in found if not a.startswith(("127.", "169.254.")))
