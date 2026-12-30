"""End-to-end tests: real clients against a real server on spare local ports."""

import asyncio
import ftplib
import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import asyncssh
import server_core as core
import system

ALL = [k for k, _ in core.PERMISSIONS]
PW = "test-pässword-1"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    settings = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        base = self.tmp.name
        self.home = os.path.join(base, "home")
        self.outside = os.path.join(base, "home-secret")
        os.makedirs(os.path.join(self.home, "sub"))
        os.makedirs(self.outside)
        for path, text in ((os.path.join(self.home, "hello.txt"), "hello"),
                           (os.path.join(self.outside, "secret.txt"), "secret")):
            with open(path, "w") as f:
                f.write(text)
        jump = os.path.join(self.home, "jump")
        if system.WINDOWS:
            subprocess.run(["cmd", "/c", "mklink", "/J", jump, self.outside], check=True,
                           capture_output=True)
        else:
            os.symlink(self.outside, jump)
        self.config = core.Config(os.path.join(base, "data"))
        self.fport, self.sport = free_port(), free_port()
        self.config.update({"computer_name": "Tëst PC", "ftp_port": self.fport,
                            "sftp_port": self.sport, **self.settings})
        self.add("full", ALL)
        self.add("reader", ["download"])
        self.add("off", ALL, enabled=False)
        self.lines = []
        self.m = core.ServerManager(self.config, self.lines.append)
        self.assertEqual(self.m.start(), [])
        self.addCleanup(self.m.stop)

    def add(self, name, perms, enabled=True):
        self.config.save_user({"name": name, "password": core.hash_password(PW),
                               "folder": self.home, "enabled": enabled,
                               "permissions": perms})

    def wait(self, check):
        end = time.time() + 5
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail("timed out")


class FtpTests(Base):
    def client(self, user="full", tls=False, pw=PW):
        f = (ftplib.FTP_TLS if tls else ftplib.FTP)(encoding="utf-8", timeout=10)
        self.addCleanup(f.close)
        f.connect("127.0.0.1", self.fport)
        f.login(user, pw)
        if tls:
            f.prot_p()
        return f

    def round_trip(self, f):
        data = os.urandom(3_000_000)
        f.storbinary("STOR ünï.bin", io.BytesIO(data))
        out = io.BytesIO()
        f.retrbinary("RETR ünï.bin", out.write)
        self.assertEqual(out.getvalue(), data)
        f.mkd("new"); f.rename("ünï.bin", "new/b.bin")
        self.assertIn("b.bin", " ".join(f.nlst("new")))
        f.delete("new/b.bin"); f.rmd("new")

    def test_plain(self):
        f = self.client()
        self.assertIn("Tëst PC", f.getwelcome())
        self.round_trip(f)

    def test_tls(self):
        self.round_trip(self.client(tls=True))

    def test_bad_logins(self):
        for user, pw in (("full", "wrong"), ("nobody", PW), ("off", PW), ("full", "")):
            with self.assertRaises(ftplib.error_perm):
                self.client(user, pw=pw)

    def test_read_only(self):
        f = self.client("reader")
        f.retrbinary("RETR hello.txt", lambda b: None)
        for op in (lambda: f.storbinary("STOR x", io.BytesIO(b"x")),
                   lambda: f.delete("hello.txt"), lambda: f.mkd("x"),
                   lambda: f.rmd("sub"), lambda: f.rename("hello.txt", "y"),
                   lambda: f.storbinary("APPE hello.txt", io.BytesIO(b"x")),
                   lambda: f.sendcmd("SITE CHMOD 777 hello.txt")):
            with self.assertRaises(ftplib.error_perm):
                op()
        self.assertEqual(open(os.path.join(self.home, "hello.txt")).read(), "hello")

    def test_cannot_escape(self):
        f = self.client()
        for p in ("../home-secret/secret.txt", "..\\home-secret\\secret.txt",
                  "jump/secret.txt", self.outside + "\\secret.txt",
                  "/" + self.outside.replace("\\", "/") + "/secret.txt",
                  "hello.txt::$DATA"):
            with self.assertRaises(ftplib.error_perm, msg=p):
                f.retrbinary("RETR " + p, lambda b: None)

    def test_kick(self):
        f = self.client()
        self.wait(lambda: any(s.user for s in self.m.sessions()))
        self.m.disconnect_user("FULL")
        self.wait(lambda: not self.m.sessions())
        with self.assertRaises((EOFError, OSError)):
            f.voidcmd("NOOP")

    def test_port_in_use_and_restart(self):
        other = core.Config(os.path.join(self.tmp.name, "data2"))
        other.update({"ftp_port": self.fport, "sftp_port": self.sport})
        problems = core.ServerManager(other).start()
        self.assertEqual(len(problems), 2)
        self.assertIn("already being used", problems[0])
        self.assertIn("already being used", problems[1])
        self.m.stop()
        self.assertEqual(self.m.start(), [])
        self.client()

    def test_kick_on_stop(self):
        self.client()
        self.client(tls=True)
        self.wait(lambda: len(self.m.sessions()) == 2)
        self.m.stop()
        self.assertEqual(self.m.sessions(), [])

    def test_password_not_logged(self):
        try:
            self.client(pw="hunter2-secret")
        except ftplib.error_perm:
            pass
        self.assertNotIn("hunter2", "\n".join(self.lines))
        self.assertNotIn(PW, open(self.config.path, encoding="utf-8").read())


