"""
selfupdate.py  --  installed version against GitHub's, and an update in place on a yes.

From MAHA_TRANSCRIBE_TERMUX_TERMINAL/selfupdate.py (the source; identical in GoogleVoices). The
same two calls serve all three doors to an update:

    the console's U key      check, print  v1 installed -> v2 available, wait for y, pull, restart
    the page's UPDATE button  POST /api/check-update, then POST /api/update, then the page reloads
    the launcher             `<command> update` (run.sh), for a terminal with no server running

Both numbers come from version.py (the local file, and origin/main's read with `git show`), never
from a changelog or a commit count. `git pull --ff-only` either lands whole or does not move.
The person's data lives OUTSIDE this folder (app.DATA_DIR), so a pull can never touch it
(updatable.md §6: "settings live outside the repository so a pull never overwrites them").
"""

import os
import re
import subprocess
import sys

import version as local_version

HERE = os.path.dirname(os.path.abspath(__file__))
REMOTE = "origin"
BRANCH = "main"
GIT_TIMEOUT = 20
PIP_TIMEOUT = 300
_VERSION_RE = re.compile(r"APP_VERSION\s*=\s*(\d+)")


class UpdateError(Exception):
    """Raised with a sentence safe to show the person as it is."""


def is_git_checkout():
    return os.path.isdir(os.path.join(HERE, ".git"))


def _run(args, timeout):
    try:
        return subprocess.run(args, cwd=HERE, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise UpdateError(f"{' '.join(args[:2])} did not answer in {timeout}s; "
                          f"check the network and try again. Nothing was changed.")
    except FileNotFoundError:
        raise UpdateError(f"'{args[0]}' is not installed. Nothing was changed.")


def check_remote():
    """Fetch, read origin/main's version.py without touching the working tree.
    Returns {installed, latest, up_to_date, behind}."""
    if not is_git_checkout():
        raise UpdateError(f"{HERE} is not a git checkout, so it cannot update itself. "
                          f"Run the installer again.")
    fetch = _run(["git", "fetch", "--quiet", REMOTE, BRANCH], GIT_TIMEOUT)
    if fetch.returncode != 0:
        last = (fetch.stderr or "unknown git error").strip().splitlines() or ["unknown git error"]
        raise UpdateError("could not reach GitHub: " + last[-1])
    show = _run(["git", "show", f"{REMOTE}/{BRANCH}:version.py"], GIT_TIMEOUT)
    m = _VERSION_RE.search(show.stdout or "") if show.returncode == 0 else None
    if not m:
        raise UpdateError(f"could not read APP_VERSION from {REMOTE}/{BRANCH}:version.py")
    latest = int(m.group(1))
    behind = _run(["git", "rev-list", "--count", f"HEAD..{REMOTE}/{BRANCH}"], GIT_TIMEOUT)
    out = (behind.stdout or "").strip()
    behind_n = int(out) if behind.returncode == 0 and out.isdigit() else None
    installed = local_version.APP_VERSION
    return {
        "installed": installed,
        "latest": latest,
        "up_to_date": latest <= installed and (behind_n == 0 if behind_n is not None else True),
        "behind": behind_n,
    }


def perform_update():
    """Pull, refresh dependencies. One clean line back (a multi-line git message once broke the
    console's layout). Raises UpdateError on anything that stops it short."""
    pull = _run(["git", "pull", "--ff-only", REMOTE, BRANCH], GIT_TIMEOUT)
    if pull.returncode != 0:
        last = (pull.stderr or pull.stdout or "unknown error").strip().splitlines() or ["?"]
        raise UpdateError("git pull failed, nothing was changed: " + last[-1])
    req = os.path.join(HERE, "requirements.txt")
    if os.path.exists(req):
        pip = _run([sys.executable, "-m", "pip", "install", "--quiet", "-r", req], PIP_TIMEOUT)
        if pip.returncode != 0:
            last = (pip.stderr or "unknown pip error").strip().splitlines() or ["?"]
            raise UpdateError("the code is updated but the dependencies did not install: " + last[-1])
    lines = (pull.stdout or "").strip().splitlines()
    return lines[0] if lines else "already at the latest commit"
