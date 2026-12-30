"""Client tests against our own server and a local WebDAV server."""
import os, socket, subprocess, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import client_core as cc
import server_core as sc
import system

EXE = os.path.join(os.path.dirname(sc.__file__), "rclone", system.RCLONE)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.home, self.local = os.path.join(t, "home"), os.path.join(t, "lo cal")
        os.mkdir(self.home); os.mkdir(self.local)
        self.c = cc.Client(EXE, os.path.join(t, "data"))
        self.addCleanup(self.c.rc.stop)

    def path(self, *p):
        return os.path.join(self.local, *p)

    def server(self):
        cfg = sc.Config(os.path.join(self.tmp.name, "srv"))
        self.fp, self.sp = free_port(), free_port()
        cfg.update({"computer_name": "T", "ftp_port": self.fp, "sftp_port": self.sp})
        cfg.save_user({"name": "bob", "password": sc.hash_password("p w1ü"), "folder": self.home,
                       "enabled": True, "permissions": [k for k, _ in sc.PERMISSIONS]})
        self.m = sc.ServerManager(cfg)
        self.assertEqual(self.m.start(), [])
        self.addCleanup(self.m.stop)

    def everything(self, n):
        data = os.urandom(1_500_000)
        os.makedirs(self.path("fold", "empty")); os.makedirs(self.path("fold", "in"))
        for p in (self.path("ünï é.bin"), self.path("fold", "in", "x.txt")):
            with open(p, "wb") as f:
                f.write(data)
        steps = []
        self.c.transfer(n, [(self.path("ünï é.bin"), "ünï é.bin", False),
                            (self.path("fold"), "fold", True)], True, lambda *a: steps.append(a))
        self.assertEqual(steps[-1][:2], (2, 2))
        self.assertEqual([(i["Name"], i["IsDir"]) for i in self.c.list(n, "")],
                         [("fold", True), ("ünï é.bin", False)])
        self.assertEqual([i["Name"] for i in self.c.list(n, "fold")], ["empty", "in"])
        self.assertEqual(self.c.size(n, "fold"), (len(data), 1, 0))
        self.assertEqual(self.c.size(n, "fold/empty"), (0, 0, 0))
        # no cache: a change made behind our back is seen at once
        open(os.path.join(self.home, "fold", "late.txt"), "w").close()
        self.assertIn("late.txt", [i["Name"] for i in self.c.list(n, "fold")])
        self.c.rename(n, "ünï é.bin", "b.bin", False)
        self.c.rename(n, "fold", "moved", True)
        self.c.mkdir(n, "neu")
        self.assertEqual([i["Name"] for i in self.c.list(n, "")], ["moved", "neu", "b.bin"])
        self.c.transfer(n, [(self.path("back.bin"), "b.bin", False),
                            (self.path("back"), "moved", True)], False)
        for p in (self.path("back.bin"), self.path("back", "in", "x.txt")):
            with open(p, "rb") as f:
                self.assertEqual(f.read(), data)
        self.no_lost_files(n)
        self.c.delete(n, "b.bin", False); self.c.delete(n, "moved", True)
        self.assertEqual([i["Name"] for i in self.c.list(n, "")], ["neu"])
        self.assertEqual(os.listdir(self.home), ["neu"])


    def no_lost_files(self, n):
        def put(name, text):
            with open(self.path(name), "w") as f:
                f.write(text)
        def server(*p):
            with open(os.path.join(self.home, *p)) as f:
                return f.read()
        put("note.txt", "OLD!"); put("other.txt", "keep")
        os.makedirs(self.path("pics", "in")); put("pics/in/p.txt", "pic1")
        up = [(self.path(x), x, d) for x, d in (("note.txt", 0), ("other.txt", 0), ("pics", 1))]
        self.c.transfer(n, up, True)
        # same size, other content: must be replaced, both ways
        put("note.txt", "NEW!"); put("pics/in/p.txt", "pic2")
        self.c.transfer(n, up, True)
        self.assertEqual((server("note.txt"), server("pics", "in", "p.txt")), ("NEW!", "pic2"))
        put("note.txt", "BAD!")
        self.c.transfer(n, [(self.path("note.txt"), "note.txt", False)], False)
        with open(self.path("note.txt")) as f:
            self.assertEqual(f.read(), "NEW!")
        # only upper and lower case change
        self.c.rename(n, "note.txt", "Note.txt", False)
        self.c.rename(n, "pics", "Pics", True)
        self.assertEqual((server("Note.txt"), server("Pics", "in", "p.txt")), ("NEW!", "pic2"))
        self.assertTrue({"Note.txt", "Pics"} <= set(os.listdir(self.home)))
        # a rename never replaces
        for new in ("other.txt", "OTHER.txt"):
            with self.assertRaisesRegex(cc.ClientError, "already"):
                self.c.rename(n, "Note.txt", new, False)
        self.assertEqual(server("other.txt"), "keep")
        for name, is_dir in (("Note.txt", 0), ("other.txt", 0), ("Pics", 1)):
            self.c.delete(n, name, is_dir)


