#!/usr/bin/env python3
"""
GhostLink - terminal client

Unofficial community tool. Uses the official CyberGhost Linux client only as a
live location/server directory and NetworkManager/OpenVPN for the VPN transport.

The program never reconstructs vpn.data. It changes only the "remote" entry
using nmcli's dictionary-style +/- modification and verifies that all other
vpn.data entries remain unchanged.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ghostlink_directory import CyberGhostDirectory as Directory, live_server_pool

APP_NAME = "GhostLink"
NM_PROFILE = os.environ.get("CG_SWITCHER_NM_PROFILE", "CyberGhost - Dynamic")
CG_BINARY_ENV = "CYBERGHOST_BIN"
LOW_LOAD_POOL = 5

def run(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=timeout)

def discover_cyberghost_binary() -> Path | None:
    if (value := os.environ.get(CG_BINARY_ENV)) is not None:
        p = Path(value).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()

        return None

    if found := shutil.which("cyberghostvpn"):
        return Path(found).resolve()

    for p in map(Path, (
        "/usr/bin/cyberghostvpn",
        "/usr/local/bin/cyberghostvpn",
        "/opt/cyberghost/cyberghostvpn",
        "/usr/local/cyberghost/cyberghostvpn",
    )):
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()

    for root in (Path.home() / "cg-inspect", Path.home() / "Downloads"):
        if root.exists():
            for p in sorted(root.glob("cyberghostvpn-*/cyberghost/cyberghostvpn"), reverse=True):
                if p.is_file() and os.access(p, os.X_OK):
                    return p.resolve()
    return None

class NetworkManagerVPN:
    def __init__(self, profile: str):
        self.profile = profile

    def exists(self) -> bool:
        cp = run(["nmcli", "-t", "-f", "NAME", "connection", "show"])
        return self.profile in cp.stdout.splitlines()

    def active(self) -> bool:
        cp = run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"])
        return any(line.split(":", 1)[0] == self.profile for line in cp.stdout.splitlines())

    def disconnect(self) -> None:
        if self.active():
            cp = run(["nmcli", "connection", "down", self.profile], 30)
            if cp.returncode:
                raise RuntimeError(cp.stderr.strip() or cp.stdout.strip() or "Disconnect failed.")

    def snapshot(self) -> dict[str, str]:
        cp = run(["nmcli", "--escape", "no", "-g", "vpn.data",
                  "connection", "show", self.profile])
        if cp.returncode:
            raise RuntimeError(cp.stderr.strip() or "Could not inspect vpn.data.")
        values = {}
        for item in cp.stdout.strip().split(","):
            if "=" in item:
                key, value = item.split("=", 1)
                values[key.strip()] = value.strip()
        return values

    def remote(self) -> str | None:
        value = self.snapshot().get("remote")
        return value.replace(r"\:", ":") if value else None

    @staticmethod
    def _normalized_snapshot(values: dict[str, str]) -> dict[str, str]:
        result = dict(values)
        if "remote" in result:
            result["remote"] = result["remote"].replace(r"\:", ":")
        return result

    def _modify_remote(self, operation: str, value: str) -> None:
        result = run(
            ["nmcli", "connection", "modify", self.profile, operation, value],
            timeout=30,
        )
        if result.returncode:
            raise RuntimeError("NetworkManager remote modification failed.")

    def _restore_remote(self, before: dict[str, str]) -> None:
        # Inspect first: never blindly overwrite an uncertain profile.
        current = self._normalized_snapshot(self.snapshot())
        if not current:
            raise RuntimeError("Empty VPN data during rollback.")
        if current.get("remote") != before.get("remote"):
            if "remote" in current:
                self._modify_remote("-vpn.data", "remote")
            if "remote" in before:
                self._modify_remote("+vpn.data", f"remote={before['remote']}")
        if self._normalized_snapshot(self.snapshot()) != before:
            raise RuntimeError("Restored VPN data does not match baseline.")

    def set_remote(self, hostname: str) -> str:
        """Change only remote; verify update or attempt verified rollback."""
        endpoint = f"{hostname}:443"
        before = self._normalized_snapshot(self.snapshot())
        if not before or not before.get("remote"):
            raise RuntimeError("NetworkManager returned no saved VPN remote; no changes made.")
        expected = {**before, "remote": endpoint}
        try:
            self._modify_remote("-vpn.data", "remote")
            self._modify_remote("+vpn.data", f"remote={endpoint}")
            if self._normalized_snapshot(self.snapshot()) != expected:
                raise RuntimeError("VPN data verification failed.")
        except Exception as update_error:
            try:
                self._restore_remote(before)
            except Exception as rollback_error:
                raise RuntimeError(
                    "VPN remote update failed; rollback failed or could not be verified. "
                    "Inspect the NetworkManager profile before connecting. "
                    "VPN activation was not attempted."
                ) from rollback_error
            raise RuntimeError(
                "VPN remote update failed; original VPN data restored and verified. "
                "VPN activation was not attempted."
            ) from update_error
        return endpoint

    def connect(self) -> None:
        cp = run(["nmcli", "connection", "up", self.profile], 90)
        if cp.returncode:
            raise RuntimeError(cp.stderr.strip() or cp.stdout.strip() or
                               "Connection activation failed.")

def choose(title: str, entries: list[tuple[str, Any]]) -> Any:
    print(f"\n{title}")
    for n, (label, _) in enumerate(entries, 1):
        print(f"  {n:>3}. {label}")
    while True:
        try:
            raw = input("\nSelection (q to quit): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            raise SystemExit(0)
        if raw.lower() in {"q", "quit", "exit"}:
            raise SystemExit(0)
        try:
            n = int(raw)
            if 1 <= n <= len(entries):
                return entries[n - 1][1]
        except ValueError:
            pass
        print("Invalid selection.")

def resolve(hostname: str) -> str:
    try:
        return socket.gethostbyname(hostname)
    except OSError:
        return "DNS lookup failed"

def public_ip() -> str:
    curl = shutil.which("curl")
    if not curl:
        return "Unavailable (curl not installed)"
    cp = run([curl, "-4", "--silent", "--show-error", "--max-time", "10",
              "https://ifconfig.me"], 15)
    return cp.stdout.strip() if cp.returncode == 0 and cp.stdout.strip() else "Unavailable"

def tunnel_info() -> tuple[str, str]:
    cp = run(["ip", "-4", "-o", "addr", "show"])
    for line in cp.stdout.splitlines():
        m = re.match(r"\d+:\s+(tun\S+).*?\binet\s+([0-9.]+)/", line)
        if m:
            return m.group(1), m.group(2)
    return "None", "None"

def connect_saved(vpn: NetworkManagerVPN) -> int:
    endpoint = vpn.remote()
    if not endpoint:
        raise RuntimeError("The VPN profile has no saved remote endpoint.")
    print(f"Saved endpoint: {endpoint}")
    if not vpn.active():
        vpn.connect()
    else:
        print("VPN already active; leaving it connected.")
    dev, ip = tunnel_info()
    print(f"Connected\n  Tunnel: {dev}\n  Tunnel IP: {ip}\n  Public IP: {public_ip()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="GhostLink terminal client")
    parser.add_argument("--connect-saved", action="store_true",
                        help="Activate the existing VPN profile without discovery or profile changes")
    args = parser.parse_args()
    print(f"\n{APP_NAME}")
    print("=" * len(APP_NAME))
    print(f"NetworkManager profile: {NM_PROFILE}")

    if not shutil.which("nmcli"):
        print("ERROR: nmcli is not installed.", file=sys.stderr)
        return 1

    vpn = NetworkManagerVPN(NM_PROFILE)
    if not vpn.exists():
        print(f'ERROR: NetworkManager profile "{NM_PROFILE}" does not exist.',
              file=sys.stderr)
        return 1

    if args.connect_saved:
        try:
            return connect_saved(vpn)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    binary = discover_cyberghost_binary()
    if not binary:
        print(f"ERROR: invalid {CG_BINARY_ENV} override." if CG_BINARY_ENV in os.environ else f"ERROR: official CyberGhost client not found. Set {CG_BINARY_ENV} "
              "to its executable path.", file=sys.stderr)
        return 1

    runtime_home = Path(tempfile.mkdtemp(prefix=f"cg-switcher-{os.getuid()}-"))
    directory = Directory(binary, runtime_home)

    try:
        live_countries = directory.countries()
        if "cached_at" in live_countries[0]:
            print("Using cached countries; availability unverified.")
        countries = [
            (
                f"{item['name']} ({item['code'].upper()})",
                (item["code"], item["name"]),
            )
            for item in live_countries
        ]
        code, country = choose("Country", countries)

        print(f"\nChecking current CyberGhost locations for {country}...")
        cities = directory.cities(code)
        if "cached_at" in cities[0]:
            print("Using cached cities; availability unverified.")
        city = choose("City", [
            (f"{c['name']} — {c['instances']} instances, " + ("cached; load unknown" if "cached_at" in c else f"{c['load']}% avg load"), c)
            for c in cities
        ])

        print(f"\nLoading live servers for {city['name']}...")
        servers = directory.servers(code, city["name"])
        pool = live_server_pool(servers, LOW_LOAD_POOL)
        pool_size = len(pool)
        selection = choose("Server", ([] if not pool else [
            (f"Automatic — random from {pool_size} lowest-load servers",
             {"automatic": True})
        ]) + [
            (f"{s['instance']} — " + ("cached; load unknown" if "cached_at" in s else f"{s['load']}%"), s) for s in servers
        ])

        if selection.get("automatic"):
            pool = live_server_pool(servers, LOW_LOAD_POOL)
            if not pool:
                raise RuntimeError("Automatic selection requires live server loads.")
            server = random.choice(pool)
        else:
            server = selection
        instance, load = server["instance"], server["load"]
        hostname = f"{instance}.cg-dialup.net"

        print("\nSelected")
        print(f"  Instance:    {instance}")
        print("  Load:        Unknown (cached)" if "cached_at" in server else f"  Load:        {load}%")
        print(f"  Hostname:    {hostname}")
        print(f"  Endpoint IP: {resolve(hostname)}")

        answer = input("\nConnect? [Y/n]: ").strip().lower()
        if answer not in {"", "y", "yes"}:
            print("No changes made.")
            return 0

        print("\nPreparing NetworkManager profile...")
        vpn.disconnect()
        endpoint = vpn.set_remote(hostname)
        print(f"  Remote safely changed to: {endpoint}")
        print("  Non-remote vpn.data verification: OK")

        print("Connecting...")
        vpn.connect()

        dev, ip = tunnel_info()
        print("\nConnected")
        print(f"  Instance:  {instance}")
        print(f"  Remote:    {vpn.remote()}")
        print(f"  Tunnel:    {dev}")
        print(f"  Tunnel IP: {ip}")
        print(f"  Public IP: {public_ip()}")
        return 0

    except RuntimeError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(runtime_home, ignore_errors=True)

if __name__ == "__main__":
    raise SystemExit(main())
