# Wiener Netze daily consumption on Linux

The job downloads the portal CSV for both meters and writes daily consumption to an existing InfluxDB 1.x database. Each meter has a measurement named `wiener-netze.<AT identifier>.daily.kwh`. Each point has the AT identifier as its `meter_id` tag, numeric field `kwh` and string field `tariff` (`tagstrom` or `nachtstrom`). The timestamp is midnight at the beginning of the consumption day in Europe/Vienna. UTC displays can show the previous evening. Reimporting a corrected value for the same meter and day updates the existing point.

## Clone the tested version

Use your Linux account and an application directory such as `$HOME/wn-export`. Set `repo_source` to the authorized Git remote URL or the absolute path to the Git bundle. Set `tested_commit` to the commit in the handover.

```sh
git clone "$repo_source" "$HOME/wn-export"
cd "$HOME/wn-export"
git switch --detach "$tested_commit"
git rev-parse HEAD
```

## Set up a local CSV import

The CSV path needs Python 3.10 or later and system time zone data for Europe/Vienna. Create a local configuration under your Linux account.

```sh
python3 -m venv .venv
install -d -m 700 "$HOME/.config/wn-export"
cfg="$HOME/.config/wn-export/config.ini"
if [ ! -e "$cfg" ]; then
    install -m 600 config.example.ini "$cfg"
fi
```

In `config.ini`, replace each sample AT identifier with the full identifier **before the parentheses** in its CSV header. Assign day and night from the portal's meter details. Set the InfluxDB base URL and existing database name. Use HTTPS if sending credentials across a network.

Use a saved export that contains both meters and verify it locally first.

```sh
.venv/bin/python webexport.py --config "$cfg" --csv /path/to/your/two-meter-export.csv --dry-run
```

For the first write, configure `INFLUX_USERNAME` and `INFLUX_PASSWORD` in the local environment if database authentication is enabled. The database user needs write permission on the configured database. Then import the same CSV.

```sh
.venv/bin/python webexport.py --config "$cfg" --csv /path/to/your/two-meter-export.csv
```

For backfill, pass `--csv` with a saved two-meter export covering the missing dates. The anonymized project example uses identical header identifiers and intentionally fails the identity check.

Compare both series for a known day with the portal, then run the import again and check the same timestamps. This InfluxQL query shows recent values per meter in Austrian local time.

```sql
SELECT "kwh", "tariff" FROM /^wiener-netze\.AT[A-Z0-9]+\.daily\.kwh$/
ORDER BY time DESC LIMIT 7 tz('Europe/Vienna')
```

## Set up browser downloads after approval

Use a Linux distribution supported by Playwright. Install the browser under the account that will run the job.

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
touch "$HOME/.config/wn-export/credentials"
chmod 600 "$HOME/.config/wn-export/credentials"
```

If Playwright reports missing system libraries, have the server administrator install the Chromium OS dependencies with `.venv/bin/python -m playwright install-deps chromium`.

In the private `credentials` file, set shell-quoted environment variables for the portal and, if enabled, InfluxDB authentication. This file is sourced by the shell, so quote its values as shell literals.

```sh
export WN_USERNAME='your portal login'
export WN_PASSWORD='your portal password'
export INFLUX_USERNAME='your database user'
export INFLUX_PASSWORD='your database password'
```

Omit both InfluxDB variables for a database with authentication disabled. Verify the browser download from the target host with a dry run.

```sh
. "$HOME/.config/wn-export/credentials"
cfg="$HOME/.config/wn-export/config.ini"
.venv/bin/python webexport.py --config "$cfg" --dry-run
```

## Schedule the download

Example user crontab entry (07:15 in the server's time zone). The lock prevents overlapping scheduled imports. Cron invokes the virtual environment directly and records failures via its usual output handling.

```cron
15 7 * * * . "$HOME/.config/wn-export/credentials" && flock -n "$HOME/.config/wn-export/job.lock" "$HOME/wn-export/.venv/bin/python" "$HOME/wn-export/webexport.py" --config "$HOME/.config/wn-export/config.ini"
```

The default window covers the previous seven completed Vienna calendar days and can be changed with `lookback_days` (1–31). The job prints how many of the expected daily values were available. Blank values are skipped and can be filled by a later run. A complete absence of values, ambiguous meter identities, malformed data or a failed write produces a nonzero exit. If a database write reports an error, resolve the underlying issue and rerun the same interval. Disable the crontab entry to stop further imports.

## Portal controls

The browser follows the account login and the portal's **Verbrauchsdaten → Datenexport** workflow. In the export wizard it selects **Tageswerte**, checks both configured meters, enters the date range and clicks **Daten exportieren**. Verify the download from the intended host with the portal dry run.

The login flow handles the logwien email page and its **Weiter** button before entering the password. If a control changes, set `headless = false` under `[portal]` on a machine with a graphical session, then repeat the dry run to see where it stops. Adjust `timeout_seconds` under `[portal]` for slow responses. The optional `[selectors]` section accepts Playwright locator strings for individual controls. Login controls are `login_entry` (optional first click), `username`, `username_next` (the button between email and password), `password` and `sign_in`. Export controls are `menu`, `export_page`, `start_date`, `end_date`, `value_type`, `daily_option`, `meter_checkbox` and `export_button`. A custom meter checkbox selector must contain the literal placeholder `{meter_id}` and match one checkbox per identifier.

The browser runs actions sequentially with a fixed delay of 1,500 milliseconds, configurable via `action_pause_ms` in `[portal]`. Each run attempts login once. The public demo may require a browser challenge. If the scheduled login requires human verification, the job exits with a portal error and produces no import. Run the portal dry run from the intended host before enabling cron.

The InfluxDB writer uses a single line-protocol POST to the v1 write endpoint with second precision. A successful write returns HTTP 204. [InfluxDB 1.x write API](https://docs.influxdata.com/influxdb/v1/api/write/)
