"""
giandroid.py - the login on Termux: Firefox for Android, driven over adb.

The same flow gi v3 proved on the phone, for any site: open the site in
Firefox, answer the cookie question, wait for a login if one is needed (it never
types a password), then tap  menu > Extensions > Export cookies >
Current Site: Download  and take the file from Download. Without wireless
debugging it opens Firefox, says which taps to make, and watches Download.
"""

import re
import shutil
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DOWNLOADS = Path("/storage/emulated/0/Download")
FIREFOX = "org.mozilla.firefox"
FIREFOX_VIEW = f"{FIREFOX}/org.mozilla.fenix.IntentReceiverActivity"
TERMUX = "com.termux/.app.TermuxActivity"


def installed():
    return True


def read_cookies(domains):
    return []          # Android keeps Firefox's cookies out of reach; exports only


def open_url(url=None):
    if not url:
        return False
    for am in ("am", "/system/bin/am"):
        r = run([am, "start", "-a", "android.intent.action.VIEW", "-d", url, "-n", FIREFOX_VIEW], 15)
        if r and r.returncode == 0:
            return True
    for cmd in (["termux-open-url", url],):
        if shutil.which(cmd[0]):
            return run(cmd, 15) is not None
    return False


def run(cmd, timeout=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def adb_ready():
    r = run(["adb", "devices"], 10)
    if not r:
        return []
    return [ln.split("\t")[0] for ln in r.stdout.splitlines()[1:] if ln.endswith("\tdevice")]


def open_loopback_ports():
    def probe(p):
        s = socket.socket()
        s.settimeout(0.3)
        try:
            s.connect(("127.0.0.1", p))
            return p
        except OSError:
            return None
        finally:
            s.close()
    with ThreadPoolExecutor(200) as pool:
        return [p for p in pool.map(probe, range(30000, 50000)) if p]


def adb_device(info):
    """An adb serial for this phone, connecting over wireless debugging if needed."""
    if not shutil.which("adb"):
        return None
    devs = adb_ready()
    if not devs:
        run(["adb", "connect", "127.0.0.1:5555"], 8)
        devs = adb_ready()
    if not devs:
        info("Looking for the wireless debugging port (up to a minute)")
        for p in open_loopback_ports():
            run(["adb", "connect", f"127.0.0.1:{p}"], 8)
            devs = adb_ready()
            if devs:
                break
    if not devs:
        return None
    return "127.0.0.1:5555" if "127.0.0.1:5555" in devs else devs[0]


class Phone:
    def __init__(self, serial):
        self.serial = serial

    def sh(self, *args, timeout=20):
        r = run(["adb", "-s", self.serial, "shell", *args], timeout)
        return r.stdout if r else ""

    def firefox_in_front(self):
        return FIREFOX in self.sh("dumpsys window | grep mCurrentFocus", timeout=10)

    def nodes(self):
        self.sh("uiautomator dump /sdcard/gi_ui.xml >/dev/null 2>&1", timeout=25)
        xml = self.sh("cat /sdcard/gi_ui.xml; rm -f /sdcard/gi_ui.xml", timeout=10)
        if "<" not in xml:
            return []
        try:
            root = ET.fromstring(xml[xml.find("<"):])
        except ET.ParseError:
            return []
        found = []
        for n in root.iter("node"):
            b = [int(x) for x in re.findall(r"\d+", n.get("bounds", ""))]
            if len(b) != 4:
                continue
            found.append({
                "text": n.get("text", ""), "desc": n.get("content-desc", ""),
                "cls": n.get("class", ""), "password": n.get("password") == "true",
                "box": b, "x": (b[0] + b[2]) // 2, "y": (b[1] + b[3]) // 2,
            })
        return found

    def tap(self, node):
        self.sh("input", "tap", str(node["x"]), str(node["y"]), timeout=10)

    def open_url(self, url):
        self.sh("am", "start", "-a", "android.intent.action.VIEW",
                "-d", url, "-n", FIREFOX_VIEW, timeout=15)

    def back_to_termux(self):
        self.sh("am", "start", "-n", TERMUX, timeout=10)


def pick(nodes, text=None, desc=None, after=None):
    for i, n in enumerate(nodes):
        if after is not None and i <= after:
            continue
        if text is not None and n["text"] == text:
            return i, n
        if desc is not None and re.match(desc, n["desc"]):
            return i, n
    return None, None


def page_state(nodes):
    """'consent', 'login' or 'page' for the tab in front."""
    if any(n["text"] in ("Decline optional cookies", "Only allow essential cookies",
                         "Reject all") for n in nodes):
        return "consent"
    if any(n["password"] for n in nodes):
        return "login"
    if any(re.match(r"^(Log in|Log In|Sign in|Sign up|Continue as\b)", n["text"]) for n in nodes):
        return "login"
    return "page"


def new_exports(since):
    try:
        return sorted((p for p in DOWNLOADS.glob("cookies*.txt") if p.stat().st_mtime >= since),
                      key=lambda p: p.stat().st_mtime)
    except OSError:
        return []


def export_with_extension(phone, warn):
    """Firefox menu > Extensions > Export cookies > Current Site > Download."""
    t0 = time.time() - 2
    steps = [("the Firefox menu", r"^(More options|Menu|Main menu)$"),
             ("Extensions", r"^Extensions"),
             ("Export cookies", r"^Export cookies$")]
    for name, desc in steps:
        nodes = phone.nodes()
        if not phone.firefox_in_front():
            return None
        _, n = pick(nodes, desc=desc)
        if n is None and name == "Export cookies":
            _, n = pick(nodes, text="Export cookies")
        if n is None:
            warn(f"Could not find {name} in Firefox")
            return None
        if name == "Extensions" and "Expanded" in n["desc"]:
            continue
        phone.tap(n)
        time.sleep(2.5 if name == "Export cookies" else 1.5)

    nodes = phone.nodes()
    i, _ = pick(nodes, text="Current Site")
    _, dl = pick(nodes, text="Download", after=i) if i is not None else (None, None)
    if dl is None:
        warn("The Export cookies window did not open")
        return None
    phone.tap(dl)
    time.sleep(2)

    nodes = phone.nodes()           # Firefox asks "Download file?" unless that is off
    edit = next((n for n in nodes if n["cls"].endswith("EditText")), None)
    if edit is not None:
        btn = next((n for n in nodes if n["text"] == "Download" and n["box"][1] > edit["box"][3]), None)
        if btn is not None:
            phone.tap(btn)

    for _ in range(30):
        got = new_exports(t0)
        if got:
            time.sleep(0.5)
            return got[-1]
        time.sleep(0.5)
    warn("Firefox did not save a cookie file in Download")
    return None


def enter_pressed(seconds):
    import select
    if not sys.stdin.isatty():
        time.sleep(seconds)
        return False
    r, _, _ = select.select([sys.stdin], [], [], seconds)
    if r:
        sys.stdin.readline()
        return True
    return False


def over_adb(phone, site, alive, info, warn, wait):
    info(f"adb {phone.serial}: opening {site.name} in Firefox")
    phone.open_url(site.home)
    time.sleep(6)
    told, last_try = None, 0
    deadline = time.time() + wait
    try:
        while time.time() < deadline:
            forced = False
            if not phone.firefox_in_front():
                if told != "away":
                    info(f"Firefox is not in front. Log into {site.name} there, "
                         "or press Enter here to try the export now")
                    told = "away"
                if not enter_pressed(4):
                    continue
                forced = True
                phone.open_url(site.home)
                time.sleep(5)
            nodes = phone.nodes()
            state = page_state(nodes)
            if state == "consent" and not forced:
                _, b = next(((i, n) for i, n in enumerate(nodes) if n["text"] in (
                    "Decline optional cookies", "Only allow essential cookies", "Reject all")),
                    (None, None))
                if b:
                    info("Answering the cookie question (optional cookies off)")
                    phone.tap(b)
                    time.sleep(4)
                continue
            if state == "login" and not forced:
                if told != "login":
                    warn(f"{site.name} wants a login. Log in in Firefox; this watches "
                         "and continues by itself (or press Enter here)")
                    told = "login"
                if enter_pressed(5):
                    last_try = 0
                continue
            if not forced and time.time() - last_try < 30:
                enter_pressed(3)
                continue
            last_try = time.time()
            info("Exporting the cookie with the Export cookies extension")
            got = export_with_extension(phone, warn)
            if got and alive(got):
                return got
            if got:
                warn(f"That export has no {site.name} session yet. Log in in Firefox")
                got.unlink(missing_ok=True)
                told = "login"
            enter_pressed(3)
        warn(f"Gave up after {wait // 60} minutes")
        return None
    finally:
        phone.back_to_termux()


def by_hand(site, alive, warn, wait):
    t0 = time.time() - 2
    open_url(site.home)
    print()
    print(f"  In Firefox, on {site.home} (logged in):")
    print("  menu (three dots) > Extensions > Export cookies")
    print("  Current Site: Download, then Download again")
    print("  Watching the Download folder. Ctrl-C to stop.\n", flush=True)
    deadline = time.time() + wait
    seen = set()
    while time.time() < deadline:
        for p in new_exports(t0):
            if p in seen:
                continue
            seen.add(p)
            if alive(p):
                return p
            warn(f"{p.name} has no {site.name} session. Log in, then export again")
        time.sleep(2)
    return None


def fetch_cookie(site, alive, info, warn, wait=600):
    """An exported cookie file with a live session for this site, or None."""
    serial = adb_device(info)
    if serial:
        return over_adb(Phone(serial), site, alive, info, warn, wait)
    warn("No adb (wireless debugging is off), so this part is done by hand")
    return by_hand(site, alive, warn, wait)
