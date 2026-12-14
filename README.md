# GhostLink

**An unofficial native Linux frontend for CyberGhost VPN.**

The project uses the official CyberGhost Linux client as a **live server-directory source** and uses **NetworkManager/OpenVPN** for the actual VPN connection. It is intended for Linux users who want convenient city/server selection without relying on CyberGhost's graphical client.

> This project is not affiliated with, endorsed by, or maintained by CyberGhost. CyberGhost is a trademark of its respective owner.

## Features

- Country and city selection
- Live CyberGhost server enumeration
- Individual server selection with current load
- Automatic selection from the five lowest-load valid servers
- Exact `*.cg-dialup.net` server targeting
- NetworkManager/OpenVPN transport
- Terminal client and PySide6 GUI
- Public IP, tunnel IP, hostname, and endpoint information
- Defensive validation of CyberGhost instance names and load values
- Safe NetworkManager mutation that changes **only** `vpn.data["remote"]`

## Installation (experimental multi-distro installer)

Clone the repository and run `./install.sh` as your normal desktop user. The installer supports Arch-family, Fedora-family and Debian/Ubuntu-family systems. It asks before installing system packages. On other distributions, install the requirements manually and run `./install.sh --skip-system`.

GhostLink is copied to `$XDG_DATA_HOME/ghostlink` (default `~/.local/share/ghostlink`). It uses system PySide6 when available, otherwise a dedicated virtual environment with PySide6 from PyPI. The application menu and `~/.local/bin/ghostlink` and `ghostlink-cli` shortcuts are installed for the current user. Quit the running application before installing or updating. Run the installer again from an updated checkout to upgrade. Run `./uninstall.sh` from the checkout to remove the managed installation; VPN profiles, credentials and system packages are preserved.

The installer does not install the proprietary CyberGhost client, change NetworkManager settings, or create VPN profiles. Complete the setup below before connecting. Distribution support is provisional until tested on actual desktops. PySide6 wheels may not be available for every Python version or architecture.

## Requirements

You need:

- Linux
- Python 3
- NetworkManager and `nmcli`
- NetworkManager OpenVPN support
- OpenVPN
- `curl` for public-IP display
- A valid CyberGhost account
- The official CyberGhost Linux client, authenticated/setup (for live directory discovery)
- An existing working CyberGhost NetworkManager OpenVPN profile
- PySide6 only if using the GUI

The project does **not** include or redistribute CyberGhost's client, credentials, certificates, private keys, or OpenVPN configuration.

### Arch / Garuda

A typical package set is:

```text
networkmanager
networkmanager-openvpn
openvpn
curl
python
pyside6
```

Install these using your normal Arch package-management workflow.

Other distributions use different package names; look for NetworkManager's OpenVPN plugin, OpenVPN, Python 3, curl, and PySide6.

## Setup

### 1. Install and set up CyberGhost's official Linux client

Download the official Linux client directly from CyberGhost and complete its normal account/device setup.

This project intentionally does not implement CyberGhost authentication. If you already have a working saved NetworkManager VPN profile, the official executable is not required for saved-endpoint activation.

### 2. Create a working NetworkManager CyberGhost profile

Import or create a CyberGhost OpenVPN connection in NetworkManager and verify that it connects normally before using this project.

The default profile name expected by the switcher is:

```text
CyberGhost - Dynamic
```

You can use a different profile without editing the program:

```text
CG_SWITCHER_NM_PROFILE="My CyberGhost VPN" ./ghostlink-cli.py
```

The same environment variable works with the GUI.

### 3. Make the scripts executable

```text
chmod +x ghostlink-cli.py
chmod +x ghostlink-gui.py
```

### 4. CyberGhost binary discovery

The switcher looks for `cyberghostvpn` in:

1. `CYBERGHOST_BIN`
2. `$PATH`
3. `/usr/bin`
4. `/usr/local/bin`
5. `/opt/cyberghost`
6. `/usr/local/cyberghost`
7. CyberGhost extraction directories under `~/cg-inspect`
8. Matching downloads under `~/Downloads`

For a nonstandard location:

```text
CYBERGHOST_BIN="/path/to/cyberghostvpn" ./ghostlink-cli.py
```

## Terminal usage

Run:

```text
./ghostlink-cli.py
```

The terminal workflow is:

```text
Country
   ↓
live CyberGhost city query
   ↓
City
   ↓
live CyberGhost server query
   ↓
Automatic or exact server
   ↓
NetworkManager remote change
   ↓
OpenVPN connection
```

