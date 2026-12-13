"""A stand-in for gallery-dl in the tests: writes one file into -D's folder, prints its path,
and checks the cookie file it was given has the session the test planted."""
import os
import sys

args = sys.argv[1:]
out = args[args.index("-D") + 1] if "-D" in args else "."
cookies = args[args.index("--cookies") + 1] if "--cookies" in args else ""
url = args[-1]
if os.environ.get("FAKE_NEEDS_LOGIN") and (not cookies or "sessionid" not in open(cookies).read()):
    print("[instagram][error] HTTP Error 401: login required")
    sys.exit(1)
if "nothing" in url:
    print("[instagram][info] No results")
    sys.exit(0)
os.makedirs(out, exist_ok=True)
name = os.path.join(out, "fake_" + url.rstrip("/").rsplit("/", 1)[-1] + ".jpg")
if os.path.exists(name):                       # like gallery-dl: skip, and say so with "# path"
    print("# " + name)
    sys.exit(0)
with open(name, "wb") as f:
    f.write(b"\xff\xd8\xff" + b"0" * 100)
print(name)
