#!/usr/bin/env python3
"""
instagram - Instagram Downloader for the macOS terminal and Termux (by DJ Mantra)

    instagram                          the page: paste links, watch the downloads
    instagram <url|@name> ...          download in the terminal (@name: their stories)
    instagram -f links.txt             a batch, one link per line
    instagram browser [site]           GI Browser, to log in (macOS)
    instagram cookies [site]           take a fresh login cookie now
    instagram update                   the newest version from GitHub

Engines: gallery-dl first, yt-dlp as the fallback (YouTube: yt-dlp only).

The login lives in a browser and instagram takes the cookie from it:
  macOS   GI Browser, a private Firefox that instagram installs for itself
          (with the Export Cookies extension in it). Log in there once.
  Termux  Firefox for Android, driven over adb with the Export Cookies extension,
          exactly as gi v3 did.

Cookie order: ./cookies.txt (Instagram, one you put there yourself), the browser's
live login (macOS), the last saved cookie (cookies*.txt in the app folder). When
none has a session, the login page opens and instagram waits for you.
"""

import argparse
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path.home()
APP_DIR = Path(__file__).resolve().parent          # the code: replaced by every update
sys.path.insert(0, str(APP_DIR))
from version import APP_VERSION  # noqa: E402
APP_ID = "instagram"
APP_NAME = "Instagram Downloader"
# The person's data, OUTSIDE the code folder so an update never touches it:
# cookies, GI Browser and its profile (the logins), the download history.
DATA_DIR = Path(os.environ.get("INSTAGRAM_DATA") or HOME / ".instagram")

_PLATFORM = os.environ.get("INSTAGRAM_PLATFORM", "")         # termux | desktop: tests and odd setups
ANDROID = (_PLATFORM == "termux") or (not _PLATFORM and (
    "com.termux" in os.environ.get("PREFIX", "") or Path("/system/bin/app_process").exists()))
if ANDROID:
    import giandroid as backend  # noqa: E402
else:
    import gibrowser as backend  # noqa: E402

DOWNLOADS = (HOME / "storage" / "downloads") if ANDROID else (HOME / "Downloads")
QUIET = False
EVENTS = os.environ.get("GI_EVENTS") == "1"      # set by the page's job runner
LOGIN_WAIT = 900          # seconds instagram waits for a login
AUTH_RE = re.compile(
    r"login required|log ?in|logged out|not logged|unauthori[sz]ed|sign in to confirm|"
    r"HTTP Error 40[13]|\b40[13]\b|checkpoint|challenge_required|"
    r"cookies? \w* ?(expired|invalid|no longer valid)|accounts/login|"
    r"use --cookies|cookies are no longer valid",
    re.IGNORECASE)


class Site:
    def __init__(self, key, name, domains, home, login, session, required,
                 url_re, folder, engines):
        self.key = key                  # instagram, facebook, youtube
        self.name = name
        self.domains = domains          # cookies of these domains are taken
        self.home = home
        self.login = login
        self.session = session          # any of these cookies means "logged in"
        self.required = required        # False: downloads also work without a login
        self.url_re = re.compile(url_re, re.IGNORECASE)
        self.folder = folder            # under Downloads
        self.engines = engines
        self.filename = "cookies.txt" if key == "instagram" else f"cookies-{key}.txt"


INSTAGRAM = Site("instagram", "Instagram", ("instagram.com",),
                 "https://www.instagram.com/", "https://www.instagram.com/accounts/login/",
                 ("sessionid",), True,
                 r"^https?://([a-z0-9-]+\.)?instagram\.com/", "Instagram",
                 ("gallery-dl", "yt-dlp"))
FACEBOOK = Site("facebook", "Facebook", ("facebook.com",),
                "https://www.facebook.com/", "https://www.facebook.com/login/",
                ("c_user",), True,
                r"^https?://([a-z0-9-]+\.)?(facebook\.com|fb\.com|fb\.watch)/", "Facebook",
                ("gallery-dl", "yt-dlp"))
YOUTUBE = Site("youtube", "YouTube", ("youtube.com", "google.com"),
               "https://www.youtube.com/",
               "https://accounts.google.com/ServiceLogin?service=youtube"
               "&continue=https%3A%2F%2Fwww.youtube.com%2F",
               ("SAPISID", "__Secure-3PSID", "LOGIN_INFO"), False,
               r"^https?://([a-z0-9-]+\.)?(youtube\.com|youtu\.be)/", "YouTube",
               ("yt-dlp",))
