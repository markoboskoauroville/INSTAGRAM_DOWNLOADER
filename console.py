"""
console.py  --  the terminal side of Instagram Downloader (the house console, flask-app-standard.md).

From MAHA_TRANSCRIBE_TERMUX_TERMINAL/console.py (v6) and KEYRING_TERMUX/console.py (waitress).
PLAIN LINES, NEVER A BOX (never-back-to-zero.md §1): the bordered live dashboard of
GDRIVE_DOWNLOADER_FLASK_MACOS lost its own KEYS row on a ~40-column Termux screen (4.9.2026);
"[Q] quit" was the only key left visible. Lines that the terminal scrolls and wraps cannot lose
anything. A key press prints a NEW line; nothing is repainted.

    q   quit                 (Ctrl-C and Ctrl-D too)
    o   open the page again  (Chrome on Android, whatever the default browser is)
    u   check for an update: v1 installed -> v2 available, y to update, then restart on the same port
    r   restart
    c   clear, and print the banner and the keys again
    + the app's own keys, passed in as {key: (label, callback)}; a callback returns one line

DEGRADES HONESTLY: without a terminal (piped, launchd, a test) it prints the address and serves,
and still restarts when the page's update asks it to.
"""

import os
import shutil
import socket
import subprocess
import sys
import threading
import time

AMBER = "\033[38;5;214m"      # #F59E0B, the page's accent
SAND = "\033[38;5;223m"       # #F2DDB4, the page's ink
SLATE = "\033[38;5;245m"
RED = "\033[38;5;203m"        # real faults only (design-language.md §3)
OFF = "\033[0m"

# The block logo: the app's own word, in the ANSI Shadow figlet font, as every house console has.
LOGO = [
    "██╗ ██████╗ ",
    "██║██╔════╝ ",
    "██║██║  ███╗",
    "██║██║   ██║",
    "██║╚██████╔╝",
    "╚═╝ ╚═════╝ ",
]

# The app can open the page somewhere better than the default browser (Instagram Downloader:
# in GI Browser, where the logins are). A callable(url) -> True when it opened the page.
OPENER = None


def w(s, colour, enabled=True):
    return f"{colour}{s}{OFF}" if enabled else s


def say(line=""):
    print(line, flush=True)


# --- the page opener (termux-app.md §5) ------------------------------------------------------

CHROMES = ("com.android.chrome", "com.chrome.beta", "com.chrome.dev", "com.chrome.canary")
_HAS_PKG = {}


def has_package(pkg):
    """`pm list packages` works from Termux and from inside the PRoot. Cached for the run."""
    if pkg not in _HAS_PKG:
        try:
            r = subprocess.run(["pm", "list", "packages", pkg], capture_output=True, text=True, timeout=10)
            _HAS_PKG[pkg] = ("package:" + pkg) in r.stdout.split()
        except Exception:                                        # noqa: BLE001
            _HAS_PKG[pkg] = False
    return _HAS_PKG[pkg]


def open_page(target, env_off="APP_NO_BROWSER"):
    """Chrome by PACKAGE (never by activity), then the default browser, then open / xdg-open.
    Each call bounded by timeout(1): a Termux:API call can hang for ever. True when started."""
    if os.environ.get(env_off):
        return False                                             # the tests: no tab per run
    url = target if str(target).startswith("http") else f"http://127.0.0.1:{target}"
    if OPENER is not None:
        try:
            if OPENER(url):
                return True
        except Exception:                                        # noqa: BLE001
            pass
    chain = []
    if shutil.which("termux-open-url"):
        for pkg in CHROMES:
            if has_package(pkg):
                chain.append(["termux-open-url", url, pkg])
                break
        chain.append(["termux-open-url", url])
    for other in ("open", "xdg-open"):
        if shutil.which(other):
            chain.append([other, url])
    for cmd in chain:
        if shutil.which("timeout"):
            cmd = ["timeout", "-k", "5", "30"] + cmd
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return True
        except Exception:                                        # noqa: BLE001
            continue
    return False


def wait_port(port, seconds=10.0):
    """Connect for real before opening: a timer is a guess, and guessing low shows
    'connection refused' on the one screen that matters (termux-app.md §5)."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.15)
    return False


# --- the server -----------------------------------------------------------------------------

def quiet_flask():
    """Werkzeug's red development-server block reads as broken (design-language.md §3)."""
    import logging
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    logging.getLogger("waitress").setLevel(logging.ERROR)
    try:
        import flask.cli
        flask.cli.show_server_banner = lambda *a, **k: None
    except Exception:                                            # noqa: BLE001
        pass


def serve(app, host, port, ident):
    """Waitress (pure Python, thread-pooled, works in Termux); the dev server with one printed
    word when waitress is missing, so a broken install degrades rather than dies."""
    try:
        import waitress
        waitress.serve(app, host=host, port=port, threads=6, _quiet=True, ident=ident)
    except ImportError:
        say("  waitress is not installed (pip install waitress): the development server for now")
        app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)


