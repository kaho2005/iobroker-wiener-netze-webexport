"""Download daily readings through the Wiener Netze customer web interface."""

import os
import re
import sys
from configparser import ConfigParser
from datetime import date
from pathlib import Path
from time import sleep
from urllib.parse import urlsplit


PORTAL_URL = "https://smartmeter-web.wienernetze.at/"
LOGIN_RETRY_SECONDS = 30


class _LoginFormTimeout(RuntimeError):
    pass


def _check_login_origin(url):
    origin = urlsplit(url)
    if (origin.scheme != "https" or origin.port not in (443, None)
            or origin.hostname not in {"log.wien", "smartmeter-web.wienernetze.at"}):
        raise ValueError("Unexpected portal sign-in origin. Check the provider's login page.")


def _fill_date(field, day):
    value = day.isoformat() if field.get_attribute("type") == "date" else day.strftime("%d.%m.%Y")
    field.fill(value)
    field.press("Tab")


def _select_meters(page, meter_ids, selector, wizard):
    if not all(re.fullmatch(r"AT[A-Za-z0-9]+", meter_id) for meter_id in meter_ids):
        raise ValueError("Invalid AT identifier in meter configuration.")
    if selector and "{meter_id}" not in selector:
        raise ValueError("meter_checkbox must include {meter_id}.")

    if not selector and not wizard and len(meter_ids) == 2:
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
        elif wizard:
            checkbox = page.locator(f'input[type="checkbox"][id$="/{meter_id}"]')
        else:
            row = page.get_by_role("row").filter(has_text=re.compile(
                rf"(?<![A-Za-z0-9]){re.escape(meter_id)}(?![A-Za-z0-9])"
            ))
            checkbox = row.get_by_role("checkbox")
        checkbox.check()


def _control(page, config, key, default):
    selector = config.get("selectors", key, fallback="")
    return page.locator(selector) if selector else default


def _no_progress(phase):
    pass


def _debug_host(url):
    host = urlsplit(url).hostname or ""
    if host in {"smartmeter-web.wienernetze.at", "log.wien", "validate.perfdrive.com"}:
        return host
    if host.endswith(".wienernetze.at"):
        return "Wiener Netze service"
    return "other host" if host else "no host"


def _is_portal_page(page):
    origin = urlsplit(page.url)
    return origin.scheme == "https" and origin.netloc == urlsplit(PORTAL_URL).netloc


def _observe_page(page, debug):
    def response_received(response):
        kind = response.request.resource_type
        if kind == "document" or (kind in {"fetch", "xhr"} and response.status >= 400):
            debug(f"HTTP {response.status} ({kind}) on {_debug_host(response.url)}.")

    def request_failed(request):
        kind = request.resource_type
        if kind in {"document", "fetch", "xhr"}:
            failure = request.failure or ""
            reason = f" ({failure})" if re.fullmatch(r"net::ERR_[A-Z0-9_]+", failure) else ""
            debug(f"Request failed ({kind}) on {_debug_host(request.url)}{reason}.")

    page.on("response", response_received)
    page.on("requestfailed", request_failed)
    page.on("pageerror", lambda _: debug("The browser reported a page script error."))


def _sign_in(page, config, username, password, *, step=_no_progress):
    from playwright.sync_api import Error, TimeoutError

    step("opening the portal entry page")
    try:
        response = page.goto(PORTAL_URL, wait_until="commit")
    except Error:
        raise RuntimeError("Could not open the portal.") from None
    if urlsplit(page.url).hostname == "validate.perfdrive.com":
        raise RuntimeError("The portal requests human verification in the browser.")
    if response and response.status >= 400:
        raise RuntimeError(f"Portal sign-in entry returned HTTP {response.status}.")

    step("waiting for the logwien email form")
    try:
        login_entry = config.get("selectors", "login_entry", fallback="")
        if login_entry:
            page.locator(login_entry).click()
        user_field = _control(page, config, "username", page.locator(
            'input:is([name="username"], [type="email"], [autocomplete="username"]):visible'
        ))
        user_field.wait_for()
    except Error as error:
        host = urlsplit(page.url).hostname
        if host == "validate.perfdrive.com":
            raise RuntimeError("The portal requests human verification in the browser.") from None
        if isinstance(error, TimeoutError):
            location = host if host in {"log.wien", "smartmeter-web.wienernetze.at"} else "unknown host"
            raise _LoginFormTimeout(f"Timed out opening the logwien email form ({location}).") from None
        raise RuntimeError("Portal login failed while opening the logwien email form.") from None

    phase = "entering the logwien email address"
    try:
        step(phase)
        _check_login_origin(page.url)
        user_field.fill(username)

        phase = "opening the logwien password form"
        step(phase)
        pass_field = _control(page, config, "password", page.locator('input[type="password"]:visible'))
        next_button = _control(page, config, "username_next", page.locator("#stepEmail_loginContinueButton:visible"))
        next_button.or_(pass_field).first.wait_for()
        if next_button.is_visible():
            next_button.click()
        pass_field.wait_for()
        _check_login_origin(page.url)

        phase = "submitting the logwien password form"
        step(phase)
        pass_field.fill(password)
        submit = page.locator("#stepPw_submitButton:visible")
        if not submit.is_visible():
            submit = page.locator(
                'form:has(input[type="password"]) :is(button, input)[type="submit"]:visible'
            )
        _control(page, config, "sign_in", submit).click()
    except Error:
        if urlsplit(page.url).hostname == "validate.perfdrive.com":
            raise RuntimeError("The portal requests human verification in the browser.") from None
        raise RuntimeError(f"Portal login failed while {phase}.") from None