SITES = (INSTAGRAM, FACEBOOK, YOUTUBE)
STORY_RE = re.compile(r"^@([A-Za-z0-9._]{1,30})$")


def site_for_url(url):
    return next((s for s in SITES if s.url_re.match(url or "")), None)


def site_by_word(word):
    w = (word or "instagram").strip().lower()
    for s in SITES:
        if w in (s.key, s.name.lower()) or s.url_re.match(w) or any(w.endswith(d) for d in s.domains):
            return s
    short = {"fb": FACEBOOK, "ig": INSTAGRAM, "insta": INSTAGRAM, "yt": YOUTUBE,
             "youtu.be": YOUTUBE, "fb.watch": FACEBOOK}
    if w in short:
        return short[w]
    raise ValueError(f"Unknown site: {word} (instagram, facebook or youtube)")


def normalize_link(text):
    """A pasted line as a download URL: '@name' is that person's stories.
    Returns (url, site) or raises ValueError with a sentence a person can read."""
    t = (text or "").strip().strip("<>\"'")
    m = STORY_RE.match(t)
    if m:
        return f"https://www.instagram.com/stories/{m.group(1)}/", INSTAGRAM
    if t and not re.match(r"^https?://", t, re.IGNORECASE) and re.match(
            r"^([a-z0-9-]+\.)?(instagram\.com|facebook\.com|fb\.watch|youtube\.com|youtu\.be)/",
            t, re.IGNORECASE):
        t = "https://" + t
    site = site_for_url(t)
    if site is None:
        raise ValueError(f"Not an Instagram, Facebook or YouTube link: {t[:120]}")
    # Instagram's query string is only tracking; Facebook's and YouTube's carry the id.
    return (t.split("?", 1)[0] if site is INSTAGRAM else t), site


def split_links(text):
    """Every link in a pasted block: one per line, or separated by spaces/commas."""
    return [p.strip() for p in re.split(r"[\s,]+", text or "") if p.strip()]


class C:
    enabled = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    RED = "\033[38;5;203m"; GRN = "\033[38;5;114m"; YLW = "\033[38;5;214m"
    BLU = "\033[38;5;245m"; CYN = "\033[38;5;214m"; MAG = "\033[38;5;223m"
    BOLD = "\033[1m"; NC = "\033[0m"


def c(code, text):
    return f"{code}{text}{C.NC}" if C.enabled else text


def event(kind, *values):
    """A line for the page's job runner: '@@gi <kind> <value>...'."""
    if EVENTS:
        print("@@gi", kind, *values, flush=True)


def info(msg):
    if not QUIET:
        print(f"{c(C.BLU, '[i]')} {msg}", flush=True)


def ok(msg):
    print(f"{c(C.GRN, '[ok]')} {msg}", flush=True)


def warn(msg):
    print(f"{c(C.YLW, '[!]')} {msg}", flush=True)


def section(title):
    print(f"\n{c(C.CYN + C.BOLD, '== ' + title + ' ==')}", flush=True)


def die(msg):
    event("error", msg)
    print(f"{c(C.RED, '[x]')} {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def human_size(n):
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}P"


def module_available(name):
    try:
        import importlib.util
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


# The engines run through this Python, never through their own launchers: a
# Python upgrade leaves a launcher pointing at an interpreter that is gone.
def engine_cmd(engine):
    module = engine.replace("-", "_")
    override = os.environ.get("GI_ENGINE_" + module.upper())      # the tests' fake engine
    if override:
        import shlex
        return shlex.split(override)
    if module_available(module):
        return [sys.executable, "-m", module]
    path = shutil.which(engine)
    return [path] if path else None


def ensure_engines(site):
    if not any(engine_cmd(e) for e in site.engines):
        die("No download engine found. Run: instagram update")


def detect_type(url):
    if "/stories/" in url:
        return "story"
    if "/reel/" in url or "/reels/" in url or "/shorts/" in url:
        return "reel"
    if "highlights" in url:
        return "highlight"
    if "list=" in url and "v=" not in url:
        return "playlist"
    if re.search(r"/tv/|/watch|fb\.watch|/videos/|youtu\.be/", url):
        return "video"
    return "post"


# ---------------------------------------------------------------- cookies

