"""Builds the macOS or Linux download into output. Run get_rclone.py first.

macOS: a zip with the program. Linux: a .deb package and a .tar.gz.
"""
import os, platform, re, shutil, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
work, out = os.path.join(here, "work"), os.path.join(root, "output")
shutil.rmtree(work, ignore_errors=True); os.makedirs(work); os.makedirs(out, exist_ok=True)
run = lambda *a, **k: subprocess.run(a, check=True, **k)
with open(os.path.join(root, "src", "server_core.py"), encoding="utf-8") as f:
    version = re.search(r'APP_VERSION = "(.+)"', f.read())[1]
import wx
app = wx.App()
icon = wx.Icon(os.path.join(root, "src", "app.ico"), wx.BITMAP_TYPE_ICO)
image = wx.Image(os.path.join(root, "src", "app.ico"), wx.BITMAP_TYPE_ICO, 5)
png = lambda size, path: image.Scale(size, size, wx.IMAGE_QUALITY_HIGH).SaveFile(path, wx.BITMAP_TYPE_PNG)


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.chmod(path, mode)


if sys.platform == "darwin":
    icons = os.path.join(work, "app.iconset"); os.mkdir(icons)
    for n in (16, 32, 128, 256):
        png(n, os.path.join(icons, f"icon_{n}x{n}.png")); png(n * 2, os.path.join(icons, f"icon_{n}x{n}@2x.png"))
    os.environ["AFTP_ICON"] = os.path.join(work, "app.icns")
    run("iconutil", "-c", "icns", icons, "-o", os.environ["AFTP_ICON"])
run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", os.path.join(work, "dist"),
    "--workpath", os.path.join(work, "w"), os.path.join(here, "unix.spec"))
if sys.platform == "darwin":
    bundle = os.path.join(work, "dist", "Accessible FTP Server.app")
    run("codesign", "--verify", "--deep", bundle)
    kind = "AppleSilicon" if platform.machine() == "arm64" else "Intel"
    target = os.path.join(out, f"AccessibleFTP-Mac-{kind}.zip")
    if os.path.exists(target): os.remove(target)
    run("ditto", "-c", "-k", "--keepParent", bundle, target)
else:
    program = os.path.join(work, "dist", "accessible-ftp")
    menu = lambda exe, name, extra, text: ("[Desktop Entry]\nType=Application\n"
        f"Name={name}\nComment={text}\nExec={exe}{extra}\nIcon=accessible-ftp\nTerminal=false\nCategories=Network;FileTransfer;\n")
    entries = (("accessible-ftp-server", "Accessible FTP Server", "", "FTP and SFTP server"),
               ("accessible-ftp-client", "Accessible FTP Client", " --client", "Files on FTP, SFTP and cloud storage"))
    # the package for Debian, Ubuntu and Mint
    deb = os.path.join(work, "deb")
    shutil.copytree(program, os.path.join(deb, "opt", "accessible-ftp"), symlinks=True)
    png_dir = os.path.join(deb, "usr/share/icons/hicolor/256x256/apps"); os.makedirs(png_dir)
    png(256, os.path.join(png_dir, "accessible-ftp.png"))
    for file, name, extra, text in entries:
        write(os.path.join(deb, "usr/share/applications", file + ".desktop"),
              menu("/opt/accessible-ftp/accessible-ftp", name, extra, text))
    size = sum(os.lstat(os.path.join(b, f)).st_size for b, _, fs in os.walk(deb) for f in fs) // 1024
    write(os.path.join(deb, "DEBIAN/control"), f"""Package: accessible-ftp-server
Version: {version}
Architecture: amd64
Maintainer: aaronpreston12345678 <36216585+aaronpreston12345678@users.noreply.github.com>
Installed-Size: {size}
Depends: libc6 (>= 2.35), libgtk-3-0 | libgtk-3-0t64, libnotify4, libnotify-bin, xdg-utils
Recommends: speech-dispatcher, pulseaudio-utils | pipewire-bin | alsa-utils
Section: net
Priority: optional
Homepage: https://github.com/aaronpreston12345678/accessible-ftp-server
Description: Accessible FTP and SFTP server, and file client
 Made to work with screen readers. The client also opens WebDAV, Dropbox,
 OpenDrive, OneDrive and Google Drive.
""")
    run("dpkg-deb", "--build", "--root-owner-group", deb, os.path.join(out, "AccessibleFTP-Linux.deb"))
    # the same without a package, for other systems
    png(256, os.path.join(program, "accessible-ftp.png"))
    write(os.path.join(program, "add-to-menu.sh"), """#!/bin/sh
# Adds the server and the client to your applications menu. Run it again if you move this folder.
here=$(cd "$(dirname "$0")" && pwd)
menu="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$menu"
add() {
cat > "$menu/$1.desktop" <<END
[Desktop Entry]
Type=Application
Name=$2
Exec="$here/accessible-ftp"$3
Icon=$here/accessible-ftp.png
Terminal=false
Categories=Network;FileTransfer;
END
}
add accessible-ftp-server "Accessible FTP Server" ""
add accessible-ftp-client "Accessible FTP Client" " --client"
echo "Accessible FTP Server and Accessible FTP Client are now in your applications menu."
""", 0o755)
    run("tar", "-C", os.path.dirname(program), "-czf", os.path.join(out, "AccessibleFTP-Linux.tar.gz"), "accessible-ftp")
for f in sorted(os.listdir(out)):
    print(f, round(os.path.getsize(os.path.join(out, f)) / 1e6, 1), "MB")
