# Wiener Netze smart meter web export

Run a Python cron job on Linux to download daily day-meter and night-meter consumption from the Wiener Netze web portal and write it to InfluxDB 1.x. See the [installation and operations guide](RUNBOOK.md) and [example configuration](config.example.ini).

Run `python -m unittest -v` for the local test suite after installing the browser dependency. Tests exercise substitute portal pages and a local HTTP server. See [project state](PROJECT_STATE.md) for the scope and live acceptance checks.
