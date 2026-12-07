"""Exercise the browser against local substitute pages without portal accounts."""

import os
import tempfile
import unittest
from configparser import ConfigParser
from datetime import date
from pathlib import Path

from portal import PORTAL_URL, _check_login_origin, _export_csv, _sign_in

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
        logwien = "https://log.wien/"
        entry = '<script>location.replace("https://log.wien/email")</script>'
        email = """<form onsubmit="location.replace('/password');return false">
            <input name="username" type="email" required>
            <button type="submit" id="stepEmail_loginContinueButton">Weiter</button></form>"""
        password = """<form id="login" onsubmit="location.replace('https://smartmeter-web.wienernetze.at/dashboard');return false">
            <input type="password" required></form>
            <button id="stepPw_submitButton" form="login" type="submit">Anmelden</button>"""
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
        pages = {
            PORTAL_URL: entry,
            logwien + "email": email,
            logwien + "password": password,
            PORTAL_URL + "dashboard": dashboard,
            PORTAL_URL + "export": export,
        }
        with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
            executable = os.environ.get("WN_TEST_CHROMIUM")
            browser = pw.chromium.launch(executable_path=executable)
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=pages[route.request.url]
            ))
            page.set_default_timeout(5000)
            destination = Path(directory) / "download.csv"
            config = ConfigParser()
            _sign_in(page, config, "test@example.invalid", "test")
            _export_csv(page, destination, date(2025, 3, 29), date(2025, 3, 31),
                        ["AT001", "AT002"], config)
            self.assertEqual(destination.read_text(), "test CSV")
            browser.close()

    @unittest.skipUnless(sync_playwright, "Playwright is required for the local browser test")
    def test_wizard_from_privacy_dialog_to_csv(self):
        dashboard = """<div id="consent" role="dialog">
            <button type="button" onclick="consent.hidden=true; nav.inert=false">Nichts akzeptieren</button>
            </div><nav id="nav" inert><a href="/consumption">Verbrauchsdaten</a></nav>"""
        consumption = """<a class="c-card__link" href="/export"><h2>Datenexport</h2>Hier öffnen</a>"""
        wizard = """<section id="kind"><input id="radio-DayValues" type="radio">
            <button onclick="if (document.getElementById('radio-DayValues').checked)
                {kind.hidden=true; meters.hidden=false}">Weiter</button></section>
            <section id="meters" hidden><input type="checkbox" id="checkbox-account/AT001">
            <input type="checkbox" id="checkbox-account/AT002">
            <input type="checkbox" id="checkbox-account/AT003">
            <button onclick="chooseMeters()">Weiter</button></section>
            <section id="dates" hidden><input id="dateFrom"><input id="dateTo">
            <button onclick="save()">Daten exportieren</button></section>
            <script>
            function chooseMeters() {
                const checked = [...meters.querySelectorAll('input:checked')].map(e => e.id);
                if (checked.join(',') === 'checkbox-account/AT001,checkbox-account/AT002') {
                    meters.hidden = true; dates.hidden = false;
                }
            }
            function save() {
                if (dateFrom.value !== '29.03.2025' || dateTo.value !== '31.03.2025') return;
                const link = document.createElement('a');
                link.href = URL.createObjectURL(new Blob(['wizard CSV'], {type:'text/csv'}));
                link.download = 'Tageswerte.csv'; link.click();
            }
            </script>"""
        pages = {PORTAL_URL: dashboard, PORTAL_URL + "consumption": consumption, PORTAL_URL + "export": wizard}
        with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("WN_TEST_CHROMIUM"))
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=pages[route.request.url]
            ))
            page.set_default_timeout(5000)
            page.goto(PORTAL_URL)
            destination = Path(directory) / "download.csv"
            _export_csv(page, destination, date(2025, 3, 29), date(2025, 3, 31),
                        ["AT001", "AT002"], ConfigParser())
            self.assertEqual(destination.read_text(), "wizard CSV")
            browser.close()
