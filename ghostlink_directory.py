"""Shared unprivileged CyberGhost directory adapter."""
from __future__ import annotations

import re
import os
import json
import tempfile
import logging
import random
import time
import subprocess
from pathlib import Path
from typing import Any

def parse_table_rows(output: str) -> list[list[str]]:
    rows: list[list[str]] = []

    for line in output.splitlines():
        line = line.strip()

        if not line.startswith("|"):
            continue

        columns = [
            item.strip()
            for item in line.strip("|").split("|")
        ]

        if not columns:
            continue

        if columns[0].lower() in {"no.", "no", "#"}:
            continue

        if not columns[0].isdigit():
            continue

        rows.append(columns)

    return rows


def is_valid_instance_name(instance: str) -> bool:
    return bool(
        re.fullmatch(
            r"[a-z0-9-]+-s\d+-i\d+",
            instance.lower(),
        )
    )


def live_server_pool(servers, limit=5):
    """Only complete live inventories may drive automatic selection."""
    if not servers or any(
        "cached_at" in row or type(row.get("load")) is not int
        or not 0 <= row["load"] <= 100
        or not is_valid_instance_name(row.get("instance", ""))
        for row in servers
    ):
        return []
    return sorted(servers, key=lambda row: (row["load"], row["instance"]))[:limit]


