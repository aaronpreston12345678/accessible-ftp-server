"""What differs between Windows, macOS and Linux. No windows or speech here."""

import os
import re
import subprocess
import sys

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
NAME = "Windows" if WINDOWS else "macOS" if MAC else "Linux"
RCLONE = "rclone.exe" if WINDOWS else "rclone"
# Asks rclone's helper to repeat the password it finds in its environment.
PRINT_PASSWORD = ("cmd /c echo %RCLONE_CONFIG_PASS%" if WINDOWS else
                  "printenv RCLONE_CONFIG_PASS")
NO_WINDOW = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW

if WINDOWS:
    import win32api
    import win32con
    import win32crypt
    import win32job
elif getattr(sys, "frozen", False):
    # Our own libraries are only for us, not for the web browser and other programs.
    for _name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        if _name + "_ORIG" in os.environ:
            os.environ[_name] = os.environ.pop(_name + "_ORIG")
        else:
            os.environ.pop(_name, None)


def data_dir(app):
    """The folder for settings, if the user did not choose another one."""
    if WINDOWS:
        return os.path.join(os.environ["APPDATA"], app)
    if MAC:
        return os.path.join(os.path.expanduser("~/Library/Application Support"), app)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, app.lower().replace(" ", "-"))


def make_private(folder):
    """Keys and settings are not for other people on this computer.

    On Windows the folder already belongs to one user."""
    if not WINDOWS:
        os.chmod(folder, 0o700)


def keys(text):
    """Name the keys as they are on this computer."""
    if MAC:
        text = text.replace("Control+H", "Shift+Command+H")
        text = re.sub(r"Control\+(?!Tab|Space)", "Command+", text).replace("Alt+Tab", "Command+Tab")
    return text


# -- the password of the connections file

def protect(path, secret):
    """Save a secret so that only this user can read it."""
    if WINDOWS:
        with open(path, "wb") as f:
            f.write(win32crypt.CryptProtectData(secret.encode(), "connections",
                                                None, None, None, 0))
    else:
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        with os.fdopen(os.open(path, flags, 0o600), "wb") as f:
            f.write(secret.encode())


def unprotect(path):
    with open(path, "rb") as f:
        data = f.read()
    if WINDOWS:
        return win32crypt.CryptUnprotectData(data, None, None, None, 0)[1].decode()
    return data.decode()


# -- a helper program that must never outlive us

class Guard:
    """Ends the given process when this program ends, also after a crash."""

    def __init__(self):
        self.watcher = None
        if WINDOWS:
            self.job = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(
                self.job, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] = \
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(
                self.job, win32job.JobObjectExtendedLimitInformation, info)

    def add(self, proc):
        if WINDOWS:
            handle = win32api.OpenProcess(win32con.PROCESS_ALL_ACCESS, False, proc.pid)
            win32job.AssignProcessToJobObject(self.job, handle)
        else:
            self.stop()
            # Waits for its input to end, which happens when we are gone.
            self.watcher = subprocess.Popen(
                ["/bin/sh", "-c", 'read x; kill -9 "$1"', "sh", str(proc.pid)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)

    def stop(self):
        """Call before ending the process: its number may be used again later."""
        if self.watcher:
            self.watcher.kill()
            self.watcher.wait(5)
            self.watcher.stdin.close()
            self.watcher = None