class Robust(Base):
    def test_failed_save_changes_nothing(self):
        with unittest.mock.patch("server_core.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.add("ghost", ALL)
            with self.assertRaises(PermissionError):
                self.config.remove_user("full")
        self.assertIsNone(self.config.user("ghost"))
        self.assertIsNotNone(self.config.user("full"))

    def test_failed_stop_can_start_again(self):
        real = self.m.sftp.stop
        def broken():
            real()
            raise TimeoutError
        self.m.sftp.stop = broken
        self.m.stop()
        self.assertFalse(self.m.running)
        self.assertEqual(self.m.start(), [])


class RequireTls(Base):
    settings = {"ftp_require_tls": True}

    def test_plain_refused(self):
        f = ftplib.FTP(timeout=10)
        f.connect("127.0.0.1", self.fport)
        self.addCleanup(f.close)
        with self.assertRaises(ftplib.error_perm):
            f.login("full", "x")


class MaxConnections(Base):
    settings = {"max_connections": 1}

    def test_limit(self):
        a = ftplib.FTP(timeout=10)
        a.connect("127.0.0.1", self.fport)
        self.addCleanup(a.close)
        b = ftplib.FTP(timeout=10)
        self.addCleanup(b.close)
        with self.assertRaises((ftplib.Error, EOFError, OSError)):
            b.connect("127.0.0.1", self.fport)


class SftpTests(Base):
    def run_sftp(self, test, user="full", pw=PW):
        async def go():
            async with asyncssh.connect("127.0.0.1", self.sport, username=user, password=pw,
                                        known_hosts=None, client_keys=None, agent_path=None,
                                        config=None) as conn:
                async with conn.start_sftp_client() as sftp:
                    await test(conn, sftp)
        asyncio.run(asyncio.wait_for(go(), 30))

    def test_round_trip(self):
        async def t(conn, s):
            data = os.urandom(3_000_000)
            async with s.open("ünï.bin", "wb") as f:
                await f.write(data)
            async with s.open("ünï.bin", "rb") as f:
                self.assertEqual(await f.read(), data)
            await s.mkdir("new")
            await s.rename("ünï.bin", "new/b.bin")
            self.assertIn("b.bin", await s.listdir("new"))
            self.assertEqual(await s.realpath("."), "/")
            self.assertIn("hello.txt", await s.listdir("."))
            await s.remove("new/b.bin")
            await s.rmdir("new")
        self.run_sftp(t)

    def test_read_only(self):
        async def t(conn, s):
            async with s.open("hello.txt") as f:
                self.assertEqual(await f.read(), "hello")
            for op in (lambda: s.open("x", "w"), lambda: s.open("hello.txt", "a"),
                       lambda: s.open("hello.txt", "r+"),
                       lambda: s.remove("hello.txt"), lambda: s.mkdir("x"),
                       lambda: s.rmdir("sub"), lambda: s.rename("hello.txt", "y"),
                       lambda: s.posix_rename("hello.txt", "y"),
                       lambda: s.utime("hello.txt", (1, 1)),
                       lambda: s.truncate("hello.txt", 0),
                       lambda: s.symlink("hello.txt", "z")):
                with self.assertRaises(asyncssh.SFTPError):
                    await op()
        self.run_sftp(t, "reader")
        self.assertEqual(open(os.path.join(self.home, "hello.txt")).read(), "hello")

    def test_cannot_escape(self):
        async def t(conn, s):
            for p in ("../home-secret/secret.txt", "..\\home-secret\\secret.txt",
                      "jump/secret.txt", self.outside + "\\secret.txt",
                      "/" + self.outside.replace("\\", "/") + "/secret.txt",
                      ".. /home-secret/secret.txt", "hello.txt::$DATA"):
                with self.assertRaises(asyncssh.SFTPError, msg=p):
                    async with s.open(p) as f:
                        await f.read()
            with self.assertRaises(asyncssh.SFTPError):
                await s.rmdir("/")
        self.run_sftp(t)

    def test_no_shell_or_tunnel(self):
        async def t(conn, s):
            with self.assertRaises(asyncssh.Error):
                await conn.run("whoami")
            with self.assertRaises(asyncssh.Error):
                await conn.open_connection("127.0.0.1", self.fport)
        self.run_sftp(t)

    def test_bad_logins_then_ban(self):
        async def t(conn, s):
            pass
        for user, pw in (("nobody", PW), ("off", PW)) + (("full", "wrong"),) * 8:
            with self.assertRaises((asyncssh.Error, OSError)):
                self.run_sftp(t, user, pw)
        with self.assertRaises((asyncssh.Error, OSError)):
            self.run_sftp(t)  # right password, but blocked
        self.assertTrue(any("blocked" in line for line in self.lines))

    def test_stop_clears_sessions(self):
        async def t(conn, s):
            self.assertEqual(len(self.m.sessions()), 1)
            await asyncio.get_running_loop().run_in_executor(None, self.m.stop)
            self.assertEqual(self.m.sessions(), [])
        try:
            self.run_sftp(t)
        except (asyncssh.Error, OSError):
            pass  # the server hung up, as it should
        self.assertEqual(self.m.sessions(), [])

    def test_revoked_live(self):
        async def t(conn, s):
            self.config.remove_user("full")
            with self.assertRaises(asyncssh.SFTPError):
                await s.open("hello.txt")
        self.run_sftp(t)


if __name__ == "__main__":
    unittest.main()
