#!/usr/bin/env bash
# =============================================================================
# Instagram Downloader — install, version 2          (macOS, Termux, Linux)
#
#   bash 2sh_i_instagram_downloader.sh
#   curl -fsSL https://raw.githubusercontent.com/markoboskoauroville/INSTAGRAM_DOWNLOADER/main/2sh_i_instagram_downloader.sh | bash
#
# The house installer (flask-app-standard.md, from GDRIVE_DOWNLOADER_FLASK_MACOS):
#   1 CHECKS   everything is checked before anything is touched, in plain words
#   2 ASK      single keys, y or n, read from the terminal even when piped from curl
#   3 INSTALL  the code is a git checkout (so U and `instagram update` can pull); the command
#              is written beside its name and renamed over it; on a Mac GI Browser is added
#   4 PROVE    every part loads, /health answers with this version, the data is still there
#   5 DONE     the one word to type, the keys, and "start it now?"
#
# The person's data lives in ~/.instagram (logins, GI Browser, the download history), OUTSIDE
# the app folder, so neither this installer nor an update can touch it.
# =============================================================================

VERSION=2
APP_ID="instagram"
NAME="Instagram Downloader"
CMD="instagram"
REPO="${INSTAGRAM_REPO:-https://github.com/markoboskoauroville/INSTAGRAM_DOWNLOADER.git}"
BRANCH="${INSTAGRAM_BRANCH:-main}"
DATA_DIR="${INSTAGRAM_DATA:-$HOME/.instagram}"
NEED_SPACE_MB=600
KEEP=""

# ------------------------------------------------------------- the platform --
if [ -n "${PREFIX:-}" ] && [ "${PREFIX#*com.termux}" != "$PREFIX" ]; then
  PLATFORM=termux
  APP_DIR="$HOME/INSTAGRAM_DOWNLOADER"
  BIN_DIRS="$PREFIX/bin"
elif [ "$(uname -s)" = "Darwin" ]; then
  PLATFORM=macos
  APP_DIR="$HOME/Applications/InstagramDownloader"
  BIN_DIRS="/usr/local/bin"
else
  PLATFORM=linux
  APP_DIR="$HOME/.local/share/$APP_ID"
  BIN_DIRS="$HOME/.local/bin"
fi
BIN_MAIN="${BIN_DIRS%% *}"
HAVE_BREW=no; command -v brew >/dev/null 2>&1 && HAVE_BREW=yes

# --------------------------------------------------------------- painting --
if [ -t 1 ]; then
  R=$'\033[0m'; B=$'\033[1m'; AMBER=$'\033[38;5;214m'
  GREY=$'\033[38;5;245m'; RED=$'\033[38;5;203m'; GREEN=$'\033[38;5;114m'
else
  R=; B=; AMBER=; GREY=; RED=; GREEN=
fi
say()   { printf '%s\n' "$*"; }
head_() { printf '%s%s%s\n' "$AMBER" "$*" "$R"; }
dim()   { printf '%s%s%s\n' "$GREY" "$*" "$R"; }

PASS=0; FAIL=0; WARN=0; FAILED_LINES=""
check() {   # check "what it is" 0|1 "what to do about it"
  if [ "$2" = "0" ]; then PASS=$((PASS+1)); printf '  %sok%s     %s\n' "$GREEN" "$R" "$1"
  else FAIL=$((FAIL+1)); printf '  %sMISSING%s %s\n' "$RED" "$R" "$1"
       [ -n "${3:-}" ] && FAILED_LINES="$FAILED_LINES
      $3"; fi
}
warn() { WARN=$((WARN+1)); printf '  %snote%s   %s\n' "$AMBER" "$R" "$1"; }
info() { printf '  %s·%s      %s\n' "$GREY" "$R" "$1"; }

