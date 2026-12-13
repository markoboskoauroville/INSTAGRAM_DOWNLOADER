#!/usr/bin/env python3
"""
tests.py  --  the four tests (four-tests.md), each able to fail while the others pass.

    python3 tests.py

  1  the mechanism, alone   links (@name, bare domains, query strings), cookie files (Netscape and
                            raw, expiry, session values), GI Browser's cookie reader on a real
                            sqlite file (milliseconds and seconds), its profile (user.js, the
                            extension), portpick, the ACTIONS table
  2  the real thing, once   app.py as a real process: /health, /api, a batch through POST
                            /api/download downloaded by a stand-in engine, files in /api/state,
                            served by /file; the terminal command on the same stand-in
  3  the ugly cases         foreign Host, cross-origin POST, no guard header, unknown action,
                            bad links, a login the site refuses
  4  the upgrade            the download history written by one process is read by the next;
                            the installer parses (bash -n) and ends in its sentinel line
"""

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DATA = tempfile.mkdtemp(prefix="instagram-test-")
os.environ["INSTAGRAM_DATA"] = DATA
os.environ["INSTAGRAM_NO_BROWSER"] = "1"
os.environ["INSTAGRAM_PLATFORM"] = "desktop"
FAKE = f"{sys.executable} {os.path.join(HERE, 'tests', 'fake_engine.py')}"
os.environ["GI_ENGINE_GALLERY_DL"] = FAKE
os.environ["GI_ENGINE_YT_DLP"] = FAKE

import instagram as core     # noqa: E402
import gibrowser             # noqa: E402
import localguard            # noqa: E402
import portpick              # noqa: E402
import app as A              # noqa: E402

PASSED, FAILED = [], []


def test(name):
    def wrap(fn):
        try:
            fn()
            PASSED.append(name)
            print(f"  ok    {name}")
        except Exception as e:                                   # noqa: BLE001
            FAILED.append(name)
            print(f"  FAIL  {name}: {type(e).__name__}: {e}")
        return fn
    return wrap


def eq(a, b, what=""):
    if a != b:
        raise AssertionError(f"{what} {a!r} != {b!r}")


def session_file(path, value="abc123", expiry=None):
    expiry = expiry if expiry is not None else int(time.time()) + 86400 * 300
    Path(path).write_text("# Netscape HTTP Cookie File\n\n"
                          f".instagram.com\tTRUE\t/\tTRUE\t{expiry}\tsessionid\t{value}\n"
                          f".instagram.com\tTRUE\t/\tTRUE\t{expiry}\tcsrftoken\tx\n")


# ------------------------------------------------------------------ 1 · the mechanism
print("1 · the mechanism")


@test("links: @name, bare domain, query strings, rejects")
def _():
    eq(core.normalize_link("@some.one_1")[0], "https://www.instagram.com/stories/some.one_1/")
    url, site = core.normalize_link("instagram.com/p/ABC/?igsh=xyz")
    eq((url, site.key), ("https://instagram.com/p/ABC/", "instagram"))
    url, site = core.normalize_link("https://www.youtube.com/watch?v=abc&t=3")
    eq((url, site.key), ("https://www.youtube.com/watch?v=abc&t=3", "youtube"))
    eq(core.normalize_link("https://fb.watch/xyz/")[1].key, "facebook")
    eq(core.normalize_link("https://youtu.be/abc")[1].key, "youtube")
    for bad in ("https://example.com/x", "hello", "@", ""):
        try:
            core.normalize_link(bad)
            raise AssertionError(f"accepted {bad!r}")
        except ValueError:
            pass
    eq(core.split_links("a\nb, c  d"), ["a", "b", "c", "d"])
    eq(core.detect_type("https://www.instagram.com/stories/x/"), "story")
    eq(core.detect_type("https://www.instagram.com/reel/x/"), "reel")


