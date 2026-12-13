"""Import Wiener Netze daily consumption from the portal or a saved CSV."""

import argparse
import configparser
import csv
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from importer import read_points, write_points


def run(args) -> None:
    config = configparser.ConfigParser(interpolation=None)
    with args.config.open(encoding="utf-8-sig") as stream:
        config.read_file(stream)
    meters = {}
    for role in ("tagstrom", "nachtstrom"):
        meter_id = config.get("meters", role).strip()
        if not re.fullmatch(r"AT[A-Z0-9]+", meter_id) or meter_id in meters:
            raise ValueError("Configure two distinct AT identifiers in [meters].")
        meters[meter_id] = role

    if args.csv:
        points = read_points(args.csv, meters)
    else:
        from portal import download_csv

        days = config.getint("portal", "lookback_days", fallback=7)
        if not 1 <= days <= 31:
            raise ValueError("Configure lookback_days between 1 and 31.")
        now = datetime.now(ZoneInfo("Europe/Vienna"))
        today = now.date()
        start, end = today - timedelta(days=days), today - timedelta(days=1)
        print(f"{now.isoformat(timespec='seconds')}: downloading {start} through {end}.", flush=True)
        with tempfile.TemporaryDirectory(prefix="wn-export-") as directory:
            path = Path(directory) / "daily.csv"
            download_csv(path, start, end, list(meters), config)
            points = read_points(path, meters, start, end)
        print(f"{start} through {end}: {len(points)} of {days * 2} daily values available.")

    if args.dry_run:
        print(f"Validated {len(points)} daily values (dry run).")
        return
    write_points(points, config.get("influxdb", "url"), config.get("influxdb", "database"),
                 os.environ.get("INFLUX_USERNAME"), os.environ.get("INFLUX_PASSWORD"))
    print(f"Wrote {len(points)} daily values.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="path to the local INI file")
    parser.add_argument("--csv", type=Path, help="read a saved two-meter export")
    parser.add_argument("--dry-run", action="store_true", help="validate without writing to InfluxDB")
    try:
        run(parser.parse_args(argv))
    except configparser.Error:
        print("Invalid INI file or missing configuration option.", file=sys.stderr)
    except ZoneInfoNotFoundError:
        print("Install IANA time zone data for Europe/Vienna.", file=sys.stderr)
    except (csv.Error, OSError, RuntimeError, ValueError) as error:
        print(f"Import failed: {error}", file=sys.stderr)
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
