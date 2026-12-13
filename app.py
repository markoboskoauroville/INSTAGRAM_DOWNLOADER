"""
Instagram Downloader  --  the page, the door and the console.
Mantra Productions

    instagram                     the server, the page (opens in GI Browser on a Mac), the console
    instagram <link|@name> ...    downloads in the terminal instead (instagram.py)

The shape (flask-app-standard.md):
    portpick     the port is never a reason not to start; the banner says which one
    localguard   127.0.0.1 only, and a page in another tab cannot drive it
    the door     GET /health, GET /api (the declared ACTIONS), POST /api/<action>, GET /api/state
    console      q o u r c + b (GI Browser) l (log in) s (state), plain lines
    selfupdate   the U key, the page's update button and `instagram update`, one mechanism
    DATA_DIR     ~/.instagram: cookies, GI Browser and its logins, the download history,
                 OUTSIDE the code folder so an update can never touch it

Downloads run one at a time, each as `instagram.py <link>` in its own process: the page, the
terminal command and the API all download through exactly the same code. A process reports
to this server through '@@gi <kind> <value>' lines (instagram.event).
"""

import collections
import json
import os
import re
import subprocess
import sys
import threading
import time

from flask import Flask, Response, abort, jsonify, render_template, request, send_file

import console as term
import localguard
import portpick
import selfupdate
import version
import instagram as core

APP_ID = core.APP_ID                 # "instagram": the id in MANTRA_PORTS, /health and the door
APP_NAME = core.APP_NAME
COMMAND = "instagram"
APP_VERSION = version.APP_VERSION
PREFERRED_PORT = 9200                # its own number (ports.md §2), then the next fifteen
HOST = "127.0.0.1"                   # it holds login cookies: loopback only
GUARD_HEADER = "X-Instagram-Local"

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = str(core.DATA_DIR)
JOBS_FILE = os.path.join(DATA_DIR, "jobs.json")
KEEP_JOBS = 300

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
START = time.time()
LIVE_PORT = PREFERRED_PORT

localguard.configure(GUARD_HEADER)


@app.before_request
def gate():
    return localguard.check(LIVE_PORT)


@app.after_request
def headers(resp):
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if request.path == "/" or request.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# --- the jobs -------------------------------------------------------------------------------

_lock = threading.RLock()
_queue = collections.deque()
_wake = threading.Event()
JOBS = collections.OrderedDict()       # id -> Job, oldest first
_next_id = [1]

PROGRESS_RE = re.compile(r"\[download\]\s+(\d{1,3}(?:\.\d)?)%")
GALLERY_FILE_RE = re.compile(r"^(?:# )?(/.+\.\w{2,5})$")


class Job:
    FIELDS = ("id", "kind", "link", "url", "site", "folder", "state", "percent", "engine",
              "files", "message", "created", "started", "finished")

    def __init__(self, link, url, site, folder, kind="download", jid=None):
        with _lock:
            self.id = jid or _next_id[0]
            _next_id[0] = max(_next_id[0], self.id) + 1
        self.kind = kind                  # download | login
        self.link = link                  # what was pasted
        self.url = url
        self.site = site
        self.folder = folder
        self.state = "queued"             # queued | login | downloading | done | failed | cancelled
        self.percent = 0.0
        self.engine = ""
        self.files = []
        self.message = ""
        self.created = time.time()
        self.started = 0.0
        self.finished = 0.0
        self.log = collections.deque(maxlen=400)
        self.proc = None

    def active(self):
        return self.state in ("queued", "login", "downloading")

    def to_dict(self, log_lines=0):
        d = {k: getattr(self, k) for k in self.FIELDS}
        d["names"] = [os.path.basename(f) for f in self.files]
        if log_lines:
            d["log"] = list(self.log)[-log_lines:]
        return d

    @classmethod
    def from_dict(cls, d):
        j = cls(d.get("link", ""), d.get("url", ""), d.get("site", ""), d.get("folder", ""),
                d.get("kind", "download"), jid=int(d["id"]))
        for k in cls.FIELDS:
            if k in d and k != "id":
                setattr(j, k, d[k])
        if j.active():                    # it was running when the server stopped
            j.state, j.message = "cancelled", "the app was stopped before this finished; Retry starts it again"
        return j