@test("cookie files: netscape, raw, expired, values")
def _():
    d = Path(tempfile.mkdtemp())
    session_file(d / "a.txt")
    eq(core.cookie_alive(d / "a.txt"), True, "live")
    session_file(d / "b.txt", expiry=int(time.time()) - 10)
    eq(core.cookie_alive(d / "b.txt"), False, "expired")
    (d / "c.txt").write_text("sessionid=zz; csrftoken=y")
    eq(core.cookie_alive(d / "c.txt"), True, "raw")
    p, temp = core.prepare_cookies(d / "c.txt")
    eq(temp, True)
    eq(core.cookie_alive(p), True, "converted")
    p.unlink()
    eq(core.file_session_value(d / "a.txt", core.INSTAGRAM), "abc123")
    eq(core.cookie_alive(d / "a.txt", core.FACEBOOK), False, "other site")


@test("GI Browser: reads cookies.sqlite (ms and s expiry), filters domains, skips partitions")
def _():
    gibrowser.PROFILE.mkdir(parents=True, exist_ok=True)
    db = gibrowser.PROFILE / "cookies.sqlite"
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT NOT NULL DEFAULT '',"
                " name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER, lastAccessed INTEGER,"
                " creationTime INTEGER, isSecure INTEGER, isHttpOnly INTEGER)")
    later = int(time.time()) + 86400
    rows = [("", "sessionid", "S1", ".instagram.com", "/", later * 1000, 1, 1),
            ("", "csrftoken", "C", ".instagram.com", "/", later, 1, 0),
            ("^partitionKey=x", "sessionid", "P", ".instagram.com", "/", later, 1, 1),
            ("", "c_user", "1", ".facebook.com", "/", later, 1, 0)]
    con.executemany("INSERT INTO moz_cookies (originAttributes,name,value,host,path,expiry,isSecure,isHttpOnly)"
                    " VALUES (?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    got = gibrowser.read_cookies(("instagram.com",))
    eq(sorted(c["name"] for c in got), ["csrftoken", "sessionid"])
    s = next(c for c in got if c["name"] == "sessionid")
    eq(s["expiry"], later, "milliseconds normalised")
    eq(core.session_value(got, core.INSTAGRAM), "S1")
    eq(core.logged_in(core.INSTAGRAM), True)
    eq(core.logged_in(core.FACEBOOK), True)
    eq(core.logged_in(core.YOUTUBE), False)
    text = core.netscape_text(got)
    f = Path(tempfile.mkdtemp()) / "n.txt"
    f.write_text(text)
    eq(core.cookie_alive(f), True, "netscape from browser")
    eq("#HttpOnly_.instagram.com" in text, True, "httponly kept")


@test("GI Browser: the profile (user.js, the extension, the home page)")
def _():
    gibrowser.prepare_profile()
    uj = (gibrowser.PROFILE / "user.js").read_text()
    for pref in ('"extensions.autoDisableScopes", 0', '"toolkit.telemetry.enabled", false',
                 '"privacy.clearOnShutdown.cookies", false', '"browser.shell.checkDefaultBrowser", false'):
        if pref not in uj:
            raise AssertionError(f"user.js lacks {pref}")
    for ext_id, name in gibrowser.EXTENSIONS.items():
        dst = gibrowser.PROFILE / "extensions" / f"{ext_id}.xpi"
        eq(dst.read_bytes(), (Path(HERE) / "extensions" / name).read_bytes(), "xpi copied")


@test("the bundled extension is the signed file from addons.mozilla.org")
def _():
    import hashlib
    h = hashlib.sha256((Path(HERE) / "extensions" / "export-cookies-0.3.2.xpi").read_bytes()).hexdigest()
    eq(h, "8bb7d83fc0185c8e789ff1c81d8905cf0bba69294cebec861cca7b45abf1d2b7")


@test("portpick moves past a held port and says so")
def _():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    held = s.getsockname()[1]
    port, note = portpick.pick("127.0.0.1", held, name="t")
    s.close()
    if port == held or not note:
        raise AssertionError(f"stayed on {held}")


@test("every action declares what it does")
def _():
    for n, (does, args, fn) in A.ACTIONS.items():
        if not does or not callable(fn) or not isinstance(args, dict):
            raise AssertionError(n)
    for n in ("download", "stories", "cancel", "retry", "login", "sessions", "update", "check-update"):
        if n not in A.ACTIONS:
            raise AssertionError(f"missing {n}")


# ------------------------------------------------------------------ 2 · the real thing
print("2 · the real thing")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http(port, path, body=None, headers=None, guard=True):
    h = dict(headers or {})
    if guard:
        h[A.GUARD_HEADER] = "1"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=h,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def start_server(port):
    env = dict(os.environ)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "app.py"), str(port)], env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    end = time.time() + 20
    while time.time() < end:
        try:
            st, h = http(port, "/health", guard=False)
            if st == 200 and h.get("app") == "instagram":
                return p
        except OSError:
            time.sleep(0.3)
    p.kill()
    raise AssertionError("the server did not answer: " + p.stdout.read().decode(errors="replace")[-800:])


