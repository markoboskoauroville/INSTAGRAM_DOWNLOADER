"""
localguard.py  --  no password, and still not open to a web page in another tab.

From GDRIVE_DOWNLOADER_FLASK_MACOS/localguard.py (v13, where it replaced the password) by way of
MAHA_TRANSCRIBE_TERMUX_TERMINAL and KEYRING_TERMUX (every /api/ call guarded, GET included).

Binding to 127.0.0.1 stops the network. It does not stop a WEB PAGE: any site open in the browser
can make it send requests to http://127.0.0.1:<port>. Three checks stop that:

    1  HOST     the Host header must be a loopback name. This is what catches DNS rebinding
                (evil.com pointed at 127.0.0.1 still sends "Host: evil.com"). Never 0.0.0.0 here.
    2  ORIGIN   an Origin (or Referer) that is present must be this app at the port bound today.
    3  HEADER   every /api/ call and every change carries a custom header. A cross-site form cannot
                set one, and a cross-site fetch that tries is stopped by the CORS preflight. Its
                VALUE does not matter, only its presence.

The page sends GUARD_HEADER from the one api() helper every call goes through (termux-app.md §13:
ZET Strike V6 sent it on POST only, and every GET broke the day the guard covered GETs).
A remote-door client (Mantra Door, mantra_remote.py, curl) sends the same header.
"""

from flask import jsonify, request

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# Set by configure() from app.py.
GUARD_HEADER = "X-App-Local"
OPEN_ENDPOINTS = {"static", "index", "favicon", "favicon_ico", "health"}

# RECOMMENDATION (not yet seen in a Flask app): the Mantra Door already sends X-Mantra-Token on
# every request it passes on (remote-door.md §3), so its presence is accepted in place of the
# app's own header. Presence is what defeats a cross-site request; the door checks the value.
DOOR_HEADER = "X-Mantra-Token"


def configure(header, open_endpoints=None):
    global GUARD_HEADER, OPEN_ENDPOINTS
    GUARD_HEADER = header
    if open_endpoints:
        OPEN_ENDPOINTS = set(open_endpoints)


def _host_ok(host_header):
    if not host_header:
        return False
    host = host_header.rsplit(":", 1)[0] if host_header.count(":") == 1 else host_header
    if host.startswith("[") and "]" in host:
        host = host[:host.index("]") + 1]
    return host in LOCAL_HOSTS


def _origin_ok(origin, port):
    if not origin:
        return True                      # absent: a typed address, curl, a same-origin GET
    allowed = {f"http://{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")}
    return origin.rstrip("/") in allowed


def _refuse(msg):
    return jsonify({"ok": False, "error": msg}), 403


def check(port):
    """None to allow, or a (body, status) to refuse. Called from before_request."""
    if not _host_ok(request.headers.get("Host", "")):
        return _refuse("This app only answers to 127.0.0.1. The address used to reach it was "
                       "different, which is what a DNS-rebinding attack looks like. "
                       "Open http://127.0.0.1:%d instead." % port)

    origin = request.headers.get("Origin") or ""
    if not origin:
        ref = request.headers.get("Referer") or ""
        parts = ref.split("/")
        origin = "/".join(parts[:3]) if ref and len(parts) >= 3 else ""
    if not _origin_ok(origin, port):
        return _refuse("That request came from another web page, so it was refused. "
                       "Nothing was changed.")

    changes = request.method not in SAFE_METHODS
    is_api = (request.path or "").startswith("/api")
    if (changes or is_api) and request.endpoint not in OPEN_ENDPOINTS:
        if not (request.headers.get(GUARD_HEADER) or request.headers.get(DOOR_HEADER)):
            return _refuse("That request did not come from this app's own page. Nothing was changed.")
    return None