def session_expiry(path, site=INSTAGRAM):
    """Expiry of the site's session cookie in a cookie file.
    None: no session at all. 0: a session cookie with no expiry date."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    first = text.strip().splitlines()[0] if text.strip() else ""
    if "\t" not in text and not first.startswith("#"):          # a raw "a=b; c=d" string
        return 0 if any(f"{n}=" in text for n in site.session) else None
    for line in text.splitlines():
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#"):
            continue
        f = line.rstrip("\r\n").split("\t")
        if (len(f) >= 7 and any(d in f[0] for d in site.domains)
                and f[5] in site.session and f[6]):
            try:
                return int(float(f[4]))
            except ValueError:
                return 0
    return None


def cookie_alive(path, site=INSTAGRAM):
    if not path or not Path(path).is_file():
        return False
    exp = session_expiry(path, site)
    return exp is not None and (exp == 0 or exp > time.time() + 60)


def write_private(dest, text):
    """Write a file only the owner can read, atomically."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, dest)


def same_file(a, b):
    try:
        return Path(a).exists() and Path(b).exists() and os.path.samefile(a, b)
    except OSError:
        return False


def store_cookie(src, dest):
    try:
        if same_file(src, dest):
            return
        write_private(dest, Path(src).read_text(encoding="utf-8", errors="replace"))
    except OSError as e:
        warn(f"could not write {dest}: {e}")


def netscape_text(cookies):
    """A Netscape cookie file from the browser's cookies (gibrowser.read_cookies)."""
    lines = ["# Netscape HTTP Cookie File",
             "# Written by instagram from GI Browser. Private: never share or commit it.", ""]
    for ck in cookies:
        host = ck["host"]
        lines.append(("#HttpOnly_" if ck.get("httponly") else "") + "\t".join((
            host, "TRUE" if host.startswith(".") else "FALSE", ck.get("path") or "/",
            "TRUE" if ck.get("secure") else "FALSE", str(int(ck.get("expiry") or 0)),
            ck["name"], ck.get("value") or "")))
    return "\n".join(lines) + "\n"


def session_value(cookies, site):
    """The value of the live session cookie in a list of browser cookies, or None."""
    now = time.time()
    for ck in cookies:
        if (ck["name"] in site.session and ck.get("value")
                and any(ck["host"].lstrip(".").endswith(d) for d in site.domains)
                and (not ck.get("expiry") or ck["expiry"] > now + 60)):
            return ck["value"]
    return None


def file_session_value(path, site):
    try:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            f = line.replace("#HttpOnly_", "").split("\t")
            if len(f) >= 7 and f[5] in site.session:
                return f[6]
    except OSError:
        pass
    return None


def browser_cookies(site):
    try:
        return backend.read_cookies(site.domains)
    except Exception as e:                     # a locked or missing database is not fatal
        info(f"the browser's cookies could not be read ({e})")
        return []


def save_browser_cookie(site, found):
    kept = DATA_DIR / site.filename
    write_private(kept, netscape_text(found))
    ok(f"{site.name} cookie taken from GI Browser ({len(found)} cookies), private: {kept}")
    event("session", site.key, "1")
    return kept


def logged_in(site):
    """Is there a live login for this site, in the browser or a saved cookie?"""
    if session_value(browser_cookies(site), site):
        return True
    if cookie_alive(DATA_DIR / site.filename, site):
        return True
    return site is INSTAGRAM and cookie_alive(Path.cwd() / "cookies.txt", site)


def get_cookie(site, force=False, refused=None):
    """Path of a cookie file with a live session, or None when the site works
    without one. force: skip the saved files. refused: a session value the site
    has just turned down, so a different one is awaited."""
    kept = DATA_DIR / site.filename
    here = Path.cwd() / "cookies.txt"
    if not force and site is INSTAGRAM and cookie_alive(here, site):
        if not same_file(here, kept) and (
                not cookie_alive(kept, site) or here.stat().st_mtime > kept.stat().st_mtime):
            store_cookie(here, kept)
            info("cookies.txt from this folder copied to the data folder")
        return here
    found = browser_cookies(site)
    value = session_value(found, site)
    if value and value != refused:
        return save_browser_cookie(site, found)
    if not force and cookie_alive(kept, site):
        info(f"Using the saved cookie ({kept})")
        return kept
    if not force and not site.required:
        info(f"Not logged into {site.name}; downloading without a login")
        return None
    return wait_for_login(site, refused)


def new_exports(since):
    """Cookie files the Export Cookies extension saved in Downloads since then."""
    found = []
    for d in {DOWNLOADS, HOME / "Downloads"}:
        try:
            found += [p for p in d.glob("cookies*.txt") if p.stat().st_mtime >= since]
        except OSError:
            pass
    return sorted(found, key=lambda p: p.stat().st_mtime)


