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

## Update an existing Git installation

On `grafana`, use the existing SSH clone at `/root/wn-export`. Fetch `master`, then check out the commit you intend to deploy. `FETCH_HEAD` below is the commit fetched from `master` in that command. Check the resulting hash against the Git handover before running an import.

```bash
cd /root/wn-export &&
git status --short --branch &&
git fetch origin master &&
git switch --detach FETCH_HEAD &&
git rev-parse HEAD
```

The deployed measurement format was introduced in `d4fd48ae1b7f264c4dad04be6c53ead8b3d8ef10`. Documentation-only commits can be checked out without rebuilding the virtual environment or the portal image. The portal image contains the Python sources copied at build time. Rebuild it when deploying changes to those sources.

On `grafana`, run `bash /root/wn-export/deploy-portal.sh` as `root` after checking out the tested GitHub commit. It uses the existing local `localhost/wn-export:d4fd48a` image and the checked-out commit's Python files. After a successful startup check, it backs up `run-portal` and installs the launcher from the same commit under the cron job's lock. The next scheduled run uses the new image. The startup check prints the program's help without opening the portal. The initial setup below documents how to build the local base image.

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

On RHEL 8.10, install `python3.12` through AppStream and use `python3.12 -m venv .venv`. The existing installation on `grafana` already uses Python 3.12 and `/root/wn-export/config.ini`. [Red Hat RHEL 8.10 release notes](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/8/html/8.10_release_notes/new-features)

Use a saved export that contains both meters and verify it locally first.

```sh
.venv/bin/python webexport.py --config "$cfg" --csv /path/to/your/two-meter-export.csv --dry-run
```

For the first write, configure `INFLUX_USERNAME` and `INFLUX_PASSWORD` in the local environment if database authentication is enabled. The database user needs write permission on the configured database. Then import the same CSV.

```sh
.venv/bin/python webexport.py --config "$cfg" --csv /path/to/your/two-meter-export.csv
```

### Backfill saved files on `grafana`

Import one export at a time. Each CSV must contain Tageswerte and both configured AT identifiers. For overlapping exports, import the preferred version last. The importer reads the CSV in place and leaves it available for repeat imports. The anonymized project example uses identical header identifiers and intentionally fails the identity check.

```bash
cd /root/wn-export
csv='/absolute/path/to/Tageswerte-November.csv'
.venv/bin/python webexport.py --config config.ini --csv "$csv" --dry-run
```

After the expected number of values is reported, use the stored local credentials if already configured. Run the same two steps with a new `csv` path for each additional export.

```bash
(
  . /root/.config/wn-export/portal.env &&
  .venv/bin/python webexport.py --config config.ini --csv "$csv"
)
```

If the credentials file has not been created, enter the InfluxDB credentials for this import. The password prompt is hidden and the exported variables are scoped to this block.

```bash
(
  IFS= read -r -p 'InfluxDB user: ' INFLUX_USERNAME || exit 1
  IFS= read -r -s -p 'InfluxDB password: ' INFLUX_PASSWORD || exit 1
  printf '\n'
  export INFLUX_USERNAME INFLUX_PASSWORD
  .venv/bin/python webexport.py --config config.ini --csv "$csv"
)
```

Compare both series for a known day with the portal, then run the import again and check the same timestamps. This InfluxQL query shows recent values per meter in Austrian local time.

```sql
SELECT "kwh", "tariff" FROM /^wiener-netze\.AT[A-Z0-9]+\.daily\.kwh$/
ORDER BY time DESC LIMIT 7 tz('Europe/Vienna')
```

When checking a historical backfill, filter that query to the CSV's time range before `ORDER BY`. Compare the two measurement names, tariffs, timestamps, and kWh values with the export. For a retry, compare the same result and run `SELECT COUNT("kwh")` over the same measurements and time range before and after the retry.

## Portal automation on RHEL 8.10

