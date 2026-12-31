# PyInstaller recipe for macOS and Linux. Used by build_unix.py.
import os, platform, re, sys
from PyInstaller.utils.hooks import collect_submodules
root = os.path.dirname(SPECPATH)
src = os.path.join(root, "src")
version = re.search(r'APP_VERSION = "(.+)"', open(os.path.join(src, "server_core.py"), encoding="utf-8").read())[1]
mac = sys.platform == "darwin"
a = Analysis([os.path.join(src, "app.py")], pathex=[src],
             binaries=[(os.path.join(src, "rclone", "rclone"), "rclone")],
             datas=[(os.path.join(src, "app.ico"), "."), (os.path.join(src, "sounds"), "sounds"),
                    (os.path.join(src, "rclone", "LICENSE.txt"), "rclone")],
             hiddenimports=["desktop_unix", "tray_unix", *collect_submodules("asyncssh")], excludes=["numpy", "tkinter"])
if not mac:
    # GTK and everything under it must be the ones of the computer it runs on:
    # they belong together with the theme and with Orca's connection to it.
    own = re.compile(r"lib(gtk-|gdk|atk|atspi|glib|gobject|gio|gmodule|gthread|pango|cairo|harfbuzz|fontconfig|"
                     r"freetype|fribidi|graphite2|epoxy|X|x|wayland|dbus|stdc\+\+|gcc_s|EGL|GL|mount|blkid|selinux|"
                     r"pcre|systemd|udev|drm|gbm|z\.|expat|thai|datrie|pixman|cloudproviders|tracker|json-glib|"
                     r"lzma|lz4|zstd|gcrypt|gpg-error|cap\.|bsd|md\.|notify)")
    a.binaries = [b for b in a.binaries if not own.match(os.path.basename(b[0]))]
    a.datas = [d for d in a.datas if not d[0].startswith(("share/", "lib/gtk", "lib/gdk", "etc/"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="AccessibleFTP" if mac else "accessible-ftp",
          console=False, upx=False)
files = COLLECT(exe, a.binaries, a.datas, upx=False, name="accessible-ftp")
if mac:
    BUNDLE(files, name="Accessible FTP Server.app", icon=os.environ["AFTP_ICON"],
           bundle_identifier="io.github.aaronpreston12345678.accessible-ftp-server", version=version,
           info_plist={"NSHighResolutionCapable": True, # On Intel, OpenSSL comes from the computer that builds, which has macOS 15.
                       "LSMinimumSystemVersion": "15.0" if platform.machine() == "x86_64" else "11.0",
                       "NSLocalNetworkUsageDescription": "To connect to servers on your network."})
