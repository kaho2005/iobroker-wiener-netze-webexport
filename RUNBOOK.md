# Wiener Netze daily consumption on Linux

The job downloads the portal CSV for both meters and writes daily consumption to an existing InfluxDB 1.x database. Each point in `smartmeter_daily` has the AT identifier as its `meter_id` tag, numeric field `kwh` and string field `tariff` (`tagstrom` or `nachtstrom`). The timestamp is midnight at the beginning of the consumption day in Europe/Vienna. UTC displays can show the previous evening. Reimporting a corrected value for the same meter and day updates the existing point.

## Set up the cron user

The following examples use an application directory of `/opt/wn-export` and a Linux user with a writable home directory. Use Python 3.10 or later, system time zone data and a Linux distribution supported by Playwright. Install the browser under the account that will run cron.

```sh
cd /opt/wn-export
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
install -d -m 700 "$HOME/.config/wn-export"
install -m 600 config.example.ini "$HOME/.config/wn-export/config.ini"
touch "$HOME/.config/wn-export/credentials"
chmod 600 "$HOME/.config/wn-export/credentials"
```

If Playwright reports missing system libraries, have the server administrator install the Chromium OS dependencies with `.venv/bin/python -m playwright install-deps chromium`.

In `config.ini`, replace each sample AT identifier with the full identifier **before the parentheses** in its CSV header. Assign day and night from the portal's meter details. Set the InfluxDB base URL and existing database name. Use HTTPS if sending credentials across a network.

In the private `credentials` file, set shell-quoted environment variables for the portal and, if enabled, InfluxDB authentication. The database user needs write permission on the configured database. This file is sourced by the shell, so quote its values as shell literals.

```sh
export WN_USERNAME='your portal login'
export WN_PASSWORD='your portal password'
export INFLUX_USERNAME='your database user'
export INFLUX_PASSWORD='your database password'
```

Omit both InfluxDB variables for a database with authentication disabled.

## Verify the first run

```sh
cd /opt/wn-export
. "$HOME/.config/wn-export/credentials"
cfg="$HOME/.config/wn-export/config.ini"
.venv/bin/python webexport.py --config "$cfg" --csv /path/to/your/two-meter-export.csv --dry-run
.venv/bin/python webexport.py --config "$cfg" --dry-run
.venv/bin/python webexport.py --config "$cfg"
```

The first command using `--dry-run` checks a saved CSV. The next exercises login, export and parsing. The final command writes the validated batch. For backfill, pass `--csv` with a saved two-meter export covering the missing dates. The anonymized project example uses identical header identifiers and intentionally fails the identity check.

Compare both series for a known day with the portal, then run the import again and check the same timestamps. This InfluxQL query shows recent values per meter in Austrian local time.

```sql
SELECT "kwh", "tariff" FROM "smartmeter_daily"
GROUP BY "meter_id" ORDER BY time DESC LIMIT 7 tz('Europe/Vienna')
```

## Schedule the download

Example user crontab entry (07:15 in the server's time zone). The lock prevents overlapping scheduled imports. Cron invokes the virtual environment directly and records failures via its usual output handling.

```cron
15 7 * * * . "$HOME/.config/wn-export/credentials" && flock -n "$HOME/.config/wn-export/job.lock" /opt/wn-export/.venv/bin/python /opt/wn-export/webexport.py --config "$HOME/.config/wn-export/config.ini"
```

The default window covers the previous seven completed Vienna calendar days and can be changed with `lookback_days` (1–31). The job prints how many of the expected daily values were available. Blank values are skipped and can be filled by a later run. A complete absence of values, ambiguous meter identities, malformed data or a failed write produces a nonzero exit. If a database write reports an error, resolve the underlying issue and rerun the same interval. Disable the crontab entry to stop further imports.

## Portal controls

The browser follows the account login and the portal's **Verbrauchsdaten → Datenexport** workflow. It selects daily values and both configured meters. The public manual shows the form and export operation. Verify the current authenticated interface once with the portal dry run. [Wiener Netze portal guide, pp. 24–25](https://www.wienernetze.at/o/document/wienernetze/smartmeter_b2c-handbuch_final#page=24)

If a control changes, set `headless = false` under `[portal]` on a machine with a graphical session, then repeat the dry run to see where it stops. Adjust `timeout_seconds` under `[portal]` for slow responses. The optional `[selectors]` section accepts Playwright locator strings for individual controls. Login controls are `login_entry` (optional first click), `username`, `username_next` (optional next click), `password` and `sign_in`. Export controls are `menu`, `export_page`, `start_date`, `end_date`, `value_type`, `daily_option`, `meter_checkbox` and `export_button`. A custom meter checkbox selector must contain the literal placeholder `{meter_id}` and match one checkbox per identifier.

The InfluxDB writer uses a single line-protocol POST to the v1 write endpoint with second precision. A successful write returns HTTP 204. [InfluxDB 1.x write API](https://docs.influxdata.com/influxdb/v1/api/write/)
