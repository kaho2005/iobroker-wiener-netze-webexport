"""Exercise the browser against local substitute pages without portal accounts."""

import os
import tempfile
import unittest
from configparser import ConfigParser
from datetime import date
from pathlib import Path

from portal import PORTAL_URL, _check_login_origin, _use_portal

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class PortalTest(unittest.TestCase):
    def test_login_origin(self):
        _check_login_origin("https://log.wien/auth/")
        for url in ("http://log.wien", "https://log.wien.example", "https://other.invalid"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _check_login_origin(url)

    @unittest.skipUnless(sync_playwright, "Playwright is required for the local browser test")
    def test_ui_to_csv(self):
        login = """<form onsubmit="location.replace('/dashboard');return false">
            <input name="username" required><input type="password" required>
            <button type="submit">Anmelden</button></form>"""
        dashboard = """<h2>Datenexport</h2>
            <button onclick="document.querySelector('a').hidden=false">Verbrauchsdaten</button>
            <a href="/export" hidden>Datenexport</a>"""
        export = """<form><label>Zeitpunkt von<input name="start" type="date"></label>
            <label>Zeitpunkt bis<input name="end"></label>
            <select name="kind"><option>Zählerstände</option><option>Tageswerte</option></select>
            <table><tr><th>Zählpunkt</th><th>Auswahl</th></tr>
            <tr><td>AT…02</td><td><input name="night" type="checkbox" checked></td></tr>
            <tr><td>AT…01</td><td><input name="day" type="checkbox"></td></tr></table>
            <button type="button" onclick="save(this.form)">Exportieren</button></form>
            <script>
            function save(form) {
                if (form.start.value !== '2025-03-29' || form.end.value !== '31.03.2025'
                    || form.kind.value !== 'Tageswerte' || !form.night.checked || !form.day.checked) return;
                let link = document.createElement('a');
                link.href = URL.createObjectURL(new Blob(['test CSV'], {type:'text/csv'}));
                link.download = 'Tageswerte.csv'; link.click();
            }
            </script>"""
        pages = {PORTAL_URL: login, PORTAL_URL + "dashboard": dashboard, PORTAL_URL + "export": export}
        with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
            executable = os.environ.get("WN_TEST_CHROMIUM")
            browser = pw.chromium.launch(executable_path=executable)
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=pages[route.request.url]
            ))
            page.set_default_timeout(5000)
            destination = Path(directory) / "download.csv"
            _use_portal(page, destination, date(2025, 3, 29), date(2025, 3, 31),
                        ["AT001", "AT002"], ConfigParser(), "test", "test")
            self.assertEqual(destination.read_text(), "test CSV")
            browser.close()
