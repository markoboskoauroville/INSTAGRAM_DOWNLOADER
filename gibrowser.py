"""
gibrowser.py - GI Browser: the private Firefox that Instagram Downloader keeps
for itself, so logins never depend on the person's everyday browser.

    ~/.instagram/browser/GI Browser.app     Mozilla's own Firefox (open source, MPL 2.0),
                                       downloaded from mozilla.org and left exactly
                                       as Mozilla signed it, so macOS trusts it
    ~/.instagram/browser-profile/           its own profile: the logins live here
        user.js                        the stripping: no telemetry, no studies, no
                                       Pocket, no sponsored tiles, no first-run
                                       pages, no default-browser question; the
                                       home page is the app's own page
        extensions/<id>.xpi            Export Cookies (MIT, signed by Mozilla),
                                       enabled without asking

Nothing in Mozilla's bundle is edited: an edited bundle loses its signature
and macOS then calls it damaged. Everything that makes it GI Browser lives in
the profile, which is Firefox's supported way to configure itself.

The cookie is read from the profile's cookies.sqlite (a copy of it, with its
write-ahead log, so a running browser is never disturbed). The browser is never
remote-controlled: sites flag a remote-controlled Firefox as a bot at login.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent          # the code (the extension ships here)
DATA_DIR = Path(os.environ.get("INSTAGRAM_DATA") or Path.home() / ".instagram")
BROWSER_DIR = DATA_DIR / "browser"
MAC_APP = BROWSER_DIR / "GI Browser.app"
LINUX_DIR = BROWSER_DIR / "firefox"
PROFILE = DATA_DIR / "browser-profile"
EXTENSIONS = {
    # id: file in APP_DIR/extensions
    "{36bdf805-c6f2-4f41-94d2-9b646342c1dc}": "export-cookies-0.3.2.xpi",   # Export Cookies, Rotem Dan, MIT
}
FIREFOX_URL = {
    "darwin": "https://download.mozilla.org/?product=firefox-latest-ssl&os=osx&lang=en-US",
    "linux": "https://download.mozilla.org/?product=firefox-latest-ssl&os=linux64&lang=en-US",
}

PREFS = {
    # first run and nagging
    "browser.shell.checkDefaultBrowser": False,
    "browser.startup.homepage_override.mstone": "ignore",
    "startup.homepage_welcome_url": "",
    "startup.homepage_welcome_url.additional": "",
    "browser.aboutwelcome.enabled": False,
    "trailhead.firstrun.didSeeAboutWelcome": True,
    "browser.rights.3.shown": True,
    "datareporting.policy.dataSubmissionPolicyBypassNotification": True,
    "browser.tabs.warnOnClose": False,
    "browser.warnOnQuit": False,
    "browser.sessionstore.resume_from_crash": False,
    "browser.uitour.enabled": False,
    "browser.translations.automaticallyPopup": False,
    # telemetry and studies
    "datareporting.healthreport.uploadEnabled": False,
    "datareporting.policy.dataSubmissionEnabled": False,
    "toolkit.telemetry.enabled": False,
    "toolkit.telemetry.unified": False,
    "toolkit.telemetry.archive.enabled": False,
    "toolkit.telemetry.reportingpolicy.firstRun": False,
    "app.shield.optoutstudies.enabled": False,
    "app.normandy.enabled": False,
    "browser.discovery.enabled": False,
    "browser.ping-centre.telemetry": False,
    # what a download tool does not need
    "extensions.pocket.enabled": False,
    "identity.fxaccounts.enabled": False,
    "browser.newtabpage.activity-stream.showSponsored": False,
    "browser.newtabpage.activity-stream.showSponsoredTopSites": False,
    "browser.newtabpage.activity-stream.feeds.section.topstories": False,
    "browser.urlbar.suggest.quicksuggest.sponsored": False,
    "browser.urlbar.suggest.quicksuggest.nonsponsored": False,
    "browser.ml.chat.enabled": False,
    "extensions.htmlaboutaddons.recommendations.enabled": False,
    # the bundled extension: installed from the profile, enabled without a question
    "extensions.autoDisableScopes": 0,
    "extensions.enabledScopes": 15,
    # logins must survive a restart
    "privacy.clearOnShutdown.cookies": False,
    "privacy.clearOnShutdown_v2.cookiesAndStorage": False,
    "privacy.sanitize.sanitizeOnShutdown": False,
    # the home page is the app's own page
    "browser.startup.page": 1,
}


def binary():
    env = os.environ.get("GI_FIREFOX")
    if env and os.path.isfile(env):
        return env
    if sys.platform == "darwin":
        p = MAC_APP / "Contents" / "MacOS" / "firefox"
    else:
        p = LINUX_DIR / "firefox"
    return str(p) if p.is_file() else None


def installed():
    return binary() is not None


def app_url():
    """The page, at the port the running server announced (~/.mantra/ports/instagram)."""
    try:
        import portpick
        port = portpick.registered("instagram")
    except Exception:                                    # noqa: BLE001
        port = None
    return f"http://127.0.0.1:{port}/" if port else None


def _say(msg):
    print(f"  · {msg}", flush=True)


def install(force=False, say=_say):
    """Download Mozilla's Firefox into APP_DIR/browser. Returns True when it is there."""
    if installed() and not force:
        say("GI Browser is already installed")
        return True
    BROWSER_DIR.mkdir(parents=True, exist_ok=True)
    url = FIREFOX_URL.get("darwin" if sys.platform == "darwin" else "linux")
    tmp = Path(tempfile.mkdtemp(prefix="gibrowser-"))
    try:
        if sys.platform == "darwin":
            dmg = tmp / "firefox.dmg"
            say("downloading Firefox from mozilla.org (about 140 MB)")
            subprocess.run(["curl", "-fL", "--retry", "3", "-sS", "-o", str(dmg), url], check=True)
            mnt = tmp / "mnt"
            mnt.mkdir()
            subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen",
                            "-quiet", "-mountpoint", str(mnt), str(dmg)], check=True)
            try:
                src = next(mnt.glob("*.app"))
                new = BROWSER_DIR / "GI Browser.app.new"
                shutil.rmtree(new, ignore_errors=True)
                subprocess.run(["ditto", str(src), str(new)], check=True)
            finally:
                subprocess.run(["hdiutil", "detach", "-quiet", str(mnt)], check=False)
            subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(new)], check=False)
            shutil.rmtree(MAC_APP, ignore_errors=True)
            new.rename(MAC_APP)
        else:
            tarball = tmp / "firefox.tar"
            say("downloading Firefox from mozilla.org")
            subprocess.run(["curl", "-fL", "--retry", "3", "-sS", "-o", str(tarball), url], check=True)
            shutil.rmtree(LINUX_DIR, ignore_errors=True)
            subprocess.run(["tar", "-xf", str(tarball), "-C", str(BROWSER_DIR)], check=True)
    except (subprocess.CalledProcessError, OSError, StopIteration) as e:
        say(f"Firefox could not be installed: {e}")
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    prepare_profile()
    say(f"GI Browser installed: {version() or 'version unknown'}")
    return installed()


