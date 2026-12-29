"""
Uses the app in a real browser, with simulated devices.

The browser cannot reach the internet, as on a hotspot in the field.

The browser runs in another container. See tests/run.sh.
"""

import os
import re
import threading
import time

import pytest
from playwright.sync_api import Error, expect, sync_playwright
from werkzeug.serving import make_server

import plugins.implementations.morse.sdr_receiver as morse
import signals
from conftest import PLUGINS
from test_morse import FakeRtlSdr

PASSWORD = 'Test123!x'
PAGES = [
    '/dashboard/', '/logbook/', '/logbook/add', '/logbook/stats',
    '/plugins/',
    *(f'/plugin/{name}/' for name in PLUGINS),
    *(f'/plugin/{name}/settings' for name in PLUGINS),
    '/plugin/satdump/pipelines', '/plugin/satdump/products',
]


@pytest.fixture(scope='session')
def site(app):
    """The app on a real port, with its form protection on."""
    app.config['WTF_CSRF_ENABLED'] = True
    server = make_server('127.0.0.1', 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()


@pytest.fixture(scope='session')
def browser():
    with sync_playwright() as playwright:
        deadline = time.monotonic() + 90
        while True:
            try:
                browser = playwright.chromium.connect(
                    os.environ['BROWSER'])
                break
            except Error:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        yield browser
        browser.close()


class Problems(list):
    """Script errors and failed requests on a page."""

    def watch(self, page, site):
        page.on('pageerror', lambda e: self.append(f'script: {e}'))
        page.on('response', lambda r: self.append(
            f'{r.status} from {r.url}')
            if r.url.startswith(site) and r.status >= 400 else None)


@pytest.fixture
def new_page(browser, site):
    """Open pages that fail the test if anything on them breaks."""
    contexts, problems = [], Problems()

    def block(route):
        problems.append(f'needs the internet: {route.request.url}')
        route.abort()

    def make(**options):
        contexts.append(browser.new_context(base_url=site, **options))
        contexts[-1].set_default_timeout(10000)
        contexts[-1].route(
            lambda url: not url.startswith(site), block)
        page = contexts[-1].new_page()
        problems.watch(page, site)
        return page

    yield make
    for context in contexts:
        context.close()
    assert not problems


def sign_in(page):
    page.goto('/auth/login')
    page.get_by_label('Callsign').fill('W1TEST')
    page.get_by_label('Password').fill(PASSWORD)
    page.get_by_role('button', name='Sign In').click()
    page.wait_for_url('**/dashboard/')


@pytest.fixture(scope='session')
def _login(browser, site):
    """Register in the browser and keep the login for later pages."""
    context = browser.new_context(base_url=site)
    page = context.new_page()
    page.goto('/auth/register')
    page.get_by_label('Callsign').fill('W1TEST')
    page.get_by_label('Password', exact=True).fill(PASSWORD)
    page.get_by_label('Repeat Password').fill(PASSWORD)
    page.get_by_role('button', name='Register').click()
    page.wait_for_url('**/auth/login')
    sign_in(page)
    yield context.storage_state()
    context.close()


@pytest.fixture
def page(new_page, _login):
    return new_page(storage_state=_login)


def button(page, script):
    """The button that runs a script."""
    return page.locator(f'[onclick^="{script}"]').first


def test_log_in_and_out(new_page, _login):
    page = new_page()
    sign_in(page)
    expect(page.locator('nav')).to_contain_text('W1TEST')
    page.get_by_role('link', name='Logout').click()
    page.goto('/dashboard/')
    expect(page).to_have_url(re.compile('/auth/login'))


@pytest.mark.parametrize('path', PAGES)
def test_page_has_no_errors(page, path):
    page.goto(path)
    page.wait_for_timeout(700)      # For what it loads afterwards


@pytest.mark.parametrize('path', PAGES)
def test_dialogs_open(page, path):
    page.goto(path)
    buttons = page.locator(
        'main [data-bs-toggle="modal"], main [onclick^="showDbModal"],'
        ' main [onclick^="showGpsDetail"]')
    for i in range(buttons.count()):
        if not buttons.nth(i).is_visible():
            continue
        buttons.nth(i).click()
        dialog = page.locator('.modal.show')
        expect(dialog).to_be_visible()
        page.wait_for_timeout(400)      # For the fade
        dialog.locator('[data-bs-dismiss="modal"]').first.click()
        expect(page.locator('.modal.show')).to_have_count(0)


def test_styles_icons_and_pictures_load(page):
    page.goto('/plugin/morse/')
    assert page.evaluate(
        "getComputedStyle(document.querySelector('.card')).display"
    ) == 'flex'
    for font in ('900 16px "Font Awesome 6 Free"',
                 '400 16px "Font Awesome 6 Free"',
                 '400 16px "Font Awesome 6 Brands"'):
        assert page.evaluate(
            'async font => (await document.fonts.load(font)).length',
            font), font
    chart = page.get_by_alt_text('International Morse Code Chart')
    expect(chart).to_be_visible()
    assert chart.evaluate('image => image.naturalWidth') > 0


def test_menu_on_a_phone(new_page, _login):
    page = new_page(
        storage_state=_login, viewport={'width': 390, 'height': 800})
    page.goto('/dashboard/')
    page.locator('.navbar-toggler').click()
    page.locator('#pluginsDropdown').click()
    page.locator('.dropdown-item', has_text='Morse').click()
    page.wait_for_url('**/plugin/morse/')


def test_log_edit_and_delete_a_contact(page, tmp_path):
    page.goto('/logbook/add')
    page.locator('#contact_callsign').fill('VE3XYZ')
    page.locator('#mode').select_option('CW')
    page.locator('#band').select_option('40m')
    page.locator('#frequency').fill('7.03')
    page.locator('main form [type=submit]').click()
    page.wait_for_url('**/logbook/')
    row = page.locator('tr', has_text='VE3XYZ')
    expect(row).to_contain_text('7.030')

    row.locator('.btn-warning').click()
    page.locator('#frequency').fill('7.035')
    page.locator('main form [type=submit]').click()
    page.wait_for_url('**/logbook/')
    expect(row).to_contain_text('7.035')

    with page.expect_download() as download:
        page.get_by_role('link', name='Export ADIF').click()
    # The browser is in another container
    download.value.save_as(tmp_path / 'log.adi')
    assert 'VE3XYZ' in (tmp_path / 'log.adi').read_text()

    page.on('dialog', lambda dialog: dialog.accept())
    row.locator('.btn-danger').click()
    expect(row).to_have_count(0)


def test_dmr_receives_and_can_be_released(page, sdr, free_radio):
    sdr.send(446.0, signals.dmr())
    page.goto('/plugin/dmr/')
    page.locator('#freq-input').fill('446.0')
    button(page, 'setFrequency()').click()
    button(page, 'startRX()').click()
    expect(button(page, 'stopRX()')).to_be_visible()
    assert free_radio.get_owner('sdr') == 'DMR'
    assert sdr.frequencies()[-1] == 446.0

    # Another plugin is told who has it
    page.goto('/plugin/p25survey/')
    button(page, 'startRX()').click()
    expect(page.get_by_text('in use by the DMR plugin').first) \
        .to_be_visible()

    # The dashboard can take it away
    page.on('dialog', lambda dialog: dialog.accept())
    page.goto('/dashboard/')
    button(page, 'releaseDevice(').click()
    expect(page.locator('.toast.bg-success').first).to_be_visible()
    assert free_radio.get_owner('sdr') is None
    page.goto('/plugin/dmr/')
    expect(button(page, 'startRX()')).to_be_visible()


def test_p25_shows_the_system(page, sdr, free_radio):
    sdr.send(851.0, signals.p25('clear'))
    page.goto('/plugin/p25survey/')
    page.locator('#freq-input').fill('851.0')
    button(page, 'setFrequency()').click()
    button(page, 'startRX()').click()
    expect(button(page, 'stopRX()')).to_be_visible()
    expect(page.get_by_text('0x293').first).to_be_visible(
        timeout=20000)
    expect(page.get_by_text('1201').first).to_be_visible()
    button(page, 'stopRX()').click()
    expect(button(page, 'startRX()')).to_be_visible()
    assert free_radio.get_owner('sdr') is None


def test_morse_shows_the_text(page, monkeypatch, free_radio):
    monkeypatch.setattr(morse, 'RTLSDR_AVAILABLE', True)
    monkeypatch.setattr(morse, '_rtlsdr_module', FakeRtlSdr.module())
    monkeypatch.setattr(FakeRtlSdr, 'signal', (
        7.03, signals.morse_iq('CQ DE W1AW', wpm=20)))
    page.goto('/plugin/morse/')
    page.get_by_role('button', name='40m').click()
    expect(page.locator('#freq-input')).to_have_value(
        re.compile(r'^7\.030?$'))
    button(page, 'startReceiver()').click()
    expect(button(page, 'stopReceiver()')).to_be_visible()
    expect(page.locator('#decode-display')).to_contain_text(
        'CQ DE W1AW', timeout=20000)
    button(page, 'stopReceiver()').click()
    expect(button(page, 'startReceiver()')).to_be_visible()
    assert free_radio.get_owner('sdr') is None


def test_satdump_starts_and_stops(page, app, sdr, monkeypatch):
    manager = app.extensions['plugin_loader'] \
        .get_plugin('SatDump').manager
    program = str(sdr.folder / 'satdump')
    monkeypatch.setattr(manager, 'binary_path', program)
    monkeypatch.setattr(
        manager.pipeline_manager, 'satdump_binary', program)
    page.on('dialog', lambda dialog: dialog.accept())

    page.goto('/plugin/satdump/pipelines')
    page.locator('#pipeline').select_option('NOAA-19 APT')
    page.locator('main form [type=submit]').click()
    page.goto('/plugin/satdump/pipelines')
    stop = button(page, 'stopPipeline(')
    expect(stop).to_be_visible()
    stop.click()
    expect(stop).to_have_count(0)
    assert sdr.log[-1] == 'satdump close'