def wait_jobs(port, ids, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        st, s = http(port, "/api/state")
        mine = [j for j in s["jobs"] if j["id"] in ids]
        if mine and all(j["state"] in ("done", "failed", "cancelled") for j in mine):
            return mine
        time.sleep(0.5)
    raise AssertionError(f"jobs {ids} did not finish")


PORT = free_port()
session_file(Path(DATA) / "cookies.txt")          # a saved Instagram login
SERVER = None


@test("the server starts on the port it was given; /health and /api answer")
def _():
    global SERVER
    SERVER = start_server(PORT)
    st, h = http(PORT, "/health", guard=False)
    eq((st, h["version"]), (200, core.APP_VERSION))
    st, a = http(PORT, "/api")
    eq(st, 200)
    eq(set(a2["name"] for a2 in a["actions"]) >= {"download", "stories"}, True)
    st, page = http(PORT, "/", guard=False)
    eq(st, 200)
    if b"Instagram Downloader" not in page:
        raise AssertionError("page title")


@test("a batch: links and @name downloaded, files in the state and served")
def _():
    st, r = http(PORT, "/api/download", {"urls": ["https://www.instagram.com/p/AAA/", "@someone",
                                                  "https://example.com/no"]})
    eq(st, 200)
    eq(len(r["result"]["jobs"]), 2, "queued")
    eq(len(r["result"]["rejected"]), 1, "rejected")
    jobs = wait_jobs(PORT, r["result"]["jobs"])
    for j in jobs:
        eq(j["state"], "done", f"job {j['id']} {j.get('message')}")
        eq(len(j["files"]), 1)
        if not j["files"][0].startswith(os.path.join(os.path.expanduser("~"), "Downloads")) and \
                "Instagram" not in j["files"][0]:
            raise AssertionError(j["files"])
        st, body = http(PORT, f"/file/{j['id']}/0", guard=False)
        eq(st, 200)
    eq(any("stories/someone" in j["url"] for j in jobs), True)


@test("a download into a chosen folder, then cancel / retry / remove")
def _():
    out = tempfile.mkdtemp()
    st, r = http(PORT, "/api/download", {"url": "https://www.instagram.com/p/BBB/", "folder": out})
    jid = r["result"]["jobs"][0]
    j = wait_jobs(PORT, [jid])[0]
    eq(os.path.dirname(j["files"][0]), out)
    st, r = http(PORT, "/api/retry", {"id": jid})
    eq(st, 200)
    wait_jobs(PORT, [r["result"]["job"]])
    st, r = http(PORT, "/api/remove", {"id": jid})
    eq(r["ok"], True)


@test("the terminal command downloads with the same engine")
def _():
    out = tempfile.mkdtemp()
    r = subprocess.run([sys.executable, os.path.join(HERE, "instagram.py"),
                        "https://www.instagram.com/reel/CCC/", "-o", out],
                       capture_output=True, text=True, timeout=60, cwd=DATA)
    eq(r.returncode, 0, r.stdout[-500:] + r.stderr[-500:])
    eq(os.listdir(out), ["fake_CCC.jpg"])


@test("a link downloaded before counts as done (the engine skips it), not as a bad login")
def _():
    out = tempfile.mkdtemp()
    for _round in (1, 2):
        r = subprocess.run([sys.executable, os.path.join(HERE, "instagram.py"),
                            "https://www.instagram.com/p/AGAIN/", "-o", out],
                           capture_output=True, text=True, timeout=60, cwd=DATA)
        eq(r.returncode, 0, f"round {_round}: " + r.stdout[-300:] + r.stderr[-300:])
    eq(os.listdir(out), ["fake_AGAIN.jpg"])


@test("the Python client queues a batch and waits for it")
def _():
    os.environ["INSTAGRAM_PORT"] = str(PORT)
    import instagram_client as ig
    ids = ig.download("https://www.instagram.com/p/DDD/\nhttps://www.instagram.com/p/EEE/")
    jobs = ig.wait(ids, timeout=40)
    eq(sorted(j["state"] for j in jobs), ["done", "done"])
    eq(ig.sessions()["instagram"], True)


# ------------------------------------------------------------------ 3 · the ugly cases
print("3 · the ugly cases")


@test("a foreign Host is refused (DNS rebinding)")
def _():
    st, r = http(PORT, "/api/state", headers={"Host": "evil.example"})
    eq(st, 403)


@test("a POST from another page is refused")
def _():
    st, r = http(PORT, "/api/download", {"url": "@x"}, headers={"Origin": "https://evil.example"})
    eq(st, 403)


@test("a POST without the guard header is refused")
def _():
    st, r = http(PORT, "/api/download", {"url": "@x"}, guard=False)
    eq(st, 403)


@test("unknown action and bad arguments answer with a sentence")
def _():
    st, r = http(PORT, "/api/nope", {})
    eq((st, r["ok"]), (404, False))
    st, r = http(PORT, "/api/download", {"urls": ["not a link"]})
    eq((st, r["ok"]), (400, False))
    st, r = http(PORT, "/api/cancel", {"id": "x"})
    eq(st, 400)


@test("a link that gives nothing fails with a reason, not a hang")
def _():
    st, r = http(PORT, "/api/download", {"url": "https://www.instagram.com/p/nothing/"})
    j = wait_jobs(PORT, r["result"]["jobs"])[0]
    eq(j["state"], "failed")
    if not j["message"]:
        raise AssertionError("no reason given")


@test("a refused login with no other login: fails cleanly in the terminal")
def _():
    out = tempfile.mkdtemp()
    data2 = tempfile.mkdtemp()
    env = dict(os.environ, INSTAGRAM_DATA=data2, FAKE_NEEDS_LOGIN="1", GI_FIREFOX="/nonexistent")
    r = subprocess.run([sys.executable, os.path.join(HERE, "instagram.py"),
                        "https://www.instagram.com/p/FFF/", "-o", out],
                       capture_output=True, text=True, timeout=60, cwd=data2, env=env)
    eq(r.returncode, 1)
    if "GI Browser is not installed" not in r.stderr and "login" not in (r.stdout + r.stderr).lower():
        raise AssertionError(r.stdout[-400:] + r.stderr[-400:])


# ------------------------------------------------------------------ 4 · the upgrade
print("4 · the upgrade")


@test("the history survives a restart (the next process reads it)")
def _():
    st, s = http(PORT, "/api/state")
    before = {j["id"] for j in s["jobs"]}
    SERVER.terminate()
    SERVER.wait(10)
    port2 = free_port()
    p2 = start_server(port2)
    try:
        st, s2 = http(port2, "/api/state")
        eq({j["id"] for j in s2["jobs"]} >= before, True, "history")
    finally:
        p2.terminate()
        p2.wait(10)


@test("the installer parses and ends in its sentinel line")
def _():
    inst = os.path.join(HERE, "2sh_i_instagram_downloader.sh")
    r = subprocess.run(["bash", "-n", inst], capture_output=True, text=True)
    eq(r.returncode, 0, r.stderr)
    r = subprocess.run(["bash", "-n", os.path.join(HERE, "run.sh")], capture_output=True, text=True)
    eq(r.returncode, 0, r.stderr)
    last = Path(inst).read_text().rstrip().splitlines()[-1]
    if not last.startswith("# END OF 2sh_i_instagram_downloader.sh"):
        raise AssertionError(last)


@test("one version number, and run.sh reads it")
def _():
    r = subprocess.run(["bash", os.path.join(HERE, "run.sh"), "version"], capture_output=True, text=True)
    eq(r.stdout.strip(), str(core.APP_VERSION))


if SERVER and SERVER.poll() is None:
    SERVER.terminate()
shutil.rmtree(DATA, ignore_errors=True)
print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
sys.exit(1 if FAILED else 0)
