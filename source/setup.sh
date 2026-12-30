#!/usr/bin/env bash
# JARVIS setup for macOS and Linux. Everything goes into .venv inside this folder.
set -euo pipefail
cd "$(dirname "$0")"
py=""
for c in python3.12 python3.13 python3.11 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(not (3,11) <= sys.version_info[:2] <= (3,13))'; then py="$c"; break; fi
done
[ -n "$py" ] || { echo "JARVIS needs Python 3.11, 3.12 or 3.13. Install it from https://www.python.org/downloads/ and run this again."; exit 1; }
echo "This downloads JARVIS's Python packages (about 100 MB, or 250 MB with voice) into $(pwd)/.venv"
read -r -p "Continue? [y/N] " a; case "$a" in y|Y) ;; *) exit 0;; esac
read -r -p "Include listening and the wake word? [y/N] " v
"$py" -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
req=(-r requirements.txt); case "$v" in y|Y) req+=(-r requirements-voice.txt) ;; esac
.venv/bin/python -m pip install -q "${req[@]}"
case "$v" in y|Y)
  command -v apt-get >/dev/null && ! ldconfig -p | grep -q portaudio && echo "For the microphone, also run: sudo apt install libportaudio2"
  if [ -d ../voice ]; then
    d="${XDG_DATA_HOME:-$HOME/.local/share}/jarvis/models"; mkdir -p "$d"; cp -R ../voice/. "$d/"; echo "Speech models copied to $d"
  else echo "Download the speech models on JARVIS's Voice screen."; fi ;;
esac
printf '#!/usr/bin/env bash\ncd "$(dirname "$0")"\nexec .venv/bin/python -m jarvis_app "$@"\n' > jarvis.sh
chmod +x jarvis.sh
echo "Done. Start JARVIS with: ./jarvis.sh"