def save_jobs():
    with _lock:
        data = [j.to_dict() for j in list(JOBS.values())[-KEEP_JOBS:]]
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
    tmp = JOBS_FILE + ".new"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, JOBS_FILE)


def load_jobs():
    try:
        with open(JOBS_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    with _lock:
        for d in data if isinstance(data, list) else []:
            try:
                j = Job.from_dict(d)
            except (KeyError, ValueError, TypeError):
                continue
            JOBS[j.id] = j


def add_job(link, folder=None, kind="download", site_key=None):
    """Queue one pasted link. Raises ValueError with a readable sentence."""
    if kind == "login":
        site = core.site_by_word(site_key)
        j = Job(site.name, site.login, site.key, "", kind="login")
    else:
        url, site = core.normalize_link(link)
        target = os.path.expanduser(folder) if folder else str(core.default_folder(site))
        j = Job(link, url, site.key, target)
    with _lock:
        JOBS[j.id] = j
        _queue.append(j.id)
    _wake.set()
    save_jobs()
    return j


def handle_line(j, line):
    """One line of a job's output: an event for the page, or a line for its log."""
    if line.startswith("@@gi "):
        parts = line[5:].split(" ", 1)
        kind, val = parts[0], (parts[1] if len(parts) > 1 else "")
        if kind == "progress":
            try:
                j.percent = float(val)
            except ValueError:
                pass
        elif kind == "state":
            j.state = "downloading"
        elif kind == "login":
            j.state = "login"
            j.message = (f"log into {val.title()} in GI Browser; this continues by itself"
                         if not core.ANDROID else f"log into {val.title()} in Firefox")
        elif kind == "session":
            j.message = ""
            _sessions_cache["at"] = 0
        elif kind == "engine":
            j.engine = val
            j.percent = 0.0
        elif kind == "file":
            if val not in j.files:
                j.files.append(val)
        elif kind == "error":
            j.message = val
        return
    j.log.append(line[:400])
    m = PROGRESS_RE.search(line)
    if m:
        try:
            j.percent = float(m.group(1))
        except ValueError:
            pass


def run_job(j):
    j.state = "downloading" if j.kind == "download" else "login"
    j.started = time.time()
    if j.kind == "login":
        cmd = [sys.executable, os.path.join(HERE, "instagram.py"), "cookies", j.site]
    else:
        cmd = [sys.executable, os.path.join(HERE, "instagram.py"), j.url, "-o", j.folder]
    env = dict(os.environ, GI_EVENTS="1", NO_COLOR="1", PYTHONUNBUFFERED="1")
    try:
        j.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, env=env, cwd=DATA_DIR,
                                  text=True, errors="replace", bufsize=1)
    except OSError as e:
        j.state, j.message, j.finished = "failed", f"could not start: {e}", time.time()
        return
    for line in j.proc.stdout:
        handle_line(j, line.rstrip("\n"))
    rc = j.proc.wait()
    j.proc = None
    j.finished = time.time()
    if j.state == "cancelled":
        return
    if j.kind == "login":
        j.state = "done" if rc == 0 else "failed"
        j.message = "logged in" if rc == 0 else (j.message or "no login")
    elif rc == 0 and j.files:
        j.state, j.percent = "done", 100.0
        j.message = f"{len(j.files)} file(s)"
    else:
        j.state = "failed"
        if not j.message:
            tail = [ln for ln in j.log if ln.startswith(("[x]", "[!]"))]
            j.message = (tail[-1][4:] if tail else "no files were saved")[:240]


def worker():
    """One download at a time: Instagram notices a burst, and the order is the person's."""
    while True:
        _wake.wait(1.0)
        _wake.clear()
        while True:
            with _lock:
                jid = _queue.popleft() if _queue else None
            if jid is None:
                break
            j = JOBS.get(jid)
            if j is None or j.state != "queued":
                continue
            try:
                run_job(j)
            except Exception as e:                               # noqa: BLE001
                j.state, j.message, j.finished = "failed", str(e), time.time()
            save_jobs()


_sessions_cache = {"at": 0.0, "value": {}}


