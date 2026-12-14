#!/usr/bin/env bash
set -euo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your normal desktop user, not root.' >&2; exit 1; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
mode=${1:-}
[[ -z $mode || $mode == --skip-system ]] || { echo 'Usage: ./install.sh [--skip-system]'; exit 2; }
for f in ghostlink-gui.py ghostlink-cli.py ghostlink_directory.py install-launcher.py icons/ghost.svg; do
  [[ -f $root/$f ]] || { echo "Missing source: $f" >&2; exit 1; }
done
if [[ $mode != --skip-system ]]; then
  . /etc/os-release
  case " ${ID:-} ${ID_LIKE:-} " in
    *' arch '*) cmd=(pacman -S --needed python pyside6 networkmanager networkmanager-openvpn openvpn curl iproute2);;
    *' fedora '*|*' rhel '*) cmd=(dnf install python3 python3-pip mesa-libEGL mesa-libGL libxkbcommon-x11 xcb-util-cursor NetworkManager NetworkManager-openvpn openvpn curl iproute);;
    *' debian '*|*' ubuntu '*) cmd=(apt-get install python3 python3-venv python3-pip network-manager network-manager-openvpn openvpn curl iproute2 libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0);;
    *) echo 'Unsupported distribution: install dependencies manually, then use --skip-system.'; exit 1;;
  esac
  printf 'System dependency command: sudo'; printf ' %q' "${cmd[@]}"; printf '\n'
  read -r -p 'Proceed? [y/N] ' answer
  [[ $answer == [yY] || $answer == [yY][eE][sS] ]] || exit 1
  if [[ ${cmd[0]} == apt-get ]]; then sudo apt-get update; fi
  sudo "${cmd[@]}"
fi
for tool in python3 nmcli curl ip; do
  command -v "$tool" >/dev/null || { echo "Missing dependency: $tool" >&2; exit 1; }
done
base=${XDG_DATA_HOME:-$HOME/.local/share}
app=$base/ghostlink
mkdir -p -- "$base"
if [[ -e $app || -L $app ]]; then
  [[ ! -L $app && -f $app/.ghostlink-managed ]] || { echo "Refusing to overwrite unmanaged directory: $app"; exit 1; }
fi
# Build dependencies before replacing the installed application. Venv stays at its final path.
mkdir -p -- "$app"
touch "$app/.ghostlink-managed"
if python3 -c 'from PySide6.QtWidgets import QApplication' >/dev/null 2>&1; then
  py=$(command -v python3)
else
  python3 -m venv "$app/venv"
  py=$app/venv/bin/python
  "$py" -m pip install PySide6
fi
"$py" -c 'from PySide6.QtWidgets import QApplication, QSystemTrayIcon; from PySide6.QtCore import QLockFile'
install -m 755 "$root/ghostlink-gui.py" "$root/ghostlink-cli.py" "$root/install-launcher.py" "$app/"
install -m 644 "$root/ghostlink_directory.py" "$app/"
mkdir -p "$app/icons"
cp -a "$root/icons/." "$app/icons/"
"$py" "$app/install-launcher.py"
echo "Installed GhostLink in $app"
echo 'Launch from your application menu or ~/.local/bin/ghostlink.'
if ! nmcli -t -f RUNNING general 2>/dev/null | grep -qx running; then echo 'Warning: NetworkManager is not running; configure it before using GhostLink.'; fi
profile=${CG_SWITCHER_NM_PROFILE:-CyberGhost - Dynamic}
if ! nmcli connection show "$profile" >/dev/null 2>&1; then echo "Setup required: create a working CyberGhost OpenVPN profile named $profile (or set CG_SWITCHER_NM_PROFILE)."; fi
echo 'A working VPN profile is required. The official CyberGhost Linux client is required for live directory discovery, not saved-endpoint activation. See README.md.'