ask() {     # ask "question" "keys" -> $REPLY_KEY. One key, from the terminal even under curl | bash.
  local q="$1" keys="$2" k
  if ! { : </dev/tty; } 2>/dev/null; then
    if [ "${INSTAGRAM_YES:-}" = 1 ] && [ "${3:-}" != never ]; then REPLY_KEY=y; else REPLY_KEY=n; fi
    say "  $q  -> $REPLY_KEY (no terminal to ask)"; return 0
  fi
  while true; do
    printf '\n%s%s%s [%s] ' "$B" "$q" "$R" "$keys"
    IFS= read -r -n 1 k </dev/tty
    printf '\n'
    k=$(printf '%s' "$k" | tr '[:upper:]' '[:lower:]')
    case "$keys" in *"$k"*) [ -n "$k" ] && { REPLY_KEY="$k"; return 0; } ;; esac
    dim "  Press one of: $keys"
  done
}

[ -t 1 ] && clear 2>/dev/null
cat <<'LOGO'

 ██╗ ██████╗
 ██║██╔════╝
 ██║██║  ███╗
 ██║██║   ██║
 ██║╚██████╔╝
 ╚═╝ ╚═════╝
LOGO
say ""
head_ "  $NAME — install — version $VERSION — $PLATFORM"
dim   "  Nothing is changed until every check below is green and you press y."
say ""

# ================================================================ 1 · CHECKS ==
head_ "  BEFORE ANYTHING — checking this machine"
say ""

# yt-dlp needs Python 3.11 or newer: the newest python on the machine is taken.
find_python() {
  local c
  for c in python3.14 python3.13 python3.12 python3.11 python3 python \
           /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 \
       && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      command -v "$c"; return 0
    fi
  done
  return 1
}
PY="$(find_python)"
if [ -z "$PY" ] && [ "$PLATFORM" = macos ] && [ "$HAVE_BREW" = yes ]; then
  warn "Python 3.11 or newer is needed (yt-dlp); Homebrew can add it"
  ask "Install Python with Homebrew now (brew install python)?  y = yes   n = stop" "yn"
  [ "$REPLY_KEY" = y ] && brew install python >/dev/null 2>&1
  PY="$(find_python)"
fi
if [ -n "$PY" ]; then
  check "python $("$PY" -c 'import sys;print("%d.%d"%sys.version_info[:2])')  ($PY)" 0
else
  case $PLATFORM in
    termux) check "python 3.11+" 1 "pkg install python" ;;
    macos)  check "python 3.11+" 1 "Install Homebrew (https://brew.sh), then: brew install python — or the installer from python.org" ;;
    *)      check "python 3.11+" 1 "install python 3.11 or newer with your package manager" ;;
  esac
fi

if command -v git >/dev/null 2>&1; then check "git" 0
else
  case $PLATFORM in
    termux) check "git" 1 "pkg install git" ;;
    macos)  check "git" 1 "xcode-select --install, then run this again" ;;
    *)      check "git" 1 "install git with your package manager" ;;
  esac
fi

if [ "$PLATFORM" != termux ]; then
  if [ -n "$PY" ] && "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then check "python can make a virtual environment" 0
  else check "python can make a virtual environment" 1 "the venv module is missing (Debian: apt install python3-venv)"; fi
fi

# ffmpeg joins video and sound; without it many reels and every YouTube video fail.
if command -v ffmpeg >/dev/null 2>&1; then check "ffmpeg (videos)" 0
else
  case $PLATFORM in
    termux) NEED_PKG="${NEED_PKG:-} ffmpeg"; warn "ffmpeg will be installed (pkg install ffmpeg)" ;;
    macos)  if [ "$HAVE_BREW" = yes ]; then NEED_BREW="${NEED_BREW:-} ffmpeg"; warn "ffmpeg will be installed with Homebrew"
            else warn "ffmpeg is missing: videos with separate sound will fail. Install Homebrew, then brew install ffmpeg"; fi ;;
    *)      warn "ffmpeg is missing: install it with your package manager" ;;
  esac