def version():
    b = binary()
    if not b:
        return None
    try:
        r = subprocess.run([b, "--version"], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def prepare_profile():
    """The profile's settings and extensions, written every launch (cheap, idempotent)."""
    PROFILE.mkdir(parents=True, exist_ok=True)
    os.chmod(PROFILE, 0o700)
    prefs = dict(PREFS)
    home = app_url()
    if home:
        prefs["browser.startup.homepage"] = home
    lines = ["// Written by Instagram Downloader on every start. Edits here are replaced.\n"]
    lines += [f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()]
    (PROFILE / "user.js").write_text("".join(lines), encoding="utf-8")
    ext_dir = PROFILE / "extensions"
    ext_dir.mkdir(exist_ok=True)
    for ext_id, name in EXTENSIONS.items():
        src = APP_DIR / "extensions" / name
        dst = ext_dir / f"{ext_id}.xpi"
        if src.is_file() and (not dst.is_file() or dst.stat().st_size != src.stat().st_size):
            shutil.copyfile(src, dst)


def running():
    """Is a browser on our profile running? Read from `ps`, not pgrep: `pgrep -f "--profile …"`
    reads the pattern as its own option (always "no", the macOS runner, v1), and in some
    environments pgrep matches itself (always "yes", Termux PRoot)."""
    try:
        r = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    me, needle = os.getpid(), f"--profile {PROFILE}"
    for line in r.stdout.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if needle in cmd and pid.isdigit() and int(pid) != me and not cmd.lstrip().startswith("ps "):
            return True
    return False


def open_url(url=None, headless=False):
    """Open a page in GI Browser, starting it if needed. A running GI Browser
    receives the page in a new tab (Firefox hands it over by profile)."""
    b = binary()
    if not b:
        raise RuntimeError("GI Browser is not installed (instagram update)")
    if not running():
        prepare_profile()
    cmd = [b, "--profile", str(PROFILE)]
    if headless:
        cmd.append("--headless")
    target = url or app_url()
    if target:
        cmd.append(target)
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def read_cookies(domains):
    """Cookies of these domains from GI Browser's profile, as dicts:
    host, name, value, path, expiry (seconds), secure, httponly.
    Reads a copy of the database and its write-ahead log, so the freshest
    login is seen and the running browser is never touched."""
    db = PROFILE / "cookies.sqlite"
    if not db.is_file():
        return []
    tmp = Path(tempfile.mkdtemp(prefix="gicookies-"))
    try:
        for suffix in ("", "-wal"):
            src = Path(str(db) + suffix)
            if src.is_file():
                shutil.copyfile(src, tmp / ("cookies.sqlite" + suffix))
        con = sqlite3.connect(str(tmp / "cookies.sqlite"))
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(moz_cookies)")}
            where = "WHERE originAttributes = ''" if "originAttributes" in cols else ""
            rows = con.execute(
                "SELECT host, name, value, path, expiry, isSecure, isHttpOnly "
                f"FROM moz_cookies {where}").fetchall()
        finally:
            con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = []
    for host, name, value, path, expiry, secure, httponly in rows:
        h = (host or "").lstrip(".").lower()
        if not any(h == d or h.endswith("." + d) for d in domains):
            continue
        exp = int(expiry or 0)
        if exp > 10 ** 11:                      # newer Firefox keeps milliseconds
            exp //= 1000
        out.append({"host": host, "name": name, "value": value, "path": path or "/",
                    "expiry": exp, "secure": bool(secure), "httponly": bool(httponly)})
    return out


def extension_state():
    """{id: active?} from the profile's extensions.json (after a first start)."""
    try:
        data = json.loads((PROFILE / "extensions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {a.get("id"): bool(a.get("active")) for a in data.get("addons", [])
            if a.get("id") in EXTENSIONS}


if __name__ == "__main__":
    # python3 gibrowser.py install | version | open [url] | cookies domain...
    cmd = sys.argv[1] if len(sys.argv) > 1 else "version"
    if cmd == "install":
        sys.exit(0 if install(force="--force" in sys.argv) else 1)
    if cmd == "version":
        print(version() or "not installed")
    elif cmd == "open":
        open_url(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "cookies":
        for ck in read_cookies(tuple(sys.argv[2:]) or ("instagram.com",)):
            print(ck["host"], ck["name"], "expires", ck["expiry"])   # never the value
    elif cmd == "extensions":
        print(json.dumps(extension_state()))
