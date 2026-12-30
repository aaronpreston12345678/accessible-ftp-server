"""Looks for a newer version among the releases on GitHub.

It only tells the user. Nothing is downloaded or installed by itself.
"""

import json
import re
import urllib.error
import urllib.request

import server_core as core

REPO = "aaronpreston12345678/accessible-ftp-server"  # on GitHub. Empty: no updates.
API = "https://api.github.com/repos/{}/releases/latest"
PAGE = "https://github.com/{}/releases"


class UpdateError(Exception):
    """A message that can be shown to the user."""


def numbers(version):
    """"v1.10.2" becomes (1, 10, 2), so that 1.10 is newer than 1.9."""
    found = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip(), re.IGNORECASE)
    parts = [int(n) for n in found[1].split(".")] if found else []
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def newer():
    """(version, what is new) of a newer release, or None."""
    if not REPO:
        raise UpdateError("The place for updates has not been set up yet.")
    # Nothing about the user or the computer is sent.
    request = urllib.request.Request(API.format(REPO), headers={
        "User-Agent": "AccessibleFTPServer", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            data = json.loads(reply.read(1_000_000))
        version = data["tag_name"]
        notes = data.get("body") or "No description."
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None  # no release has been published
        raise UpdateError(f"The update page answered with error {e.code}. Try again later.") from e
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise UpdateError("Could not check for updates. Check your internet connection.") from e
    if numbers(version) <= numbers(core.APP_VERSION):
        return None
    return version.strip().lstrip("vV"), notes.replace("\r\n", "\n")[:20000]


def page():
    return PAGE.format(REPO)
