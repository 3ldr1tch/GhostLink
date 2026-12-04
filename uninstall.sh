#!/usr/bin/env bash
set -euo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your normal user.'; exit 1; }
app=${XDG_DATA_HOME:-$HOME/.local/share}/ghostlink
[[ ! -L $app && -f $app/.ghostlink-managed ]] || { echo 'No managed installation found.'; exit 1; }
read -r -p 'Quit GhostLink first. Remove installed app and its launchers? [y/N] ' answer
[[ $answer == [yY] || $answer == [yY][eE][sS] ]] || exit 1
for f in "$HOME/.local/bin/ghostlink" "$HOME/.local/bin/ghostlink-cli"; do
  if [[ -f $f && ! -L $f ]] && grep -Fq '# GhostLink managed launcher' "$f" && grep -Fq "$app/" "$f"; then rm -- "$f"; fi
done
for f in "${XDG_DATA_HOME:-$HOME/.local/share}/applications/ghostlink.desktop" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/ghostlink.desktop"; do
  if [[ -f $f && ! -L $f ]] && grep -Fq "$app/" "$f"; then rm -- "$f"; fi
done
rm -rf -- "$app"
# Refresh caches after removing the desktop entry.
if command -v update-desktop-database >/dev/null; then
  update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications" || echo 'Warning: desktop MIME cache refresh failed.' >&2
fi
if command -v kbuildsycoca6 >/dev/null; then
  kbuildsycoca6 --noincremental || echo 'Warning: KDE application cache refresh failed.' >&2
fi
echo 'Removed GhostLink. VPN profiles, credentials, caches and system packages were retained.'