def _wait_for_portal_menu(page, ready, reject_optional_cookies, *, step, report):
    from playwright.sync_api import TimeoutError

    visible_menu = ready.filter(visible=True).first
    entry = ready.or_(reject_optional_cookies).filter(visible=True).first
    for attempt in range(2):
        step("waiting for the portal menu after reloading" if attempt else "waiting for the portal menu after sign-in")
        entry.wait_for()
        if not reject_optional_cookies.is_visible():
            return

        try:
            step("dismissing the cookie dialog")
            reject_optional_cookies.click()
            step("waiting for the cookie dialog to close")
            reject_optional_cookies.wait_for(state="hidden")
            step("waiting for the portal menu after the cookie dialog")
            visible_menu.wait_for()
        except TimeoutError:
            if attempt or not _is_portal_page(page):
                raise
            report("Portal menu unavailable after handling the cookie dialog. Reloading the portal once.",
                   file=sys.stderr)
            step("reloading the portal after the cookie dialog")
            response = page.reload(wait_until="commit")
            if response and response.status >= 400:
                raise RuntimeError(f"Portal reload returned HTTP {response.status}.")
        else:
            return


def _export_csv(page, destination, start, end, meter_ids, config, *, step=_no_progress, report=print, capture=None):
    """Download from the portal once the browser has signed in."""
    from playwright.sync_api import Error, TimeoutError

    def control(key, default):
        return _control(page, config, key, default)

    export_card = page.locator("a.c-card__link").filter(
        has=page.get_by_role("heading", name="Datenexport", exact=True)
    )
    export_page = control(
        "export_page",
        page.get_by_role("link", name="Datenexport", exact=True)
        .or_(page.get_by_role("link", name="Details Datenexport", exact=True))
        .or_(page.get_by_role("button", name="Datenexport", exact=True))
        .or_(page.get_by_role("menuitem", name="Datenexport", exact=True))
        .or_(export_card),
    ).filter(visible=True).first
    menu = control(
        "menu",
        page.get_by_role("button", name="Untermenü von Energiedaten", exact=True)
        .or_(page.get_by_role("link", name="Verbrauchsdaten", exact=True))
        .or_(page.get_by_role("button", name="Verbrauchsdaten", exact=True)),
    ).filter(visible=True).first
    reject_optional_cookies = page.get_by_role("button", name="Nichts akzeptieren", exact=True)
    try:
        _wait_for_portal_menu(page, menu.or_(export_page), reject_optional_cookies, step=step, report=report)
    except TimeoutError:
        if capture and _is_portal_page(page):
            try:
                screenshot = page.screenshot(timeout=5000, mask=[page.locator("input, textarea, iframe, [contenteditable]")])
            except Error:
                report("Could not capture the portal page.", file=sys.stderr)
            else:
                capture(screenshot)
        raise
    if not export_page.is_visible():
        step("opening the energy data menu")
        menu.click()
    step("opening Datenexport")
    export_page.click()

    daily_radio = page.locator("#radio-DayValues:visible")
    value_type = control("value_type", page.get_by_role("combobox"))
    step("waiting for the export controls")
    daily_radio.or_(value_type).filter(visible=True).first.wait_for()
    wizard = daily_radio.is_visible()
    meter_selector = config.get("selectors", "meter_checkbox", fallback="")
    step("selecting Tageswerte")
    if wizard:
        daily_radio.check()
        next_button = page.get_by_role("button", name="Weiter", exact=True)
        next_button.click()
        step("selecting both meters")
        _select_meters(page, meter_ids, meter_selector, wizard)
        step("opening the export date form")
        next_button.click()
    elif value_type.evaluate("element => element.tagName") == "SELECT":
        value_type.select_option(label="Tageswerte")
    else:
        value_type.click()
        control("daily_option", page.get_by_role("option", name="Tageswerte", exact=True)).click()

    step("entering the export start date")
    if wizard:
        _fill_date(control("start_date", page.locator("#dateFrom")), start)
        step("entering the export end date")
        _fill_date(control("end_date", page.locator("#dateTo")), end)
    else:
        _fill_date(control("start_date", page.get_by_label(re.compile("Zeitpunkt von", re.I))), start)
        step("entering the export end date")
        _fill_date(control("end_date", page.get_by_label(re.compile("Zeitpunkt bis", re.I))), end)
        step("selecting both meters")
        _select_meters(page, meter_ids, meter_selector, wizard)

    button_label = "Daten exportieren" if wizard else "Exportieren"
    step("clicking the export button")
    try:
        with page.expect_download() as download:
            control("export_button", page.get_by_role("button", name=button_label, exact=True)).click()
            step("waiting for the CSV download")
    except TimeoutError:
        if page.get_by_text("Es ist ein Netzwerkfehler passiert", exact=False).is_visible():
            raise RuntimeError("The portal reported a network error during export.") from None
        raise
    step("saving the downloaded CSV")
    download.value.save_as(destination)


