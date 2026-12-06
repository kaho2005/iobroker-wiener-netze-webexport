# Project state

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