fi
# YouTube needs a JavaScript runtime for yt-dlp (deno); everything else works without it.
if ! command -v deno >/dev/null 2>&1; then
  case $PLATFORM in
    macos) [ "$HAVE_BREW" = yes ] && { NEED_BREW="${NEED_BREW:-} deno"; info "deno (YouTube) will be installed with Homebrew"; } \
                                  || info "deno is missing: some YouTube videos may fail (brew install deno)" ;;
    *)     info "deno is missing: some YouTube videos may fail" ;;
  esac
fi
if [ "$PLATFORM" = termux ] && ! command -v adb >/dev/null 2>&1; then
  NEED_PKG="${NEED_PKG:-} android-tools"; warn "adb will be installed (pkg install android-tools): the login over wireless debugging"
fi

if curl -sS -o /dev/null --max-time 10 https://github.com 2>/dev/null; then check "GitHub can be reached" 0
else check "GitHub can be reached" 1 "No route to github.com. Check the internet connection."; fi

for d in $BIN_DIRS; do
  if [ -d "$d" ] && [ -w "$d" ]; then check "the command can go in $d" 0
  elif [ "$PLATFORM" = macos ]; then warn "$d needs your password once"
  else warn "$d will be created"; fi
done
case ":$PATH:" in
  *":$BIN_MAIN:"*) check "$BIN_MAIN is on the PATH" 0 ;;
  *) warn "$BIN_MAIN is not on the PATH; add:  export PATH=\"$BIN_MAIN:\$PATH\"" ;;
esac

FREE_MB=$(df -Pm "$HOME" 2>/dev/null | awk 'NR==2{print $4}')
if [ -n "$FREE_MB" ] && [ "$FREE_MB" -ge "$NEED_SPACE_MB" ]; then check "free space, $((FREE_MB/1024)) GB" 0
else check "free space" 1 "Less than ${NEED_SPACE_MB} MB free in $HOME."; fi

info "the page opens on port 9200, or the next free one; the console says which"

UPGRADE=no
if [ -d "$APP_DIR" ]; then
  UPGRADE=yes
  OLDV=$(sed -nE 's/^APP_VERSION *= *([0-9]+).*/\1/p' "$APP_DIR/version.py" 2>/dev/null)
  info "installed now: version ${OLDV:-unknown}, in $APP_DIR"
fi
NFILES=0
if [ -d "$DATA_DIR" ]; then
  NFILES=$(find "$DATA_DIR" -maxdepth 1 -type f 2>/dev/null | wc -l | tr -d ' ')
  info "your data in $DATA_DIR (logins, history, GI Browser) — kept, not touched by this install"
fi

say ""
if [ "$FAIL" -gt 0 ]; then
  printf '%s  %d check(s) failed. Nothing has been changed.%s\n\n' "$RED" "$FAIL" "$R"
  head_ "  WHAT TO DO"; printf '%s\n\n' "$FAILED_LINES"
  exit 1
fi
printf '  %s%d checks passed' "$GREEN" "$PASS"; [ "$WARN" -gt 0 ] && printf ', %d note(s)' "$WARN"; printf '%s\n' "$R"

# =================================================================== 2 · ASK ==
if [ "$UPGRADE" = yes ]; then
  ask "Install version $VERSION over version ${OLDV:-?}?  y = yes   n = stop" "yn"
else
  ask "Install $NAME version $VERSION?  y = yes   n = stop" "yn"
fi
[ "$REPLY_KEY" = "y" ] || { say ""; dim "  Nothing was changed."; exit 0; }

# =============================================================== 3 · INSTALL ==
say ""; head_ "  INSTALLING"; say ""

if [ -n "${NEED_PKG:-}" ]; then
  info "pkg install$NEED_PKG"
  pkg install -y $NEED_PKG >/dev/null 2>&1 && check "$NEED_PKG" 0 || warn "could not install$NEED_PKG; install by hand later"
