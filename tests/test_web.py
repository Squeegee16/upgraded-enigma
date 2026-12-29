"""Every page, logging in, the logbook and the plugin pages."""

import json
import re

import pytest

from conftest import PLUGINS, ROOT

PAGES = [
    '/dashboard/', '/logbook/', '/logbook/add', '/logbook/stats',
    '/plugins/',
    *(f'/plugin/{name}/' for name in PLUGINS),
    *(f'/plugin/{name}/settings' for name in PLUGINS),
    '/plugin/satdump/pipelines',
]


def test_all_plugins_load(app):
    loaded = app.extensions['plugin_loader'].get_all_plugins()
    assert sorted(loaded) == sorted(PLUGINS.values())


@pytest.mark.parametrize('page', PAGES)
def test_page_opens(client, page):
    reply = client.get(page)
    assert reply.status_code == 200, reply.get_data(as_text=True)[:500]


@pytest.mark.parametrize('page', PAGES)
def test_page_needs_a_login(visitor, page):
    reply = visitor.get(page)
    assert reply.status_code == 302
    assert '/auth/login' in reply.location


@pytest.mark.parametrize('page', PAGES)
def test_page_scripts_are_complete(client, page):
    """Buttons and scripts only call functions that exist."""
    html = client.get(page).get_data(as_text=True)
    scripts = html + (ROOT / 'static/js/app.js').read_text()
    called = set(re.findall(
        r'\bon(?:click|change|input|submit)="\s*(?:return\s+)?'
        r'([A-Za-z_]\w*)\(', html))
    called |= set(re.findall(
        r'(?<![\w.])(showToast|apiPost|getCsrfToken)\(', html))
    called -= {'confirm', 'alert', 'if'}
    missing = [
        name for name in sorted(called) if not re.search(
            rf'function\s+{name}\s*\(|\b{name}\s*=', scripts)
    ]
    assert not missing


@pytest.mark.parametrize('page', PAGES + ['/auth/login'])
def test_page_does_not_need_the_internet(client, page):
    html = client.get(page, follow_redirects=True) \
        .get_data(as_text=True)
    files = re.findall(r'<(?:script|img|iframe)\b[^>]*\ssrc="([^"]+)',
                       html)
    files += re.findall(r'<link\b[^>]*\shref="([^"]+)', html)
    assert files
    for name in files:
        assert not re.match(r'(https?:)?//', name), name
        if name.startswith('/static/'):
            assert client.get(name).status_code == 200, name


def test_plugin_list_links_to_every_plugin(client):
    html = client.get('/plugins/').get_data(as_text=True)
    for name in PLUGINS:
        assert f'/plugin/{name}/' in html


def test_unknown_plugin_goes_back_to_the_list(client):
    reply = client.get('/plugins/nope')
    assert reply.status_code == 302
    assert reply.location.endswith('/plugins/')


def test_wrong_password(visitor, _account):
    visitor.post('/auth/login', data={
        **_account, 'password': 'wrong'})
    assert visitor.get('/dashboard/').status_code == 302


def test_log_and_export_a_contact(client):
    page = client.post('/logbook/add', follow_redirects=True, data={
        'contact_callsign': 'VE3ABC', 'mode': 'CW', 'band': '40m',
        'frequency': '7.03', 'timestamp': '2026-01-02 03:04:05',
        'signal_report_sent': '599', 'signal_report_rcvd': '579',
        'notes': '', 'grid': 'FN25',
    }).get_data(as_text=True)
    assert 'VE3ABC' in page

    adif = client.get('/logbook/export/adif').get_data(as_text=True)
    assert 'VE3ABC' in adif and '7.03' in adif
    assert 'VE3ABC' in client.get(
        '/logbook/export/csv').get_data(as_text=True)
    assert 'VE3ABC' in json.dumps(json.loads(
        client.get('/logbook/export/json').data))


def test_radio_pages_do_not_start_by_themselves(client):
    """A plugin that starts itself blocks the others."""
    for name in ('dmr', 'p25survey'):
        status = client.get(f'/plugin/{name}/api/status').get_json()
        assert not status['running'], name
    status = client.get('/plugin/morse/api/receiver/status').get_json()
    assert not status['receiver']['running']