class Plain(unittest.TestCase):
    def test_safe_names(self):
        top = os.path.abspath(os.sep + "t")
        for bad in ("..\\..\\evil.exe", "D:x", "a/b", "..", ".", "nul", "COM1.txt", "x. ", "a\0b"):
            good = cc.safe_name(bad)
            full = os.path.join(top, good)
            self.assertEqual(os.path.dirname(os.path.abspath(full)), top, bad)
            self.assertNotIn(":", good)
        self.assertEqual(cc.safe_name("ünï é.bin"), "ünï é.bin")

    def test_explain(self):
        self.assertNotIn("sign in", cc.explain("open C:/x/report 530.txt: in use").lower())
        self.assertIn("refused", cc.explain("ftp: 530 Login failed"))


class Unattended(Base):
    def test_engine_ends_with_us(self):
        """Also when the program crashes, no transfer engine may stay behind."""
        code = ("import sys, os; sys.path.insert(0, sys.argv[1]); import client_core as cc; "
                "c = cc.Client(sys.argv[2], sys.argv[3]); c.rc.start(); "
                "print(c.rc.proc.pid, c.rc.url, flush=True); os._exit(1)")
        got = subprocess.run([sys.executable, "-c", code, os.path.dirname(cc.__file__), EXE,
                              self.path("d")], stdout=subprocess.PIPE, text=True, timeout=30).stdout
        port = int(got.rsplit(":", 1)[1].strip("/\n"))
        end = time.time() + 5
        while time.time() < end:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)):
                    return
            time.sleep(.1)
        self.fail("rclone is still running")

    @unittest.skipIf(system.WINDOWS, "Windows encrypts the key instead")
    def test_private_files(self):
        sc.Config(self.path("cfg"))
        self.c.connections()
        self.assertEqual(os.stat(self.path("cfg")).st_mode & 0o77, 0)
        self.assertEqual(os.stat(os.path.join(self.c.rc.dir, "key.bin")).st_mode & 0o77, 0)


