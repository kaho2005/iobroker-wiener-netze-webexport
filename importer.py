"""Import Wiener Netze daily consumption CSVs into InfluxDB 1.x."""

import base64
import csv
import http.client
import math
import re
from datetime import date, datetime, time
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo


METER_HEADER = re.compile(r"(AT[A-Z0-9]+)\s+(?:\([^()]*\)\s*)?-\s*Verbrauch\s*\[kWh\]")
KWH_VALUE = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+),[0-9]+|[0-9]+")


def _meter_columns(header: list[str], meters: dict[str, str]) -> dict[int, str]:
    if len(meters) != 2 or set(meters.values()) != {"tagstrom", "nachtstrom"}:
        raise ValueError("Configure distinct day and night meter IDs.")
    if not header or header[0].strip() != "Datum":
        raise ValueError("Expected a daily consumption CSV starting with Datum.")

    columns = {}
    seen = set()
    for index, cell in enumerate(header[1:], 1):
        if not cell.strip():
            continue
        match = METER_HEADER.fullmatch(cell.strip())
        if not match:
            raise ValueError(f"Unexpected CSV header in column {index + 1}.")
        meter_id = match.group(1)
        if meter_id in seen:
            raise ValueError("Repeated meter ID in CSV header.")
        if meter_id not in meters:
            raise ValueError(f"Unconfigured meter in column {index + 1}.")
        columns[index] = meter_id
        seen.add(meter_id)
    if seen != set(meters):
        raise ValueError("Export must contain both configured meters.")
    return columns


def read_points(
    path: Path, meters: dict[str, str], start: date | None = None, end: date | None = None
) -> list[str]:
    """Validate the entire export before returning any line protocol for writing."""
    timezone = ZoneInfo("Europe/Vienna")
    points = []
    seen_dates = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, delimiter=";", strict=True)
        header = next(rows, [])
        columns = _meter_columns(header, meters)
        required_width = max(columns) + 1
        for row in rows:
            cells = [index for index, value in enumerate(row) if value.strip()]
            if not cells:
                continue
            number = rows.line_num
            # Empty trailing fields can vary. A row with readings must include both meter positions.
            if (len(row) < required_width and cells != [0]) or cells[-1] >= len(header):
                meter_positions = ", ".join(str(index + 1) for index in columns)
                populated_positions = ", ".join(str(index + 1) for index in cells)
                raise ValueError(
                    f"Unexpected columns on CSV line {number}: header has {len(header)} fields, "
                    f"row has {len(row)}; meter fields: {meter_positions}; "
                    f"nonempty fields: {populated_positions}."
                )
            try:
                day = datetime.strptime(row[0].strip(), "%d.%m.%Y").date()
            except ValueError:
                raise ValueError(f"Invalid date on CSV line {number}.") from None
            if (start and day < start) or (end and day > end):
                raise ValueError(f"Date outside requested interval on CSV line {number}.")
            if day in seen_dates:
                raise ValueError(f"Repeated date on CSV line {number}.")
            seen_dates.add(day)
            timestamp = int(datetime.combine(day, time.min, timezone).timestamp())
            for index in cells:
                if index == 0:
                    continue
                if index not in columns:
                    raise ValueError(f"Value in unlabeled column {index + 1} on CSV line {number}.")
                value = row[index].strip()
                if not KWH_VALUE.fullmatch(value):
                    raise ValueError(f"Invalid consumption on CSV line {number}.")
                amount = value.replace(".", "").replace(",", ".")
                if not math.isfinite(float(amount)):
                    raise ValueError(f"Consumption exceeds numeric range on CSV line {number}.")
                meter_id = columns[index]
                points.append(
                    f'wiener-netze.{meter_id}.daily.kwh,meter_id={meter_id} '
                    f'kwh={amount},tariff="{meters[meter_id]}" {timestamp}'
                )
    if not points:
        raise ValueError("Export contains no daily consumption values.")
    return points


def write_points(
    points: list[str], url: str, database: str, username: str | None = None,
    password: str | None = None,
) -> None:
    """Write one validated batch to the configured existing InfluxDB database."""
    target = urlsplit(url)
    if (target.scheme not in {"http", "https"} or not target.hostname
            or target.username is not None or target.query or target.fragment):
        raise ValueError("Use an HTTP(S) InfluxDB base URL without credentials or query.")
    if not database.strip() or not points:
        raise ValueError("Database and a nonempty batch of points are required.")
    if bool(username) != bool(password):
        raise ValueError("Supply both InfluxDB authentication parameters or neither.")
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if username:
        token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    query = urlencode({"db": database, "precision": "s"})
    path = f"{target.path.rstrip('/')}/write?{query}"
    client = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
    connection = client(target.hostname, target.port, timeout=30)
    try:
        connection.request("POST", path, "\n".join(points).encode(), headers)
        response = connection.getresponse()
        if response.status != 204:
            raise RuntimeError(f"InfluxDB write returned HTTP {response.status}.")
    except (OSError, http.client.HTTPException):
        raise RuntimeError("InfluxDB write failed during the HTTP connection.") from None
    finally:
        connection.close()
