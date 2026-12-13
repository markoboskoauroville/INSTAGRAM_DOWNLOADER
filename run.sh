#!/usr/bin/env bash
# run.sh  --  the launcher behind the one-word command `instagram` (the installer writes it).
# The platform lives here and in the installer; the app knows nothing about it.
#
#   instagram                     the server, the page and the console (q o u r c b l s)
#   instagram <link|@name> ...    downloads in the terminal, no server
#   instagram -f links.txt        a batch from a file
#   instagram browser [site]      GI Browser (macOS), to log in
#   instagram cookies [site]      a fresh login cookie now
#   instagram update              fetch, show installed -> available, pull --ff-only, refresh, exit
#   instagram version             the installed number
set -u
SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do                       # reached through a symlink: find the real folder
  DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ $SOURCE != /* ]] && SOURCE="$DIR/$SOURCE"
done
APP="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
if [ -x "$APP/.venv/bin/python" ]; then PY="$APP/.venv/bin/python"      # macOS / Linux
else PY="$(command -v python3 || command -v python)"; fi                 # Termux: no venv
if [ -t 1 ]; then AM=$'\033[38;5;214m'; BAD=$'\033[38;5;203m'; OFF=$'\033[0m'; else AM=""; BAD=""; OFF=""; fi
version() { sed -nE 's/^APP_VERSION *= *([0-9]+).*/\1/p' "$APP/version.py" 2>/dev/null; }
need_python() { [ -n "$PY" ] || { printf "  ${BAD}no python3${OFF}: run the installer again\n"; exit 1; }; }

case "${1:-run}" in
  run|web|page|[0-9]*)
    need_python
    "$PY" -c "import flask" 2>/dev/null || { printf "  ${BAD}flask is missing${OFF}: run the installer again\n"; exit 1; }
    command -v termux-wake-lock >/dev/null 2>&1 && { termux-wake-lock 2>/dev/null || true; }
    case "${1:-run}" in run|web|page) shift 2>/dev/null ;; esac
    exec "$PY" "$APP/app.py" "$@"
    ;;
  update)
    printf "\n  ${AM}update${OFF}  installed v$(version)\n"
    [ -d "$APP/.git" ] || { printf "  ${BAD}$APP is not a git checkout${OFF}: run the installer again\n\n"; exit 1; }
    git -C "$APP" fetch --quiet origin main || { printf "  ${BAD}could not reach GitHub${OFF}, nothing was changed\n\n"; exit 1; }
    NEW="$(git -C "$APP" show origin/main:version.py 2>/dev/null | sed -nE 's/^APP_VERSION *= *([0-9]+).*/\1/p')"
    if [ "$(git -C "$APP" rev-parse @)" = "$(git -C "$APP" rev-parse origin/main)" ]; then
      printf "  already the latest (v$(version)); refreshing the download engines\n"
    else
      printf "  v$(version) installed  ->  v${NEW:-?} available\n"
      git -C "$APP" pull --quiet --ff-only origin main || { printf "  ${BAD}git pull failed${OFF}, nothing was changed\n\n"; exit 1; }
    fi
    need_python
    # The engines follow Instagram's changes week by week: always the newest (download-always-latest.md).
    "$PY" -m pip install --quiet --upgrade -r "$APP/requirements.txt" >/dev/null 2>&1 \
      || printf "  ${BAD}the dependencies did not refresh${OFF}\n"
    printf "  ${AM}v$(version)${OFF}, engines refreshed; type  instagram  again\n\n"
    ;;
  version|-v|--version) version ;;
  *)
    need_python
    exec "$PY" "$APP/instagram.py" "$@"
    ;;
esac
