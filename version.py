"""
version.py  --  the single number everything else reads (versioning.md: one whole number, never a dot).

Kept in its own file so selfupdate.py, run.sh and the installer can read it without importing
the app. Bumped on EVERY change, however small. One line per version: what changed, with the date.

v1 (13.12.2026): first version. The macOS (and Termux) edition of gi: the page, the remote-door
    API, GI Browser with Export Cookies, Instagram / Facebook / YouTube, @name for stories.
v2 (13.12.2026): GI Browser's "is it running" check always said no (pgrep read the pattern as
    an option); the page now shows "GI Browser is open". A link downloaded before counted as a
    failure ("the login went bad"); files the engine skips because they exist are now a success.
"""

APP_VERSION = 2
