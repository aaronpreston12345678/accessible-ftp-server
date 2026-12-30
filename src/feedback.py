"""Sounds, and the computer's own voice for people who want it."""

import os
import shutil
import subprocess
import sys

from system import MAC, WINDOWS

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
_voice = None

if WINDOWS:
    import winsound


def _run(*command, text=None):
    """Start a small program and do not wait for it."""
    proc = subprocess.Popen(command, stdin=subprocess.PIPE if text else subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if text:
        proc.stdin.write(text.encode())
        proc.stdin.close()
    return proc


def play(name):
    """name: connected, downloaded, uploaded or failed. Never waits, never fails."""
    path = os.path.join(HERE, "sounds", name + ".wav")
    try:
        if WINDOWS:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC |
                               winsound.SND_NODEFAULT)
            return True
        for player in ("afplay",) if MAC else ("pw-play", "paplay", "aplay"):
            if shutil.which(player):
                _run(player, path)
                return True
    except (RuntimeError, OSError):
        pass
    return False


def speak(text):
    """Speak with the computer's voice. New words replace what is still being said."""
    global _voice
    try:
        if WINDOWS:
            if _voice is None:
                from win32com.client import dynamic
                _voice = dynamic.Dispatch("SAPI.SpVoice")
            _voice.Speak(text, 1 | 2 | 16)  # in the background, replace, plain text
        elif MAC:
            if _voice and _voice.poll() is None:
                _voice.terminate()
            _voice = _run("say", "-f", "-", text=text)
        else:
            subprocess.run(["spd-say", "-C"], timeout=2, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _run("spd-say", "--", text)
        return True
    except Exception:  # no voice or no sound device: never disturb a transfer
        _voice = None
        return False