def sessions():
    """{site: logged in?}, at most every 3 seconds (reading the browser copies a database)."""
    if time.time() - _sessions_cache["at"] > 3:
        out = {}
        for s in core.SITES:
            try:
                out[s.key] = bool(core.logged_in(s))
            except Exception:                                    # noqa: BLE001
                out[s.key] = False
        _sessions_cache.update(at=time.time(), value=out)
    return _sessions_cache["value"]


def browser_state():
    if core.ANDROID:
        return {"kind": "firefox-android", "installed": True, "running": False}
    import gibrowser
    return {"kind": "gi-browser", "installed": gibrowser.installed(), "running": gibrowser.running()}


def find_job(args):
    try:
        jid = int(args.get("id"))
    except (TypeError, ValueError):
        raise ValueError("id must be the number of a download")
    j = JOBS.get(jid)
    if j is None:
        raise ValueError(f"there is no download number {jid}")
    return j


# --- the actions: declared once, served to the page, the door and the console -----------------

def act_download(args):
    links = args.get("urls") or args.get("links") or []
    if isinstance(links, str):
        links = core.split_links(links)
    if args.get("url"):
        links = [args["url"]] + list(links)
    if args.get("text"):
        links = list(links) + core.split_links(args["text"])
    if not links:
        raise ValueError("no links: send urls (a list), url, or text with one link per line")
    if len(links) > 500:
        raise ValueError("at most 500 links at once")
    folder = args.get("folder") or None
    made, rejected = [], []
    for link in links:
        try:
            made.append(add_job(str(link), folder).id)
        except ValueError as e:
            rejected.append({"link": str(link)[:200], "error": str(e)})
    if not made and rejected:
        raise ValueError(rejected[0]["error"])
    return {"started": True, "jobs": made, "rejected": rejected}


def act_stories(args):
    users = args.get("users") or args.get("user") or ""
    if isinstance(users, str):
        users = core.split_links(users)
    links = ["@" + str(u).lstrip("@").strip() for u in users if str(u).strip()]
    if not links:
        raise ValueError("user: the Instagram name whose stories to download")
    return act_download({"urls": links, "folder": args.get("folder")})


def act_cancel(args):
    j = find_job(args)
    if not j.active():
        return {"cancelled": False, "state": j.state}
    j.state, j.message, j.finished = "cancelled", "cancelled", time.time()
    p = j.proc
    if p is not None:
        try:
            p.terminate()
        except OSError:
            pass
    save_jobs()
    return {"cancelled": True}


def act_retry(args):
    j = find_job(args)
    if j.active():
        raise ValueError("that download is still running")
    if j.kind == "login":
        return {"job": add_job("", kind="login", site_key=j.site).id}
    return {"job": add_job(j.link or j.url, j.folder).id}


def act_remove(args):
    j = find_job(args)
    if j.active():
        act_cancel(args)
    with _lock:
        JOBS.pop(j.id, None)
    save_jobs()
    return {"removed": True}


def act_clear(args):
    with _lock:
        gone = [k for k, j in JOBS.items() if not j.active()]
        for k in gone:
            JOBS.pop(k, None)
    save_jobs()
    return {"removed": len(gone)}


def act_login(args):
    site = core.site_by_word(args.get("site") or "instagram")
    if core.ANDROID:
        return {"job": add_job("", kind="login", site_key=site.key).id}
    import gibrowser
    if not gibrowser.installed():
        raise ValueError("GI Browser is not installed yet: run the installer again, or instagram update")
    gibrowser.open_url(site.login)
    _sessions_cache["at"] = 0
    return {"opened": site.login}


def act_browser(args):
    if core.ANDROID:
        raise ValueError("on Termux the logins live in Firefox for Android")
    import gibrowser
    if not gibrowser.installed():
        raise ValueError("GI Browser is not installed yet: run the installer again, or instagram update")
    gibrowser.open_url(args.get("url") or None)
    return {"opened": True}


def act_reveal(args):
    j = find_job(args)
    target = next((f for f in j.files if os.path.exists(f)), None) or j.folder
    if not target or not os.path.exists(target):
        raise ValueError("nothing on disk for that download yet")
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", target] if os.path.isfile(target) else ["open", target])
    elif core.ANDROID:
        return {"path": target}
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(target) if os.path.isfile(target) else target])
    return {"shown": target}


