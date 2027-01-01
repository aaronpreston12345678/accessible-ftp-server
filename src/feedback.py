"""Sounds, and the computer's own voice for people who want it."""

import os
import shutil
import subprocess
import sys

from system import MAC, WINDOWS

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
_voice = None
_voice_id = ""  # the SAPI voice that _voice was made for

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


def voices():
    """The installed SAPI voices as (id, name). Empty on other systems."""
    if not WINDOWS:
        return []
    found = []
    try:
        from win32com.client import dynamic
        tokens = dynamic.Dispatch("SAPI.SpVoice").GetVoices()
        for i in range(tokens.Count):
            try:
                token = tokens.Item(i)
                found.append((token.Id, token.GetDescription()))
            except Exception:  # a voice that is only partly installed
                continue
    except Exception:  # no speech on this computer
        pass
    return found


def _sapi(voice):
    """A SAPI speaker. An empty or removed voice gives the Windows default voice."""
    from win32com.client import dynamic
    speaker = dynamic.Dispatch("SAPI.SpVoice")
    if voice:
        try:
            tokens = speaker.GetVoices()
            for i in range(tokens.Count):
                if tokens.Item(i).Id == voice:
                    speaker.Voice = tokens.Item(i)
                    break
        except Exception:  # the voice does not work: keep the default
            speaker = dynamic.Dispatch("SAPI.SpVoice")
    return speaker


def speak(text, voice=""):
    """Speak with the computer's voice. New words replace what is still being said.

    voice: an id from voices(), or empty for the default. Only used on Windows.
    """
    global _voice, _voice_id
    try:
        if WINDOWS:
            if _voice is None or _voice_id != voice:
                _voice, _voice_id = _sapi(voice), voice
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
