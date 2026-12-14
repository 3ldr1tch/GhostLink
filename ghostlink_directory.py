"""Shared unprivileged CyberGhost directory adapter."""
from __future__ import annotations

import re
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

    def _command(
        self,
        *arguments: str,
        timeout: int = 90,
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "env",
                f"HOME={self.runtime_home}",
                str(self.binary),
                "--openvpn",
                *arguments,
            ],
            timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def get_countries(self) -> list[dict[str, str]]:
        result = self._command(
            "--traffic",
            "--country-code",
        )

        if result.returncode != 0:
            combined = "\n".join(
                value
                for value in (
                    result.stdout.strip(),
                    result.stderr.strip(),
                )
                if value
            )
            raise RuntimeError(
                combined
                or "CyberGhost could not retrieve the country list."
            )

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

    def get_cities(
        self,
        country_code: str,
    ) -> list[dict[str, Any]]:
        result = self._command(
            "--traffic",
            "--country-code",
            country_code.lower(),
        )

        if result.returncode != 0:
            combined = "\n".join(
                value
                for value in (
                    result.stdout.strip(),
                    result.stderr.strip(),
                )
                if value
            )

            if "JSONDecodeError" in combined:
                raise RuntimeError(
                    "CyberGhost did not return usable location "
                    "data for this country.\n\n"
                    "This may mean the country currently has no "
                    "CyberGhost traffic locations, or the "
                    "CyberGhost directory API returned an "
                    "invalid/transient response."
                )

            raise RuntimeError(
                combined
                or "CyberGhost could not validate this country."
            )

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

    def get_servers(
        self,
        country_code: str,
        city: str,
    ) -> list[dict[str, Any]]:
        result = self._command(
            "--traffic",
            "--country-code",
            country_code.lower(),
            "--city",
            city.lower(),
        )

        if result.returncode != 0:
            combined = "\n".join(
                value
                for value in (
                    result.stdout.strip(),
                    result.stderr.strip(),
                )
                if value
            )

            raise RuntimeError(
                combined
                or "CyberGhost could not retrieve servers."
            )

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
                f"for {city}."
            )

        return servers


    # CLI compatibility aliases.
    countries = get_countries
    cities = get_cities
    servers = get_servers

