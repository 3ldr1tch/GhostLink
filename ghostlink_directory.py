"""Shared unprivileged CyberGhost directory adapter."""
from __future__ import annotations

import re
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


class CyberGhostDirectory:
    def __init__(self, binary: Path, runtime_home: Path):
        self.binary = binary
        self.runtime_home = runtime_home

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

    def get_countries(self) -> list[dict[str, str]]:
        return self._request(self._parse_countries, "--traffic", "--country-code")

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
        return self._request(self._parse_cities, "--traffic", "--country-code", country_code.lower())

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

            if not city_name:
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
        return self._request(self._parse_servers, "--traffic", "--country-code", country_code.lower(), "--city", city.lower())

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
