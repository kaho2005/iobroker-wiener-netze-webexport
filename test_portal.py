"""Exercise the browser against local substitute pages without portal accounts."""

import contextlib
import io
import os
import tempfile
import unittest
from configparser import ConfigParser
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from portal import (PORTAL_URL, _check_login_origin, _export_csv, _observe_page, _sign_in,
                    _wait_for_portal_menu, download_csv)

try:
    from playwright.sync_api import TimeoutError, sync_playwright
except ImportError:
    sync_playwright = None


class PortalTest(unittest.TestCase):
    def test_login_origin(self):
        _check_login_origin("https://log.wien/auth/")
        for url in ("http://log.wien", "https://log.wien.example", "https://other.invalid"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _check_login_origin(url)

    def test_browser_diagnostics_keep_status_and_omit_url_details(self):
        page = Mock()
        lines = []
        _observe_page(page, lines.append)
        handlers = dict(call.args for call in page.on.call_args_list)
        response = Mock(status=401, url="https://api.wienernetze.at/AT123?token=private")
        response.request.resource_type = "xhr"
        handlers["response"](response)
        response.status = 200
        handlers["response"](response)
        request = Mock(resource_type="document", url="https://log.wien/session?token=private",
                       failure="net::ERR_CONNECTION_RESET")
        handlers["requestfailed"](request)
        handlers["pageerror"](RuntimeError("private page details"))
        self.assertEqual(lines, [
            "HTTP 401 (xhr) on Wiener Netze service.",
            "Request failed (document) on log.wien (net::ERR_CONNECTION_RESET).",
            "The browser reported a page script error.",
        ])

    @unittest.skipUnless(sync_playwright, "Playwright is required for the login test")
    def test_download_timeout_reports_the_last_step(self):
        def timed_out(*args, step, report, capture):
            step("waiting for the CSV download")
            raise TimeoutError("private Playwright call log")

        lines = []
        with patch.dict(os.environ, WN_USERNAME="test@example.invalid", WN_PASSWORD="test"), \
                patch("playwright.sync_api.sync_playwright") as playwright, \
                patch("portal._sign_in"), patch("portal._export_csv", side_effect=timed_out):
            browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
            page = browser.new_context.return_value.new_page.return_value
            page.url = f"{PORTAL_URL}export?token=private"
            with self.assertRaisesRegex(RuntimeError, r"timed out while waiting for the CSV download\."):
                download_csv(Path("test.csv"), date(2026, 12, 1), date(2026, 12, 2),
                             ["AT001", "AT002"], ConfigParser(), debug=lines.append)
        self.assertIn("Stopped while waiting for the CSV download (TimeoutError, smartmeter-web.wienernetze.at).", lines)
        self.assertNotIn("private", "\n".join(lines))

    @unittest.skipUnless(sync_playwright, "Playwright is required for the portal test")
    def test_screenshot_is_only_captured_on_the_portal(self):
        for url in (PORTAL_URL, "https://log.wien/"):
            with self.subTest(url=url), patch("portal._wait_for_portal_menu", side_effect=TimeoutError("menu")):
                page = Mock(url=url)
                page.screenshot.return_value = b"image"
                capture = Mock()
                with self.assertRaises(TimeoutError):
                    _export_csv(page, Path("test.csv"), date(2026, 12, 1), date(2026, 12, 2),
                                ["AT001", "AT002"], ConfigParser(), capture=capture)
                if url == PORTAL_URL:
                    capture.assert_called_once_with(b"image")
                else:
                    page.screenshot.assert_not_called()
                    capture.assert_not_called()

    @unittest.skipUnless(sync_playwright, "Playwright is required for the login test")
    def test_email_form_timeout_retries_before_sending_credentials(self):
        with patch.dict(os.environ, WN_USERNAME="test@example.invalid", WN_PASSWORD="test"), \
                patch("playwright.sync_api.sync_playwright") as playwright, \
                patch("portal._export_csv") as export, patch("portal.sleep") as wait, \
                contextlib.redirect_stderr(io.StringIO()) as log:
            browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
            first, second = Mock(), Mock()
            browser.new_context.side_effect = [first, second]
            for context in (first, second):
                page = context.new_page.return_value
                page.goto.return_value.status = 200
                page.url = "https://log.wien/session?token=private"
            field = first.new_page.return_value.locator.return_value
            field.wait_for.side_effect = TimeoutError("private error details")

            def no_credentials_sent(_):
                field.fill.assert_not_called()
                first.close.assert_called_once()

            wait.side_effect = no_credentials_sent
            download_csv(Path("test.csv"), date(2026, 12, 1), date(2026, 12, 2),
                         ["AT001", "AT002"], ConfigParser())
            self.assertEqual(browser.new_context.call_count, 2)
            wait.assert_called_once_with(30)
            export.assert_called_once()
            field.fill.assert_not_called()
            second.new_page.return_value.locator.return_value.fill.assert_any_call("test")
            self.assertIn("email form (log.wien). Retrying once", log.getvalue())
            self.assertNotIn("private", log.getvalue())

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
        consent = """<div id="consent" role="dialog">
            <button type="button" onclick="consent.hidden=true; nav.inert=false">Nichts akzeptieren</button></div>"""
        navigation = {
            "legacy": """<nav id="nav" inert><a href="/consumption">Verbrauchsdaten</a></nav>""",
            "submenu": """<nav id="nav" inert><a href="/energiedaten">Energiedaten</a>
                <button aria-label="Untermenü von Energiedaten" onclick="exportLink.hidden=false">▼</button>
                <a id="exportLink" href="/energiedaten/datenexport" hidden>Datenexport</a></nav>""",
            "dashboard": """<section id="nav" inert><h2>Export von Daten</h2>
                <a href="/energiedaten/datenexport" aria-label="Details Datenexport">Details</a></section>""",
        }
        legacy_card = """<a class="c-card__link" href="/energiedaten/datenexport"><h2>Datenexport</h2>Hier öffnen</a>"""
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
        with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("WN_TEST_CHROMIUM"))
            for entry, markup in navigation.items():
                with self.subTest(entry=entry):
                    pages = {
                        PORTAL_URL: consent + markup,
                        PORTAL_URL + "consumption": legacy_card,
                        PORTAL_URL + "energiedaten/datenexport": wizard,
                    }
                    page = browser.new_page()
                    page.route("**/*", lambda route: route.fulfill(
                        content_type="text/html; charset=utf-8", body=pages[route.request.url]
                    ))
                    page.set_default_timeout(5000)
                    page.goto(PORTAL_URL)
                    destination = Path(directory) / f"{entry}.csv"
                    _export_csv(page, destination, date(2025, 3, 29), date(2025, 3, 31),
                                ["AT001", "AT002"], ConfigParser())
                    self.assertEqual(destination.read_text(), "wizard CSV")
                    page.close()
            browser.close()

    @unittest.skipUnless(sync_playwright, "Playwright is required for the local browser test")
    def test_reload_recovers_menu_after_cookie_consent(self):
        dashboard = """<button id="reject" onclick="acceptCookies()">Nichts akzeptieren</button>
            <nav id="menu" hidden><a href="/consumption">Verbrauchsdaten</a></nav>
            <script>
                if (sessionStorage.getItem('cookies-reviewed')) {
                    reject.hidden = true;
                    menu.hidden = false;
                }
                function acceptCookies() {
                    sessionStorage.setItem('cookies-reviewed', 'yes');
                    reject.hidden = true;
                }
            </script>"""
        steps = []
        messages = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("WN_TEST_CHROMIUM"))
            page = browser.new_page()
            page.route(PORTAL_URL, lambda route: route.fulfill(content_type="text/html", body=dashboard))
            page.set_default_navigation_timeout(10000)
            page.goto(PORTAL_URL)
            page.set_default_timeout(3000)
            menu = page.get_by_role("link", name="Verbrauchsdaten")
            cookie_button = page.get_by_role("button", name="Nichts akzeptieren")
            _wait_for_portal_menu(page, menu, cookie_button, step=steps.append,
                                  report=lambda message, **_: messages.append(message))
            self.assertTrue(menu.is_visible())
            self.assertEqual(steps, [
                "waiting for the portal menu after sign-in",
                "dismissing the cookie dialog",
                "waiting for the cookie dialog to close",
                "waiting for the portal menu after the cookie dialog",
                "reloading the portal after the cookie dialog",
                "waiting for the portal menu after reloading",
            ])
            self.assertEqual(len(messages), 1)
            browser.close()
