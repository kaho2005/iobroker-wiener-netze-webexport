# Project state

## Current deployment and acceptance

- Server `grafana` runs RHEL 8.10 with Python 3.12 and InfluxDB 1.12.4. The GitHub SSH clone is installed under `/root/wn-export`. Its local configuration is `/root/wn-export/config.ini` and targets `http://localhost:8086`, database `iobroker`, using InfluxDB authentication.
- Commit `d4fd48ae1b7f264c4dad04be6c53ead8b3d8ef10` introduced `wiener-netze.<AT identifier>.daily.kwh`. All 11 local tests passed for that code. The owner reported a Linux CSV dry run with 10 validated values, confirmed correct values for both meters in `iobroker`, and confirmed the same point counts after reimporting the file.
- The owner has authorized scheduled portal downloads. The live portal dry run previously succeeded on Windows. The Podman build, portal dry run, authenticated portal import, and first scheduled run on `grafana` still need confirmation. The RHEL procedure in [RUNBOOK.md](RUNBOOK.md#portal-automation-on-rhel-810) uses a local credentials file and a daily schedule at 07:15 Europe/Vienna.
- Additional saved daily CSV files can be imported individually from the Linux virtual environment. For overlapping exports, import the preferred version last because the same meter and date update the same point.

## Scope

- Status: ACTIVE
- Project: iobroker-wiener-netze-webexport
- Objective: Download smart meter readings through the Wiener Netze website and write daily values to InfluxDB. The owner operates two meters at one site, one for day electricity and one for night electricity.
- Context: The owner is independently testing API access and reports unreliable results. This project explores the website download as a parallel approach.
- Proposed acceptance: For a reference day with data from both meters, the stored values agree with the portal in date, meter identity, unit and amount. Reimporting the same download produces no duplicate points.
- Confirmed first delivery: Daily consumption in kWh for each meter. Cumulative meter readings are deferred.
- Meter identity: The owner confirms that the leading AT identifier is unique per meter in a real export. Configure the day/night labels by this identifier.
- Portal access: The owner signs in with username and password without a second factor. The web interface supports selecting one or both meters for export.
- Runtime: A standalone script scheduled by cron on the Linux InfluxDB server suits the owner. An ioBroker runtime is optional.
- Database: InfluxDB 1.x on the Linux host.
- Class: Medium, given the authenticated external portal, two meter identities and a persistent database integration.

## Design and first work item

The anonymized sample in `project input/Tageswerte-20261201-bis-20261205.csv` contains both meters in one UTF-8 CSV with a BOM. It uses semicolon delimiters, empty separator columns, DD.MM.YYYY dates and decimal commas. Two consumption headers carry the same anonymized identifier. Five dates contain ten numeric values. The sample alone cannot identify the day/night roles.

Proposed implementation: A Python command run daily by cron on the Linux server drives the normal portal UI through a headless browser, selects both meters and downloads the CSV for recent completed days. It validates the export before writing to InfluxDB. Use a stable series per meter and a timestamp derived from the Europe/Vienna consumption date. An overlapping download window allows late readings to be picked up on subsequent runs.

First work item proposed: parse the export locally and verify one consumption value per meter and local calendar day. Use distinct synthetic identifiers for the successful two-meter test. Reject duplicate identifiers before writing. Verify that changing the column order preserves attribution and that retrying an import preserves point identity. Then validate the portal download flow and the target InfluxDB integration.

## Approval and checkpoint

2026-12-06: The owner selected InfluxDB 1.x and approved the proposed implementation ("Ich gebe die Umsetzung frei."). G1/G2 cover the Medium project, Python headless portal download, two-meter daily import and Linux cron setup.

W1 passed separate read-only review on `feature/daily-webexport` (initial repository, no parent commit). All ten tests passed with `python -B -m unittest -q`. They exercise CSV validation, both DST transitions, retry identity, the v1 HTTP write request and the browser flow against substitute forms. A temporary copy of the owner's sample with two distinct test IDs produced ten points. The runbook gives Linux installation, dry run and cron instructions.

Live acceptance and release are pending. The public portal did not render a usable sign-in form during the anonymous browser check. Verify the selectors on the owner's authenticated session and confirm two reference-day values and their timestamps in the target database. No production job has been installed.

2026-12-07 portal test: The public entry rendered the real logwien email form with an explicit Continue button (`stepEmail_loginContinueButton`). The script now handles that step by default. The official demo redirected to a Radware human-verification challenge during the headless test. The browser connection was unavailable for a manual demo session. A real authenticated two-meter CSV test is pending.

2026-12-07 authenticated diagnosis: The password form uses `stepPw_submitButton`. The updated login reached the dashboard. The privacy dialog blocked navigation until optional cookies were declined. In **Verbrauchsdaten → Datenexport**, the current wizard takes the daily-values option, both configured meter identifiers and the date interval in that order. Both configured meter controls matched once and the export button was enabled for 2026-11-30 through 2026-12-06. One export request produced a network-error notice and no CSV. The last observed Wiener Netze service resource returned HTTP 401. Its cause is still open. The session was closed. The code follows the observed wizard and waits 1.5 seconds between browser actions by default, with one login and one export attempt per run.

Verification: The full local suite includes a browser regression for the privacy dialog and wizard. The live acceptance checkpoint is a valid CSV with both meters. InfluxDB remains outside this portal test.

2026-12-07 live dry run: `webexport.py --config config.ini --dry-run` completed with exit code 0 on the local Windows setup. The updated browser flow downloaded the live export for 2026-11-30 through 2026-12-06. The importer validated all 14 expected daily values across both configured meters. Live portal acceptance is met for this window. Target Linux and InfluxDB verification remain open.

Initial Git handover: The owner selected Git for Linux installation and requested a separate installation chat. The initial plan was to start with a saved two-meter CSV on Linux and confirm the InfluxDB write before authorizing scheduled portal access.