def enter_pressed(seconds):
    """Wait, and say whether Enter was pressed in the terminal meanwhile."""
    if not sys.stdin.isatty():
        time.sleep(seconds)
        return False
    r, _, _ = select.select([sys.stdin], [], [], seconds)
    if r:
        sys.stdin.readline()
        return True
    return False


def take_export(p, site):
    kept = DATA_DIR / site.filename
    store_cookie(p, kept)
    try:
        if not same_file(p, kept):
            Path(p).unlink()
    except OSError:
        pass
    ok(f"Exported cookie taken from {Path(p).name}, saved privately: {kept}")
    event("session", site.key, "1")
    return kept


def wait_for_login(site, refused=None):
    if ANDROID:
        section(f"Getting a fresh {site.name} cookie from Firefox")
        event("login", site.key)
        got = backend.fetch_cookie(
            site, lambda p: cookie_alive(p, site) and file_session_value(p, site) != refused,
            info, warn, LOGIN_WAIT)
        if not got:
            die(f"No cookie with a {site.name} session. Nothing downloaded")
        return take_export(got, site)

    section(f"Log into {site.name} in GI Browser")
    if not backend.installed():
        die("GI Browser is not installed. Run: instagram update")
    t0 = time.time() - 2
    backend.open_url(site.login)
    event("login", site.key)
    warn(f"GI Browser is open on the {site.name} login. Log in there; instagram sees "
         "the login by itself and continues (it never types a password)")
    deadline = time.time() + LOGIN_WAIT
    while time.time() < deadline:
        found = browser_cookies(site)
        value = session_value(found, site)
        if value and value != refused:
            return save_browser_cookie(site, found)
        for p in new_exports(t0):                # a by-hand Export Cookies download
            if cookie_alive(p, site) and file_session_value(p, site) != refused:
                return take_export(p, site)
        enter_pressed(2)
    die(f"No {site.name} login after {LOGIN_WAIT // 60} minutes. Nothing downloaded")


def prepare_cookies(raw_path, site=INSTAGRAM):
    """A Netscape cookie file for the engines; a raw 'a=b; c=d' string is converted."""
    text = Path(raw_path).read_text(encoding="utf-8", errors="replace")
    first_line = text.splitlines()[0].strip() if text.strip() else ""

    if first_line in ("# Netscape HTTP Cookie File", "# HTTP Cookie File"):
        return Path(raw_path), False

    info("Converting raw cookie string to Netscape format")
    raw = text.replace("\n", "").replace("\r", "").strip()
    pairs = [p.strip() for p in raw.split(";") if p.strip()]

    lines = ["# Netscape HTTP Cookie File", ""]
    count = 0
    for pair in pairs:
        if "=" not in pair:
            continue
        name, value = pair.split("=", 1)
        name = name.strip()
        if not name:
            continue
        lines.append(f".{site.domains[0]}\tTRUE\t/\tTRUE\t2147483647\t{name}\t{value}")
        count += 1

    if count == 0:
        die("0 cookies converted, check the cookies.txt format")

    fd, tmp = tempfile.mkstemp(prefix="gi_netscape_", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    ok(f"Converted {count} cookies")
    return Path(tmp), True


# ---------------------------------------------------------------- download

FIREFOX_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) "
              "Gecko/20100101 Firefox/140.0")
PROGRESS_RE = re.compile(rb"\[download\]\s+(\d{1,3}(?:\.\d)?)%")
SKIP_SUFFIX = (".json", ".part", ".ytdl", ".temp", ".tmp")


def snapshot(d):
    try:
        return {p for p in Path(d).iterdir() if p.is_file()}
    except FileNotFoundError:
        return set()


def media_only(files):
    return {f for f in files if f.suffix.lower() not in SKIP_SUFFIX
            and ".part-" not in f.name and not f.name.startswith(".")}


def tee(cmd):
    """Run an engine, show its output as it comes, and return that output."""
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL)
    except OSError:
        warn(f"{cmd[0]} could not be launched")
        return ""
    seen = bytearray()
    last = -1.0
    while True:
        chunk = p.stdout.read1(4096)
        if not chunk:
            break
        if EVENTS:
            m = None
            for m in PROGRESS_RE.finditer(chunk):
                pass
            if m and abs(float(m.group(1)) - last) >= 1:
                last = float(m.group(1))
                event("progress", m.group(1).decode())
            chunk = chunk.replace(b"\r", b"\n")
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        seen += chunk
        del seen[:-65536]
    p.wait()
    return seen.decode("utf-8", "replace")