Automatic mode randomly selects one server from the five currently lowest-load valid servers. Loads outside `0–100%` and malformed instance names are ignored.

## GUI usage

Run:

```text
./ghostlink-gui.py
```

Select a country, city, and either **Automatic** or an exact server, then press **Connect**.

Closing the GUI does not intentionally disconnect an already active NetworkManager VPN connection.

## Architecture

GhostLink deliberately separates server discovery from VPN transport.

### Server directory

The official CyberGhost Linux executable is invoked to obtain live location/server information. The switcher parses its country/city/server tables.

Directory queries run unprivileged as the current user. The switcher supplies its temporary runtime `HOME` to the official client but does not use `sudo` for country, city, or server discovery.

The application does not reimplement CyberGhost account authentication or directly maintain CyberGhost account tokens.

### VPN transport

NetworkManager and its OpenVPN plugin own the actual VPN connection.

The switcher reuses an already configured NetworkManager profile and changes only its `remote` VPN-data dictionary entry.

An instance such as:

```text
dallas-s409-i10
```

maps to:

```text
dallas-s409-i10.cg-dialup.net:443
```

### Why `vpn.data` is not reconstructed

`nmcli` serializes and escapes NetworkManager dictionary properties. Reading the entire serialized `vpn.data` value and writing it back can compound escaping. Values such as:

```text
AES-256-GCM\:AES-128-GCM\:AES-256-CBC
```

can consequently become corrupted.

The current implementation therefore uses NetworkManager's multi-value property operations:

```text
-vpn.data remote
+vpn.data remote=<hostname>:443
```

It then takes before/after snapshots and verifies that every non-`remote` VPN-data entry remains unchanged. If that safety check fails, VPN activation is not attempted.

## Security model

The switcher follows several intentional boundaries:

- It does not ask for or store your CyberGhost password.
- It does not implement CyberGhost authentication.
- It does not package CyberGhost's executable.
- It does not package certificates, private keys, `.ovpn` files, JWTs, or account/device secrets.
- It does not need to read your private-key contents.
- NetworkManager remains responsible for VPN credentials and activation.
- The official CyberGhost client remains responsible for CyberGhost account/device access.
- A temporary runtime `HOME` is used when querying the official client and is removed when the process exits.
- Server instance names must match the expected CyberGhost instance format.
- Reported server loads outside `0–100` are rejected.
- The application changes only the NetworkManager `remote` dictionary entry and verifies that other VPN-data keys were not changed.

CyberGhost location/server discovery runs as the current user and does not invoke the official CyberGhost executable with `sudo`. NetworkManager remains responsible for VPN activation and for any authorization required by the system's NetworkManager/Polkit configuration.

## Country availability

The country selector is populated live using the official Linux client command `--traffic --country-code`. No static country catalog is required.

Selecting a country causes the official CyberGhost client to query current availability. A failed query is not permanently interpreted as proof that a country is unsupported because API/transient failures can produce similar errors.

The GUI may cache previous successful country validations for convenience, but cached validation is not treated as proof of current availability.

## Troubleshooting

### `CyberGhost client not found`

Set its path explicitly:

```text
CYBERGHOST_BIN="/full/path/to/cyberghostvpn" ./ghostlink-cli.py
```

Make sure the executable has execute permission.

### NetworkManager profile not found

List profiles:

```text
nmcli connection show
```

Either name the working profile `CyberGhost - Dynamic` or set:

```text
CG_SWITCHER_NM_PROFILE="Your Profile Name"
```

### `Connection activation failed: Unknown reason`

NetworkManager often puts the useful OpenVPN error in its journal:

```text
sudo journalctl -u NetworkManager --since '-2 minutes' --no-pager | tail -100
```

You can also manually test the profile:

```text
nmcli connection up 'CyberGhost - Dynamic'
```

### `Unsupported cipher in --data-ciphers`

Inspect the current VPN data:

```text
nmcli --escape no -g vpn.data connection show 'CyberGhost - Dynamic'
```

A valid cipher list may look like:

```text
data-ciphers = AES-256-GCM\:AES-128-GCM\:AES-256-CBC
```

If it contains a large number of repeated backslashes, the profile may have been damaged by a tool that round-tripped serialized `vpn.data`. Restore the profile from a known-good configuration before using the switcher.

Current versions of this project do not reconstruct `vpn.data`.

### Country query fails or returns JSON errors

CyberGhost's directory/API may fail transiently, and some ISO countries may not have current CyberGhost locations.