class FtpClient(Base):
    def add(self, name="My FTP", **more):
        self.c.save(name, "ftp", {"host": "127.0.0.1", "port": self.fp, "user": "bob",
                                  "pass": "p w1ü", "explicit_tls": "true",
                                  "no_check_certificate": "true", **more})

    def test_tls(self):
        self.server(); self.add(); self.everything("My FTP")

    def test_plain(self):
        self.server(); self.add(explicit_tls="false"); self.everything("My FTP")

    def test_errors_and_storage(self):
        self.server(); self.add(); self.add("strict", no_check_certificate="false")
        self.add("bad", **{"pass": "nope"})
        with self.assertRaisesRegex(cc.ClientError, "certificate"):
            self.c.list("strict", "")
        with self.assertRaisesRegex(cc.ClientError, "refused"):
            self.c.list("bad", "")
        with self.assertRaisesRegex(cc.ClientError, "not found"):
            self.c.list("My FTP", "nothing")
        self.c.save("bad", "ftp", {"pass": "p w1ü"}, existing=True)
        self.c.list("bad", "")
        with open(self.c.rc.config, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("RCLONE_ENCRYPT", text)
        self.assertNotIn("127.0.0.1", text)
        self.c.rc.stop()
        again = cc.Client(EXE, os.path.join(self.tmp.name, "data"))
        self.addCleanup(again.rc.stop)
        self.assertEqual([n for n, _ in again.connections()], ["bad", "My FTP", "strict"])
        again.remove("bad")
        self.assertEqual(len(again.connections()), 2)

    def test_encryption_is_required(self):
        self.server()
        open(self.c.rc.config, "w").close()  # as left by an interrupted first start
        self.add()
        with open(self.c.rc.config, encoding="utf-8") as f:
            self.assertIn("RCLONE_ENCRYPT", f.read())

    def test_failed_edit_keeps_old(self):
        self.server(); self.add("g")
        self.c.rc.call("config/create", name="gd", type="drive", opt={"nonInteractive": True, "obscure": True},
                       parameters={"client_id": "old", "client_secret": "s", "token": "{}"})
        with self.assertRaises(cc.Cancelled):
            self.c.save("gd", "drive", {"client_id": "new"}, True, cancelled=lambda: True)
        got = self.c.get("gd")
        self.assertEqual((got["client_id"], got["client_secret"], got["token"]), ("old", "s", "{}"))

    def test_rename_connection(self):
        self.server(); self.add("old name")
        before = self.c.get("old name"); self.add("other")
        with self.assertRaisesRegex(cc.ClientError, "already"):
            self.c.rename_connection("old name", "Other")
        self.c.rename_connection("old name", "Dad's PC".replace("'", ""))
        self.c.rename_connection("Dads PC", "dads pc")  # only upper and lower case
        self.assertEqual([n for n, _ in self.c.connections()], ["dads pc", "other"])
        self.assertEqual(self.c.get("dads pc"), before)
        self.c.list("dads pc", "")  # the password still works
        self.c.rc.call("config/create", name="cloud", type="dropbox", parameters={"token": '{"a":"b"}'},
                       opt={"nonInteractive": True, "noObscure": True})
        before = self.c.get("cloud")
        self.c.rename_connection("cloud", "My cloud")
        self.assertEqual(self.c.get("My cloud"), before)

    def test_cancel(self):
        self.server(); self.add()
        with open(self.path("big"), "wb") as f:
            f.truncate(3_000_000_000)
        end = time.time() + 1
        with self.assertRaises(cc.Cancelled):
            self.c.transfer("My FTP", [(self.path("big"), "big", False)], True,
                            cancelled=lambda: time.time() > end)
        self.assertNotIn("big", [i["Name"] for i in self.c.list("My FTP", "")])


class SftpClient(Base):
    def test_all(self):
        self.server()
        with self.assertRaises(cc.UnknownHost) as got:
            self.c.check_host("127.0.0.1", self.sp)
        self.assertEqual(got.exception.fingerprint, self.m.fingerprint())
        self.c.trust(got.exception)
        self.c.check_host("127.0.0.1", self.sp)
        self.c.save("S-1", "sftp", {"host": "127.0.0.1", "port": self.sp, "user": "bob",
                                    "pass": "p w1ü", "known_hosts_file": self.c.rc.known_hosts,
                                    "shell_type": "none", "disable_hashcheck": "true"})
        self.everything("S-1")
        # a different server identity must be refused
        self.m.stop()
        for f in os.listdir(self.m.config.data_dir):
            if f.startswith("sftp_key"):
                os.remove(os.path.join(self.m.config.data_dir, f))
        self.m.start()
        with self.assertRaisesRegex(cc.ClientError, "identity has changed"):
            self.c.list("S-1", "")


class HostileServer(Base):
    def test_folder_download_stays_inside(self):
        import asyncio, threading, asyncssh
        class Files(asyncssh.SFTPServer):
            async def scandir(self, path):
                yield asyncssh.SFTPName(b"..\\..\\evil.txt", attrs=asyncssh.SFTPAttrs(
                    type=1, size=4, permissions=0o100644, mtime=1, atime=1, uid=0, gid=0))
            def stat(self, path):
                d = b"evil" not in path
                return asyncssh.SFTPAttrs(type=2 if d else 1, size=4, mtime=1, atime=1, uid=0, gid=0,
                                          permissions=0o40755 if d else 0o100644)
            lstat = stat
            def fstat(self, f): return self.stat(b"evil")
            def realpath(self, path): return path
            def open(self, path, flags, attrs):
                import tempfile as t
                f = t.TemporaryFile(); f.write(b"evil"); f.seek(0); return f
        class Server(asyncssh.SSHServer):
            def begin_auth(self, u): return False
        loop, port = asyncio.new_event_loop(), free_port()
        threading.Thread(target=loop.run_forever, daemon=True).start()
        async def listen():
            await asyncssh.listen("127.0.0.1", port, server_factory=Server, sftp_factory=Files,
                                  server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")])
        asyncio.run_coroutine_threadsafe(listen(), loop).result(10)
        self.c.save("evil", "sftp", {"host": "127.0.0.1", "port": port, "user": "u", "pass": "x",
                                     "shell_type": "none", "disable_hashcheck": "true"})
        self.assertEqual(self.c.list("evil", "")[0]["Name"], "..\\..\\evil.txt")
        target = self.path("a", "b", "c"); os.makedirs(target)
        try:
            self.c.transfer("evil", [(target, "", True)], False)
        except cc.ClientError as e:
            print("refused:", str(e)[:120])
        for base, _, files in os.walk(self.tmp.name):
            for f in files:
                if "evil" in f:
                    self.assertTrue(os.path.join(base, f).startswith(target), os.path.join(base, f))
        loop.call_soon_threadsafe(loop.stop)


class WebDavClient(Base):
    def test_all(self):
        port = free_port()
        p = subprocess.Popen([EXE, "serve", "webdav", self.home, "--addr", f"127.0.0.1:{port}",
                              "--user", "u", "--pass", "p", "--dir-cache-time", "0"],
                             stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait); self.addCleanup(p.kill)
        time.sleep(2)
        self.c.save("dav", "webdav", {"url": f"http://127.0.0.1:{port}", "user": "u", "pass": "p",
                                      "vendor": "other"})
        self.everything("dav")


if __name__ == "__main__":
    unittest.main()