class CyberGhostDirectory:
    def __init__(self, binary: Path, runtime_home: Path, cache_dir: Path | None = None):
        self.binary = binary
        self.runtime_home = runtime_home
        self.cache_dir = cache_dir if cache_dir is not None else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ghostlink" / "directory-v1"

    def _command(self, *arguments: str, timeout: float = 15) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["env", f"HOME={self.runtime_home}", str(self.binary),
             "--openvpn", *arguments],
            timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def _request(self, parser, *arguments: str):
        deadline = time.monotonic() + 50
        last = "deadline exceeded"
        attempts = 0
        for attempt in range(1, 4):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            attempts = attempt
            try:
                result = self._command(*arguments, timeout=min(15, remaining))
            except subprocess.TimeoutExpired:
                last = "request timed out"
            except OSError as exc:
                raise RuntimeError("CyberGhost directory client could not execute.") from exc
            else:
                if result.returncode == 0:
                    try:
                        return parser(result)
                    except RuntimeError:
                        last = "no usable directory rows"
                else:
                    output = (result.stdout + "\n" + result.stderr).lower()
                    if re.search(r"\b999\b", output):
                        last = "upstream error 999"
                    elif "jsondecodeerror" in output:
                        last = "invalid upstream JSON response"
                    elif any(marker in output for marker in ("timed out", "timeout", "connection reset", "temporary failure", "connection refused")):
                        last = "transient network failure"
                    else:
                        raise RuntimeError(f"CyberGhost directory request failed (exit {result.returncode}); not retried.")
            logging.getLogger(__name__).warning("Directory attempt %d/3: %s", attempt, last)
            if attempt < 3:
                delay = 2 ** (attempt - 1) + random.uniform(0, 0.25)
                if time.monotonic() + delay >= deadline:
                    break
                time.sleep(delay)
        raise RuntimeError(f"CyberGhost directory unavailable after {attempts} attempt(s): {last}.")

    def _cached_request(self, parser, *arguments):
        # Separate files avoid lost updates between GUI and CLI writers.
        import hashlib
        key = hashlib.sha256(json.dumps(arguments).encode()).hexdigest()
        path = self.cache_dir / (key + ".json")
        try:
            rows = self._request(parser, *arguments)
        except RuntimeError:
            try:
                entry = json.loads(path.read_text())
                stamp = entry["timestamp"]
                if entry["version"] != 1 or entry["arguments"] != list(arguments) or not isinstance(stamp, (int, float)) or not 0 < stamp <= time.time():
                    raise ValueError("invalid cache metadata")
                # Reuse the live parser to validate cached rows.
                rows = parser(subprocess.CompletedProcess([], 0, entry["output"], ""))
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
                rows = None
            if rows is None:
                raise
            for row in rows:
                row["cached_at"] = stamp
                if "load" in row:
                    row["load"] = None
            if rows and "instance" in rows[0]:
                rows.sort(key=lambda row: row["instance"])
            return rows
        # Store only validated, normalized table data, never raw client output.
        lines = []
        for i, row in enumerate(rows, 1):
            if "code" in row:
                fields = [row["name"], row["code"]]
            elif "instances" in row:
                fields = [row["name"], str(row["instances"]), str(row["load"])]
            else:
                fields = ["server", row["instance"], str(row["load"])]
            lines.append("| " + " | ".join([str(i), *fields]) + " |")
        temporary = None
        try:
            self.cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=self.cache_dir, delete=False) as handle:
                temporary = Path(handle.name)
                json.dump({"version": 1, "arguments": list(arguments), "timestamp": time.time(), "output": "\n".join(lines)}, handle)
            temporary.replace(path)
        except OSError:
            logging.getLogger(__name__).warning("Directory cache write failed")
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        return rows

    def get_countries(self) -> list[dict[str, str]]:
        return self._cached_request(self._parse_countries, "--traffic", "--country-code")

    def _parse_countries(self, result: subprocess.CompletedProcess) -> list[dict[str, str]]:
        countries: list[dict[str, str]] = []

        for row in parse_table_rows(result.stdout):
            if len(row) < 3:
                continue

            name = row[1].strip()
            code = row[2].strip().upper()

            if name and re.fullmatch(r"[A-Z]{2}", code):
                countries.append({
                    "code": code.lower(),
                    "name": name,
                })

        countries.sort(key=lambda item: item["name"].casefold())

        if not countries:
            raise RuntimeError(
                "CyberGhost returned successfully, but no valid "
                "country rows were found."
            )

        return countries

    def get_cities(self, country_code: str) -> list[dict[str, Any]]:
        return self._cached_request(self._parse_cities, "--traffic", "--country-code", country_code.lower())

    def _parse_cities(self, result: subprocess.CompletedProcess) -> list[dict[str, Any]]:
        rows = parse_table_rows(result.stdout)

        cities: list[dict[str, Any]] = []

        for row in rows:
            if len(row) < 4:
                continue

            city_name = row[1].strip()

            try:
                instance_count = int(row[2])

                load = int(
                    row[3].replace("%", "").strip()
                )

            except ValueError:
                continue

            if not city_name or instance_count < 0 or not 0 <= load <= 100:
                continue

            cities.append(
                {
                    "name": city_name,
                    "instances": instance_count,
                    "load": load,
                }
            )

        if not cities:
            raise RuntimeError(
                "CyberGhost returned successfully, but no "
                "valid city rows were found."
            )

        return cities

    def get_servers(self, country_code: str, city: str) -> list[dict[str, Any]]:
        return self._cached_request(self._parse_servers, "--traffic", "--country-code", country_code.lower(), "--city", city.lower())

    def _parse_servers(self, result: subprocess.CompletedProcess) -> list[dict[str, Any]]:
        rows = parse_table_rows(result.stdout)

        servers: list[dict[str, Any]] = []

        # Official client output:
        #
        # | No. | City | Instance | Load |
        #
        # row[1] = City
        # row[2] = Instance
        # row[3] = Load

        for row in rows:
            if len(row) < 4:
                continue

            instance = row[2].strip().lower()

            try:
                load = int(
                    row[3].replace("%", "").strip()
                )

            except ValueError:
                continue

            if not is_valid_instance_name(instance):
                continue

            if not 0 <= load <= 100:
                continue

            servers.append(
                {
                    "instance": instance,
                    "load": load,
                }
            )

        servers.sort(
            key=lambda item: (
                item["load"],
                item["instance"],
            )
        )

        if not servers:
            raise RuntimeError(
                f"No usable server instances were returned "
                "for this city."
            )

        return servers


    # CLI compatibility aliases.
    countries = get_countries
    cities = get_cities
    servers = get_servers