fi
if [ -n "${NEED_BREW:-}" ]; then
  info "brew install$NEED_BREW (a few minutes the first time)"
  brew install $NEED_BREW >/dev/null 2>&1 && check "$NEED_BREW" 0 || warn "Homebrew could not install$NEED_BREW; videos may fail until it is there"
fi

if pgrep -f "$APP_DIR/app.py" >/dev/null 2>&1; then
  info "stopping the copy that is running"
  pkill -f "$APP_DIR/app.py" 2>/dev/null; sleep 2
fi

NEW="$APP_DIR.new"; PREV="$APP_DIR.previous"
rm -rf "$NEW"
info "fetching version $VERSION from GitHub"
if ! git clone --quiet --depth 20 --branch "$BRANCH" "$REPO" "$NEW" 2>/dev/null; then
  printf '  %scould not fetch the code from GitHub. Nothing has been changed.%s\n' "$RED" "$R"
  rm -rf "$NEW"; exit 1
fi
check "code fetched" 0
for keep in $KEEP; do [ -e "$APP_DIR/$keep" ] && cp -Rp "$APP_DIR/$keep" "$NEW/"; done

rollback() {
  printf '  %s%s%s\n' "$RED" "$1" "$R"
  if [ -d "$PREV" ]; then rm -rf "$APP_DIR"; mv "$PREV" "$APP_DIR"; say "     the version you had is back, unchanged."
  else rm -rf "$APP_DIR"; say "     nothing is left half-installed."; fi
  exit 1
}

rm -rf "$PREV"
[ -d "$APP_DIR" ] && mv "$APP_DIR" "$PREV"
mkdir -p "$(dirname "$APP_DIR")" && mv "$NEW" "$APP_DIR"

if [ "$PLATFORM" != termux ]; then
  info "building the virtual environment"
  "$PY" -m venv "$APP_DIR/.venv" >/dev/null 2>&1 || rollback "could not build the virtual environment."
  "$APP_DIR/.venv/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || warn "pip could not be upgraded, continuing"
  "$APP_DIR/.venv/bin/python" -m pip install --quiet --upgrade -r "$APP_DIR/requirements.txt" >/dev/null 2>&1 \
    || rollback "could not install flask, gallery-dl and yt-dlp. Try again with a working connection."
  check "flask, gallery-dl, yt-dlp installed" 0
  RUNPY="$APP_DIR/.venv/bin/python"
else
  info "the Python packages (no venv on Termux)"
  "$PY" -m pip install --quiet --upgrade -r "$APP_DIR/requirements.txt" >/dev/null 2>&1 \
    || rollback "pip could not install flask, gallery-dl and yt-dlp."
  check "flask, gallery-dl, yt-dlp installed" 0
  RUNPY="$PY"
fi
chmod +x "$APP_DIR/run.sh"
mkdir -p "$DATA_DIR" && chmod 700 "$DATA_DIR"

write_cmd() {   # write_cmd <dir> [sudo]
  local d="$1" s="${2:-}"
  $s mkdir -p "$d" 2>/dev/null || return 1
  rm -f "$d/$CMD.new" 2>/dev/null
  printf '#!/usr/bin/env bash\nexec bash "%s/run.sh" "$@"\n' "$APP_DIR" | $s tee "$d/$CMD.new" >/dev/null \
    && $s chmod +x "$d/$CMD.new" && $s mv -f "$d/$CMD.new" "$d/$CMD"
}
for d in $BIN_DIRS; do
  if write_cmd "$d" 2>/dev/null; then check "the command '$CMD' in $d" 0
  elif [ "$PLATFORM" = macos ]; then info "the command needs your password once"
       write_cmd "$d" sudo && check "the command '$CMD' in $d" 0 || check "the command '$CMD'" 1 "Could not write $d/$CMD"
  else check "the command '$CMD' in $d" 1 "Could not write $d/$CMD"; fi
done

