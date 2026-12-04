#!/usr/bin/env python3
from pathlib import Path
import os
import sys
import shlex
import argparse
import shutil
import subprocess

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description='Install GhostLink launchers for the current user')
parser.add_argument('--autostart', action='store_true')
parser.add_argument('--no-autostart', action='store_true')
args = parser.parse_args()
if args.autostart and args.no_autostart:
    parser.error('Choose only one autostart option')
base = Path(os.environ.get('XDG_DATA_HOME') or str(Path.home()/'.local/share')) / 'applications'
auto = Path(os.environ.get('XDG_CONFIG_HOME') or str(Path.home()/'.config')) / 'autostart'
bin_dir = Path.home()/'.local/bin'
for folder in (base, bin_dir):
    folder.mkdir(parents=True, exist_ok=True)
def quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '\\$').replace('`', '\\`') + '"'
entry = '[Desktop Entry]\nType=Application\nName=GhostLink\nComment=Unofficial Linux frontend for CyberGhost VPN\nExec=' + quote(sys.executable) + ' ' + quote(root/'ghostlink-gui.py') + '\nIcon=' + str(root/'icons/ghost.svg') + '\nTerminal=false\nCategories=Network;Security;\nStartupNotify=false\n'
legacy_auto = auto/'cg-switcher.desktop'
new_auto = auto/'ghostlink.desktop'
# Preserve existing autostart preference unless explicitly disabled.
if args.no_autostart:
    new_auto.unlink(missing_ok=True)
elif args.autostart or legacy_auto.exists() or new_auto.exists():
    auto.mkdir(parents=True, exist_ok=True)
    new_auto.write_text(entry.replace('\nIcon=', ' --minimized\nIcon='))
legacy_auto.unlink(missing_ok=True)
(base/'ghostlink.desktop').write_text(entry)
(base/'cg-switcher.desktop').unlink(missing_ok=True)
for name, script in [('ghostlink','ghostlink-gui.py'), ('ghostlink-cli','ghostlink-cli.py')]:
    target = bin_dir/name
    content = '#!/bin/sh\n# GhostLink managed launcher\nexec ' + shlex.quote(sys.executable) + ' ' + shlex.quote(str(root/script)) + ' "$@"\n'
    if target.is_symlink() or (target.exists() and '# GhostLink managed launcher\n' not in target.read_text(errors='replace')):
        print(f'Skipping existing unrelated launcher: {target}')
        continue
    target.write_text(content)
    target.chmod(0o755)
print('Installed GhostLink application entry and command shortcuts.')

# Refresh desktop integration without requiring desktop-specific tools.
for command in (["update-desktop-database", str(base)], ["kbuildsycoca6", "--noincremental"]):
    if shutil.which(command[0]):
        try:
            subprocess.run(command, check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"Warning: desktop cache refresh failed: {exc}", file=sys.stderr)
