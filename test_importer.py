import base64
import tempfile
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from importer import read_points, write_points


METERS = {"AT000A": "tagstrom", "AT000B": "nachtstrom"}
DAY = "AT000A (000001) - Verbrauch [kWh]"
NIGHT = "AT000B (000002) - Verbrauch [kWh]"


class CSVTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "export.csv"

    def read(self, rows, header=None, **kwargs):
        data = (header or f"Datum;{DAY};;{NIGHT};;") + "\n" + rows
        self.path.write_text(data, encoding="utf-8-sig")
        return read_points(self.path, METERS, **kwargs)

    def test_numeric_values_meter_mapping_and_retry(self):
        expected = [
            'wiener-netze.AT000A.daily.kwh,meter_id=AT000A kwh=11.243,tariff="tagstrom" 1796079600',
            'wiener-netze.AT000B.daily.kwh,meter_id=AT000B kwh=0.068,tariff="nachtstrom" 1796079600',
        ]
        points = self.read("01.12.2026;11,243;;0,068;;")
        self.assertEqual(points, expected)
        self.assertEqual(read_points(self.path, METERS), expected)
        swapped = self.read("01.12.2026;0,068;;11,243;;", f"Datum;{NIGHT};;{DAY};;")
        self.assertCountEqual(swapped, expected)

    def test_missing_value_and_zero(self):
        self.assertEqual(len(self.read("01.12.2026;0,000;;;;")), 1)
        self.assertIn("kwh=0.000", read_points(self.path, METERS)[0])

    def test_trailing_empty_fields_and_days_without_readings(self):
        expected = self.read("01.12.2026;1;;2;;\n04.12.2026;3;;4;;")
        self.assertEqual(self.read("01.12.2026;1;;2\n02.12.2026;\n03.12.2026\n"
                                   ";;\n04.12.2026;3;;4;;;;"), expected)

    def test_unexpected_columns_show_layout_without_csv_values(self):
        for row, width, populated in [
                ("01.12.2026;123,456;", 3, "1, 2"),
                ("01.12.2026;1;;2;;;123,456", 7, "1, 2, 4, 7"),
        ]:
            with self.subTest(row=row):
                with self.assertRaises(ValueError) as error:
                    self.read(row)
                self.assertEqual(str(error.exception),
                                 f"Unexpected columns on CSV line 2: header has 6 fields, row has {width}; "
                                 f"meter fields: 2, 4; nonempty fields: {populated}.")

    def test_local_midnight_respects_both_clock_changes(self):
        for days, hours in [(("29.03.2026", "30.03.2026"), 23),
                            (("25.10.2026", "26.10.2026"), 25)]:
            points = self.read("\n".join(f"{day};1;;;;" for day in days))
            times = [int(point.split()[-1]) for point in points]
            self.assertEqual(times[1] - times[0], hours * 3600)

    def test_reject_ambiguous_meters_and_other_export_types(self):
        for header in [f"Datum;{DAY};;{DAY};;", f"Datum;{NIGHT};;;;",
                       f"Datum;{DAY};;{NIGHT.replace('AT000B', 'AT000C')};;",
                       f"Datum;{DAY};;{NIGHT.replace('Verbrauch', 'Zählerstand')};;"]:
            with self.subTest(header=header), self.assertRaises(ValueError):
                self.read("01.12.2026;1;;2;;", header=header)

    def test_reject_invalid_or_duplicate_dates_and_invalid_cells(self):
        for rows in [
                "31.11.2026;1;;2;;", "01.12.2026;1;;2;;\n01.12.2026;3;;4;;",
                "01.12.2026;1;;NaN;;", "01.12.2026;1;;-0,1;;",
                "01.12.2026;1;2;;;", "01.12.2026;;;;;",
        ]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.read(rows)
        with self.assertRaisesRegex(ValueError, "outside requested interval"):
            self.read("01.12.2026;1;;2;;", start=date(2026, 12, 2))
        with self.assertRaisesRegex(ValueError, "outside requested interval"):
            self.read("03.12.2026;1;;2;;", end=date(2026, 12, 2))


class InfluxHTTPTests(unittest.TestCase):
    def test_write_and_retry_then_error(self):
        requests = []

        class Capture(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                requests.append((self.path, self.headers["Authorization"], body))
                self.send_response(204 if len(requests) <= 2 else 401)
                self.end_headers()

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Capture) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/influx/"
                points = ['wiener-netze.AT000A.daily.kwh,meter_id=AT000A kwh=4.125,tariff="tagstrom" 10']
                for _ in range(2):
                    write_points(points, url, "power data", "user", "test-password")
                with self.assertRaisesRegex(RuntimeError, r"^InfluxDB write returned HTTP 401\.$"):
                    write_points(points, url, "power data", "user", "test-password")
            finally:
                server.shutdown()
                worker.join()
        auth = "Basic " + base64.b64encode(b"user:test-password").decode()
        self.assertEqual(requests[0], ("/influx/write?db=power+data&precision=s",
                                      auth, points[0].encode()))
        self.assertEqual(requests[1], requests[0])


if __name__ == "__main__":
    unittest.main()
