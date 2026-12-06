import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webexport import main


class CommandTest(unittest.TestCase):
    def test_portal_job_window_and_dry_run(self):
        meters = ["AT000A", "AT000B"]

        def fake_download(path, start, end, selected, config):
            self.assertEqual(selected, meters)
            self.assertEqual((end - start).days, 6)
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
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([*args, "--dry-run"]), 0)
                write.assert_not_called()
                self.assertEqual(main(args), 0)
                points, url, database, *_ = write.call_args.args
                self.assertEqual(len(points), 2)
                self.assertEqual((url, database), ("http://localhost:8086", "energy"))

    def test_invalid_export_never_reaches_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("Datum;AT000A (1) - Verbrauch [kWh];;AT000A (2) - Verbrauch [kWh];;\n")
            config = Path(__file__).with_name("config.example.ini")
            with patch("webexport.write_points") as write, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--config", str(config), "--csv", str(path)]), 1)
                write.assert_not_called()
