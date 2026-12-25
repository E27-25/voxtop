#!/bin/sh
# Builds voxtop into one file and installs it.
#   ./install.sh          for you     (~/.local/bin/voxtop)
#   sudo ./install.sh     for everyone (/usr/local/bin/voxtop)
set -eu
case "${PREFIX:-/}" in /*) ;; *) PREFIX=$PWD/$PREFIX ;; esac
cd "$(dirname "$0")"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || { echo "voxtop needs Python 3.8 or newer" >&2; exit 1; }
if [ "$(id -u)" = 0 ]; then dir=${PREFIX:-/usr/local}/bin; else dir=${PREFIX:-$HOME/.local}/bin; fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/app"
mkdir "$tmp/app/voxtop"
cp voxtop/*.py "$tmp/app/voxtop/"
cp -r voxtop/loops "$tmp/app/voxtop/"
printf 'import sys\nfrom voxtop.cli import main\nsys.exit(main())\n' > "$tmp/app/__main__.py"
python3 -m zipapp "$tmp/app" -o "$tmp/voxtop" -p "/usr/bin/env python3" -c
mkdir -p "$dir"
install -m 755 "$tmp/voxtop" "$dir/voxtop"
echo "Installed $dir/voxtop"
case ":$PATH:" in *":$dir:"*) ;; *)
    echo "Your shell does not look in that folder yet. Run this once, then open a new terminal:"
    echo "  echo 'export PATH=\"$dir:\$PATH\"' >> ~/.bashrc" ;; esac
