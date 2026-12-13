"""
portpick.py  --  the app never fails to start because a port is taken.

Copied from the source, MAHA_TRANSCRIBE_TERMUX_TERMINAL/portpick.py (v6, with the TIME_WAIT fix
and the live registry of 13.9.2026); only the app name and the marker are parameters here instead
of constants. A fix is made in the source and pulled into the copies (never-back-to-zero.md §4).

    IT NEVER GIVES UP. Preferred port, then the next fifteen, then whatever the operating system
    hands out. There is no path through this module that ends in "could not start" (ports.md §1).

Two places depend on the port ACTUALLY bound, never the configured one: the page opener and
localguard (it checks Origin against the port). pick() returns the number; the caller uses THAT.
"""

import atexit
import os
import socket

MAX_TRIES = 16          # preferred .. preferred+15, then the OS decides


def is_free(host, port, timeout=0.4):
    """Can we bind it? A port only in TIME_WAIT (the last copy of this app, just stopped) is FREE:
    the real server binds it with SO_REUSEADDR. Only a port that ANSWERS a connection is taken."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # NOT SO_REUSEADDR here: with it the test can succeed on a port another process serves.
        s.settimeout(timeout)
        s.bind((host, port))
        return True
    except OSError:
        pass
    finally:
        s.close()
    c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        c.settimeout(timeout)
        c.connect((host, port))
        return False
    except ConnectionRefusedError:
        return True                     # nothing listens: TIME_WAIT only
    except OSError:
        return False
    finally:
        c.close()


def whats_there(port, marker, timeout=1.0):
    """'self' if another copy of this app answers, 'something' if anything answers, else None.
    For the message only; never raises. A raw socket, so it can only ever speak HTTP to loopback."""
    try:
        port = int(port)
        if not (1 <= port <= 65535):
            return None
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(("127.0.0.1", port))
            s.sendall(b"GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            body = b""
            while len(body) < 4000:
                chunk = s.recv(2048)
                if not chunk:
                    break
                body += chunk
        finally:
            s.close()
        if not body:
            return None
        return "self" if marker and marker.encode() in body else "something"
    except Exception:                                            # noqa: BLE001
        return None


def pick(host, preferred, name="this app", marker=None, tries=MAX_TRIES):
    """Find a port. Always returns (port, note); note is None when the preferred one was free,
    otherwise a sentence for the banner: a page that quietly opens elsewhere is its own confusion."""
    preferred = int(preferred)
    if is_free(host, preferred):
        return preferred, None

    holder = whats_there(preferred, marker)
    if holder == "self":
        why = f"port {preferred} is already used by another copy of {name}"
    elif holder == "something":
        why = f"port {preferred} is used by another program"
    else:
        why = f"port {preferred} could not be opened"

    for offset in range(1, tries):
        candidate = preferred + offset
        if candidate > 65535:
            break
        if is_free(host, candidate):
            return candidate, f"{why}, so this one is on {candidate} instead."

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, 0))
        chosen = s.getsockname()[1]
    except OSError:
        return preferred, f"{why}, and no other port could be opened on {host}. Check that address."
    finally:
        s.close()
    return chosen, (f"{why}, and {preferred}-{preferred + tries - 1} were all taken, "
                    f"so this one is on {chosen} instead.")


# --- the live registry (ports.md §3): ~/.mantra/ports/<command> = the port bound today ----------

REGISTRY = os.path.join(os.path.expanduser("~"), ".mantra", "ports")


def _entry(command):
    command = str(command or "").strip()
    if not command or "/" in command or command in (".", ".."):
        return None
    return os.path.join(REGISTRY, command)


def announce(command, port):
    """Write the line beside its name and rename it over (a reader never sees half a number);
    remove it at exit. Never raises: a registry is not worth failing a start over."""
    path = _entry(command)
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if path is None or not (1 <= port <= 65535):
        return None
    try:
        os.makedirs(REGISTRY, mode=0o700, exist_ok=True)
        tmp = path + ".new"
        with open(tmp, "w") as f:
            f.write("%d\n" % port)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        return None
    atexit.register(forget, command, port)
    return path


def forget(command, port=None):
    """Remove the line, but only if it still says OUR port (a second copy may own it now)."""
    path = _entry(command)
    if path is None:
        return False
    try:
        if port is not None:
            with open(path) as f:
                if f.read().strip() != str(int(port)):
                    return False
        os.remove(path)
        return True
    except (OSError, ValueError):
        return False


def registered(command):
    """The launcher's side. Whether that port ANSWERS is the caller's question."""
    path = _entry(command)
    if path is None:
        return None
    try:
        with open(path) as f:
            port = int(f.read(16).strip())
    except (OSError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def claim(app_id, command, host, preferred, name, marker=None):
    """The one call app.py makes. On a Mac with MANTRA_PORTS installed (ports.md §5) the
    registry chooses; everywhere else pick(). Either way the phone's line is written.
    The registry is a convenience, never a dependency: any failure falls back to pick()."""
    note = None
    port = None
    lib = os.path.expanduser("~/.local/lib/mantra")
    if os.path.isfile(os.path.join(lib, "ports.py")):
        try:
            import sys
            if lib not in sys.path:
                sys.path.insert(0, lib)
            import ports as _ports                               # MANTRA_PORTS
            port = int(_ports.claim(app_id, preferred))
            if port != preferred:
                note = f"port {preferred} was taken, so this one is on {port} instead."
        except Exception:                                        # noqa: BLE001
            port = None
    if port is None:
        port, note = pick(host, preferred, name=name, marker=marker)
    announce(command, port)
    return port, note