def act_log(args):
    j = find_job(args)
    return {"id": j.id, "log": list(j.log)}


def act_sessions(args):
    _sessions_cache["at"] = 0
    return sessions()


def act_check_update(args):
    try:
        return selfupdate.check_remote()
    except selfupdate.UpdateError as e:
        raise ValueError(str(e))


def act_update(args):
    if any(j.active() and j.state != "queued" for j in JOBS.values()):
        raise ValueError("a download is running; update when it has finished")
    try:
        msg = selfupdate.perform_update()
    except selfupdate.UpdateError as e:
        raise ValueError(str(e))
    threading.Timer(0.8, term.request_restart).start()      # after this answer reaches the page
    return {"message": msg, "restarting": True}


# name: (does, args, function). /api lists these; nothing else is callable (remote-door.md §2).
ACTIONS = {
    "download": ("queues links (a batch); @name means that person's Instagram stories; "
                 "progress in /api/state",
                 {"urls": "list of links, or text with one per line", "folder": "optional folder"},
                 act_download),
    "stories": ("queues the Instagram stories of one or more people",
                {"user": "name, or users: list", "folder": "optional folder"}, act_stories),
    "cancel": ("stops a queued or running download", {"id": "int"}, act_cancel),
    "retry": ("queues a finished, failed or cancelled download again", {"id": "int"}, act_retry),
    "remove": ("takes a download off the list (the files stay)", {"id": "int"}, act_remove),
    "clear": ("takes every finished download off the list (the files stay)", {}, act_clear),
    "login": ("opens the login of instagram, facebook or youtube in GI Browser "
              "(Termux: fetches the cookie from Firefox)", {"site": "instagram|facebook|youtube"},
              act_login),
    "browser": ("opens GI Browser, on a page if one is given (macOS)", {"url": "optional"}, act_browser),
    "reveal": ("shows a download's file in Finder", {"id": "int"}, act_reveal),
    "log": ("the whole output of one download", {"id": "int"}, act_log),
    "sessions": ("which sites are logged in", {}, act_sessions),
    "check-update": ("compares the installed version with GitHub's", {}, act_check_update),
    "update": ("pulls the newest version and restarts on the same port", {}, act_update),
}


def state(log_lines=6):
    with _lock:
        jobs = [j.to_dict(log_lines) for j in reversed(list(JOBS.values()))]
    return {"app": APP_ID, "version": APP_VERSION, "port": LIVE_PORT,
            "platform": "termux" if core.ANDROID else sys.platform,
            "jobs": jobs, "queued": sum(1 for j in jobs if j["state"] == "queued"),
            "running": next((j["id"] for j in jobs if j["state"] in ("downloading", "login")), None),
            "sessions": sessions(), "browser": browser_state(),
            "folders": {s.key: str(core.default_folder(s)) for s in core.SITES}}


# --- routes -------------------------------------------------------------------------------------

FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="14" fill="#0B0D10"/>'
           '<rect x="14" y="14" width="36" height="36" rx="11" fill="none" stroke="#F59E0B" stroke-width="5"/>'
           '<circle cx="32" cy="32" r="8" fill="none" stroke="#F59E0B" stroke-width="5"/>'
           '<circle cx="42.5" cy="21.5" r="2.6" fill="#F59E0B"/></svg>')


@app.route("/")
def index():
    return render_template("index.html", name=APP_NAME, version=APP_VERSION, guard=GUARD_HEADER)


@app.route("/favicon.svg")
def favicon():
    return Response(FAVICON, mimetype="image/svg+xml")


@app.route("/favicon.ico")
def favicon_ico():
    return Response(FAVICON, mimetype="image/svg+xml")


@app.route("/health")
def health():
    return jsonify({"ok": True, "app": APP_ID, "name": APP_NAME, "version": APP_VERSION,
                    "pid": os.getpid(), "port": LIVE_PORT, "boot": START})


