"""Sounds, and the Windows voice for people who want it."""

import os
import sys
import winsound

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
_voice = None


def play(name):
    """name: connected, downloaded, uploaded or failed. Never waits, never fails."""
    try:
        winsound.PlaySound(os.path.join(HERE, "sounds", name + ".wav"),
                           winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        return True
    except RuntimeError:
        return False


def speak(text):
    """Speak with the Windows voice. New words replace what is still being said."""
    global _voice
    try:
        if _voice is None:
            from win32com.client import dynamic
            _voice = dynamic.Dispatch("SAPI.SpVoice")
        _voice.Speak(text, 1 | 2 | 16)  # in the background, replace, plain text
        return True
    except Exception:  # no voice or no sound device: never disturb a transfer
        _voice = None
        return False
