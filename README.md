# Wiener Netze smart meter web export

Import daily consumption for two Wiener Netze meters into InfluxDB 1.x. The importer accepts saved Tageswerte CSV files for manual imports and backfill. The optional Playwright job downloads new Tageswerte files from the portal and can run daily under cron.

Each meter has a measurement named `wiener-netze.<AT identifier>.daily.kwh`. Within a measurement, reimporting a value for the same meter and Vienna calendar day updates the existing point.

- [Installation and operations](RUNBOOK.md) covers Git updates, local CSV imports, and portal automation on RHEL 8.10.
- [Example configuration](config.example.ini) lists the available settings. Keep actual meter identifiers and credentials on the server.
- [Project state](PROJECT_STATE.md) records the verified deployment and the remaining acceptance checks.

Run `python -m unittest -v` for the local test suite after installing Playwright and its Chromium browser. Tests exercise substitute portal pages and a local HTTP server.
