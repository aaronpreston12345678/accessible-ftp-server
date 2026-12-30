"""Builds the portable EXE and the installer.

Usage: python build.py <work folder> <path to ISCC.exe>
Needs: wxPython pywin32 asyncssh pyftpdlib pyOpenSSL pyinstaller,
and rclone.exe (tested with 1.76.1) in src/rclone
"""
import os, shutil, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
work, iscc = os.path.abspath(sys.argv[1]), sys.argv[2]
out = os.path.join(root, "output"); os.makedirs(out, exist_ok=True); os.makedirs(work, exist_ok=True)
icon = os.path.join(work, "app.ico")
subprocess.run([sys.executable, os.path.join(here, "make_icon.py"), icon], check=True)

def build(kind, name, dist, *extra):
    log = open(os.path.join(work, kind + ".log"), "w")
    return subprocess.Popen([sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--noupx", kind,
        "--name", name, "--icon", icon, "--version-file", os.path.join(here, "version.txt"),
        "--add-data", icon + ";.",
        "--add-binary", os.path.join(root, "src", "rclone", "rclone.exe") + ";rclone",
        "--add-data", os.path.join(root, "src", "rclone", "LICENSE.txt") + ";rclone",
        "--add-data", os.path.join(root, "src", "sounds") + ";sounds", "--collect-submodules", "asyncssh", "--exclude-module", "numpy", "--exclude-module", "tkinter",
        "--distpath", dist, "--workpath", os.path.join(work, "w" + kind), "--specpath", os.path.join(work, "s" + kind),
        *extra, os.path.join(root, "src", "app.py")], stdout=log, stderr=log)

dist = os.path.join(work, "dist")
jobs = [build("--onedir", "AccessibleFTPServer", dist),
        build("--onefile", "AccessibleFTPServer-Portable", out, "--add-data", os.path.join(here, "portable.flag") + ";.")]
if any([j.wait() for j in jobs]):
    sys.exit("PyInstaller failed, see the logs in " + work)
subprocess.run([iscc, "/Qp", "/DSource=" + os.path.join(dist, "AccessibleFTPServer"), "/DOut=" + out,
                os.path.join(here, "installer.iss")], check=True)
for f in os.listdir(out):
    print(f, round(os.path.getsize(os.path.join(out, f)) / 1e6, 1), "MB")