# GI Browser: Mozilla's Firefox, kept in ~/.instagram/browser with its own profile and the
# Export Cookies extension. Kept across updates (it lives in the data folder).
if [ "$PLATFORM" = macos ]; then
  if (cd "$APP_DIR" && "$RUNPY" -c "import gibrowser,sys; sys.exit(0 if gibrowser.installed() else 1)") 2>/dev/null; then
    check "GI Browser (already installed, your logins are kept)" 0
  else
    ask "Install GI Browser (Firefox from mozilla.org, about 140 MB; your logins live there)?  y = yes   n = later" "yn"
    if [ "$REPLY_KEY" = y ]; then
      (cd "$APP_DIR" && "$RUNPY" gibrowser.py install) && check "GI Browser installed" 0 \
        || warn "GI Browser could not be installed now; instagram update tries again"
    else
      warn "GI Browser is not installed: logins wait until you run  instagram update"
    fi
  fi
fi

# ================================================================= 4 · PROVE ==
say ""; head_ "  CHECKING THE INSTALL"; say ""
OUT=$(cd "$APP_DIR" && INSTAGRAM_NO_BROWSER=1 "$RUNPY" -c "
import sys; sys.path.insert(0, '.')
import app
c = app.app.test_client()
h = c.get('/health', headers={'Host': '127.0.0.1'}).get_json()
a = c.get('/api', headers={'Host': '127.0.0.1', app.GUARD_HEADER: '1'}).get_json()
import instagram
ok = all(instagram.engine_cmd(e) for e in ('gallery-dl', 'yt-dlp'))
print('OK', h['version'], len(a['actions']), 'engines' if ok else 'no-engines')
" 2>&1)
case "$OUT" in
  OK\ $VERSION\ *engines) case "$OUT" in *no-engines) check "the download engines" 1 "gallery-dl / yt-dlp did not install" ;;
                                         *) check "every part loads, /health says version $VERSION, engines present" 0 ;; esac ;;
  OK\ *)           check "the version" 1 "/health says ${OUT#OK }, this installer is $VERSION" ;;
  *)               check "every part loads" 1 "$(printf '%s' "$OUT" | tail -3)" ;;
esac
if [ -d "$DATA_DIR" ]; then
  N2=$(find "$DATA_DIR" -maxdepth 1 -type f 2>/dev/null | wc -l | tr -d ' ')
  [ "${NFILES:-0}" -le "$N2" ] && check "your data is all there" 0 \
                               || check "your data" 1 "$DATA_DIR had ${NFILES} files and now has $N2"
fi
if [ "$FAIL" -gt 0 ]; then
  say ""; printf '%s\n' "$FAILED_LINES"
  rollback "The install did not prove itself."
fi
rm -rf "$PREV"

# ================================================================== 5 · DONE ==
say ""
printf '%s  ════════════════════════════════════════════════════%s\n' "$GREEN" "$R"
printf '%s  Installed, version %s.%s\n\n' "$GREEN$B" "$VERSION" "$R"
printf '%s  Type:  %s%s%s\n\n' "$GREEN" "$B$AMBER" "$CMD" "$R"
dim   "  The page opens by itself (in GI Browser on a Mac). Paste links, @name for stories."
dim   "  In the terminal:  q quit   o open the page   u update   r restart   c clear"
dim   "                    b GI Browser   l log in to Instagram   s state"
dim   "  $CMD <link>   downloads without the page.   $CMD update   updates."
dim   "  Python: instagram_client.py in $APP_DIR.   Your data: $DATA_DIR"
[ "$PLATFORM" = termux ] && dim "  Once, by hand:  termux-setup-storage   (downloads go to Download/Instagram)"
printf '%s  ════════════════════════════════════════════════════%s\n\n' "$GREEN" "$R"

ask "Start it now?  y = yes   n = later" "yn" never
[ "$REPLY_KEY" = "y" ] && exec "$BIN_MAIN/$CMD"
dim "  Type  $CMD  whenever you are ready."; say ""
# END OF 2sh_i_instagram_downloader.sh — an updater that fetches this file checks this line is here
