import contextlib
import io
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from webexport import main


PORTAL_START = datetime.fromisoformat("2026-12-16T07:15:02+01:00")
PORTAL_HEADING = "2026-12-16T07:15:02+01:00: downloading 2026-12-09 through 2026-12-15."
INDENT = " " * 27


class CommandTest(unittest.TestCase):
    def test_portal_job_window_and_dry_run(self):
        meters = ["AT000A", "AT000B"]

        def fake_download(path, start, end, selected, config, *, report, debug, capture):
            self.assertEqual(selected, meters)
            self.assertEqual((end - start).days, 6)
            self.assertIsNone(debug)
            self.assertIsNone(capture)
            path.write_text(
                f"Datum;AT000A (1) - Verbrauch [kWh];;AT000B (2) - Verbrauch [kWh];;\n"
                f"{end:%d.%m.%Y};3,456;;0,000;;",
                encoding="utf-8-sig",
            )

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.ini"
            config.write_text("[meters]\ntagstrom=AT000A\nnachtstrom=AT000B\n"
                              "[influxdb]\nurl=http://localhost:8086\ndatabase=energy\n")
            args = ["--config", str(config)]
            with patch("portal.download_csv", side_effect=fake_download), \
                    patch("webexport.write_points") as write, \
                    patch("webexport.datetime") as clock, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                clock.now.return_value = PORTAL_START
                self.assertEqual(main([*args, "--dry-run"]), 0)
                write.assert_not_called()
                self.assertEqual(main(args), 0)
                points, url, database, *_ = write.call_args.args
                self.assertEqual(len(points), 2)
                self.assertEqual((url, database), ("http://localhost:8086", "energy"))
                self.assertEqual(output.getvalue().splitlines(), [
                    PORTAL_HEADING,
                    f"{INDENT}2 of 14 daily values available.",
                    f"{INDENT}Validated 2 daily values (dry run).",
                    PORTAL_HEADING,
                    f"{INDENT}2 of 14 daily values available.",
                    f"{INDENT}Wrote 2 daily values.",
                ])

    def test_portal_retry_and_failure_align_under_run_start(self):
        def failed_download(*args, report, debug, capture):
            report("Timed out opening the logwien email form. Retrying once.", file=sys.stderr)
            debug("Step: waiting for the CSV download.")
            raise RuntimeError("Portal download timed out while waiting for the CSV download.")

        config = Path(__file__).with_name("config.example.ini")
        with patch("portal.download_csv", side_effect=failed_download), \
                patch("webexport.write_points") as write, \
                patch("webexport.datetime") as clock, \
                contextlib.redirect_stdout(io.StringIO()) as output, \
                contextlib.redirect_stderr(output):
            clock.now.return_value = PORTAL_START
            self.assertEqual(main(["--config", str(config), "--debug"]), 1)
            write.assert_not_called()
        heading, retry, debug_line, failure = output.getvalue().splitlines()
        self.assertRegex(debug_line, r"^DEBUG \+\d+\.\d+s Step: waiting for the CSV download\.$")
        self.assertEqual([heading, retry, failure], [
            PORTAL_HEADING,
            f"{INDENT}Timed out opening the logwien email form. Retrying once.",
            f"{INDENT}Import failed: Portal download timed out while waiting for the CSV download.",
        ])

    def test_invalid_export_never_reaches_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("Datum;AT000A (1) - Verbrauch [kWh];;AT000A (2) - Verbrauch [kWh];;\n")
            config = Path(__file__).with_name("config.example.ini")
            with patch("webexport.write_points") as write, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--config", str(config), "--csv", str(path)]), 1)
                write.assert_not_called()
