"""Download daily readings through the Wiener Netze customer web interface."""

import os
import re
from configparser import ConfigParser
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit


PORTAL_URL = "https://smartmeter-web.wienernetze.at/"


def _check_login_origin(url):
    origin = urlsplit(url)
    if (origin.scheme != "https" or origin.port not in (443, None)
            or origin.hostname not in {"log.wien", "smartmeter-web.wienernetze.at"}):
        raise ValueError("Unexpected portal sign-in origin. Check the provider's login page.")


def _fill_date(field, day):
    value = day.isoformat() if field.get_attribute("type") == "date" else day.strftime("%d.%m.%Y")
    field.fill(value)
    field.press("Tab")


def _select_meters(page, meter_ids, selector):
    if not all(re.fullmatch(r"AT[A-Za-z0-9]+", meter_id) for meter_id in meter_ids):
        raise ValueError("Invalid AT identifier in meter configuration.")
    if selector and "{meter_id}" not in selector:
        raise ValueError("meter_checkbox must include {meter_id}.")

    if not selector and len(meter_ids) == 2:
        table = page.get_by_role("table").filter(
            has=page.get_by_role("columnheader", name="Zählpunkt", exact=True)
        )
        page.get_by_role("row").get_by_role("checkbox").first.wait_for()
        if table.count() == 1:
            data_rows = table.get_by_role("row").filter(has=page.get_by_role("cell"))
            boxes = data_rows.get_by_role("checkbox")
            if data_rows.count() == boxes.count() == 2:
                # The UI can shorten identifiers. The CSV importer verifies both full IDs.
                for checkbox in boxes.all():
                    checkbox.check()
                return

    for meter_id in meter_ids:
        if selector:
            checkbox = page.locator(selector.replace("{meter_id}", meter_id))
        else:
            row = page.get_by_role("row").filter(has_text=re.compile(
                rf"(?<![A-Za-z0-9]){re.escape(meter_id)}(?![A-Za-z0-9])"
            ))
            checkbox = row.get_by_role("checkbox")
        checkbox.check()


def _use_portal(page, destination, start, end, meter_ids, config, username, password):
    """Control the normal login and export forms. Selectors can be adapted per installation."""
    def control(key, default):
        selector = config.get("selectors", key, fallback="")
        return page.locator(selector) if selector else default

    def optional_click(key):
        selector = config.get("selectors", key, fallback="")
        if selector:
            page.locator(selector).click()

    page.goto(PORTAL_URL, wait_until="domcontentloaded")
    optional_click("login_entry")
    user_field = control("username", page.locator(
        'input:is([name="username"], [type="email"], [autocomplete="username"]):visible'
    ))
    user_field.wait_for()
    _check_login_origin(page.url)
    user_field.fill(username)
    optional_click("username_next")
    pass_field = control("password", page.locator('input[type="password"]:visible'))
    pass_field.wait_for()
    _check_login_origin(page.url)
    pass_field.fill(password)
    control("sign_in", page.locator('form:has(input[type="password"]) :is(button, input)[type="submit"]:visible')).click()

    export_page = control("export_page", page.get_by_role("link", name="Datenexport", exact=True)
                          .or_(page.get_by_role("button", name="Datenexport", exact=True))
                          .or_(page.get_by_role("menuitem", name="Datenexport", exact=True)))
    menu = control("menu", page.get_by_text("Verbrauchsdaten", exact=True))
    menu.or_(export_page).filter(visible=True).first.wait_for()
    if not export_page.is_visible():
        menu.click()
    export_page.click()
    for key, label, day in (("start_date", "Zeitpunkt von", start), ("end_date", "Zeitpunkt bis", end)):
        _fill_date(control(key, page.get_by_label(re.compile(label, re.I))), day)

    value_type = control("value_type", page.get_by_role("combobox"))
    if value_type.evaluate("element => element.tagName") == "SELECT":
        value_type.select_option(label="Tageswerte")
    else:
        value_type.click()
        control("daily_option", page.get_by_role("option", name="Tageswerte", exact=True)).click()

    _select_meters(page, meter_ids, config.get("selectors", "meter_checkbox", fallback=""))

    with page.expect_download() as download:
        control("export_button", page.get_by_role("button", name="Exportieren", exact=True)).click()
    download.value.save_as(destination)


def download_csv(destination: Path, start: date, end: date, meter_ids: list[str],
                 config: ConfigParser) -> None:
    """Save the website download to the caller's private working directory."""
    username = os.environ.get("WN_USERNAME")
    password = os.environ.get("WN_PASSWORD")
    if not username or not password:
        raise ValueError("Set WN_USERNAME and WN_PASSWORD in the job environment.")
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise RuntimeError("Install requirements.txt and run python -m playwright install chromium.") from None

    timeout = config.getint("portal", "timeout_seconds", fallback=30)
    if timeout <= 0:
        raise ValueError("portal.timeout_seconds must be positive.")
    phase = "starting Chromium (install the browser with python -m playwright install chromium)"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=config.getboolean("portal", "headless", fallback=True))
            context = browser.new_context(accept_downloads=True, locale="de-AT", timezone_id="Europe/Vienna")
            page = context.new_page()
            page.set_default_timeout(timeout * 1000)
            phase = "using the login or export form (check credentials and configured selectors)"
            _use_portal(page, destination, start, end, meter_ids, config, username, password)
            context.close()
            browser.close()
    except Error:
        # Playwright call logs can contain credential values, meter IDs and session URLs.
        raise RuntimeError(f"Portal download failed while {phase}.") from None