def run_gallery_dl(cookie_path, output_dir, url):
    cmd = engine_cmd("gallery-dl") + ["-D", str(output_dir), "--no-mtime"]
    if cookie_path:
        cmd += ["--cookies", str(cookie_path)]
    return tee(cmd + [url])


def run_ytdlp(cookie_path, output_dir, url, ctype, site):
    cmd = engine_cmd("yt-dlp") + [
        "--add-header", f"User-Agent:{FIREFOX_UA}",
        "--add-header", f"Referer:{site.home}",
        "--retries", "8", "--fragment-retries", "8", "--concurrent-fragments", "4",
        "--socket-timeout", "30", "--no-warnings", "--newline", "--progress",
        "--merge-output-format", "mp4", "--no-overwrites",
    ]
    if cookie_path:
        cmd += ["--cookies", str(cookie_path)]
    if site is INSTAGRAM:
        cmd += ["--add-header", "X-IG-App-ID:936619743392459", "--restrict-filenames",
                "--output", str(Path(output_dir) / f"{ctype}_%(uploader)s_%(autonumber)02d_%(id)s.%(ext)s")]
    else:
        cmd += ["--output", str(Path(output_dir) / "%(title).150B [%(id)s].%(ext)s")]
    if site is YOUTUBE:
        cmd += ["-f", "bv*+ba/b"]
    if ctype == "story" or (site is YOUTUBE and "v=" in url) or "/shorts/" in url:
        cmd.append("--no-playlist")
    else:
        cmd.append("--yes-playlist")
    return tee(cmd + [url])


def fetch(url, site, output_dir, cookie_path):
    """One pass through the site's engines. Returns (new files, what they said)."""
    ctype = detect_type(url)
    before = snapshot(output_dir)
    said = ""
    new = set()
    tried = []
    for engine in site.engines:
        if not engine_cmd(engine):
            continue
        if tried:
            warn(f"{tried[-1]} returned nothing, trying {engine}")
        tried.append(engine)
        info(f"Fetching with {engine}")
        event("engine", engine)
        if engine == "gallery-dl":
            said += run_gallery_dl(cookie_path, output_dir, url)
        else:
            said += run_ytdlp(cookie_path, output_dir, url, ctype, site)
        new = media_only(snapshot(output_dir) - before) | already_there(said, output_dir)
        if new:
            break
    return new, said


ALREADY_RES = (re.compile(r"^# (.+)$", re.M),                                   # gallery-dl: skipped, exists
               re.compile(r"^\[download\] (.+) has already been downloaded", re.M))   # yt-dlp


def already_there(said, output_dir):
    """Files the engine skipped because an earlier download saved them: a success, not a refusal."""
    out = Path(output_dir).resolve()
    found = set()
    for rx in ALREADY_RES:
        for m in rx.finditer(said):
            f = Path(m.group(1).strip())
            try:
                if f.is_file() and f.resolve().parent == out:
                    found.add(f)
            except OSError:
                pass
    return media_only(found)


def report(output_dir, new_files, refused, site):
    for j in list(Path(output_dir).glob("*.json")):
        try:
            j.unlink()
        except OSError:
            pass
    media = sorted(f for f in new_files if f.exists())
    print()
    section("Files saved")
    if not media:
        warn("No media files were saved.")
        if refused:
            warn(f"{site.name} refused the login even with a fresh cookie.")
            warn(f"Log in again (instagram browser {site.key}) and check the account is not locked.")
        else:
            warn("Most common causes:")
            warn("  1. The post is private and your account cannot see it")
            warn("  2. Engines are stale, run: instagram update")
            warn(f"  3. The login went bad, run: instagram cookies {site.key}")
            if not shutil.which("ffmpeg"):
                warn("  4. ffmpeg is missing (videos need it)")
        return False
    for f in media:
        event("file", str(f))
        print(f"  {c(C.GRN, '>')} {f.name}  "
              f"{c(C.MAG, '(' + human_size(f.stat().st_size) + ')')}")
    ok(f"Saved {len(media)} file(s) to: {c(C.BOLD, str(output_dir))}")
    return True