# Set when the page's update has pulled a new version; the loop restarts within half a second,
# restoring the terminal first, exactly as R does.
_RESTART = threading.Event()


def request_restart():
    _RESTART.set()


def is_interactive():
    return sys.stdout.isatty() and sys.stdin.isatty()


def run(app, host, port, name, version, snapshot=None, note=None, keys=None,
        on_check_update=None, on_perform_update=None, env_off="APP_NO_BROWSER"):
    """Serve with the console. Returns "quit" or "restart".

    snapshot() -> one line for the banner (str). keys = {"x": ("label", callback)}.
    """
    keys = keys or {}
    quiet_flask()
    colour = is_interactive()
    threading.Thread(target=serve, args=(app, host, port, name), daemon=True).start()

    def banner():
        for row in LOGO:
            say(w(row, AMBER, colour))
        say()
        say("  " + w(name, SAND, colour) + "   ·   " + w(f"http://127.0.0.1:{port}", SLATE, colour))
        line = snapshot() if snapshot else ""
        say("  version " + str(version) + ("   ·   " + w(line, SLATE, colour) if line else ""))
        if note:
            say("  " + w(note, AMBER, colour))       # a moved port is said plainly (ports.md §1)
        say()

    def key_line():
        parts = [("q", "quit"), ("o", "open page")]
        if on_check_update:
            parts.append(("u", "update"))
        parts += [("r", "restart"), ("c", "clear")]
        parts += [(k, v[0]) for k, v in keys.items()]
        say("  " + "   ".join(w(k, AMBER, colour) + " " + v for k, v in parts))
        cols = shutil.get_terminal_size((40, 20)).columns
        say(w("ॐ" + "─" * max(cols - 3, 0), AMBER, colour))

    banner()
    if not is_interactive():
        say(f"{name} — http://127.0.0.1:{port}")
        try:
            while not _RESTART.wait(0.5):
                pass
        except KeyboardInterrupt:
            return "quit"
        say("  updated from the page, restarting…")
        return "restart"

    key_line()
    threading.Thread(target=lambda: wait_port(port) and open_page(port, env_off), daemon=True).start()

    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    pending = [None]               # an offered update: the NEXT key answers it, nothing else

    def check_update():
        say("  checking for an update…")
        try:
            info = on_check_update()
        except Exception as e:                                   # noqa: BLE001
            say("  " + w("could not check: " + str(e), RED, colour))
            return
        if info["up_to_date"]:
            say("  " + w(f"v{info['installed']} is already the latest version", SLATE, colour))
            return
        say("  " + w(f"v{info['installed']} installed", SAND, colour) + "   →   "
            + w(f"v{info['latest']} available", AMBER, colour))
        say("  press " + w("y", AMBER, colour) + " to update, any other key cancels")
        pending[0] = info

    def confirm(ch):
        info, pending[0] = pending[0], None
        if ch != "y":
            say("  update cancelled, nothing was changed")
            return None
        say(f"  updating v{info['installed']} → v{info['latest']}…")
        try:
            msg = on_perform_update()
        except Exception as e:                                   # noqa: BLE001
            say("  " + w("update failed: " + str(e), RED, colour))
            return None
        say("  " + w(msg, SLATE, colour))
        say("  " + w(f"updated to v{info['latest']}, restarting on the same port…", AMBER, colour))
        time.sleep(0.8)
        return "restart"

    action = "quit"
    try:
        tty.setcbreak(fd)          # the finally below restores it on every way out
        while True:
            if _RESTART.is_set():
                say("  " + w("updated from the page, restarting…", AMBER, colour))
                action = "restart"
                break
            r, _, _ = select.select([fd], [], [], 0.5)
            if not r:
                continue
            ch = os.read(fd, 1).decode(errors="ignore").lower()
            if pending[0] is not None:
                if confirm(ch):
                    action = "restart"
                    break
                continue
            if ch in ("q", "\x03", "\x04"):
                break
            if ch == "r":
                say("  restarting…")
                action = "restart"
                break
            if ch == "o":
                ok = open_page(port, env_off)
                say("  " + ("opening the browser" if ok else w("no way to open a browser from here", RED, colour)))
            elif ch == "u" and on_check_update:
                check_update()
            elif ch == "c":
                sys.stdout.write("\033[2J\033[H")
                banner()
                key_line()
            elif ch in keys:
                try:
                    say("  " + (keys[ch][1]() or ""))
                except Exception as e:                           # noqa: BLE001
                    say("  " + w(str(e), RED, colour))
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

    if action == "quit":
        say(w("  stopped. Your data is kept; type the command again to start.", SLATE, colour))
    return action
