#!/usr/bin/env python3
"""
instagram_client.py  --  drive Instagram Downloader from any Python on this machine.
Standard library only. It talks to the running app's door (remote-door.md §2) at the port the
app announced in ~/.mantra/ports/instagram, and starts the app (without a page) if it is not
running.

    import instagram_client as ig

    ids = ig.download("https://www.instagram.com/p/XXXX/", "@someone")   # a batch, @name = stories
    ig.download(open("links.txt").read())                               # text, one link per line
    ig.stories("someone", "someone_else")
    jobs = ig.wait(ids)                     # blocks until they finish; each has state and files
    for j in jobs: print(j["state"], j["files"])
    ig.state()  ig.sessions()  ig.login("instagram")  ig.cancel(7)  ig.retry(7)  ig.actions()
    ig.call("any-action", **args)           # whatever GET /api lists

From a terminal:
    python3 instagram_client.py download LINK [LINK ...] [--wait]
    python3 instagram_client.py stories NAME [--wait]
    python3 instagram_client.py state | sessions | actions
"""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

APP_ID = "instagram"
GUARD_HEADER = "X-Instagram-Local"
PREFERRED_PORT = 9200
REGISTRY = os.path.join(os.path.expanduser("~"), ".mantra", "ports", APP_ID)
FINISHED = ("done", "failed", "cancelled")


class InstagramError(Exception):
    """The app said no; the message is its sentence."""


def _port():
    env = os.environ.get("INSTAGRAM_PORT")
    if env and env.isdigit():
        return int(env)
    try:
        with open(REGISTRY) as f:
            return int(f.read(16).strip())
    except (OSError, ValueError):
        return PREFERRED_PORT


def _request(path, body=None, timeout=15):
    url = f"http://127.0.0.1:{_port()}{path}"
    data = None
    headers = {GUARD_HEADER: "1"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (loopback only)
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except ValueError:
            raise InstagramError(f"the app answered {e.code}")


def running():
    try:
        return _request("/health", timeout=2).get("app") == APP_ID
    except (OSError, ValueError, InstagramError):
        return False


def ensure_running(seconds=20):
    """Start `instagram` in the background (no page, no console) if it is not running."""
    if running():
        return True
    cmd = shutil.which("instagram")
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run.sh")
    if not cmd and os.path.isfile(here):
        cmd = here
    if not cmd:
        raise InstagramError("Instagram Downloader is not running and the command 'instagram' is not installed")
    env = dict(os.environ, INSTAGRAM_NO_BROWSER="1")
    subprocess.Popen(["bash", cmd] if cmd.endswith(".sh") else [cmd], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, start_new_session=True)
    end = time.time() + seconds
    while time.time() < end:
        if running():
            return True
        time.sleep(0.5)
    raise InstagramError("Instagram Downloader did not start")


def call(action, **args):
    ensure_running()
    j = _request(f"/api/{action}", args)
    if not j.get("ok"):
        raise InstagramError(j.get("error") or f"{action} failed")
    return j.get("result")


def actions():
    ensure_running()
    return _request("/api")["actions"]


def state():
    ensure_running()
    return _request("/api/state")


def sessions():
    return call("sessions")


def download(*links, folder=None):
    """Queue links (and/or blocks of text with one link per line). Returns the new job ids."""
    urls = []
    for item in links:
        if isinstance(item, (list, tuple)):
            urls += [str(x) for x in item]
        else:
            urls += [p for p in str(item).replace(",", " ").split() if p.strip()]
    r = call("download", urls=urls, folder=folder) if folder else call("download", urls=urls)
    for bad in r.get("rejected", []):
        print(f"not queued: {bad['link']}: {bad['error']}", file=sys.stderr)
    return r["jobs"]


def stories(*users, folder=None):
    return download(*["@" + u.lstrip("@") for u in users], folder=folder)


def job(jid):
    return next((j for j in state()["jobs"] if j["id"] == jid), None)


def wait(ids=None, timeout=None, every=2.0):
    """Wait until these jobs (default: every job) have finished. Returns their dicts."""
    end = time.time() + timeout if timeout else None
    while True:
        jobs = state()["jobs"]
        mine = [j for j in jobs if ids is None or j["id"] in ids]
        if all(j["state"] in FINISHED for j in mine):
            return mine
        if end and time.time() > end:
            raise InstagramError("timed out waiting for the downloads")
        time.sleep(every)


def login(site="instagram"):
    return call("login", site=site)


def cancel(jid):
    return call("cancel", id=jid)


def retry(jid):
    return call("retry", id=jid)


def _main(argv):
    if not argv:
        print(__doc__)
        return 0
    cmd, rest = argv[0], [a for a in argv[1:] if a != "--wait"]
    try:
        if cmd in ("download", "stories"):
            ids = download(*rest) if cmd == "download" else stories(*rest)
            print("queued:", " ".join(f"#{i}" for i in ids))
            if "--wait" in argv:
                for j in wait(ids):
                    print(f"#{j['id']} {j['state']}: " + (", ".join(j["files"]) or j["message"]))
        elif cmd == "state":
            print(json.dumps(state(), indent=2))
        elif cmd == "sessions":
            print(json.dumps(sessions(), indent=2))
        elif cmd == "actions":
            for a in actions():
                print(f"{a['name']:14} {a['does']}")
        else:
            print(json.dumps(call(cmd, **dict(a.split("=", 1) for a in rest if "=" in a)), indent=2))
    except InstagramError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