@app.route("/api")
def api_index():
    return jsonify({"app": APP_ID, "name": APP_NAME, "version": APP_VERSION,
                    "actions": [{"name": n, "does": a[0], "args": a[1]} for n, a in ACTIONS.items()]})


@app.route("/api/state")
def api_state():
    return jsonify(state())


@app.route("/api/<action>", methods=["POST"])
def api_action(action):
    entry = ACTIONS.get(action)
    if entry is None:
        return jsonify({"ok": False, "error": f"there is no action called {action!r}; GET /api lists them"}), 404
    args = request.get_json(silent=True)
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return jsonify({"ok": False, "error": "the body must be a JSON object of arguments"}), 400
    try:
        return jsonify({"ok": True, "result": entry[2](args)})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/file/<int:jid>/<int:n>")
def file(jid, n):
    """A downloaded file, to look at in the page. Only files a job itself reported."""
    j = JOBS.get(jid)
    if j is None or not (0 <= n < len(j.files)) or not os.path.isfile(j.files[n]):
        abort(404)
    return send_file(j.files[n], conditional=True)


# --- the console's view and keys --------------------------------------------------------------

def console_line():
    s = sessions()
    on = [k for k, v in s.items() if v]
    return "logged in: " + (", ".join(on) if on else "nothing yet")


def console_state():
    with _lock:
        js = list(JOBS.values())
    run = next((j for j in js if j.state in ("downloading", "login")), None)
    q = sum(1 for j in js if j.state == "queued")
    done = sum(1 for j in js if j.state == "done")
    now = (f"#{run.id} {run.state} {run.percent:.0f}%  {run.url[:60]}" if run else "nothing running")
    return f"{now}   ·   {q} queued   ·   {done} done"


def console_browser():
    try:
        act_browser({})
        return "GI Browser is opening"
    except ValueError as e:
        return str(e)


def console_login():
    try:
        r = act_login({"site": "instagram"})
        return "Instagram login: " + ("in GI Browser" if "opened" in r else f"download #{r['job']}")
    except ValueError as e:
        return str(e)


def main(argv=None):
    global LIVE_PORT
    argv = list(sys.argv[1:] if argv is None else argv)
    requested = PREFERRED_PORT
    if argv:
        try:
            requested = int(argv[0])
        except ValueError:
            print(f"ignoring the port argument {argv[0]!r}, using {PREFERRED_PORT}")
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)

    # Already running? Open its page instead of starting a second copy.
    running = portpick.registered(COMMAND)
    if running and requested == PREFERRED_PORT and portpick.whats_there(running, APP_NAME) == "self":
        print(f"  {APP_NAME} is already running on http://127.0.0.1:{running}; opening its page")
        _install_opener()
        term.open_page(running, "INSTAGRAM_NO_BROWSER")
        return

    load_jobs()
    threading.Thread(target=worker, daemon=True).start()
    LIVE_PORT, port_note = portpick.claim(APP_ID, COMMAND, HOST, requested, APP_NAME, marker=APP_NAME)
    _install_opener()
    keys = {"s": ("state", console_state), "l": ("log in", console_login)}
    if not core.ANDROID:
        keys["b"] = ("GI Browser", console_browser)
    action = term.run(app, HOST, LIVE_PORT, APP_NAME, APP_VERSION, snapshot=console_line,
                      note=port_note, keys=keys,
                      on_check_update=selfupdate.check_remote,
                      on_perform_update=selfupdate.perform_update,
                      env_off="INSTAGRAM_NO_BROWSER")
    for j in list(JOBS.values()):
        if j.proc is not None:
            try:
                j.proc.terminate()
            except OSError:
                pass
    save_jobs()
    if action == "restart":
        # The listening socket would ride through execv: close everything but stdio, then take
        # the SAME port again so the open page finds its server (MAHA_TRANSCRIBE_TERMUX_TERMINAL v6).
        os.closerange(3, 65536)
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), str(LIVE_PORT)])


def _install_opener():
    """On a Mac the page opens in GI Browser, where the logins are (the default browser if
    GI Browser is not installed yet)."""
    if core.ANDROID:
        return
    import gibrowser
    if gibrowser.installed():
        term.OPENER = lambda url: gibrowser.open_url(url)


if __name__ == "__main__":
    main()
