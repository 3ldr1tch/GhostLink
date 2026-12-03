#!/usr/bin/env python3
from pathlib import Path
import sys
import os
root = Path(__file__).resolve().parent
base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home()/".local/share"))) / "applications"
base.mkdir(parents=True, exist_ok=True)
def quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '\\$').replace('`', '\\`') + '"'
entry = "[Desktop Entry]\nType=Application\nName=CyberGhost Linux Switcher\nComment=Unofficial VPN switcher\nExec=" + quote(sys.executable) + " " + quote(root/"cg-switcher-gui.py") + "\nIcon=" + str(root/"icons/ghost.svg") + "\nTerminal=false\nCategories=Network;Utility;\nStartupNotify=false\n"
path = base/"cg-switcher.desktop"
path.write_text(entry)
print(f"Installed {path}")
if "--autostart" in sys.argv:
    auto = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home()/".config"))) / "autostart"
    auto.mkdir(parents=True, exist_ok=True)
    (auto/path.name).write_text(entry.replace("\nIcon=", " --minimized\nIcon="))
    print("Enabled minimized launch at login")