Retry later or select another country. The switcher intentionally does not permanently classify a failed country query as unsupported.

### Server list contains strange load values

The switcher rejects loads below `0%` or above `100%`.

### Check the active endpoint

```text
nmcli --escape no -g vpn.data connection show 'CyberGhost - Dynamic'
```

### Check your public IPv4 address

```text
curl -4 https://ifconfig.me
```

### Inspect tunnel interfaces

```text
ip -4 addr
```

## Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `CYBERGHOST_BIN` | Explicit path to the official CyberGhost executable | Auto-discovered |
| `CG_SWITCHER_NM_PROFILE` | NetworkManager VPN profile to reuse | `CyberGhost - Dynamic` |

## Project files

```text
ghostlink-cli.py       Terminal client
ghostlink-gui.py   PySide6 GUI
README.md            Documentation
LICENSE              MIT license
.gitignore           Private/generated-file exclusions
```

## Publishing / contribution safety

Do not commit or redistribute:

- CyberGhost passwords
- JWTs or authentication tokens
- account/device secrets
- private keys
- client certificates from your account
- `.ovpn` files containing private configuration
- `/usr/local/cyberghost/openvpn/`
- downloaded or extracted proprietary CyberGhost client files
- personal NetworkManager connection files

Before committing changes, inspect the staged diff and run a secret scan appropriate for your development workflow.

## Disclaimer

GhostLink is an unofficial community project and is not affiliated with, endorsed by, sponsored by, or maintained by CyberGhost.

A valid CyberGhost account and a working NetworkManager VPN profile are required. The official CyberGhost Linux client is required for live directory discovery. CyberGhost and related marks belong to their respective owner.

This software is provided without warranty. You are responsible for reviewing the software, protecting your credentials and private key material, complying with CyberGhost's applicable terms, and verifying that your VPN connection behaves as expected.

## KDE / system tray

Run `python install-launcher.py` from the checkout to install an application-menu launcher with an original ghost icon. Pin it from the application menu. To start minimized at login, run `python install-launcher.py --autostart`; remove `ghostlink.desktop` from your XDG autostart directory to disable it. The tray polls NetworkManager every three seconds. Closing the window hides it when a tray is available; Quit leaves the VPN connected. A second launch reports that the application is already running. Without a system tray the normal window remains available.

## Command shortcuts

The launcher installer also creates `ghostlink` and `ghostlink-cli` in `~/.local/bin`. Add that directory to your PATH if necessary. Existing `CG_SWITCHER_NM_PROFILE` and `CYBERGHOST_BIN` settings remain supported. Existing cache and single-instance lock names are retained for compatibility.

### Connect without live discovery

If CyberGhost's directory is unavailable, use **Connect Saved Endpoint** in the GUI without waiting for directory discovery, or run `ghostlink-cli --connect-saved` (from a checkout: `python3 ghostlink-cli.py --connect-saved`). This activates the existing NetworkManager profile without changing its saved remote or other settings. If already active, it leaves the VPN connected. Neither saved-endpoint interface requires the official directory client. A working saved VPN profile is still required. This does not guarantee that a saved server remains available.

The GUI and CLI share `ghostlink_directory.py` for live OpenVPN traffic directory requests and parsing. Keep this module alongside both entry points when running from a checkout. Explicit protocol selection does not guarantee upstream availability.

Directory discovery retries known transient failures and unusable responses up to three attempts, with 15-second request timeouts, a 50-second operation budget, and exponential backoff with jitter. Unknown nonzero exits are not retried. Attempt diagnostics omit raw client output. Saved endpoint connectivity is unchanged.

Directory discovery writes validated snapshots to `$XDG_CACHE_HOME/ghostlink/directory-v1/` (default `~/.cache/ghostlink/directory-v1/`). Each query has an independent atomic JSON snapshot. Live requests are always attempted first; on failure, cached entries are marked as unverified. Cached city and server loads are returned as unknown and automatic lowest-load selection requires a complete live server inventory. Directory and VPN operations run independently. An explicitly set invalid `CYBERGHOST_BIN` disables discovery rather than falling back to another executable; saved-endpoint connectivity remains independent. Cached endpoints may no longer be available. No credentials are stored in these snapshots.

Remote updates modify only the NetworkManager remote entry. If an update fails, GhostLink attempts to restore and verify the original VPN data. If restoration cannot be verified, inspect the profile manually before reconnecting. GhostLink does not activate the profile as part of a failed update. This is not a kill switch or comprehensive DNS leak protection.
