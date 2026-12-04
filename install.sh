#!/usr/bin/env bash
# LXSTAT installer for Linux. Installs for the current user only (no sudo).
#
#   ./install.sh              install LXSTAT, or update it after a `git pull`
#   ./install.sh --uninstall  remove LXSTAT
#   ./install.sh --help       show this help
#
# Installs to:
#   ~/.local/share/lxstat/                          the app
#   ~/.local/bin/lxstat                             the `lxstat` command
#   ~/.local/share/applications/lxstat.desktop      application menu entry
#   ~/.local/share/icons/hicolor/scalable/apps/     icon
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA_HOME/lxstat"
BIN_DIR="$HOME/.local/bin"
BIN="$BIN_DIR/lxstat"
DESKTOP_FILE="$DATA_HOME/applications/lxstat.desktop"
ICON_FILE="$DATA_HOME/icons/hicolor/scalable/apps/lxstat.svg"

if [ -t 1 ] && [ -t 2 ]; then B=$'\033[1;34m' Y=$'\033[1;33m' R=$'\033[1;31m' N=$'\033[0m'
else B="" Y="" R="" N=""; fi
info() { printf '%s==>%s %s\n' "$B" "$N" "$*"; }
warn() { printf '%sWarning:%s %s\n' "$Y" "$N" "$*" >&2; }
die()  { printf '%sError:%s %s\n' "$R" "$N" "$*" >&2; exit 1; }

usage() { sed -n '2,13s/^# \{0,1\}//p' "$(readlink -f "${BASH_SOURCE[0]}")"; }

app_version() {
    sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$REPO_DIR/lxstat.py"
}

refresh_menus() {
    # Let the desktop pick up the new or removed menu entry and icon (all optional).
    command -v update-desktop-database >/dev/null 2>&1 \
        && update-desktop-database -q "$DATA_HOME/applications" 2>/dev/null || true
    # Only refresh an icon cache that already exists: creating a new one could hide
    # icons that other apps add later.
    if [ -f "$DATA_HOME/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" 2>/dev/null || true
    fi
    for k in kbuildsycoca6 kbuildsycoca5; do
        if command -v "$k" >/dev/null 2>&1; then "$k" >/dev/null 2>&1 || true; break; fi
    done
}

tk_hint() {
    if command -v apt-get >/dev/null 2>&1; then echo "sudo apt install python3-tk"
    elif command -v dnf >/dev/null 2>&1; then echo "sudo dnf install python3-tkinter"
    elif command -v pacman >/dev/null 2>&1; then echo "sudo pacman -S tk"
    elif command -v zypper >/dev/null 2>&1; then echo "sudo zypper install python3-tk"
    else echo "install the Tkinter package for Python 3 with your package manager"
    fi
}

check_requirements() {
    [ "$(uname -s)" = "Linux" ] || die "LXSTAT is for Linux."
    command -v python3 >/dev/null 2>&1 || die "python3 was not found. Install Python 3 and run this again."
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' \
        || die "LXSTAT needs Python 3.8 or newer (found $(python3 -V 2>&1))."
    if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
        local cmd; cmd="$(tk_hint)"
        if [ -t 0 ] && [[ "$cmd" == sudo\ * ]]; then
            printf "Python's Tk module is missing. Install it now with:\n  %s\nContinue? [Y/n] " "$cmd"
            read -r answer
            case "$answer" in
                ""|y|Y|yes|YES) $cmd || die "installing Tk failed." ;;
                *) die "LXSTAT needs Python's Tk module. Install it with: $cmd" ;;
            esac
            python3 -c 'import tkinter' >/dev/null 2>&1 || die "Tk still can't be loaded. Try: $cmd"
        else
            die "LXSTAT needs Python's Tk module. Install it with: $cmd"
        fi
    fi
}

install_lxstat() {
    local version; version="$(app_version)"
    [ -n "$version" ] || die "can't find lxstat.py next to install.sh. Run it from the LXSTAT folder."
    check_requirements

    info "Installing LXSTAT $version for $(id -un)"
    install -Dm644 "$REPO_DIR/lxstat.py" "$APP_DIR/lxstat.py"
    install -Dm644 "$REPO_DIR/LICENSE" "$APP_DIR/LICENSE"
    install -Dm644 "$REPO_DIR/README.md" "$APP_DIR/README.md"
    install -Dm644 "$REPO_DIR/assets/lxstat.svg" "$ICON_FILE"
    rm -rf "$APP_DIR/__pycache__"

    mkdir -p "$BIN_DIR"
    cat > "$BIN.tmp" <<EOF
#!/usr/bin/env bash
# LXSTAT launcher, written by install.sh
exec python3 "$APP_DIR/lxstat.py" "\$@"
EOF
    chmod 755 "$BIN.tmp"
    mv -f "$BIN.tmp" "$BIN"

    mkdir -p "$(dirname "$DESKTOP_FILE")"
    cat > "$DESKTOP_FILE.tmp" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=LXSTAT
GenericName=Disk Usage Analyzer
Comment=See where your disk space went
Exec="$BIN" %f
Icon=lxstat
Terminal=false
Categories=System;Filesystem;
Keywords=disk;usage;space;storage;size;analyzer;treemap;sunburst;
StartupNotify=true
StartupWMClass=Lxstat
EOF
    mv -f "$DESKTOP_FILE.tmp" "$DESKTOP_FILE"
    refresh_menus

    info "LXSTAT $version installed."
    echo "    Start it from your application menu, or run: lxstat"
    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *) warn "$BIN_DIR is not on your PATH yet. Log out and back in, or run it as: $BIN" ;;
    esac
}

uninstall_lxstat() {
    local found=0 f
    for f in "$BIN" "$DESKTOP_FILE" "$ICON_FILE"; do
        if [ -e "$f" ]; then rm -f "$f"; found=1; fi
    done
    if [ -d "$APP_DIR" ]; then rm -rf "$APP_DIR"; found=1; fi
    if [ "$found" = 1 ]; then
        refresh_menus
        info "LXSTAT removed."
    else
        info "LXSTAT is not installed."
    fi
}

case "${1:-}" in
    "")           install_lxstat ;;
    --uninstall)  uninstall_lxstat ;;
    -h|--help)    usage ;;
    *)            usage >&2; exit 2 ;;
esac