On `grafana`, the manual importer runs in the host virtual environment. For browser automation use a Podman image with the Playwright-supported Ubuntu 24.04 browser dependencies. The container runs as `pwuser`. It uses host networking to reach the existing `http://localhost:8086` endpoint and reads `/root/wn-export/config.ini` over standard input. [Playwright image documentation](https://playwright.dev/python/docs/docker) · [Podman host networking](https://docs.podman.io/en/v4.6.1/markdown/podman-run.1.html#network-mode-net)

### Build the portal image once

Run the RHEL setup as `root` on the existing installation. Use `podman image exists localhost/wn-export:d4fd48a` to check for an existing build of this revision. The build context contains the three tracked Python files from the verified application commit. Podman removes each run's container at exit and retains the image across reboots. `podman info --format '{{.Store.GraphRoot}}'` shows Podman's local storage directory.

```bash
dnf install podman cronie

(
  set -euo pipefail
  build_dir=$(mktemp -d)
  trap 'rm -rf -- "$build_dir"' EXIT

  git -C /root/wn-export archive d4fd48ae1b7f264c4dad04be6c53ead8b3d8ef10 \
    importer.py portal.py webexport.py | tar -xf - -C "$build_dir"

  cat > "$build_dir/Containerfile" <<'EOF'
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble
RUN python -m pip install --no-cache-dir playwright==1.64.1
WORKDIR /app
COPY importer.py portal.py webexport.py ./
USER pwuser
ENTRYPOINT ["python", "/app/webexport.py", "--config", "/dev/stdin"]
EOF

  podman build -t localhost/wn-export:d4fd48a "$build_dir"
)
```

### Save the credentials once and test on the server

Keep the four credentials in `/root/.config/wn-export/portal.env`, outside the Git clone. Reuse an existing working file. Run this block to create the file or replace its credentials. The prompts are hidden and the file is written with mode `600`.

```bash
install -d -m 700 /root/.config/wn-export

(
  set +x
  set -e
  umask 077
  tmp=$(mktemp /root/.config/wn-export/portal.env.XXXXXX)
  trap 'rm -f -- "$tmp"' EXIT

  for name in WN_USERNAME WN_PASSWORD INFLUX_USERNAME INFLUX_PASSWORD; do
    IFS= read -r -s -p "$name: " secret
    printf '\n'
    if [ -z "$secret" ]; then
      printf '%s must have a value.\n' "$name" >&2
      exit 1
    fi
    printf 'export %s=%q\n' "$name" "$secret" >> "$tmp"
  done

  mv -- "$tmp" /root/.config/wn-export/portal.env
)
```

Create the launcher if it is missing. In `/root/wn-export/config.ini`, use the accepted meter mapping with `url = http://localhost:8086` and `database = iobroker` under `[influxdb]`.

```bash
sed 's|@PORTAL_IMAGE@|localhost/wn-export:d4fd48a|g' /root/wn-export/run-portal.sh \
  > /root/.config/wn-export/run-portal
chmod 700 /root/.config/wn-export/run-portal

bash /root/wn-export/deploy-portal.sh
/root/.config/wn-export/run-portal --dry-run
```

With the default seven-day window and complete readings, the portal dry run reports 14 daily values. Check that the selected dates and both meters match the expected export. After the dry run succeeds, run `/root/.config/wn-export/run-portal` once and compare the results in `iobroker` with the portal. A human-verification screen or portal error requires diagnosis before scheduling the job.

### Schedule and check the first run

Create the dedicated cron file after the first portal import succeeds. Reuse an existing equivalent job entry. The daily run is at 07:15 in `Europe/Vienna`. The lock prevents concurrent scheduled runs.

```bash
cat > /etc/cron.d/wn-export-portal <<'EOF'
CRON_TZ=Europe/Vienna
15 7 * * * root /usr/bin/flock -n /root/.config/wn-export/portal.lock /root/.config/wn-export/run-portal >> /root/.config/wn-export/portal.log 2>&1
EOF
chmod 644 /etc/cron.d/wn-export-portal
systemctl enable --now crond
systemctl is-enabled crond
systemctl is-active crond
```

Expect `enabled` and `active`. After the first scheduled time, check `tail -n 20 /root/.config/wn-export/portal.log` and confirm new daily values in both measurements. Each portal run logs its start time in Europe/Vienna and its requested date range on one line. Counts, retries, and errors appear on indented lines below it. If a data row has an unexpected layout, the log reports the number of fields and which positions contain data without printing the CSV contents. After a reboot, `crond` starts automatically and reads the job for the next scheduled time. The seven-day window can recover missed days within that window. To pause the job, move `/etc/cron.d/wn-export-portal` outside `/etc/cron.d/`.

### Diagnose a failing portal run

With `--debug`, the launcher saves each run's output on `grafana` in `/root/.config/wn-export/debug/portal-*.log`, including failed runs. The file is created with mode `600`. Set `WN_EXPORT_DEBUG_DIR` in the launcher environment to use a different directory. The regular log names the debug file and keeps its usual summary. The debug file adds timed portal steps, HTTP document statuses, failed document or API requests, HTTP API errors, and the final exit code. Diagnostics record approved host names or service labels and omit full URLs, headers, request bodies, page contents, credentials, and CSV values.

To collect diagnostics during the next scheduled run, append `--debug` to `run-portal` before the log redirection in `/etc/cron.d/wn-export-portal`. Remove the flag when diagnosis is complete. For an immediate test with no database write, run the launcher with both flags.

```bash
/usr/bin/flock -n /root/.config/wn-export/portal.lock /root/.config/wn-export/run-portal --debug --dry-run
```

Use `--debug-page` in place of `--debug` for a single run to capture the portal viewport if the menu times out. The launcher writes the PNG beside the debug log. Form fields and embedded frames are masked. Visible customer details elsewhere on the page may appear in the PNG.

## Native browser downloads on supported Linux distributions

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

### Schedule a native browser job

Example user crontab entry (07:15 in the server's time zone). The lock prevents overlapping scheduled imports. Cron invokes the virtual environment directly and records failures via its usual output handling.

```cron
15 7 * * * . "$HOME/.config/wn-export/credentials" && flock -n "$HOME/.config/wn-export/job.lock" "$HOME/wn-export/.venv/bin/python" "$HOME/wn-export/webexport.py" --config "$HOME/.config/wn-export/config.ini"
```

The default window covers the previous seven completed Vienna calendar days and can be changed with `lookback_days` (1–31). The job prints how many of the expected daily values were available. Blank values are skipped and can be filled by a later run. A complete absence of values, ambiguous meter identities, malformed data or a failed write produces a nonzero exit. If a database write reports an error, resolve the underlying issue and rerun the same interval. Disable the crontab entry to stop further imports.

## Portal controls

The browser follows the account login and opens **Datenexport** from **Energiedaten** or from the **Details Datenexport** link on the dashboard. It also recognizes the earlier **Verbrauchsdaten** menu. In the export wizard it selects **Tageswerte**, checks both configured meters, enters the date range and clicks **Daten exportieren**. Verify the download from the intended host with the portal dry run.

If the browser times out handling the cookie dialog or waiting for the menu immediately afterward, it reloads the portal once in the same browser session. The log shows the reload and which step follows it.

The login flow handles the logwien email page and its **Weiter** button before entering the password. If a control changes, set `headless = false` under `[portal]` on a machine with a graphical session, then repeat the dry run to see where it stops. Adjust `timeout_seconds` under `[portal]` for slow responses. The optional `[selectors]` section accepts Playwright locator strings for individual controls. Login controls are `login_entry` (optional first click), `username`, `username_next` (the button between email and password), `password` and `sign_in`. Export controls are `menu`, `export_page`, `start_date`, `end_date`, `value_type`, `daily_option`, `meter_checkbox` and `export_button`. A custom meter checkbox selector must contain the literal placeholder `{meter_id}` and match one checkbox per identifier.

The browser runs actions sequentially with a fixed delay of 1,500 milliseconds, configurable via `action_pause_ms` in `[portal]`. If the browser times out waiting for the email form, it waits 30 seconds and tries once in a new browser session. The public demo may require a browser challenge. If the scheduled login requires human verification, the job exits with a portal error and produces no import. Run the portal dry run from the intended host before enabling cron.

The InfluxDB writer uses a single line-protocol POST to the v1 write endpoint with second precision. A successful write returns HTTP 204. [InfluxDB 1.x write API](https://docs.influxdata.com/influxdb/v1/api/write/)