def download(url, site, output_dir, force_cookie=False):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    section(f"Downloading: {site.name} {detect_type(url)}")
    info(f"URL : {url}")
    info(f"Dest: {output_dir}")
    cookie = get_cookie(site, force=force_cookie)
    fresh = force_cookie
    refused = False
    new = set()
    for attempt in (1, 2):
        event("state", "downloading")
        cookie_path, is_temp = prepare_cookies(cookie, site) if cookie else (None, False)
        try:
            new, said = fetch(url, site, output_dir, cookie_path)
        finally:
            if is_temp:
                cookie_path.unlink(missing_ok=True)
        refused = not new and bool(AUTH_RE.search(said))
        if new or not refused or attempt == 2:
            break
        if fresh and cookie:
            warn(f"{site.name} turned the fresh cookie down too")
            break
        warn(f"{site.name} wants a (new) login. Getting one, then trying again")
        cookie = get_cookie(site, force=True,
                            refused=file_session_value(cookie, site) if cookie else None)
        fresh = True
    print()
    return report(output_dir, new, refused, site)


def default_folder(site):
    return DOWNLOADS / site.folder


def banner():
    if QUIET:
        return
    print()
    print(c(C.YLW + C.BOLD, "=============================================="))
    print(c(C.YLW + C.BOLD, f"  {APP_NAME}  v{APP_VERSION}"))
    print(c(C.YLW + C.BOLD, "  Instagram, Facebook, YouTube"))
    print(c(C.YLW + C.BOLD, "=============================================="))


def read_link_file(path):
    try:
        text = Path(path).expanduser().read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        die(f"Cannot read {path}: {e}")
    return [ln.split(" #", 1)[0].strip() for ln in text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def main(argv=None):
    global QUIET
    argv = sys.argv[1:] if argv is None else list(argv)
    word = argv[0] if argv else ""

    if not argv or word in ("web", "page", "server"):
        import app
        return app.main(argv[1:] if argv else [])
    if word == "update":
        import updater
        sys.exit(updater.main(argv[1:]))
    if word == "browser":
        if ANDROID:
            die("On Termux the login happens in Firefox for Android: instagram cookies")
        if not backend.installed():
            die("GI Browser is not installed. Run: instagram update")
        try:
            target = site_by_word(argv[1]).login if len(argv) > 1 else None
        except ValueError as e:
            die(str(e))
        backend.open_url(target)
        ok("GI Browser is open")
        return
    if word == "cookies":
        argv = ["--cookies"] + argv[1:]

    parser = argparse.ArgumentParser(
        prog="instagram",
        description=f"{APP_NAME} v{APP_VERSION}: Instagram, Facebook and YouTube links",
        epilog="Without arguments: the page (paste links, watch downloads). "
               "Also: instagram browser [site], instagram cookies [site], instagram update. "
               "@name downloads that person's Instagram stories.",
    )
    parser.add_argument("url", nargs="*", help="links, or @name for stories")
    parser.add_argument("-f", "--file", help="a file of links, one per line (a batch)")
    parser.add_argument("-o", "--output", help="output folder")
    parser.add_argument("-q", "--quiet", action="store_true", help="less output")
    parser.add_argument("--cookies", nargs="?", const="", metavar="SITE",
                        help="take a fresh login cookie now: instagram (default), "
                             "facebook or youtube")
    parser.add_argument("-v", "--version", action="version",
                        version=f"{APP_NAME} v{APP_VERSION}")
    args = parser.parse_args(argv)
    QUIET = args.quiet

    # "--cookies <url>": the URL went into --cookies; a download with a fresh cookie.
    if args.cookies and (site_for_url(args.cookies) or STORY_RE.match(args.cookies)):
        args.url.insert(0, args.cookies)
        args.cookies = ""
    links = list(args.url) + (read_link_file(args.file) if args.file else [])

    if not links:
        if args.cookies is not None:
            banner()
            try:
                site = site_by_word(args.cookies or "instagram")
            except ValueError as e:
                die(str(e))
            path = get_cookie(site, force=True)
            if path:
                ok(f"{site.name} cookie ready: {path}")
        else:
            parser.print_help()
        return

    banner()
    failed = 0
    for raw in links:
        try:
            url, site = normalize_link(raw)
        except ValueError as e:
            warn(str(e))
            failed += 1
            continue
        ensure_engines(site)
        out = Path(args.output).expanduser() if args.output else default_folder(site)
        if not download(url, site, out, force_cookie=args.cookies is not None):
            failed += 1
    if failed:
        if len(links) > 1:
            warn(f"{failed} of {len(links)} links gave no files")
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
        die("Cancelled")