def download_csv(destination: Path, start: date, end: date, meter_ids: list[str],
                 config: ConfigParser, *, report=print, debug=None, capture=None) -> None:
    """Save the website download to the caller's private working directory."""
    username = os.environ.get("WN_USERNAME")
    password = os.environ.get("WN_PASSWORD")
    if not username or not password:
        raise ValueError("Set WN_USERNAME and WN_PASSWORD in the job environment.")
    try:
        from playwright.sync_api import Error, TimeoutError, sync_playwright
    except ImportError:
        raise RuntimeError("Install requirements.txt and run python -m playwright install chromium.") from None

    timeout = config.getint("portal", "timeout_seconds", fallback=60)
    if timeout <= 0:
        raise ValueError("portal.timeout_seconds must be positive.")
    pause = config.getint("portal", "action_pause_ms", fallback=1500)
    if not 0 <= pause <= 10000:
        raise ValueError("portal.action_pause_ms must be between 0 and 10000.")
    phase = "starting Chromium (install the browser with python -m playwright install chromium)"
    page = None

    def step(name):
        nonlocal phase
        phase = name
        if debug:
            debug(f"Step: {name}.")

    if debug:
        debug(f"Browser timeout: {timeout}s. Action delay: {pause}ms.")
        debug("Starting Chromium.")
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=config.getboolean("portal", "headless", fallback=True), slow_mo=pause
            )
            for attempt in range(2):
                step("creating the browser session")
                page = None
                context = browser.new_context(accept_downloads=True, locale="de-AT", timezone_id="Europe/Vienna")
                try:
                    page = context.new_page()
                    page.set_default_timeout(timeout * 1000)
                    if debug:
                        debug(f"Browser session {attempt + 1}.")
                        _observe_page(page, debug)
                    _sign_in(page, config, username, password, step=step)
                    _export_csv(page, destination, start, end, meter_ids, config,
                                step=step, report=report, capture=capture)
                    break
                except _LoginFormTimeout as error:
                    if attempt > 0:
                        raise
                    report(f"{error} Retrying once in {LOGIN_RETRY_SECONDS} seconds.", file=sys.stderr)
                finally:
                    context.close()
                sleep(LOGIN_RETRY_SECONDS)
            browser.close()
    except (Error, RuntimeError, ValueError) as error:
        if debug:
            host = _debug_host(page.url) if page else "no page"
            debug(f"Stopped while {phase} ({type(error).__name__}, {host}).")
        if not isinstance(error, Error):
            raise
        # Playwright call logs can contain credential values, meter IDs and session URLs.
        if page and urlsplit(page.url).hostname == "validate.perfdrive.com":
            raise RuntimeError("The portal requests human verification in the browser.") from None
        outcome = "timed out" if isinstance(error, TimeoutError) else "failed"
        raise RuntimeError(f"Portal download {outcome} while {phase}.") from None
